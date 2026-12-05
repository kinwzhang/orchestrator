"""R9 regression: the second Send on a reused feedback conversation.

Round 3 cycle 9: the operator sent feedback version 2, edited and saved
version 3, clicked Reload, and Send of version 3 was refused as
``stale_revision`` because the browser reused the run revision captured at
conversation startup. Headless Chrome drives the delivered UI through the real
loopback server and a read-only recording wrapper around the production
gateway. A stub adapter satisfies capability probes and a stub broker records
queued planner turns without starting any model.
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
from orch.store import StateStore, atomic_write
from orch.ui.server import UiServer

try:
    from orch.reporting import human_test_gate
except ImportError:
    human_test_gate = None

pytestmark = pytest.mark.skipif(
    human_test_gate is None,
    reason="W04-owned feedback gate and gateway operations are not present in "
           "this pre-integration checkout; the integrated candidate exercises "
           "this scenario")

CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium",
                     "chromium-browser")
CANDIDATE = "e" * 40
V1 = "round nine version one\n\nnever sent\n"
V2 = "round nine version two\n\nfirst send\n"
V3 = "round nine version three\n\nedited after send, saved, reloaded\n"
V4 = "round nine version four\n\nraced by a competing write\n"
HARNESS_REQUEST_ID = "99999999-9999-4999-8999-999999999999"


def _chrome() -> str | None:
    for name in CHROME_CANDIDATES:
        found = shutil.which(name)
        if found:
            return found
    return None


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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
        round=9, candidate={"sha": CANDIDATE, "path": str(tmp_path / "candidate")},
        workspace={"repo": str(repo), "base_sha": "1" * 40,
                   "feature_path": str(plan.parent.parent),
                   "feature_head": "2" * 40},
        started_at="2026-11-17T00:00:00+00:00"))
    for phase, stage, cycle in (
            ("RUNNING", "WORK", 8), ("AWAITING_TEST", "NOTIFY", 8),
            ("DISCUSSING", "WORK", 9), ("RUNNING", "WORK", 9),
            ("AWAITING_TEST", "NOTIFY", 9)):
        store.event("alpha-1", "transition", phase=phase, stage=stage, cycle=cycle)
    return entry


def _stub_codex(tmp_path: Path, monkeypatch) -> None:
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


def _pretend_live_broker(store: StateStore) -> None:
    process = psutil.Process(os.getpid())
    atomic_write(store.data_dir / "broker" / "broker.json", json.dumps({
        "version": 1, "pid": os.getpid(), "create_time": process.create_time(),
        "started_at": "2026-11-17T00:00:00+00:00"}))


class _StubPlanner:
    """Drains the broker inbox like a live broker finishing each turn.

    It records every queued command exactly as written and never runs a model.
    Without draining, a second Send would see the first turn still queued and be
    reported as busy rather than exercising run authority.
    """

    def __init__(self, store: StateStore) -> None:
        self.inbox = store.data_dir / "broker" / "inbox"
        self.received: list[dict] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=10)
        self._drain()

    def _drain(self) -> None:
        if not self.inbox.is_dir():
            return
        for path in sorted(self.inbox.glob("*.json")):
            try:
                self.received.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
            path.unlink(missing_ok=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._drain()
            self._stop.wait(0.05)


def _recording_prefix(tmp_path: Path) -> tuple[str, Path]:
    """A read-only wrapper that forwards to the production gateway and traces it."""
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
    return str(wrapper), trace


def _trace(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


@pytest.mark.skipif(_chrome() is None, reason="Chrome/Chromium is not installed")
def test_second_send_after_save_and_reload_uses_current_authority(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    store = StateStore(tmp_path / "state")
    entry = _make_gate_run(tmp_path, store)
    run_id = entry["run_id"]
    _stub_codex(tmp_path, monkeypatch)
    _pretend_live_broker(store)
    before = store.load(run_id)
    human_test_gate(before, store.events(run_id))
    events_before = store.events(run_id)

    wrapper, trace_path = _recording_prefix(tmp_path)
    prefix = (sys.executable, wrapper, "--data-dir", str(store.data_dir))
    server = UiServer(("127.0.0.1", 0), data_dir=store.data_dir,
                      cli_argv_prefix=prefix,
                      test_harness_dir=Path("tests/fixtures").resolve())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    planner = _StubPlanner(store)
    planner.start()
    try:
        user_data = tmp_path / "chrome-profile"
        user_data.mkdir()
        command = [
            _chrome(), "--headless", "--disable-gpu", "--no-first-run",
            "--no-default-browser-check", f"--user-data-dir={user_data}",
            "--virtual-time-budget=90000", "--dump-dom",
            f"{server.origin}/harness/round9_feedback_resend_harness.html",
        ]
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=300, check=False)
        assert completed.returncode == 0, completed.stderr[-3000:]
        match = re.search(r'<pre id="results">(.*?)</pre>', completed.stdout, re.DOTALL)
        assert match, "The harness did not publish a result element"
        payload = json.loads(match.group(1))
        assert payload["pass"] is True, json.dumps(payload, indent=2)
        assert len(payload["results"]) >= 20
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)
        planner.stop()

    # Independent trace of the exact production requests and responses.
    trace = _trace(trace_path)
    submits = [item for item in trace
               if item["request"]["operation"] == "feedback.submit"]
    starts = [item for item in trace
              if item["request"]["operation"] == "conversation.start"]
    saves = [item for item in trace if item["request"]["operation"] == "feedback.save"]
    assert [item["response"]["result"]["answer"]["answer_version"]
            for item in saves] == [1, 2, 3, 4]
    # One browser startup plus the harness's competing write.
    browser_start, competing = starts
    assert browser_start["request"]["request_id"] != HARNESS_REQUEST_ID
    assert competing["request"]["request_id"] == HARNESS_REQUEST_ID
    assert competing["response"]["error"] is None
    conversation_id = browser_start["response"]["result"]["conversation"]["id"]

    send_two, send_three, send_four = submits
    assert send_two["response"]["error"] is None
    assert send_two["request"]["params"]["answer_version"] == 2
    assert send_two["request"]["expected_revision"] == browser_start["response"]["revision"]
    # The regression: Send of version 3 must carry the post-save authority,
    # not the revision cached at conversation startup.
    assert send_three["response"]["error"] is None, send_three["response"]
    assert send_three["request"]["params"]["answer_version"] == 3
    assert send_three["request"]["params"]["conversation_id"] == conversation_id
    assert send_three["request"]["expected_revision"] == saves[2]["response"]["revision"]
    assert send_three["request"]["expected_revision"] != browser_start["response"]["revision"]
    # The competing write makes Send of version 4 stale; nothing is delivered.
    assert send_four["response"]["error"]["code"] == "stale_revision"
    assert send_four["request"]["params"]["answer_version"] == 4
    assert send_four["request"]["expected_revision"] == saves[3]["response"]["revision"]

    # Durable read-back: four saved versions; 2 and 3 submitted to the same
    # conversation; 1 never sent; 4 remains saved and the document keeps it.
    record = json.loads((store.run_dir(run_id) / "feedback.json").read_text(
        encoding="utf-8"))
    context_entry = next(iter(record["contexts"].values()))
    versions = context_entry["versions"]
    assert [item["raw_response"] for item in versions] == [V1, V2, V3, V4]
    deliveries = context_entry.get("deliveries", {})
    assert sorted(deliveries) == ["2", "3"]
    for version, text in (("2", V2), ("3", V3)):
        reference = context_entry["version_documents"][version]
        assert Path(reference["path"]).read_text(encoding="utf-8") == text
        assert reference["sha256"] == _sha(text)
        assert deliveries[version]["state"] == "submitted"
        assert deliveries[version]["conversation_id"] == conversation_id
        assert deliveries[version]["version_document"]["sha256"] == _sha(text)
    assert (store.run_dir(run_id) / "testing-feedback.md").read_text(
        encoding="utf-8") == V4

    # The stub planner received each sent version exactly once, in order, on
    # the reused conversation, each bound to the exact saved bytes.
    messages = [item for item in planner.received if item.get("op") == "send"]
    assert len(messages) == 2, planner.received
    assert all(message["conversation_id"] == conversation_id for message in messages)
    for text in (V1, V2, V3, V4):
        version_hits = [message for message in messages if _sha(text) in message["text"]]
        assert len(version_hits) == (1 if text in (V2, V3) else 0), text
    for index, version in enumerate(("2", "3")):
        path = context_entry["version_documents"][version]["path"]
        assert sum(path in message["text"] for message in messages) == 1
        assert path in messages[index]["text"]
        assert f"version {version} was explicitly saved" in messages[index]["text"]

    final = store.load(run_id)
    assert final.phase == before.phase == "AWAITING_TEST"
    assert final.stage == before.stage == "NOTIFY"
    assert final.round == before.round == 9
    assert final.candidate["sha"] == CANDIDATE
    assert not any(event.get("kind") == "transition"
                   for event in store.events(run_id)[len(events_before):])
