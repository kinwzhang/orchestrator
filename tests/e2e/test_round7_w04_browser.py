"""R7-04 real browser -> loopback HTTP -> production CLI external-edit recovery.

Headless Chrome loads the delivered UI from the real UI server whose CLI prefix
is the production gateway command. A separate writer changes the canonical file
after the first save, exactly as an external editor would. The store,
configuration and run are temporary and isolated; no live model or native dialog
is used.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from orch.contracts import FeatureSpec, Manifest, RunState, WorkerSpec, write_markdown
from orch.reporting import human_test_gate
from orch.store import StateStore, atomic_write
from orch.ui.server import UiServer

CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium",
                     "chromium-browser")
CANDIDATE = "e" * 40
EXTERNAL = "externally edited after the first save\n\nsecond external paragraph\n"


def _chrome() -> str | None:
    for name in CHROME_CANDIDATES:
        found = shutil.which(name)
        if found:
            return found
    return None


def _make_gate_run(tmp_path: Path, store: StateStore) -> dict:
    repo = tmp_path / "project-alpha"
    repo.mkdir()
    plan = store.run_dir("alpha-1") / "worktrees" / "feature" / ".plans" / "alpha"
    plan.mkdir(parents=True)
    write_markdown(plan / "feature.md", FeatureSpec(
        slug="alpha", target_project=repo, requirement=repo / "requirement.md",
        base_branch="main"))
    write_markdown(plan / "manifest.md", Manifest(
        slug="alpha", branch="feature/alpha",
        workers=[WorkerSpec(id="w1", title="w1", instruction="workers/w1.md",
                            allowed_paths=["src/**"])]))
    atomic_write(plan / "requirement.md", "# Requirement\n\nEvidence.\n")
    atomic_write(plan / "plan.md", "# Plan\n\nApproved content.\n")
    atomic_write(repo / ".orch.toml",
                 '[models.planner]\nmodel = "stub/planner"\nreasoning = "low"\n'
                 'adapter = "codex"\n')
    entry = {"slug": "alpha", "run_id": "alpha-1", "repo": str(repo),
             "plan": str(plan), "status": "ready"}
    atomic_write(store.data_dir / "features" / "alpha.json",
                 json.dumps(entry, indent=2))
    store.save(RunState(
        run_id="alpha-1", slug="alpha", phase="AWAITING_TEST", stage="NOTIFY",
        round=6, candidate={"sha": CANDIDATE, "path": str(tmp_path / "candidate")},
        workspace={"repo": str(repo), "base_sha": "1" * 40,
                   "feature_path": str(plan.parent.parent),
                   "feature_head": "2" * 40},
        started_at="2026-11-17T00:00:00+00:00"))
    for phase, stage, cycle in (
            ("RUNNING", "WORK", 5), ("AWAITING_TEST", "NOTIFY", 5),
            ("DISCUSSING", "WORK", 6), ("RUNNING", "WORK", 6),
            ("AWAITING_TEST", "NOTIFY", 6)):
        store.event("alpha-1", "transition", phase=phase, stage=stage, cycle=cycle)
    return entry


def _wait_for_first_version(store: StateStore, run_id: str, timeout: float = 90) -> dict:
    record_path = store.run_dir(run_id) / "feedback.json"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if record_path.is_file():
            try:
                record = json.loads(record_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                record = {}
            for context_entry in (record.get("contexts") or {}).values():
                if context_entry.get("versions"):
                    return context_entry
        time.sleep(0.05)
    raise AssertionError("the browser never saved a durable feedback version")


@pytest.mark.skipif(_chrome() is None, reason="Chrome/Chromium is not installed")
def test_real_browser_external_edit_recovery_and_reconnect(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    store = StateStore(tmp_path / "state")
    entry = _make_gate_run(tmp_path, store)
    before = store.load(entry["run_id"])
    events_before = store.events(entry["run_id"])

    document = store.run_dir(entry["run_id"]) / "testing-feedback.md"
    edited = threading.Event()
    writer_errors: list[BaseException] = []

    def external_writer():
        try:
            _wait_for_first_version(store, entry["run_id"])
            atomic_write(document, EXTERNAL)
            edited.set()
        except BaseException as exc:  # noqa: BLE001 - reported after the browser run
            writer_errors.append(exc)
            edited.set()

    writer = threading.Thread(target=external_writer, daemon=True)
    writer.start()

    prefix = (sys.executable, "-m", "orch", "--data-dir", str(store.data_dir))
    server = UiServer(("127.0.0.1", 0), data_dir=store.data_dir,
                      cli_argv_prefix=prefix,
                      test_harness_dir=Path("tests/fixtures").resolve())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        user_data = tmp_path / "chrome-profile"
        user_data.mkdir()
        command = [
            _chrome(), "--headless", "--disable-gpu", "--no-first-run",
            "--no-default-browser-check", f"--user-data-dir={user_data}",
            "--virtual-time-budget=45000", "--dump-dom",
            f"{server.origin}/harness/round7_feedback_recovery_harness.html",
        ]
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=180, check=False)
        assert completed.returncode == 0, completed.stderr[-3000:]
        match = re.search(r'<pre id="results">(.*?)</pre>', completed.stdout, re.DOTALL)
        assert match, "The harness did not publish a result element"
        payload = json.loads(match.group(1))
        assert payload["pass"] is True, json.dumps(payload, indent=2)
        assert len(payload["results"]) >= 14
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)
        writer.join(timeout=10)

    assert not writer_errors, writer_errors
    assert edited.is_set(), "the external writer never observed the first version"
    assert document.read_text(encoding="utf-8") == "my unsaved local draft"

    record = json.loads((store.run_dir(entry["run_id"]) / "feedback.json").read_text(
        encoding="utf-8"))
    context_entry = next(iter(record["contexts"].values()))
    versions = context_entry["versions"]
    assert [item["answer_version"] for item in versions] == [1, 2]
    assert versions[1]["raw_response"] == "my unsaved local draft"
    assert context_entry["external_bases"]["2"]["text"] == EXTERNAL
    assert context_entry["provenance"]["2"]["external"] is True
    for version in ("1", "2"):
        reference = context_entry["version_documents"][version]
        assert Path(reference["path"]).is_file()
    assert Path(context_entry["version_documents"]["1"]["path"]).read_text(
        encoding="utf-8") == "browser version one before the external edit\n"

    state = store.load(entry["run_id"])
    gate = human_test_gate(state, store.events(entry["run_id"]))
    assert gate is not None
    assert state.phase == before.phase == "AWAITING_TEST"
    assert state.stage == before.stage == "NOTIFY"
    assert state.round == before.round == 6
    assert state.candidate["sha"] == CANDIDATE
    assert not any(event.get("kind") == "transition"
                   for event in store.events(entry["run_id"])[len(events_before):])
