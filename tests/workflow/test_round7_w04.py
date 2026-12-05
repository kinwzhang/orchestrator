"""Round-seven production feedback recovery and exact-version delivery.

The journeys use the real command-line gateway, the real loopback HTTP proxy and
the durable feedback record with an isolated store. Broker and adapters are
stubs; no live model, native dialog or live run state is used.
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

import pytest

from orch import conversations
from orch.cli import main
from orch.contracts import (
    FeatureSpec,
    GatewayFeedbackGet,
    GatewayFeedbackObservation,
    GatewayFeedbackSave,
    Manifest,
    RunState,
    WorkerSpec,
    write_markdown,
)
from orch.reporting import feedback_context_key, human_test_gate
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


def _make_development(tmp_path: Path, store: StateStore, slug: str = "alpha") -> dict:
    repo = tmp_path / f"project-{slug}"
    repo.mkdir(exist_ok=True)
    plan = store.run_dir(f"{slug}-1") / "worktrees" / "feature" / ".plans" / slug
    plan.mkdir(parents=True, exist_ok=True)
    write_markdown(plan / "feature.md", FeatureSpec(
        slug=slug, target_project=repo, requirement=repo / "requirement.md",
        base_branch="main"))
    write_markdown(plan / "manifest.md", Manifest(
        slug=slug, branch=f"feature/{slug}",
        workers=[WorkerSpec(id="w1", title="w1", instruction="workers/w1.md",
                            allowed_paths=["src/**"])]))
    atomic_write(plan / "requirement.md", "# Requirement\n\nEvidence.\n")
    atomic_write(plan / "plan.md", "# Plan\n\nApproved content.\n")
    atomic_write(repo / ".orch.toml",
                 '[models.planner]\nmodel = "stub/planner"\nreasoning = "low"\n'
                 'adapter = "codex"\n'
                 '[models.worker]\nmodel = "stub/worker"\nreasoning = "low"\n'
                 'adapter = "codex"\n')
    entry = {"slug": slug, "run_id": f"{slug}-1", "repo": str(repo),
             "plan": str(plan), "status": "ready"}
    atomic_write(store.data_dir / "features" / f"{slug}.json",
                 json.dumps(entry, indent=2))
    store.save(RunState(
        run_id=f"{slug}-1", slug=slug, phase="AWAITING_TEST", stage="NOTIFY",
        round=6, candidate={"sha": CANDIDATE, "path": str(tmp_path / "candidate")},
        workspace={"repo": str(repo), "base_sha": "1" * 40,
                   "feature_path": str(plan.parent.parent),
                   "feature_head": "2" * 40},
        started_at="2026-11-17T00:00:00+00:00"))
    for phase, stage, cycle in (
            ("RUNNING", "WORK", 5), ("AWAITING_TEST", "NOTIFY", 5),
            ("DISCUSSING", "WORK", 6), ("RUNNING", "WORK", 6),
            ("AWAITING_TEST", "NOTIFY", 6)):
        store.event(entry["run_id"], "transition", phase=phase, stage=stage,
                    cycle=cycle)
    return entry


def _setup(tmp_path, monkeypatch) -> tuple[StateStore, dict, dict]:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    store = StateStore(tmp_path / "state")
    entry = _make_development(tmp_path, store)
    state = store.load(entry["run_id"])
    gate = human_test_gate(state, store.events(entry["run_id"]))
    assert gate is not None
    return store, entry, gate


def _revision(store: StateStore, run_id: str) -> str:
    return f"run:{run_id}:{store.load(run_id).revision}"


def _document(store, entry) -> Path:
    return store.run_dir(entry["run_id"]) / "testing-feedback.md"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _save(store, entry, gate, text: str, *, expected: str,
          prior: int | None, tmp_path, capsys, request_id=None):
    return _invoke(store, _request("feedback.save", {
        "context": gate, "text": text,
        "expected_document_sha256": expected, "prior_answer_version": prior,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"]),
        request_id=request_id), tmp_path, capsys)


def _get(store, entry, gate, tmp_path, capsys):
    return _invoke(store, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"]),
        tmp_path, capsys)


def _record(store, entry) -> dict:
    return json.loads(
        (store.run_dir(entry["run_id"]) / "feedback.json").read_text(encoding="utf-8"))


def _context_entry(store, entry, gate) -> dict:
    return _record(store, entry)["contexts"][feedback_context_key(gate)]


def _conversation_record(store, entry, gate: dict, *,
                         conversation_id: str = "conv-feedback") -> dict:
    from orch.conversations import ConversationBroker

    broker = ConversationBroker(store.data_dir / "broker")
    record = {
        "version": 1, "id": conversation_id, "attempt_id": f"feedback-6-{gate['visit_id']}",
        "purpose": "testing_feedback", "adapter": "codex",
        "adapter_session_id": "session-feedback", "state": "ready", "resumed": False,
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
    broker.save(record)
    return record


@pytest.fixture
def no_broker(monkeypatch):
    monkeypatch.setattr(conversations.BrokerClient, "ensure_broker", lambda self: None)


def _inbox(store) -> list[dict]:
    messages = []
    for path in sorted((store.data_dir / "broker" / "inbox").glob("*.json")):
        messages.append(json.loads(path.read_text(encoding="utf-8")))
    return messages


def _submit(store, entry, gate, version, conversation_id, tmp_path, capsys,
            request_id=None):
    return _invoke(store, _request("feedback.submit", {
        "context": gate, "answer_version": version,
        "conversation_id": conversation_id,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"]),
        request_id=request_id), tmp_path, capsys)


# ---------------------------------------------------------------------------
# R7-03: observation independent of a matching answer
# ---------------------------------------------------------------------------

def test_external_edit_keeps_latest_version_and_suppresses_only_the_answer(
        tmp_path, monkeypatch, capsys):
    store, entry, gate = _setup(tmp_path, monkeypatch)
    first = "# Feedback\n\nsaved first version\n"
    code, saved = _save(store, entry, gate, first, expected="0" * 64, prior=None,
                        tmp_path=tmp_path, capsys=capsys)
    assert code == 0, saved
    assert saved["result"]["answer"]["answer_version"] == 1
    events_after_save = len(store.events(entry["run_id"]))

    external = "# Feedback\n\nexternally edited line one\n\nexternally edited line two\n"
    atomic_write(_document(store, entry), external)
    code, observed = _get(store, entry, gate, tmp_path, capsys)
    assert code == 0, observed
    result = observed["result"]
    assert result["document"]["sha256"] == _sha_text(external)
    assert result["text"] == external
    assert result["answer"] is None
    assert result["latest_answer_version"] == 1
    # The production observation validates against the shared recovery contract.
    parsed = GatewayFeedbackGet.model_validate(result)
    assert parsed.answer is None
    assert parsed.latest_answer_version == 1

    code, status = _invoke(store, _request(
        "status.get", run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 0, status
    projection = GatewayFeedbackObservation.model_validate(
        status["result"]["testing_feedback"])
    assert projection.document is not None
    assert projection.document.sha256 == _sha_text(external)
    assert projection.answer is None
    assert projection.latest_answer_version == 1

    # Reading never creates a version or a lifecycle event.
    context_entry = _context_entry(store, entry, gate)
    assert len(context_entry["versions"]) == 1
    assert len(store.events(entry["run_id"])) == events_after_save
    assert store.load(entry["run_id"]).phase == "AWAITING_TEST"


def test_save_after_external_edit_preserves_base_and_prior_versions(
        tmp_path, monkeypatch, capsys):
    store, entry, gate = _setup(tmp_path, monkeypatch)
    first = "# Feedback\n\nfirst saved version\n"
    code, saved = _save(store, entry, gate, first, expected="0" * 64, prior=None,
                        tmp_path=tmp_path, capsys=capsys)
    assert code == 0, saved
    external = "# Feedback\n\nexternal multiline edit\n\nsecond external paragraph\n"
    atomic_write(_document(store, entry), external)
    external_hash = _sha_text(external)

    chosen = "# Feedback\n\nkept local draft after external edit\n"
    code, second = _save(store, entry, gate, chosen, expected=external_hash, prior=1,
                         tmp_path=tmp_path, capsys=capsys)
    assert code == 0, second
    answer = second["result"]["answer"]
    assert answer["answer_version"] == 2
    GatewayFeedbackSave.model_validate(second["result"])
    assert _document(store, entry).read_text(encoding="utf-8") == chosen

    context_entry = _context_entry(store, entry, gate)
    assert [item["answer_version"] for item in context_entry["versions"]] == [1, 2]
    assert context_entry["versions"][0]["raw_response"] == first
    assert context_entry["external_bases"]["2"]["text"] == external
    assert context_entry["external_bases"]["2"]["sha256"] == external_hash
    assert context_entry["provenance"]["2"]["base_version"] == 1
    assert context_entry["provenance"]["2"]["external"] is True
    # The prior immutable version document is still the first saved bytes.
    first_snapshot = context_entry["version_documents"]["1"]
    assert Path(first_snapshot["path"]).read_text(encoding="utf-8") == first
    assert first_snapshot["sha256"] == _sha_text(first)

    code, loaded = _get(store, entry, gate, tmp_path, capsys)
    assert code == 0, loaded
    assert loaded["result"]["text"] == chosen
    assert loaded["result"]["answer"]["answer_version"] == 2
    assert loaded["result"]["latest_answer_version"] == 2
    assert len(_context_entry(store, entry, gate)["versions"]) == 2


def test_missing_and_recreated_document_keep_durable_history(
        tmp_path, monkeypatch, capsys):
    store, entry, gate = _setup(tmp_path, monkeypatch)
    first = "first saved body\n"
    code, _ = _save(store, entry, gate, first, expected="0" * 64, prior=None,
                    tmp_path=tmp_path, capsys=capsys)
    assert code == 0
    _document(store, entry).unlink()

    code, missing = _get(store, entry, gate, tmp_path, capsys)
    assert code == 0, missing
    assert missing["result"]["document"] is None
    assert missing["result"]["text"] == ""
    assert missing["result"]["answer"] is None
    assert missing["result"]["latest_answer_version"] == 1

    code, recreated = _save(store, entry, gate, "recreated body after removal\n",
                            expected="0" * 64, prior=1, tmp_path=tmp_path,
                            capsys=capsys)
    assert code == 0, recreated
    assert recreated["result"]["answer"]["answer_version"] == 2
    context_entry = _context_entry(store, entry, gate)
    assert context_entry["external_bases"]["2"]["missing"] is True
    assert context_entry["versions"][0]["raw_response"] == first
    assert Path(context_entry["version_documents"]["1"]["path"]).read_text(
        encoding="utf-8") == first

    code, loaded = _get(store, entry, gate, tmp_path, capsys)
    assert code == 0, loaded
    assert loaded["result"]["document"]["sha256"] == _sha(_document(store, entry))
    assert loaded["result"]["answer"]["answer_version"] == 2
    assert loaded["result"]["latest_answer_version"] == 2


def test_version_history_is_scoped_to_the_exact_gate_context(
        tmp_path, monkeypatch, capsys):
    store, entry, gate = _setup(tmp_path, monkeypatch)
    first = "first cycle feedback\n"
    code, _ = _save(store, entry, gate, first, expected="0" * 64, prior=None,
                    tmp_path=tmp_path, capsys=capsys)
    assert code == 0
    _document(store, entry).unlink()

    state = store.load(entry["run_id"])
    state.round = 7
    store.save(state)
    store.event(entry["run_id"], "transition", phase="DISCUSSING", stage="WORK",
                cycle=7)
    store.event(entry["run_id"], "transition", phase="RUNNING", stage="WORK",
                cycle=7)
    store.event(entry["run_id"], "transition", phase="AWAITING_TEST", stage="NOTIFY",
                cycle=7)
    state = store.load(entry["run_id"])
    next_gate = human_test_gate(state, store.events(entry["run_id"]))
    assert next_gate is not None and next_gate != gate
    assert feedback_context_key(next_gate) != feedback_context_key(gate)

    code, fresh = _get(store, entry, next_gate, tmp_path, capsys)
    assert code == 0, fresh
    assert fresh["result"]["answer"] is None
    assert fresh["result"]["latest_answer_version"] is None

    code, next_saved = _save(store, entry, next_gate, "next cycle feedback\n",
                             expected="0" * 64, prior=None, tmp_path=tmp_path,
                             capsys=capsys)
    assert code == 0, next_saved
    assert next_saved["result"]["answer"]["answer_version"] == 1

    record = _record(store, entry)
    old_entry = record["contexts"][feedback_context_key(gate)]
    new_entry = record["contexts"][feedback_context_key(next_gate)]
    assert [item["answer_version"] for item in old_entry["versions"]] == [1]
    assert old_entry["versions"][0]["raw_response"] == first
    assert [item["answer_version"] for item in new_entry["versions"]] == [1]
    assert new_entry["versions"][0]["raw_response"] == "next cycle feedback\n"


# ---------------------------------------------------------------------------
# R7-05: exact saved version delivery, identities and interruption
# ---------------------------------------------------------------------------

def test_send_after_external_divergence_delivers_the_chosen_saved_version(
        tmp_path, monkeypatch, capsys, no_broker):
    store, entry, gate = _setup(tmp_path, monkeypatch)
    code, saved = _save(store, entry, gate, "original saved body\n",
                        expected="0" * 64, prior=None, tmp_path=tmp_path,
                        capsys=capsys)
    assert code == 0, saved
    external = "external edit that must not be sent\n"
    atomic_write(_document(store, entry), external)
    chosen = "reviewed recovery body\n"
    code, second = _save(store, entry, gate, chosen, expected=_sha_text(external),
                         prior=1, tmp_path=tmp_path, capsys=capsys)
    assert code == 0, second
    assert second["result"]["answer"]["answer_version"] == 2
    _conversation_record(store, entry, gate)

    code, submitted = _submit(store, entry, gate, 2, "conv-feedback",
                              tmp_path, capsys,
                              request_id="11111111-1111-4111-8111-111111111111")
    assert code == 0, submitted
    assert submitted["result"]["answer"]["delivery"]["state"] == "submitted"
    assert submitted["result"]["answer"]["answer_version"] == 2
    # The first version keeps its own saved delivery identity.
    context_entry = _context_entry(store, entry, gate)
    assert context_entry["versions"][0]["delivery"]["state"] == "saved"

    inbox = _inbox(store)
    assert len(inbox) == 1
    payload = inbox[0]
    reference = context_entry["version_documents"]["2"]
    assert reference["path"] in payload["text"]
    assert reference["sha256"] in payload["text"]
    assert external not in payload["text"]
    assert Path(reference["path"]).read_text(encoding="utf-8") == chosen
    assert reference["sha256"] == _sha_text(chosen)
    assert payload["message_id"].endswith("-2")

    notice = (store.run_dir(entry["run_id"]) /
              "testing-feedback-notification.md").read_text(encoding="utf-8")
    assert reference["path"] in notice
    assert reference["sha256"] in notice
    assert str(_document(store, entry)) in notice

    # Replaying the same version sends no second turn.
    code, replay = _submit(store, entry, gate, 2, "conv-feedback",
                           tmp_path, capsys,
                           request_id="11111111-1111-4111-8111-111111111111")
    assert code == 0, replay
    assert replay["replayed"] is True
    assert len(_inbox(store)) == 1


def test_a_late_external_edit_during_delivery_cannot_replace_consumed_bytes(
        tmp_path, monkeypatch, capsys):
    store, entry, gate = _setup(tmp_path, monkeypatch)
    saved_text = "exact saved bytes for delivery\n"
    code, saved = _save(store, entry, gate, saved_text, expected="0" * 64, prior=None,
                        tmp_path=tmp_path, capsys=capsys)
    assert code == 0, saved
    _conversation_record(store, entry, gate)
    document = _document(store, entry)
    original_send = conversations.BrokerClient.send

    def send_after_external_edit(self, conversation_id, message_id, text, **kwargs):
        # The canonical file changes after the gateway validated the saved
        # version and before the broker consumes the queued message.
        atomic_write(document, "late external bytes under an old version\n")
        return original_send(self, conversation_id, message_id, text, **kwargs)

    monkeypatch.setattr(conversations, "transport_for",
                        lambda adapter, executable=None, secrets=():
                        SimpleNamespace(capabilities=lambda: SimpleNamespace(
                            supported=True, detail="")))
    monkeypatch.setattr(conversations.BrokerClient, "ensure_broker", lambda self: None)
    monkeypatch.setattr(conversations.BrokerClient, "send", send_after_external_edit)

    code, submitted = _submit(store, entry, gate, 1, "conv-feedback",
                              tmp_path, capsys)
    assert code == 0, submitted
    assert submitted["result"]["answer"]["delivery"]["state"] == "submitted"

    context_entry = _context_entry(store, entry, gate)
    reference = context_entry["version_documents"]["1"]
    assert reference["sha256"] == _sha_text(saved_text)
    assert Path(reference["path"]).read_text(encoding="utf-8") == saved_text
    payload = _inbox(store)[0]
    assert reference["path"] in payload["text"]
    assert reference["sha256"] in payload["text"]
    notice = (store.run_dir(entry["run_id"]) /
              "testing-feedback-notification.md").read_text(encoding="utf-8")
    assert reference["sha256"] in notice
    assert _sha_text(notice) != _sha_text("late external bytes under an old version\n")
    # The mutable canonical file was changed, but no submitted evidence claims
    # those bytes; the lifecycle is untouched.
    assert document.read_text(encoding="utf-8").startswith("late external")
    state = store.load(entry["run_id"])
    assert state.phase == "AWAITING_TEST"
    assert state.stage == "NOTIFY"


def test_pending_and_unknown_deliveries_block_blind_resend(
        tmp_path, monkeypatch, capsys, no_broker):
    store, entry, gate = _setup(tmp_path, monkeypatch)
    code, _ = _save(store, entry, gate, "saved body\n", expected="0" * 64,
                    prior=None, tmp_path=tmp_path, capsys=capsys)
    assert code == 0
    _conversation_record(store, entry, gate)
    record_path = store.run_dir(entry["run_id"]) / "feedback.json"
    record = _record(store, entry)
    record["contexts"][feedback_context_key(gate)]["deliveries"]["1"] = {
        "state": "unknown", "conversation_id": "conv-feedback",
        "conversation": None}
    atomic_write(record_path, json.dumps(record, indent=2, sort_keys=True))

    code, refused = _submit(store, entry, gate, 1, "conv-feedback",
                            tmp_path, capsys)
    assert code == 7, refused
    assert refused["error"]["code"] == "operation_interrupted"
    assert _inbox(store) == []
    assert _context_entry(store, entry, gate)["versions"][0]["delivery"][
        "state"] == "saved"


def test_busy_and_unavailable_conversations_never_create_a_turn(
        tmp_path, monkeypatch, capsys, no_broker):
    store, entry, gate = _setup(tmp_path, monkeypatch)
    code, _ = _save(store, entry, gate, "saved body\n", expected="0" * 64,
                    prior=None, tmp_path=tmp_path, capsys=capsys)
    assert code == 0
    busy = _conversation_record(store, entry, gate, conversation_id="conv-busy")
    busy["state"] = "busy"
    from orch.conversations import ConversationBroker
    ConversationBroker(store.data_dir / "broker").save(busy)

    code, refused = _submit(store, entry, gate, 1, "conv-busy", tmp_path, capsys)
    assert code == 3, refused
    assert refused["error"]["code"] == "input_busy"
    assert _inbox(store) == []

    failed = _conversation_record(store, entry, gate, conversation_id="conv-failed")
    failed["state"] = "failed"
    ConversationBroker(store.data_dir / "broker").save(failed)
    code, unavailable = _submit(store, entry, gate, 1, "conv-failed",
                                tmp_path, capsys)
    assert code == 5, unavailable
    assert unavailable["error"]["code"] == "capability_unavailable"
    assert _inbox(store) == []


# ---------------------------------------------------------------------------
# R7-04: real loopback HTTP to the production command-line gateway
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
    import psutil

    process = psutil.Process(os.getpid())
    atomic_write(store.data_dir / "broker" / "broker.json", json.dumps({
        "version": 1, "pid": os.getpid(), "create_time": process.create_time(),
        "started_at": "2026-11-17T00:00:00+00:00"}))


def test_real_http_concurrent_tabs_cannot_overwrite_a_newer_observation(
        tmp_path, monkeypatch, live_server):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    store, server = live_server
    entry = _make_development(tmp_path, store)
    state = store.load(entry["run_id"])
    gate = human_test_gate(state, store.events(entry["run_id"]))

    status, saved = _post(server, _request("feedback.save", {
        "context": gate, "text": "shared base\n",
        "expected_document_sha256": "0" * 64, "prior_answer_version": None,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])))
    assert status == 200, saved

    # Both tabs observe the same hash and version before either saves.
    status, tab_a = _post(server, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"]))
    status_b, tab_b = _post(server, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"]))
    assert status == 200 and status_b == 200
    observed_hash = tab_a["result"]["document"]["sha256"]
    assert tab_b["result"]["document"]["sha256"] == observed_hash
    assert tab_a["result"]["latest_answer_version"] == 1

    status, first = _post(server, _request("feedback.save", {
        "context": gate, "text": "tab a newer body\n",
        "expected_document_sha256": observed_hash, "prior_answer_version": 1,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])))
    assert status == 200, first
    assert first["result"]["answer"]["answer_version"] == 2

    # The earlier observation in the other tab cannot overwrite the newer one.
    status, stale = _post(server, _request("feedback.save", {
        "context": gate, "text": "tab b stale body\n",
        "expected_document_sha256": observed_hash, "prior_answer_version": 1,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])))
    assert status == 409, stale
    assert stale["error"]["code"] == "stale_document"
    assert _document(store, entry).read_text(encoding="utf-8") == "tab a newer body\n"

    # An old version alone is also refused even with the current hash.
    status, stale_version = _post(server, _request("feedback.save", {
        "context": gate, "text": "tab b stale version body\n",
        "expected_document_sha256": _sha_text("tab a newer body\n"),
        "prior_answer_version": 1,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])))
    assert status == 409, stale_version
    assert stale_version["error"]["code"] == "stale_revision"
    assert _document(store, entry).read_text(encoding="utf-8") == "tab a newer body\n"
    context_entry = _context_entry(store, entry, gate)
    assert [item["answer_version"] for item in context_entry["versions"]] == [1, 2]


def test_real_http_external_edit_recovery_and_exact_version_submit(
        tmp_path, monkeypatch, live_server):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    store, server = live_server
    entry = _make_development(tmp_path, store)
    state = store.load(entry["run_id"])
    gate = human_test_gate(state, store.events(entry["run_id"]))
    events_baseline = len(store.events(entry["run_id"]))

    status, saved = _post(server, _request("feedback.save", {
        "context": gate, "text": "version one\n",
        "expected_document_sha256": "0" * 64, "prior_answer_version": None,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])))
    assert status == 200, saved
    assert saved["result"]["answer"]["answer_version"] == 1
    document = _document(store, entry)
    external = "external edit after save\n\nnew external paragraph\n"
    atomic_write(document, external)

    status, observed = _post(server, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"]))
    assert status == 200, observed
    assert observed["result"]["document"]["sha256"] == _sha_text(external)
    assert observed["result"]["answer"] is None
    assert observed["result"]["latest_answer_version"] == 1

    revision = _revision(store, entry["run_id"])
    status, recovered = _post(server, _request("feedback.save", {
        "context": gate, "text": "recovered chosen body\n",
        "expected_document_sha256": _sha_text(external),
        "prior_answer_version": 1,
    }, run_id=entry["run_id"], revision=revision))
    assert status == 200, recovered
    assert recovered["result"]["answer"]["answer_version"] == 2
    assert document.read_text(encoding="utf-8") == "recovered chosen body\n"

    status, loaded = _post(server, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"]))
    assert status == 200, loaded
    assert loaded["result"]["answer"]["answer_version"] == 2
    assert loaded["result"]["latest_answer_version"] == 2

    status, projection = _post(server, _request(
        "status.get", run_id=entry["run_id"]))
    assert status == 200, projection
    observation = projection["result"]["testing_feedback"]
    assert observation["answer"]["answer_version"] == 2
    assert observation["latest_answer_version"] == 2
    assert projection["result"]["current_node_id"] == gate["node_id"]

    _pretend_live_broker(store)
    _conversation_record(store, entry, gate)
    status, submitted = _post(server, _request("feedback.submit", {
        "context": gate, "answer_version": 2,
        "conversation_id": "conv-feedback",
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])))
    assert status == 200, submitted
    assert submitted["result"]["answer"]["delivery"]["state"] == "submitted"

    # Independent read-back of the durable version document, canonical bytes,
    # receipt and notice; none of them claims the external text was delivered.
    context_entry = _context_entry(store, entry, gate)
    reference = context_entry["version_documents"]["2"]
    assert Path(reference["path"]).read_text(encoding="utf-8") == "recovered chosen body\n"
    assert reference["sha256"] == _sha_text("recovered chosen body\n")
    assert context_entry["external_bases"]["2"]["text"] == external
    receipt = context_entry["deliveries"]["2"]
    assert receipt["state"] == "submitted"
    assert receipt["version_document"]["sha256"] == reference["sha256"]
    notice = (store.run_dir(entry["run_id"]) /
              "testing-feedback-notification.md").read_text(encoding="utf-8")
    assert reference["sha256"] in notice
    assert _context_entry(store, entry, gate)["versions"][0]["raw_response"] == (
        "version one\n")

    final = store.load(entry["run_id"])
    assert final.phase == "AWAITING_TEST"
    assert final.stage == "NOTIFY"
    assert final.round == 6
    assert final.candidate["sha"] == CANDIDATE
    assert not any(event.get("kind") == "transition"
                   for event in store.events(entry["run_id"])[events_baseline:])
