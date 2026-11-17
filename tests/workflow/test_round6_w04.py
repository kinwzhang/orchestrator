"""Round-six authoritative human-test feedback gateway integration.

The journeys use the real command-line gateway and the real loopback HTTP proxy
with an isolated store and stub adapters. No live model, native dialog or live
run state is used.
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
from orch.contracts import FeatureSpec, Manifest, RunState, WorkerSpec, write_markdown
from orch.reporting import human_test_gate
from orch.store import StateStore, atomic_write
from orch.ui.server import UiServer

CANDIDATE = "e" * 40
OLD_CANDIDATE = "d" * 40
SECRET = "sk-round-six-configured-secret-0123456789"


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


def _make_development(tmp_path: Path, store: StateStore, slug: str, *,
                      phase: str = "AWAITING_TEST") -> dict:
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
    entry = {"slug": slug, "run_id": f"{slug}-1", "repo": str(repo),
             "plan": str(plan), "status": "ready"}
    atomic_write(store.data_dir / "features" / f"{slug}.json",
                 json.dumps(entry, indent=2))
    state = RunState(
        run_id=f"{slug}-1", slug=slug, phase=phase,
        stage="NOTIFY" if phase == "AWAITING_TEST" else "WORK", round=6,
        candidate={"sha": CANDIDATE, "path": str(tmp_path / "candidate")},
        workspace={"repo": str(repo), "base_sha": "1" * 40,
                   "feature_path": str(plan.parent.parent),
                   "feature_head": "2" * 40},
        started_at="2026-11-17T00:00:00+00:00")
    store.save(state)
    return entry


def _seed_notify_history(store: StateStore, run_id: str, *, slug: str = "alpha") -> None:
    """Two evidenced NOTIFY cycles; the latest is the current gate."""
    store.event(run_id, "transition", phase="RUNNING", stage="WORK", cycle=5)
    store.event(run_id, "transition", phase="AWAITING_TEST", stage="NOTIFY", cycle=5)
    store.event(run_id, "transition", phase="DISCUSSING", stage="WORK", cycle=6)
    store.event(run_id, "transition", phase="RUNNING", stage="WORK", cycle=6)
    store.event(run_id, "transition", phase="AWAITING_TEST", stage="NOTIFY", cycle=6)


def _gate_setup(tmp_path: Path, monkeypatch, *, redaction: bool = False,
                phase: str = "AWAITING_TEST") -> tuple[StateStore, dict, dict]:
    if redaction:
        monkeypatch.setenv("ORCH_R6_REDACTION", SECRET)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    store = StateStore(tmp_path / "state")
    entry = _make_development(tmp_path, store, "alpha", phase=phase)
    config_text = (
        '[models.planner]\nmodel = "stub/planner"\nreasoning = "low"\nadapter = "codex"\n'
        '[models.worker]\nmodel = "stub/worker"\nreasoning = "low"\nadapter = "codex"\n')
    if redaction:
        config_text = 'redaction_env = ["ORCH_R6_REDACTION"]\n' + config_text
    atomic_write(Path(entry["repo"]) / ".orch.toml", config_text)
    if phase == "AWAITING_TEST":
        _seed_notify_history(store, entry["run_id"])
    state = store.load(entry["run_id"])
    gate = human_test_gate(state, store.events(entry["run_id"]))
    return store, entry, gate


def _revision(store: StateStore, run_id: str) -> str:
    return f"run:{run_id}:{store.load(run_id).revision}"


def _save_context(gate: dict) -> dict:
    return dict(gate)


def _feedback_save(store, entry, gate, text: str, *, expected: str,
                   prior: int | None, tmp_path, capsys,
                   request_id: str | None = None):
    return _invoke(store, _request("feedback.save", {
        "context": _save_context(gate), "text": text,
        "expected_document_sha256": expected, "prior_answer_version": prior,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"]),
        request_id=request_id), tmp_path, capsys)


def _document(store, entry) -> Path:
    return store.run_dir(entry["run_id"]) / "testing-feedback.md"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# R6-02: authoritative current gate and historical read-only visits
# ---------------------------------------------------------------------------

def test_status_projects_only_the_current_notify_gate_and_marks_it_human_required(
        tmp_path, monkeypatch, capsys):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    assert gate is not None
    assert gate["cycle"] == 6
    events_before = store.events(entry["run_id"])

    code, payload = _invoke(store, _request(
        "status.get", run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 0, payload
    status = payload["result"]
    projection = status["testing_feedback"]
    assert projection["context"] == gate
    assert projection["document"] is None
    assert projection["answer"] is None
    assert status["current_node_id"] == gate["node_id"]
    nodes = {node["id"]: node for node in status["nodes"]}
    assert nodes[gate["node_id"]]["state"] == "human_required"
    historical = [node for node in status["nodes"]
                  if node["kind"] == "stage" and node["stage"] == "NOTIFY"
                  and node["id"] != gate["node_id"]]
    assert historical
    assert all(node["state"] == "complete" for node in historical)
    assert all(node["id"] != status["current_node_id"] for node in historical)
    # Observation is read-only: no document, version record or journal write.
    assert not (store.run_dir(entry["run_id"]) / "feedback.json").exists()
    assert not _document(store, entry).exists()
    assert store.events(entry["run_id"]) == events_before


def test_gate_is_unavailable_when_phase_or_identity_is_not_evidenced(
        tmp_path, monkeypatch, capsys):
    store, entry, _gate = _gate_setup(tmp_path, monkeypatch, phase="RUNNING")
    code, payload = _invoke(store, _request(
        "status.get", run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 0, payload
    assert payload["result"]["testing_feedback"] is None

    context = {"node_id": "stage-notify-2", "visit_id": "visit-2",
               "candidate_sha": CANDIDATE, "cycle": 6}
    code, payload = _invoke(store, _request(
        "feedback.get", {"context": context}, run_id=entry["run_id"]),
        tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"
    assert "no evidenced current human-test gate" in payload["error"]["message"]


def test_historical_and_stale_contexts_are_refused_before_effects(
        tmp_path, monkeypatch, capsys):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    for key, value in (("visit_id", "visit-2"), ("cycle", 5),
                       ("candidate_sha", OLD_CANDIDATE),
                       ("node_id", "stage-notify-2")):
        context = dict(gate)
        context[key] = value
        code, payload = _invoke(store, _request(
            "feedback.get", {"context": context}, run_id=entry["run_id"]),
            tmp_path, capsys)
        assert code == 3, payload
        assert payload["error"]["code"] == "stale_revision"
    assert not (store.run_dir(entry["run_id"]) / "feedback.json").exists()
    assert not _document(store, entry).exists()


def test_feedback_read_status_requires_null_revision_and_run(tmp_path, monkeypatch,
                                                            capsys):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    code, payload = _invoke(store, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"],
        revision=_revision(store, entry["run_id"])), tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"

    code, payload = _invoke(store, _request(
        "feedback.get", {"context": gate}), tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"


# ---------------------------------------------------------------------------
# R6-03: canonical versioned save, reload and corrections
# ---------------------------------------------------------------------------

def test_feedback_read_is_empty_before_creation_and_never_creates_a_document(
        tmp_path, monkeypatch, capsys):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    code, payload = _invoke(store, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"]),
        tmp_path, capsys)
    assert code == 0, payload
    assert payload["result"] == {
        "context": gate, "document": None, "text": "", "answer": None,
        "latest_answer_version": None}
    assert not _document(store, entry).exists()


def test_feedback_save_versions_preserve_history_and_reload_canonically(
        tmp_path, monkeypatch, capsys):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    first_text = "# Feedback\n\nfirst line\n\nsecond paragraph with ```fence```\n"
    code, payload = _feedback_save(
        store, entry, gate, first_text, expected="0" * 64, prior=None,
        tmp_path=tmp_path, capsys=capsys)
    assert code == 0, payload
    result = payload["result"]
    assert result["context"] == gate
    answer = result["answer"]
    assert answer["question_id"] == "testing_feedback"
    assert answer["answer_version"] == 1
    assert answer["delivery"]["state"] == "saved"
    assert answer["redacted"] is False
    document = _document(store, entry)
    assert document.read_text(encoding="utf-8") == first_text
    assert answer["document"] == {"path": str(document.resolve()),
                                  "sha256": _sha(document)}

    code, loaded = _invoke(store, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"]),
        tmp_path, capsys)
    assert code == 0, loaded
    assert loaded["result"]["text"] == first_text
    assert loaded["result"]["answer"]["answer_version"] == 1

    correction = "corrected wording\n\nthird paragraph\n"
    code, payload = _feedback_save(
        store, entry, gate, correction, expected=_sha(document), prior=1,
        tmp_path=tmp_path, capsys=capsys)
    assert code == 0, payload
    assert payload["result"]["answer"]["answer_version"] == 2
    assert document.read_text(encoding="utf-8") == correction
    record = json.loads((store.run_dir(entry["run_id"]) / "feedback.json").read_text(
        encoding="utf-8"))
    context_versions = next(iter(record["contexts"].values()))["versions"]
    assert [item["answer_version"] for item in context_versions] == [1, 2]
    # The earlier saved version remains durable evidence.
    assert context_versions[0]["raw_response"] == first_text

    code, status = _invoke(store, _request(
        "status.get", run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 0, status
    projection = status["result"]["testing_feedback"]
    assert projection["document"]["sha256"] == _sha(document)
    assert projection["answer"]["answer_version"] == 2
    assert projection["answer"]["delivery"]["state"] == "saved"


def test_feedback_save_replay_conflict_and_stale_hash_or_version(
        tmp_path, monkeypatch, capsys):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    request_id = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
    revision = _revision(store, entry["run_id"])

    def save(text, *, expected, prior, request=request_id, rev=revision):
        return _invoke(store, _request("feedback.save", {
            "context": gate, "text": text,
            "expected_document_sha256": expected, "prior_answer_version": prior,
        }, run_id=entry["run_id"], revision=rev, request_id=request),
            tmp_path, capsys)

    code, first = save("first\n", expected="0" * 64, prior=None)
    assert code == 0, first
    document = _document(store, entry)
    digest = _sha(document)

    code, replay = save("first\n", expected="0" * 64, prior=None)
    assert code == 0, replay
    assert replay["replayed"] is True
    record = json.loads((store.run_dir(entry["run_id"]) / "feedback.json").read_text(
        encoding="utf-8"))
    assert len(next(iter(record["contexts"].values()))["versions"]) == 1

    code, changed = save("different\n", expected="0" * 64, prior=None)
    assert code == 3, changed
    assert changed["error"]["code"] == "idempotency_conflict"
    assert document.read_text(encoding="utf-8") == "first\n"

    current = _revision(store, entry["run_id"])
    code, stale = save("second\n", expected="f" * 64, prior=1, request=None,
                       rev=current)
    assert code == 3, stale
    assert stale["error"]["code"] == "stale_document"
    assert document.read_text(encoding="utf-8") == "first\n"

    code, stale_version = save("second\n", expected=digest, prior=None,
                               request=None, rev=current)
    assert code == 3, stale_version
    assert stale_version["error"]["code"] == "stale_revision"
    assert document.read_text(encoding="utf-8") == "first\n"


def test_feedback_save_redacts_configured_values_before_persistence(
        tmp_path, monkeypatch, capsys):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch, redaction=True)
    code, payload = _feedback_save(
        store, entry, gate, f"Observed value {SECRET}\n",
        expected="0" * 64, prior=None, tmp_path=tmp_path, capsys=capsys)
    assert code == 0, payload
    assert payload["result"]["answer"]["redacted"] is True
    document = _document(store, entry)
    assert SECRET not in document.read_text(encoding="utf-8")
    assert "[REDACTED]" in document.read_text(encoding="utf-8")
    record = store.run_dir(entry["run_id"]) / "feedback.json"
    assert SECRET not in record.read_text(encoding="utf-8")

    code, loaded = _invoke(store, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"]),
        tmp_path, capsys)
    assert SECRET not in loaded["result"]["text"]


def test_typed_files_save_cannot_bypass_feedback_versioning(
        tmp_path, monkeypatch, capsys):
    store, entry, _gate = _gate_setup(tmp_path, monkeypatch)
    target = _document(store, entry)
    atomic_write(target, "existing\n")
    code, payload = _invoke(store, _request("files.save", {
        "kind": "testing_feedback", "path": str(target),
        "text": "bypass attempt\n",
        "expected_document_sha256": _sha(target),
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])),
        tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"
    assert target.read_text(encoding="utf-8") == "existing\n"


# ---------------------------------------------------------------------------
# R6-03/04: conversation binding, submit, idempotency and interruption
# ---------------------------------------------------------------------------

def _conversation_record(store: StateStore, entry, gate: dict, *,
                         conversation_id: str = "conv-feedback",
                         purpose: str = "testing_feedback",
                         role: str = "planner", state_name: str = "ready",
                         session_id: str | None = "session-feedback",
                         binding: dict | None = None) -> dict:
    from orch.conversations import ConversationBroker

    broker = ConversationBroker(store.data_dir / "broker")
    record = {
        "version": 1, "id": conversation_id, "attempt_id": f"feedback-6-{gate['visit_id']}",
        "purpose": purpose, "adapter": "codex", "adapter_session_id": session_id,
        "state": state_name, "resumed": False, "model": "stub/planner",
        "reasoning": "low", "cwd": str(Path(entry["repo"]).resolve()),
        "created_at": "2026-11-17T00:00:00+00:00",
        "updated_at": "2026-11-17T00:00:00+00:00", "sequence": 0,
        "exchanges": [], "pending_messages": [], "parked_messages": [],
        "retained_context": [], "last_error": None,
        "run_id": entry["run_id"], "role": role,
        "feedback_context": dict(gate if binding is None else binding),
        "phase": "AWAITING_TEST", "candidate_sha": CANDIDATE, "cycle": 6,
    }
    broker.save(record)
    return record


@pytest.fixture
def no_broker(monkeypatch):
    monkeypatch.setattr(conversations.BrokerClient, "ensure_broker", lambda self: None)


def _saved_feedback(store, entry, gate, tmp_path, capsys, text="saved text\n"):
    code, payload = _feedback_save(
        store, entry, gate, text, expected="0" * 64, prior=None,
        tmp_path=tmp_path, capsys=capsys)
    assert code == 0, payload
    return payload["result"]["answer"]


def test_submit_without_conversation_keeps_saved_version(tmp_path, monkeypatch, capsys):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    answer = _saved_feedback(store, entry, gate, tmp_path, capsys)
    code, payload = _invoke(store, _request("feedback.submit", {
        "context": gate, "answer_version": answer["answer_version"],
        "conversation_id": None,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])),
        tmp_path, capsys)
    assert code == 0, payload
    assert payload["result"]["answer"]["delivery"]["state"] == "saved"
    assert payload["result"]["conversation"] is None
    assert not (store.run_dir(entry["run_id"]) / "testing-feedback-notification.md").exists()


def test_submit_accepts_exact_saved_version_once_and_never_changes_lifecycle(
        tmp_path, monkeypatch, capsys, no_broker):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    answer = _saved_feedback(store, entry, gate, tmp_path, capsys)
    conversation = _conversation_record(store, entry, gate)
    state_before = store.load(entry["run_id"])
    events_before = store.events(entry["run_id"])

    request = _request("feedback.submit", {
        "context": gate, "answer_version": answer["answer_version"],
        "conversation_id": conversation["id"],
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"]),
        request_id="bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb")
    code, payload = _invoke(store, request, tmp_path, capsys)
    assert code == 0, payload
    assert payload["result"]["answer"]["delivery"]["state"] == "submitted"
    assert payload["result"]["conversation"]["id"] == conversation["id"]
    notice = store.run_dir(entry["run_id"]) / "testing-feedback-notification.md"
    assert notice.is_file()
    assert str(_document(store, entry)) in notice.read_text(encoding="utf-8")
    state_after = store.load(entry["run_id"])
    assert state_after.phase == state_before.phase
    assert state_after.stage == state_before.stage
    assert state_after.round == state_before.round
    assert state_after.candidate["sha"] == state_before.candidate["sha"]
    assert not any(event.get("kind") == "transition"
                   for event in store.events(entry["run_id"])[len(events_before):])
    inbox = store.data_dir / "broker" / "inbox"
    assert len(list(inbox.glob("*.json"))) == 1

    code, replay = _invoke(store, request, tmp_path, capsys)
    assert code == 0, replay
    assert replay["replayed"] is True
    # A new request for the same submitted version is idempotent and sends no
    # second broker turn.
    code, again = _invoke(store, _request("feedback.submit", {
        "context": gate, "answer_version": answer["answer_version"],
        "conversation_id": conversation["id"],
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])),
        tmp_path, capsys)
    assert code == 0, again
    assert again["result"]["answer"]["delivery"]["state"] == "submitted"
    assert len(list(inbox.glob("*.json"))) == 1


def test_submit_rejects_wrong_run_purpose_gate_and_busy_conversation(
        tmp_path, monkeypatch, capsys, no_broker):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    answer = _saved_feedback(store, entry, gate, tmp_path, capsys)
    _conversation_record(store, entry, gate, conversation_id="conv-planning",
                         purpose="planning", role="planner", binding=None)
    wrong_gate = dict(gate)
    wrong_gate["visit_id"] = "visit-2"
    _conversation_record(store, entry, gate, conversation_id="conv-wrong-gate",
                         binding=wrong_gate)
    _conversation_record(store, entry, gate, conversation_id="conv-busy",
                         state_name="busy")

    def submit(conversation_id: str):
        return _invoke(store, _request("feedback.submit", {
            "context": gate, "answer_version": answer["answer_version"],
            "conversation_id": conversation_id,
        }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])),
            tmp_path, capsys)

    code, payload = submit("conv-missing")
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"
    code, payload = submit("conv-planning")
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"
    code, payload = submit("conv-wrong-gate")
    assert code == 3, payload
    assert payload["error"]["code"] == "stale_revision"
    code, payload = submit("conv-busy")
    assert code == 3, payload
    assert payload["error"]["code"] == "input_busy"
    record = json.loads((store.run_dir(entry["run_id"]) / "feedback.json").read_text(
        encoding="utf-8"))
    stored = next(iter(record["contexts"].values()))["versions"][0]
    assert stored["delivery"]["state"] == "saved"
    assert not list((store.data_dir / "broker" / "inbox").glob("*.json"))


def test_pending_delivery_receipt_blocks_blind_resend(tmp_path, monkeypatch,
                                                      capsys, no_broker):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    answer = _saved_feedback(store, entry, gate, tmp_path, capsys)
    conversation = _conversation_record(store, entry, gate)
    path = store.run_dir(entry["run_id"]) / "feedback.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    entry_value = next(iter(record["contexts"].values()))
    entry_value["deliveries"]["1"] = {
        "state": "pending", "conversation_id": conversation["id"],
        "conversation": None}
    atomic_write(path, json.dumps(record, indent=2, sort_keys=True))

    code, payload = _invoke(store, _request("feedback.submit", {
        "context": gate, "answer_version": answer["answer_version"],
        "conversation_id": conversation["id"],
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])),
        tmp_path, capsys)
    assert code == 7, payload
    assert payload["error"]["code"] == "operation_interrupted"
    assert not list((store.data_dir / "broker" / "inbox").glob("*.json"))


def test_interrupted_gateway_receipt_blocks_retry_without_effects(
        tmp_path, monkeypatch, capsys, no_broker):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    answer = _saved_feedback(store, entry, gate, tmp_path, capsys)
    conversation = _conversation_record(store, entry, gate)
    request = _request("feedback.submit", {
        "context": gate, "answer_version": answer["answer_version"],
        "conversation_id": conversation["id"],
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"]),
        request_id="dddddddd-4444-4444-8444-dddddddddddd")
    from orch.cli import _gateway_request_hash
    from orch.contracts import parse_gateway_request

    parsed = parse_gateway_request(json.dumps(request))
    receipts_path = store.run_dir(entry["run_id"]) / "receipts.json"
    atomic_write(receipts_path, json.dumps({
        request["request_id"]: {"request_hash": _gateway_request_hash(parsed),
                                "state": "pending"}}, indent=2))

    code, payload = _invoke(store, request, tmp_path, capsys)
    assert code == 7, payload
    assert payload["error"]["code"] == "operation_interrupted"
    assert not list((store.data_dir / "broker" / "inbox").glob("*.json"))
    record = json.loads((store.run_dir(entry["run_id"]) / "feedback.json").read_text(
        encoding="utf-8"))
    stored = next(iter(record["contexts"].values()))["versions"][0]
    assert stored["delivery"]["state"] == "saved"


def test_conversation_start_binds_feedback_context_and_planner_role(
        tmp_path, monkeypatch, capsys, no_broker):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    _saved_feedback(store, entry, gate, tmp_path, capsys)

    class FakeTransport:
        def capabilities(self):
            return SimpleNamespace(supported=True, detail="")

    monkeypatch.setattr(conversations, "transport_for",
                        lambda adapter, executable=None, secrets=(): FakeTransport())
    request = _request("conversation.start", {
        "purpose": "testing_feedback", "adapter": "codex",
        "resume_id": None, "feedback_context": gate,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"]))
    code, payload = _invoke(store, request, tmp_path, capsys)
    assert code == 0, payload
    conversation = payload["result"]["conversation"]
    assert conversation["attempt_id"] == f"feedback-{entry['run_id']}-6-{gate['visit_id']}"
    record = json.loads((store.data_dir / "broker" / "conversations" /
                         f"{conversation['id']}.json").read_text(encoding="utf-8"))
    assert record["run_id"] == entry["run_id"]
    assert record["purpose"] == "testing_feedback"
    assert record["role"] == "planner"
    assert record["feedback_context"] == gate
    assert record["model"] == "stub/planner"
    assert any(path.endswith("testing-feedback.md")
               for path in record["retained_context"])
    assert any(path.endswith("plan.md") for path in record["retained_context"])

    code, replay = _invoke(store, request, tmp_path, capsys)
    assert code == 0, replay
    assert replay["replayed"] is True
    assert len(list((store.data_dir / "broker" / "conversations").glob("*.json"))) == 1


def test_conversation_start_refuses_stale_gate_and_mismatched_planning_session(
        tmp_path, monkeypatch, capsys, no_broker):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    wrong = dict(gate)
    wrong["cycle"] = 5
    code, payload = _invoke(store, _request("conversation.start", {
        "purpose": "testing_feedback", "adapter": "codex",
        "resume_id": None, "feedback_context": wrong,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])),
        tmp_path, capsys)
    assert code == 3, payload
    assert payload["error"]["code"] == "stale_revision"

    code, payload = _invoke(store, _request("conversation.start", {
        "purpose": "planning", "adapter": "codex", "resume_id": None,
        "feedback_context": gate,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])),
        tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"

    _conversation_record(store, entry, gate, conversation_id="conv-plan",
                         purpose="planning", role="planner", binding=None,
                         session_id="session-planning")
    code, payload = _invoke(store, _request("conversation.start", {
        "purpose": "testing_feedback", "adapter": "codex",
        "resume_id": "session-planning", "feedback_context": gate,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])),
        tmp_path, capsys)
    assert code == 5, payload
    assert payload["error"]["code"] == "capability_unavailable"


def test_legacy_chat_send_uses_bound_versioned_feedback_service(
        tmp_path, monkeypatch, capsys, no_broker):
    store, entry, gate = _gate_setup(tmp_path, monkeypatch)
    conversation = _conversation_record(store, entry, gate)
    code, payload = _invoke(store, _request("chat.send", {
        "conversation_id": conversation["id"], "purpose": "testing_feedback",
        "question_id": None, "text": f"legacy path {SECRET}\n",
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])),
        tmp_path, capsys)
    assert code == 0, payload
    answer = payload["result"]["answer"]
    assert answer["answer_version"] == 1
    assert answer["delivery"]["state"] == "saved"
    document = _document(store, entry)
    assert document.is_file()
    record = json.loads((store.run_dir(entry["run_id"]) / "feedback.json").read_text(
        encoding="utf-8"))
    assert next(iter(record["contexts"].values()))["versions"][0]["raw_response"]

    # Without a bound conversation the legacy append path is refused.
    code, payload = _invoke(store, _request("chat.send", {
        "conversation_id": "conv-unbound", "purpose": "testing_feedback",
        "question_id": None, "text": "no context\n",
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])),
        tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"


# ---------------------------------------------------------------------------
# R6-05: real loopback HTTP to the production command-line gateway
# ---------------------------------------------------------------------------

@pytest.fixture
def live_server(tmp_path):
    store = StateStore(tmp_path / "state")
    prefix = (sys.executable, "-m", "orch", "--data-dir", str(store.data_dir))
    server = UiServer(("127.0.0.1", 0), data_dir=store.data_dir, cli_argv_prefix=prefix)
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
            headers={"Content-Type": "application/json", "X-Orch-Token": server.token})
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


def test_real_http_feedback_gate_save_reload_submit_and_staleness(
        tmp_path, monkeypatch, live_server):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    store, server = live_server
    entry = _make_development(tmp_path, store, "alpha")
    _seed_notify_history(store, entry["run_id"])
    state = store.load(entry["run_id"])
    gate = human_test_gate(state, store.events(entry["run_id"]))
    assert gate is not None
    events_baseline = len(store.events(entry["run_id"]))

    status, current = _post(server, _request("status.get", run_id=entry["run_id"]))
    assert status == 200, current
    result = current["result"]
    assert result["testing_feedback"]["context"] == gate
    node = next(item for item in result["nodes"] if item["id"] == gate["node_id"])
    assert node["state"] == "human_required"
    revision = result["run"]["revision"]

    status, empty = _post(server, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"]))
    assert status == 200, empty
    assert empty["result"]["document"] is None
    assert empty["result"]["text"] == ""

    text = "first line\n\nsecond line with evidence\n"
    status, saved = _post(server, _request("feedback.save", {
        "context": gate, "text": text, "expected_document_sha256": "0" * 64,
        "prior_answer_version": None,
    }, run_id=entry["run_id"], revision=revision))
    assert status == 200, saved
    answer = saved["result"]["answer"]
    assert answer["answer_version"] == 1
    revision = saved["revision"]

    status, loaded = _post(server, _request(
        "feedback.get", {"context": gate}, run_id=entry["run_id"]))
    assert status == 200, loaded
    assert loaded["result"]["text"] == text
    assert loaded["result"]["answer"]["answer_version"] == 1
    assert loaded["result"]["document"]["sha256"] == _sha(_document(store, entry))

    status, stale = _post(server, _request("feedback.save", {
        "context": gate, "text": "changed\n", "expected_document_sha256": "0" * 64,
        "prior_answer_version": 1,
    }, run_id=entry["run_id"], revision=revision))
    assert status == 409, stale
    assert stale["error"]["code"] == "stale_document"

    old_gate = dict(gate, visit_id="visit-2")
    status, stale_gate = _post(server, _request(
        "feedback.get", {"context": old_gate}, run_id=entry["run_id"]))
    assert status == 409, stale_gate
    assert stale_gate["error"]["code"] == "stale_revision"

    # Submit one exact saved version through a bound conversation. No real
    # broker is started: the test process stands in as the live broker record.
    _pretend_live_broker(store)
    conversation = _conversation_record(store, entry, gate)
    status, submitted = _post(server, _request("feedback.submit", {
        "context": gate, "answer_version": 1,
        "conversation_id": conversation["id"],
    }, run_id=entry["run_id"], revision=revision,
        request_id="cccccccc-3333-4333-8333-cccccccccccc"))
    assert status == 200, submitted
    assert submitted["result"]["answer"]["delivery"]["state"] == "submitted"
    assert (store.run_dir(entry["run_id"]) /
            "testing-feedback-notification.md").is_file()

    status, replay = _post(server, _request("feedback.submit", {
        "context": gate, "answer_version": 1,
        "conversation_id": conversation["id"],
    }, run_id=entry["run_id"], revision=revision,
        request_id="cccccccc-3333-4333-8333-cccccccccccc"))
    assert status == 200, replay
    assert replay["replayed"] is True

    # Feedback actions never advance the lifecycle.
    final = store.load(entry["run_id"])
    assert final.phase == "AWAITING_TEST"
    assert final.stage == "NOTIFY"
    assert final.round == 6
    assert final.candidate["sha"] == CANDIDATE
    assert not any(event.get("kind") == "transition"
                   for event in store.events(entry["run_id"])[events_baseline:])


def test_real_http_historical_unavailable_and_busy_paths(tmp_path, monkeypatch,
                                                         live_server):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    store, server = live_server
    entry = _make_development(tmp_path, store, "alpha")
    _seed_notify_history(store, entry["run_id"])
    running = _make_development(tmp_path, store, "beta", phase="RUNNING")
    state = store.load(entry["run_id"])
    gate = human_test_gate(state, store.events(entry["run_id"]))

    status, listed = _post(server, _request("development.list"))
    assert status == 200, listed
    assert len(listed["result"]["developments"]) == 2

    status, unavailable = _post(server, _request("status.get",
                                                 run_id=running["run_id"]))
    assert status == 200, unavailable
    assert unavailable["result"]["testing_feedback"] is None
    context = {"node_id": "stage-notify-2", "visit_id": "visit-2",
               "candidate_sha": CANDIDATE, "cycle": 6}
    status, refused = _post(server, _request(
        "feedback.get", {"context": context}, run_id=running["run_id"]))
    assert status == 400, refused
    assert refused["error"]["code"] == "invalid_request"

    # Historical NOTIFY visit in the awaiting run is refused as stale.
    historical = dict(gate, node_id="stage-notify-2", visit_id="visit-2", cycle=5)
    status, stale = _post(server, _request(
        "feedback.get", {"context": historical}, run_id=entry["run_id"]))
    assert status == 409, stale
    assert stale["error"]["code"] == "stale_revision"

    _pretend_live_broker(store)
    status, saved = _post(server, _request("feedback.save", {
        "context": gate, "text": "saved for busy paths\n",
        "expected_document_sha256": "0" * 64, "prior_answer_version": None,
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])))
    assert status == 200, saved
    answer = saved["result"]["answer"]
    # A busy conversation is refused before any broker effect.
    busy = _conversation_record(store, entry, gate, conversation_id="conv-busy",
                                state_name="busy")
    status, busy_payload = _post(server, _request("feedback.submit", {
        "context": gate, "answer_version": answer["answer_version"],
        "conversation_id": busy["id"],
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])))
    assert status == 409, busy_payload
    assert busy_payload["error"]["code"] == "input_busy"
    assert not list((store.data_dir / "broker" / "inbox").glob("*.json"))

    failed = _conversation_record(store, entry, gate, conversation_id="conv-failed",
                                  state_name="failed")
    status, failed_payload = _post(server, _request("feedback.submit", {
        "context": gate, "answer_version": answer["answer_version"],
        "conversation_id": failed["id"],
    }, run_id=entry["run_id"], revision=_revision(store, entry["run_id"])))
    assert status == 503, failed_payload
    assert failed_payload["error"]["code"] == "capability_unavailable"
