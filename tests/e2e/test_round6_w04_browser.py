"""R6-05 real browser -> loopback HTTP -> production CLI feedback journey.

Headless Chrome loads the delivered UI from the real UI server whose CLI prefix
is the production gateway command. The store, configuration and run are
temporary and isolated; no live model or native dialog is used.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from orch.contracts import FeatureSpec, Manifest, RunState, WorkerSpec, write_markdown
from orch.store import StateStore, atomic_write
from orch.ui.server import UiServer

CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium",
                     "chromium-browser")
CANDIDATE = "e" * 40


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


@pytest.mark.skipif(_chrome() is None, reason="Chrome/Chromium is not installed")
def test_real_browser_feedback_gate_save_and_reload(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    store = StateStore(tmp_path / "state")
    entry = _make_gate_run(tmp_path, store)
    before = store.load(entry["run_id"])
    events_before = store.events(entry["run_id"])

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
            "--virtual-time-budget=30000", "--dump-dom",
            f"{server.origin}/harness/round6_feedback_harness.html",
        ]
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=120, check=False)
        assert completed.returncode == 0, completed.stderr[-3000:]
        match = re.search(r'<pre id="results">(.*?)</pre>', completed.stdout, re.DOTALL)
        assert match, "The harness did not publish a result element"
        payload = json.loads(match.group(1))
        assert payload["pass"] is True, json.dumps(payload, indent=2)
        assert len(payload["results"]) >= 12
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)

    document = store.run_dir(entry["run_id"]) / "testing-feedback.md"
    text = document.read_text(encoding="utf-8")
    assert text == "real browser feedback\n\nsecond paragraph"
    record = json.loads((store.run_dir(entry["run_id"]) / "feedback.json").read_text(
        encoding="utf-8"))
    versions = next(iter(record["contexts"].values()))["versions"]
    assert [item["answer_version"] for item in versions] == [1]
    after = store.load(entry["run_id"])
    assert after.phase == before.phase == "AWAITING_TEST"
    assert after.stage == before.stage == "NOTIFY"
    assert after.round == before.round == 6
    assert after.candidate["sha"] == CANDIDATE
    assert not any(event.get("kind") == "transition"
                   for event in store.events(entry["run_id"])[len(events_before):])
