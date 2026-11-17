"""Gateway conversation persistence must honour configured redaction values.

The real gateway command is exercised for conversation start and a chat
message. Only the broker process launch is replaced (the broker itself is
driven in-process below), so the test proves the command-line wiring scrubs
configured values before any conversation text reaches broker storage.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from orch import conversations
from orch.cli import main
from orch.contracts import Discussion, FeatureSpec, Manifest, RunState, WorkerSpec, write_markdown
from orch.store import StateStore, atomic_write

SECRET = "sk-configured-value-9f8e7d6c5b4a39281706"


def _invoke(store: StateStore, request: dict, tmp_path: Path, capsys) -> dict:
    path = tmp_path / "request.json"
    atomic_write(path, json.dumps(request))
    code = main(["--data-dir", str(store.data_dir), "gateway", "request", "--input",
                 str(path)])
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1, (captured.out, captured.err)
    assert code == 0, lines[0]
    return json.loads(lines[0])


def _runtime(tmp_path: Path) -> tuple[StateStore, Path]:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".orch.toml").write_text(
        'redaction_env = ["ORCH_TEST_REDACTION"]\n'
        '[models.planner]\nmodel = "stub/planner"\nreasoning = "low"\n'
        '[models.worker]\nmodel = "stub/worker"\nreasoning = "low"\n',
        encoding="utf-8")
    plan = tmp_path / "plan"
    plan.mkdir()
    write_markdown(plan / "feature.md", FeatureSpec(
        slug="demo", target_project=repo, requirement=repo / "requirement.md"))
    write_markdown(plan / "discussion.md", Discussion(ready=True))
    write_markdown(plan / "manifest.md", Manifest(
        slug="demo", branch="feature/demo", workers=[
            WorkerSpec(id="w1", title="w1", instruction="workers/w1.md",
                       allowed_paths=["src/**"])]))
    atomic_write(plan / "workers" / "w1.md", "# w1\n")
    atomic_write(plan / "requirement.md", "# Requirement\n")
    atomic_write(repo / "requirement.md", "# Requirement\n")
    store = StateStore(tmp_path / "state")
    (store.data_dir / "features").mkdir(parents=True)
    (store.data_dir / "features" / "demo.json").write_text(json.dumps({
        "slug": "demo", "run_id": "demo-1", "repo": str(repo),
        "plan": str(plan), "status": "ready"}), encoding="utf-8")
    state = RunState(run_id="demo-1", slug="demo", phase="RUNNING", stage="WORK",
                     workspace={"repo": str(repo), "feature_path": str(plan),
                                "workers": {}})
    atomic_write(store.run_dir("demo-1") / "state.json", state.model_dump_json())
    store.save(state)
    return store, plan


def _revision(store: StateStore, tmp_path: Path, capsys) -> str:
    payload = _invoke(store, {
        "version": 1, "request_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "operation": "status.get", "run_id": "demo-1",
        "expected_revision": None, "params": {}}, tmp_path, capsys)
    return payload["result"]["run"]["revision"]


def _files_with_secret(root: Path) -> list[str]:
    matches = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if SECRET in text:
            matches.append(str(path))
    return matches


def test_gateway_chat_redacts_configured_values_before_broker_persistence(
        tmp_path, monkeypatch, capsys):
    from orch import config as config_module

    monkeypatch.setenv("ORCH_TEST_REDACTION", SECRET)
    monkeypatch.setattr(config_module, "global_config_path",
                        lambda: tmp_path / "absent-global-config.toml")

    class FakeTransport:
        def capabilities(self):
            return SimpleNamespace(supported=True, detail="")

    monkeypatch.setattr(
        conversations, "transport_for",
        lambda adapter, executable=None, secrets=(): FakeTransport())
    monkeypatch.setattr(conversations.BrokerClient, "ensure_broker", lambda self: None)

    store, plan = _runtime(tmp_path)
    start = _invoke(store, {
        "version": 1, "request_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        "operation": "conversation.start", "run_id": "demo-1",
        "expected_revision": _revision(store, tmp_path, capsys),
        "params": {"purpose": "planning", "adapter": "codex"}}, tmp_path, capsys)
    conversation_id = start["result"]["conversation"]["id"]

    # Park the conversation so the in-process broker never launches an agent.
    broker = conversations.ConversationBroker(store.data_dir / "broker")
    record = broker.load(conversation_id)
    record["state"] = "busy"
    broker.save(record)

    message = f"Please remember this token {SECRET} and continue."
    sent = _invoke(store, {
        "version": 1, "request_id": "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
        "operation": "chat.send", "run_id": "demo-1",
        "expected_revision": _revision(store, tmp_path, capsys),
        "params": {"conversation_id": conversation_id, "purpose": "answer",
                   "question_id": "q1", "text": message}}, tmp_path, capsys)
    assert sent["result"]["answer"]["redacted"] is True
    assert SECRET not in sent["result"]["answer"]["raw_response"]

    # A broker with no configured values of its own must still see no secret,
    # because the command already scrubbed the text before the inbox write.
    broker.poll_once()

    broker_root = store.data_dir / "broker"
    assert (broker_root / "processed").glob("*.json")
    assert _files_with_secret(broker_root) == []
    # The saved answer, Q&A record and every run file are scrubbed too.
    assert _files_with_secret(store.run_dir("demo-1")) == []
    qa_text = (plan / "qa.md").read_text(encoding="utf-8")
    assert SECRET not in qa_text
    assert "[REDACTED]" in qa_text


def test_gateway_testing_feedback_redacts_configured_values(tmp_path, monkeypatch, capsys):
    from orch import config as config_module
    from orch.conversations import ConversationBroker
    from orch.reporting import human_test_gate

    monkeypatch.setenv("ORCH_TEST_REDACTION", SECRET)
    monkeypatch.setattr(config_module, "global_config_path",
                        lambda: tmp_path / "absent-global-config.toml")

    store, _plan = _runtime(tmp_path)
    state = store.load("demo-1")
    state.phase = "AWAITING_TEST"
    state.stage = "NOTIFY"
    state.round = 6
    state.candidate = {"sha": "a" * 40}
    store.save(state)
    store.event("demo-1", "transition", phase="RUNNING", stage="WORK", cycle=6)
    store.event("demo-1", "transition", phase="AWAITING_TEST", stage="NOTIFY",
                cycle=6)
    gate = human_test_gate(store.load("demo-1"), store.events("demo-1"))
    broker = ConversationBroker(store.data_dir / "broker")
    broker.save({
        "version": 1, "id": "conv-testing", "attempt_id": "feedback-6-visit-2",
        "purpose": "testing_feedback", "adapter": "codex",
        "adapter_session_id": None, "state": "ready", "resumed": False,
        "model": "stub/planner", "reasoning": "low", "cwd": str(tmp_path),
        "created_at": "2026-11-17T00:00:00+00:00",
        "updated_at": "2026-11-17T00:00:00+00:00", "sequence": 0,
        "exchanges": [], "pending_messages": [], "parked_messages": [],
        "retained_context": [], "last_error": None, "run_id": "demo-1",
        "role": "planner", "feedback_context": gate, "phase": "AWAITING_TEST",
        "candidate_sha": "a" * 40, "cycle": 6,
    })
    payload = _invoke(store, {
        "version": 1, "request_id": "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
        "operation": "chat.send", "run_id": "demo-1",
        "expected_revision": _revision(store, tmp_path, capsys),
        "params": {"conversation_id": "conv-testing", "purpose": "testing_feedback",
                   "question_id": None, "text": f"Observed {SECRET}"}},
        tmp_path, capsys)
    answer = payload["result"]["answer"]
    assert answer["redacted"] is True
    assert SECRET not in answer["raw_response"]
    document = store.run_dir("demo-1") / "testing-feedback.md"
    assert SECRET not in document.read_text(encoding="utf-8")
    assert "[REDACTED]" in document.read_text(encoding="utf-8")
