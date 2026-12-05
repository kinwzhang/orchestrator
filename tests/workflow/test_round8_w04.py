"""Round-eight run authority and production gateway integration.

Every mutation and coherent read in these journeys runs through the real
command-line gateway and, where marked, the real loopback HTTP proxy. Broker and
adapter behaviour are stubs; no live model, native dialog or live run state is
used.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import sys
import threading
import uuid
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from orch import conversations
from orch.cli import main
from orch.contracts import FeatureSpec, Manifest, RunState, WorkerSpec, write_markdown
from orch.reporting import human_test_gate
from orch.store import StateStore, atomic_write
from orch.ui.server import UiServer

CANDIDATE = "e" * 40


def _request(operation: str, params: dict | None = None, *, run_id=None,
             revision=None, request_id=None) -> dict:
    return {
        "version": 1,
        "request_id": request_id or str(uuid.uuid4()),
        "operation": operation,
        "run_id": run_id,
        "expected_revision": revision,
        "params": params or {},
    }


def _invoke(store: StateStore, request: dict, tmp_path: Path, capsys) -> tuple[int, dict]:
    path = tmp_path / f"request-{uuid.uuid4().hex}.json"
    atomic_write(path, json.dumps(request))
    code = main(["--data-dir", str(store.data_dir), "gateway", "request", "--input",
                 str(path)])
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1, (captured.out, captured.err)
    return code, json.loads(lines[0])


def _make_development(tmp_path: Path, store: StateStore) -> dict:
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


def _setup(tmp_path, monkeypatch) -> tuple[StateStore, dict, dict, dict]:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    store = StateStore(tmp_path / "state")
    entry = _make_development(tmp_path, store)
    state = store.load(entry["run_id"])
    gate = human_test_gate(state, store.events(entry["run_id"]))
    assert gate is not None
    return store, entry, gate, state


def _revision(store: StateStore, run_id: str) -> str:
    return f"run:{run_id}:{store.load(run_id).revision}"


def _document(store, entry) -> Path:
    return store.run_dir(entry["run_id"]) / "testing-feedback.md"


def _sha_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _save(store, entry, gate, text: str, *, expected: str = "0" * 64,
          prior: int | None = None, revision: str | None = None,
          request_id: str | None = None, tmp_path, capsys):
    return _invoke(store, _request("feedback.save", {
        "context": gate, "text": text,
        "expected_document_sha256": expected, "prior_answer_version": prior,
    }, run_id=entry["run_id"],
        revision=revision or _revision(store, entry["run_id"]),
        request_id=request_id), tmp_path, capsys)


def _get(store, entry, gate, tmp_path, capsys):
    return _invoke(store, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"]),
        tmp_path, capsys)


@pytest.fixture
def no_broker(monkeypatch):
    monkeypatch.setattr(conversations.BrokerClient, "ensure_broker", lambda self: None)

    class FakeTransport:
        def capabilities(self):
            return SimpleNamespace(supported=True, detail="")

    monkeypatch.setattr(conversations, "transport_for",
                        lambda adapter, executable=None, secrets=(): FakeTransport())


def _conversation_record(store, entry, gate, *, conversation_id="conv-feedback",
                         purpose="testing_feedback", state="ready") -> dict:
    from orch.conversations import ConversationBroker

    record = {
        "version": 1, "id": conversation_id,
        "attempt_id": f"feedback-6-{gate['visit_id']}",
        "purpose": purpose, "adapter": "codex",
        "adapter_session_id": "session-feedback", "state": state, "resumed": False,
        "model": "stub/planner", "reasoning": "low",
        "cwd": str(Path(entry["repo"]).resolve()),
        "created_at": "2026-11-17T00:00:00+00:00",
        "updated_at": "2026-11-17T00:00:00+00:00", "sequence": 0,
        "exchanges": [], "pending_messages": [], "parked_messages": [],
        "retained_context": [], "last_error": None,
        "run_id": entry["run_id"], "role": "planner",
        "feedback_context": dict(gate),
        "phase": "AWAITING_TEST", "candidate_sha": CANDIDATE, "cycle": 6,
    }
    ConversationBroker(store.data_dir / "broker").save(record)
    return record


def _inbox(store) -> list[dict]:
    return [json.loads(path.read_text(encoding="utf-8"))
            for path in sorted((store.data_dir / "broker" / "inbox").glob("*.json"))]


def _receipts(store, entry) -> dict:
    path = store.run_dir(entry["run_id"]) / "receipts.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


# ---------------------------------------------------------------------------
# R8-I1: coherent read authority and post-effect mutation authority
# ---------------------------------------------------------------------------

def test_reads_report_the_authority_of_their_own_observation(
        tmp_path, monkeypatch, capsys):
    store, entry, gate, _state = _setup(tmp_path, monkeypatch)
    observed = _revision(store, entry["run_id"])
    events_before = len(store.events(entry["run_id"]))

    code, status = _invoke(store, _request(
        "status.get", run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 0, status
    assert status["revision"] == observed
    assert status["result"]["run"]["revision"] == observed

    code, read = _get(store, entry, gate, tmp_path, capsys)
    assert code == 0, read
    assert read["revision"] == observed
    assert read["result"]["latest_answer_version"] is None
    assert store.load(entry["run_id"]).revision == int(observed.rsplit(":", 1)[1])
    assert len(store.events(entry["run_id"])) == events_before
    assert not _document(store, entry).exists()


def test_conversation_start_reports_post_effect_authority_and_stales_pre_start(
        tmp_path, monkeypatch, capsys, no_broker):
    store, entry, gate, _state = _setup(tmp_path, monkeypatch)
    pre_start = _revision(store, entry["run_id"])
    code, started = _invoke(store, _request("conversation.start", {
        "purpose": "testing_feedback", "adapter": "codex",
        "resume_id": None, "feedback_context": gate,
    }, run_id=entry["run_id"], revision=pre_start), tmp_path, capsys)
    assert code == 0, started
    post_start = _revision(store, entry["run_id"])
    assert started["revision"] == post_start
    assert started["revision"] != pre_start
    conversation_id = started["result"]["conversation"]["id"]

    # The first dependent action built from the pre-start token is refused.
    code, stale = _invoke(store, _request("feedback.submit", {
        "context": gate, "answer_version": 1,
        "conversation_id": conversation_id,
    }, run_id=entry["run_id"], revision=pre_start), tmp_path, capsys)
    assert code == 3, stale
    assert stale["error"]["code"] == "stale_revision"

    # A correctly addressed submit uses the post-start authority and reports the
    # unchanged current authority, not an invented one.
    code, saved = _save(store, entry, gate, "version one\n", revision=post_start,
                        tmp_path=tmp_path, capsys=capsys)
    assert code == 0, saved
    current = _revision(store, entry["run_id"])
    assert saved["revision"] == current
    code, submitted = _invoke(store, _request("feedback.submit", {
        "context": gate, "answer_version": 1,
        "conversation_id": conversation_id,
    }, run_id=entry["run_id"], revision=current), tmp_path, capsys)
    assert code == 0, submitted
    assert submitted["revision"] == current
    assert submitted["result"]["answer"]["delivery"]["state"] == "submitted"


def test_failed_mutations_expose_no_authority_and_reinforce_no_guess(
        tmp_path, monkeypatch, capsys):
    store, entry, gate, _state = _setup(tmp_path, monkeypatch)
    code, refused = _invoke(store, _request("feedback.save", {
        "context": gate, "text": "refused\n",
        "expected_document_sha256": "0" * 64, "prior_answer_version": None,
    }, run_id=entry["run_id"], revision="run:alpha-1:999"), tmp_path, capsys)
    assert code == 3, refused
    assert refused["revision"] is None
    assert refused["error"]["code"] == "stale_revision"
    assert not _document(store, entry).exists()
    assert _receipts(store, entry)[refused["request_id"]]["state"] == "complete"


def test_other_conversation_and_answer_mutations_report_current_authority(
        tmp_path, monkeypatch, capsys, no_broker):
    store, entry, gate, _state = _setup(tmp_path, monkeypatch)
    conversation = _conversation_record(store, entry, gate, state="busy")

    operations = [
        ("chat.send", {"conversation_id": conversation["id"],
                       "purpose": "testing_feedback", "question_id": None,
                       "text": "legacy chat save\n"}),
    ]
    for operation, params in operations:
        before = _revision(store, entry["run_id"])
        code, payload = _invoke(store, _request(
            operation, params, run_id=entry["run_id"], revision=before),
            tmp_path, capsys)
        assert code == 0, payload
        assert payload["revision"] == _revision(store, entry["run_id"])

    # ask/answer save and notify are run-scoped mutations and must expose the
    # current authority even when the durable run state did not advance.
    before = _revision(store, entry["run_id"])
    code, saved = _invoke(store, _request("answers.save", {
        "question_id": "q1", "raw_response": "an operator answer\n",
        "expected_document_sha256": "0" * 64, "prior_answer_version": None,
    }, run_id=entry["run_id"], revision=before), tmp_path, capsys)
    assert code == 0, saved
    assert saved["revision"] == _revision(store, entry["run_id"])
    code, notified = _invoke(store, _request("answers.notify", {
        "question_id": "q1", "answer_version": 1,
    }, run_id=entry["run_id"], revision=saved["revision"]), tmp_path, capsys)
    assert code == 0, notified
    assert notified["revision"] == _revision(store, entry["run_id"])

    code, exited = _invoke(store, _request("conversation.exit", {
        "conversation_id": conversation["id"],
    }, run_id=entry["run_id"], revision=notified["revision"]), tmp_path, capsys)
    assert code == 0, exited
    assert exited["revision"] == _revision(store, entry["run_id"])

    planning = _conversation_record(store, entry, gate,
                                    conversation_id="conv-plan",
                                    purpose="planning", state="ready")
    code, finished = _invoke(store, _request("conversation.finish_planning", {
        "conversation_id": planning["id"],
    }, run_id=entry["run_id"], revision=exited["revision"]), tmp_path, capsys)
    assert code == 0, finished
    assert finished["revision"] == _revision(store, entry["run_id"])


def test_replay_keeps_original_authority_and_cannot_regress_authority(
        tmp_path, monkeypatch, capsys):
    store, entry, gate, _state = _setup(tmp_path, monkeypatch)
    request_id = "11111111-1111-4111-8111-111111111111"
    original_revision = _revision(store, entry["run_id"])
    code, first = _save(store, entry, gate, "first version\n",
                        revision=original_revision, request_id=request_id,
                        tmp_path=tmp_path, capsys=capsys)
    assert code == 0, first
    first_revision = first["revision"]

    # A newer mutation advances the run authority.
    code, second = _save(store, entry, gate, "second version\n",
                         expected=_sha_text("first version\n"), prior=1,
                         tmp_path=tmp_path, capsys=capsys)
    assert code == 0, second
    current = _revision(store, entry["run_id"])
    assert current != first_revision

    code, replay = _save(store, entry, gate, "first version\n",
                         revision=original_revision, request_id=request_id,
                         tmp_path=tmp_path, capsys=capsys)
    assert code == 0, replay
    assert replay["replayed"] is True
    assert replay["revision"] == first_revision
    record = json.loads((store.run_dir(entry["run_id"]) / "feedback.json").read_text(
        encoding="utf-8"))
    versions = next(iter(record["contexts"].values()))["versions"]
    assert [item["raw_response"] for item in versions] == [
        "first version\n", "second version\n"]
    assert store.load(entry["run_id"]).revision == int(current.rsplit(":", 1)[1])


# ---------------------------------------------------------------------------
# R8-01/02/03: real loopback HTTP through the production command-line gateway
# ---------------------------------------------------------------------------

@pytest.fixture
def live_server(tmp_path):
    store = StateStore(tmp_path / "state")
    prefix = (sys.executable, "-m", "orch", "--data-dir", str(store.data_dir))
    server = UiServer(("127.0.0.1", 0), data_dir=store.data_dir,
                      cli_argv_prefix=prefix)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield store, server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


def _post(server, payload: dict) -> tuple[int, dict]:
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1],
                                           timeout=60)
    try:
        connection.request(
            "POST", "/api/request", body=json.dumps(payload),
            headers={"Content-Type": "application/json",
                     "X-Orch-Token": server.token})
        response = connection.getresponse()
        return response.status, json.loads(response.read().decode("utf-8"))
    finally:
        connection.close()


def _pretend_live_broker(store: StateStore) -> None:
    process = psutil.Process(os.getpid())
    atomic_write(store.data_dir / "broker" / "broker.json", json.dumps({
        "version": 1, "pid": os.getpid(), "create_time": process.create_time(),
        "started_at": "2026-11-17T00:00:00+00:00"}))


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


def test_real_http_first_save_start_send_and_later_save_share_authority(
        tmp_path, monkeypatch, live_server):
    store, server = live_server
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    entry = _make_development(tmp_path, store)
    _stub_codex(tmp_path, monkeypatch)
    _pretend_live_broker(store)
    state = store.load(entry["run_id"])
    gate = human_test_gate(state, store.events(entry["run_id"]))
    events_baseline = len(store.events(entry["run_id"]))

    save_one = _request("feedback.save", {
        "context": gate, "text": "version one\n",
        "expected_document_sha256": "0" * 64, "prior_answer_version": None,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"]))
    status, saved_one = _post(server, save_one)
    assert status == 200, saved_one
    assert saved_one["result"]["answer"]["answer_version"] == 1
    save_authority = saved_one["revision"]
    assert save_authority == _revision(store, entry["run_id"])

    start = _request("conversation.start", {
        "purpose": "testing_feedback", "adapter": "codex",
        "resume_id": None, "feedback_context": gate,
    }, run_id=entry["run_id"], revision=save_authority)
    status, started = _post(server, start)
    assert status == 200, started
    start_authority = started["revision"]
    assert start_authority != save_authority
    assert start_authority == _revision(store, entry["run_id"])
    conversation_id = started["result"]["conversation"]["id"]

    # A Send still carrying the pre-start token must be refused.
    status, stale = _post(server, _request("feedback.submit", {
        "context": gate, "answer_version": 1,
        "conversation_id": conversation_id,
    }, run_id=entry["run_id"], revision=save_authority))
    assert status == 409, stale
    assert stale["error"]["code"] == "stale_revision"
    assert _inbox(store) == []

    submit = _request("feedback.submit", {
        "context": gate, "answer_version": 1,
        "conversation_id": conversation_id,
    }, run_id=entry["run_id"], revision=start_authority)
    status, submitted = _post(server, submit)
    assert status == 200, submitted
    assert submitted["revision"] == start_authority
    assert submitted["result"]["answer"]["delivery"]["state"] == "submitted"
    messages = _inbox(store)
    assert len(messages) == 1
    assert messages[0]["op"] == "send"
    exact = messages[0]["text"]
    assert "version 1" in exact
    assert "SHA-256" in exact

    save_two = _request("feedback.save", {
        "context": gate, "text": "version two edited after send\n",
        "expected_document_sha256": _sha_text("version one\n"),
        "prior_answer_version": 1,
    }, run_id=entry["run_id"], revision=start_authority)
    status, saved_two = _post(server, save_two)
    assert status == 200, saved_two
    assert saved_two["result"]["answer"]["answer_version"] == 2
    assert saved_two["revision"] == _revision(store, entry["run_id"])
    assert _document(store, entry).read_text(encoding="utf-8") == (
        "version two edited after send\n")

    # Independent durable read-back: both saved versions and the immutable
    # version documents survive, and one broker turn was queued.
    record = json.loads((store.run_dir(entry["run_id"]) / "feedback.json").read_text(
        encoding="utf-8"))
    context_entry = next(iter(record["contexts"].values()))
    assert [item["answer_version"] for item in context_entry["versions"]] == [1, 2]
    for version in ("1", "2"):
        reference = context_entry["version_documents"][version]
        assert Path(reference["path"]).is_file()
    assert Path(context_entry["version_documents"]["1"]["path"]).read_text(
        encoding="utf-8") == "version one\n"
    receipt = context_entry["deliveries"]["1"]
    assert receipt["state"] == "submitted"
    assert receipt["version_document"]["sha256"] == _sha_text("version one\n")

    receipts = _receipts(store, entry)
    assert receipts[save_one["request_id"]]["response"]["revision"] == save_authority
    assert receipts[start["request_id"]]["response"]["revision"] == start_authority
    assert receipts[submit["request_id"]]["response"]["revision"] == start_authority
    assert receipts[save_two["request_id"]]["response"]["revision"] == saved_two[
        "revision"]

    final = store.load(entry["run_id"])
    assert final.phase == "AWAITING_TEST"
    assert final.stage == "NOTIFY"
    assert final.round == 6
    assert final.candidate["sha"] == CANDIDATE
    assert not any(event.get("kind") == "transition"
                   for event in store.events(entry["run_id"])[events_baseline:])


def test_real_http_competing_write_refuses_stale_effect_then_recovery_succeeds(
        tmp_path, monkeypatch, live_server):
    store, server = live_server
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    entry = _make_development(tmp_path, store)
    state = store.load(entry["run_id"])
    gate = human_test_gate(state, store.events(entry["run_id"]))

    status, first = _post(server, _request("feedback.save", {
        "context": gate, "text": "first tab body\n",
        "expected_document_sha256": "0" * 64, "prior_answer_version": None,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])))
    assert status == 200, first
    observed = {
        "revision": first["revision"],
        "hash": _sha_text("first tab body\n"),
        "prior": 1,
    }

    # Another writer saves a newer version before the first tab acts.
    status, second = _post(server, _request("feedback.save", {
        "context": gate, "text": "second writer body\n",
        "expected_document_sha256": observed["hash"],
        "prior_answer_version": observed["prior"],
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])))
    assert status == 200, second

    status, stale = _post(server, _request("feedback.save", {
        "context": gate, "text": "first tab overwrite\n",
        "expected_document_sha256": observed["hash"],
        "prior_answer_version": observed["prior"],
    }, run_id=entry["run_id"], revision=observed["revision"]))
    assert status == 409, stale
    assert stale["error"]["code"] == "stale_revision"
    assert stale["revision"] is None
    assert _document(store, entry).read_text(encoding="utf-8") == "second writer body\n"

    # Reload is a coherent read that refreshes authority and latest version.
    status, refreshed = _post(server, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"]))
    assert status == 200, refreshed
    assert refreshed["revision"] == _revision(store, entry["run_id"])
    assert refreshed["result"]["answer"]["answer_version"] == 2
    assert refreshed["result"]["document"]["sha256"] == _sha_text("second writer body\n")

    status, recovered = _post(server, _request("feedback.save", {
        "context": gate, "text": "explicitly reconciled body\n",
        "expected_document_sha256": refreshed["result"]["document"]["sha256"],
        "prior_answer_version": refreshed["result"]["latest_answer_version"],
    }, run_id=entry["run_id"], revision=refreshed["revision"]))
    assert status == 200, recovered
    assert recovered["result"]["answer"]["answer_version"] == 3
    assert _document(store, entry).read_text(encoding="utf-8") == (
        "explicitly reconciled body\n")
    assert store.load(entry["run_id"]).phase == "AWAITING_TEST"
