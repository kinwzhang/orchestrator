"""R8-01/02/04 real browser -> HTTP -> production gateway first Send journey.

Headless Chrome drives the delivered UI through the real loopback server. The
server's command prefix is a thin recording wrapper around the production CLI
gateway; the wrapper observes, never rewrites, requests or responses. A stub
adapter executable satisfies capability probes and a stub broker records the
single queued turn without starting any model. Store, configuration and run are
temporary and isolated.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import psutil
import pytest

from orch.contracts import FeatureSpec, Manifest, RunState, WorkerSpec, write_markdown
from orch.reporting import human_test_gate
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
                 'adapter = "codex"\n'
                 '[models.worker]\nmodel = "stub/worker"\nreasoning = "low"\n'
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


def _stub_codex(tmp_path: Path, monkeypatch) -> Path:
    binary = tmp_path / "bin" / "codex"
    binary.parent.mkdir(parents=True)
    binary.write_text(
        "#!/bin/sh\n"
        "case \"$*\" in\n"
        "  \"--version\") echo 'codex-cli 0.0.0-stub';;\n"
        "  \"exec --help\") echo '--json';;\n"
        "  \"exec resume --help\") echo '--json';;\n"
        "  \"app-server --help\") echo 'generate-json-schema';;\n"
        "  *) echo 'stub codex';;\n"
        "esac\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binary.parent}{os.pathsep}{os.environ.get('PATH', '')}")
    return binary


def _pretend_live_broker(store: StateStore) -> None:
    process = psutil.Process(os.getpid())
    atomic_write(store.data_dir / "broker" / "broker.json", json.dumps({
        "version": 1, "pid": os.getpid(), "create_time": process.create_time(),
        "started_at": "2026-11-17T00:00:00+00:00"}))


def _recording_prefix(tmp_path: Path, store: StateStore) -> tuple[str, Path]:
    """A read-only wrapper around the production gateway command.

    It forwards the exact request to the real command and appends the observed
    request, response and exit code to a trace. It changes no behaviour.
    """
    trace = tmp_path / "gateway-trace.jsonl"
    wrapper = tmp_path / "recording_gateway.py"
    wrapper.write_text(
        "import io, json, sys\n"
        "from pathlib import Path\n"
        "from orch.cli import main\n"
        f"TRACE = Path({str(trace)!r})\n"
        "text = sys.stdin.read()\n"
        "try:\n"
        "    request = json.loads(text)\n"
        "except ValueError:\n"
        "    request = None\n"
        "sys.stdin = io.StringIO(text)\n"
        "out = io.StringIO()\n"
        "original = sys.stdout\n"
        "sys.stdout = out\n"
        "try:\n"
        "    code = main(sys.argv[1:])\n"
        "finally:\n"
        "    sys.stdout = original\n"
        "lines = out.getvalue().splitlines()\n"
        "response = json.loads(lines[0]) if lines else None\n"
        "with TRACE.open('a', encoding='utf-8') as stream:\n"
        "    stream.write(json.dumps({'request': request, 'response': response,\n"
        "                             'code': code}) + '\\n')\n"
        "sys.stdout.write(out.getvalue())\n"
        "sys.exit(code)\n", encoding="utf-8")
    assert store.data_dir.is_dir()
    return str(wrapper), trace


def _trace(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


@pytest.mark.skipif(_chrome() is None, reason="Chrome/Chromium is not installed")
def test_real_browser_saves_starts_sends_and_saves_again(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    store = StateStore(tmp_path / "state")
    entry = _make_gate_run(tmp_path, store)
    _stub_codex(tmp_path, monkeypatch)
    _pretend_live_broker(store)
    before = store.load(entry["run_id"])
    human_test_gate(before, store.events(entry["run_id"]))
    events_before = store.events(entry["run_id"])

    wrapper, trace_path = _recording_prefix(tmp_path, store)
    prefix = (sys.executable, wrapper, "--data-dir", str(store.data_dir))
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
            "--virtual-time-budget=60000", "--dump-dom",
            f"{server.origin}/harness/round8_feedback_send_harness.html",
        ]
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=240, check=False)
        assert completed.returncode == 0, completed.stderr[-3000:]
        match = re.search(r'<pre id="results">(.*?)</pre>', completed.stdout, re.DOTALL)
        assert match, "The harness did not publish a result element"
        payload = json.loads(match.group(1))
        assert payload["pass"] is True, json.dumps(payload, indent=2)
        assert len(payload["results"]) >= 13
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)

    # Independent trace of the exact production requests and responses.
    trace = _trace(trace_path)
    operations = [item["request"]["operation"] for item in trace]
    assert operations.count("feedback.save") == 2
    assert operations.count("conversation.start") == 1
    assert operations.count("feedback.submit") == 1
    assert all(item["response"] and item["response"]["error"] is None for item in trace)

    sequence = [item for item in trace
                if item["request"]["operation"] in
                {"feedback.save", "conversation.start", "feedback.submit"}]
    save_one, start, submit, save_two = sequence
    assert save_one["request"]["params"]["expected_document_sha256"] == "0" * 64
    assert save_one["request"]["params"]["prior_answer_version"] is None
    assert save_one["response"]["revision"] == "run:alpha-1:2"
    assert start["request"]["expected_revision"] == save_one["response"]["revision"]
    assert start["response"]["revision"] == "run:alpha-1:3"
    assert submit["request"]["expected_revision"] == start["response"]["revision"]
    assert submit["response"]["revision"] == start["response"]["revision"]
    assert save_two["request"]["expected_revision"] == submit["response"]["revision"]
    assert save_two["response"]["revision"] == "run:alpha-1:4"

    first_text = "round eight first feedback version\n\nfirst body\n"
    first_sha = hashlib.sha256(first_text.encode("utf-8")).hexdigest()
    assert save_two["request"]["params"]["expected_document_sha256"] == first_sha
    assert save_two["request"]["params"]["prior_answer_version"] == 1

    conversation_id = start["response"]["result"]["conversation"]["id"]
    assert submit["request"]["params"]["conversation_id"] == conversation_id
    assert submit["request"]["params"]["answer_version"] == 1

    # Durability read-back: two saved versions, one immutable consumed version,
    # one queued turn and no lifecycle change.
    record = json.loads((store.run_dir(entry["run_id"]) / "feedback.json").read_text(
        encoding="utf-8"))
    context_entry = next(iter(record["contexts"].values()))
    versions = context_entry["versions"]
    assert [item["answer_version"] for item in versions] == [1, 2]
    assert versions[0]["raw_response"] == (
        "round eight first feedback version\n\nfirst body\n")
    assert versions[1]["raw_response"] == (
        "round eight second feedback version\n\nedited after send\n")
    first_reference = context_entry["version_documents"]["1"]
    assert Path(first_reference["path"]).read_text(encoding="utf-8") == (
        "round eight first feedback version\n\nfirst body\n")
    receipt = context_entry["deliveries"]["1"]
    assert receipt["state"] == "submitted"
    assert receipt["conversation_id"] == conversation_id
    assert receipt["version_document"]["sha256"] == first_reference["sha256"]
    assert submit["response"]["result"]["answer"]["delivery"]["id"] == (
        versions[0]["delivery"]["id"])

    inbox = sorted((store.data_dir / "broker" / "inbox").glob("*.json"))
    assert len(inbox) == 1
    message = json.loads(inbox[0].read_text(encoding="utf-8"))
    assert message["op"] == "send"
    assert message["conversation_id"] == conversation_id
    assert first_reference["sha256"] in message["text"]
    assert first_reference["path"] in message["text"]
    assert "round eight second feedback version" not in message["text"]

    final = store.load(entry["run_id"])
    assert final.phase == before.phase == "AWAITING_TEST"
    assert final.stage == before.stage == "NOTIFY"
    assert final.round == before.round == 6
    assert final.candidate["sha"] == CANDIDATE
    assert not any(event.get("kind") == "transition"
                   for event in store.events(entry["run_id"])[len(events_before):])
