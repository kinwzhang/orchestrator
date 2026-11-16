"""Structured agent transport, durable session and broker lifecycle tests."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from orch.conversations import (
    BrokerClient,
    CapabilityError,
    CodexTransport,
    ConversationBroker,
    OpenCodeTransport,
)

STUB_SOURCE = Path(__file__).resolve().parent / "stub_structured_cli.py"


def wait_for(predicate, timeout: float = 10.0, interval: float = 0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError("condition was not met before the timeout")


@pytest.fixture
def stub(tmp_path):
    target = tmp_path / "stub-agent"
    target.write_text(STUB_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    target.chmod(0o755)
    return target


@pytest.fixture
def stub_env(monkeypatch, tmp_path):
    monkeypatch.setenv("STUB_LOG", str(tmp_path / "invocations.ndjson"))
    for name in ("STUB_TURN_MODE", "STUB_REPLY"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def make_client(tmp_path, stub, **kwargs) -> BrokerClient:
    return BrokerClient(
        tmp_path / "data",
        adapter_executables={"codex": str(stub), "opencode": str(stub)},
        **kwargs,
    )


def read_invocations(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_capability_probe_and_adapter_backed_catalogs(stub_env, stub):
    codex = CodexTransport(str(stub))
    capabilities = codex.capabilities()
    assert capabilities.supported
    assert capabilities.version.startswith("stub-agent")
    assert {"exec-json", "exact-resume", "app-server"} <= set(capabilities.features)
    models = codex.list_models()
    assert [model.id for model in models] == ["alpha", "beta"]
    assert models[0].reasoning_choices == ("low", "high")
    assert all(model.source == "codex app-server model/list" for model in models)

    opencode = OpenCodeTransport(str(stub))
    assert opencode.capabilities().supported
    catalog = opencode.list_models()
    assert [model.id for model in catalog] == ["stub-provider/alpha", "stub-provider/beta"]
    assert catalog[0].provider == "stub-provider"


def test_unsupported_capability_is_explicit(tmp_path, stub):
    class Broken(CodexTransport):
        def probe_commands(self):
            return (("exec-json", [self.executable, "exec", "--help"], "missing-token"),)

    transport = Broken(str(stub))
    assert transport.capabilities().supported is False
    with pytest.raises(CapabilityError):
        transport.require_supported()
    with pytest.raises(CapabilityError):
        BrokerClient(tmp_path / "data").capabilities("nope")


def test_send_history_resume_and_independent_reattach(tmp_path, stub_env, stub):
    log = stub_env / "invocations.ndjson"
    client = make_client(tmp_path, stub)
    try:
        conversation = client.start(
            attempt_id="attempt-1", adapter="codex", purpose="planning",
            cwd=tmp_path, model="alpha", session_id="session-exact",
            retained_context=["Earlier decision: keep scope."],
        )
        assert conversation.resumed is True
        receipt = client.send(conversation.id, "message-1", "first question")
        assert receipt.state == "accepted"

        def done():
            events = client.events_since(conversation.id)
            return events if any(event.kind == "terminal" for event in events) else None

        events = wait_for(done)
        kinds = [event.kind for event in events]
        assert "assistant_text" in kinds
        assert "HIDDEN-REASONING-MARKER" not in " ".join(event.text for event in events)
        assert client.attach(conversation.id).adapter_session_id == "session-exact"
        exchanges = client.history(conversation.id)
        assert exchanges[-1]["user_message_id"] == "message-1"
        assert exchanges[-1]["user_text"] == "first question"
        assert "reply to first question" in (exchanges[-1]["assistant_text"] or "")

        invocations = read_invocations(log)
        assert invocations and "resume" in invocations[0]["argv"]
        assert "session-exact" in invocations[0]["argv"]
        # The retained record and exact answer are visible from a second client,
        # which models a CLI process while the browser has closed.
        second = make_client(tmp_path, stub)
        assert second.attach(conversation.id).state == "ready"
        assert second.events_since(conversation.id, after_sequence=len(events) - 1)
        assert second.history(conversation.id)[-1]["user_text"] == "first question"
    finally:
        client.stop_broker()


def test_resume_fallback_requires_retained_records(tmp_path, stub_env, monkeypatch, stub):
    monkeypatch.setenv("STUB_TURN_MODE", "resume_unsupported")
    client = make_client(tmp_path, stub)
    try:
        conversation = client.start(
            attempt_id="attempt-2", adapter="opencode", purpose="planning",
            cwd=tmp_path, model="stub-provider/alpha", session_id="stale-session",
            retained_context=["Retained canonical Q&A summary."],
        )
        client.send(conversation.id, "message-2", "continue")

        def settled():
            events = client.events_since(conversation.id)
            if any(event.kind == "terminal" for event in events):
                return events
            return None

        events = wait_for(settled)
        assert any(event.status == "resume_fallback" for event in events)
        record = ConversationBroker(tmp_path / "data" / "broker").load(conversation.id)
        assert record["resumed"] is False
        assert record["adapter_session_id"] != "stale-session"
        invocations = read_invocations(stub_env / "invocations.ndjson")
        assert len(invocations) == 2
        assert "--session" in invocations[0]["argv"]
        assert "--session" not in invocations[1]["argv"]
        assert "Retained canonical Q&A summary." in invocations[1]["argv"][-1]
    finally:
        client.stop_broker()


def test_busy_message_is_parked_and_not_consumed(tmp_path, stub_env, monkeypatch, stub):
    monkeypatch.setenv("STUB_REPLY", "slow reply")
    monkeypatch.setenv("STUB_SLEEP", "2")
    client = make_client(tmp_path, stub)
    try:
        conversation = client.start(
            attempt_id="attempt-3", adapter="codex", purpose="planning",
            cwd=tmp_path, model="alpha",
        )
        first = client.send(conversation.id, "message-3a", "first")
        assert first.state == "accepted"

        def running():
            record = ConversationBroker(tmp_path / "data" / "broker").load(conversation.id)
            return record if record["state"] == "busy" else None

        wait_for(running)
        second = client.send(conversation.id, "message-3b", "second while busy")
        assert second.state in {"busy", "accepted"}

        def parked():
            record = ConversationBroker(tmp_path / "data" / "broker").load(conversation.id)
            return record.get("parked_messages") or None

        parked_messages = wait_for(parked)
        assert parked_messages[-1]["text"] == "second while busy"
        events = client.events_since(conversation.id)
        assert any(event.status == "parked" for event in events)
        assert "saved and not yet read" in " ".join(event.text for event in events)
    finally:
        client.stop_broker()


def test_failed_turn_redacts_credentials_and_reports_interrupted(tmp_path, stub_env, monkeypatch, stub):
    monkeypatch.setenv("STUB_TURN_MODE", "fail")
    client = make_client(tmp_path, stub)
    try:
        conversation = client.start(
            attempt_id="attempt-4", adapter="codex", purpose="planning",
            cwd=tmp_path, model="alpha",
        )
        client.send(conversation.id, "message-4", "fail please")

        def interrupted():
            record = ConversationBroker(tmp_path / "data" / "broker").load(conversation.id)
            return record if record["state"] == "interrupted" else None

        record = wait_for(interrupted)
        events = client.events_since(conversation.id)
        transcript = " ".join(event.text for event in events) + (record.get("last_error") or "")
        assert "sk-abcdefghijklmnop" not in transcript
        assert "[REDACTED]" in transcript
        assert "HIDDEN-REASONING-MARKER" not in transcript
    finally:
        client.stop_broker()


def test_only_last_five_exchanges_are_retained(tmp_path, stub_env, stub):
    client = make_client(tmp_path, stub)
    try:
        conversation = client.start(
            attempt_id="attempt-5", adapter="opencode", purpose="planning",
            cwd=tmp_path, model="stub-provider/alpha",
        )
        for index in range(6):
            client.send(conversation.id, f"message-5-{index}", f"prompt {index}")

            def completed(count=index + 1):
                events = client.events_since(conversation.id)
                return events if sum(1 for e in events if e.kind == "terminal") >= count else None

            wait_for(completed)
        history = client.history(conversation.id)
        assert len(history) == 5
        assert [item["user_text"] for item in history] == [
            "prompt 1", "prompt 2", "prompt 3", "prompt 4", "prompt 5"]
    finally:
        client.stop_broker()


def test_exit_is_acknowledged_then_actually_exits(tmp_path, stub_env, stub):
    client = make_client(tmp_path, stub)
    try:
        conversation = client.start(
            attempt_id="attempt-6", adapter="codex", purpose="planning",
            cwd=tmp_path, model="alpha",
        )
        receipt = client.request_exit(conversation.id)
        assert receipt.state == "acknowledged"

        def exited():
            record = ConversationBroker(tmp_path / "data" / "broker").load(conversation.id)
            return record if record["state"] == "exited" else None

        wait_for(exited)
        events = client.events_since(conversation.id)
        assert events[-1].kind == "terminal"
        assert events[-1].status == "exited"
    finally:
        client.stop_broker()
