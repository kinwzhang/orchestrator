"""Interactive agent conversations owned by an independent local broker.

The broker is a small detached process that owns every live adapter session. It
persists conversation identity, retained exchanges and an append-only event log
under the run's data directory. The browser/server and the CLI are clients of the
same durable records, so closing a UI process never terminates a conversation.

Structured adapter transports only: Codex JSON events and the OpenCode JSON run
format. No terminal scraping, no invented model catalog and no hidden reasoning
is ever persisted or exposed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import psutil

from orch.platform_support import executable_argv
from orch.processes import ProcessRunner
from orch.store import atomic_write, timestamp

BROKER_VERSION = 1
RETAINED_EXCHANGES = 5
MAX_COMMAND_BYTES = 1024 * 1024
ADAPTERS = ("codex", "opencode")
TERMINAL_STATES = {"exited", "failed", "interrupted"}


class BridgeError(RuntimeError):
    """A conversation bridge failure with a stable gateway category."""

    category = "infrastructure"
    code = "capability_unavailable"

    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.details = details or {}


class CapabilityError(BridgeError):
    category = "infrastructure"
    code = "capability_unavailable"


class ConversationNotFound(BridgeError):
    category = "validation"
    code = "invalid_request"


class ConversationBusy(BridgeError):
    category = "conflict"
    code = "input_busy"


def _json_dump(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_id(value: str) -> str:
    if not value or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in value):
        raise ValueError("Unsafe conversation identity")
    return value


@dataclass(frozen=True)
class AdapterCapabilities:
    adapter: str
    version: str
    supported: bool
    features: tuple[str, ...] = ()
    detail: str = ""


@dataclass(frozen=True)
class ModelChoice:
    id: str
    display_name: str
    provider: str
    reasoning_choices: tuple[str, ...] = ()
    source: str = ""


@dataclass(frozen=True)
class ConversationView:
    id: str
    attempt_id: str
    adapter: str
    adapter_session_id: str | None
    state: str
    resumed: bool

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "attempt_id": self.attempt_id,
            "adapter": self.adapter,
            "adapter_session_id": self.adapter_session_id,
            "state": self.state,
            "resumed": self.resumed,
        }


@dataclass(frozen=True)
class SendReceipt:
    conversation_id: str
    message_id: str
    state: Literal["accepted", "busy"]
    sequence: int

    def as_dict(self) -> dict:
        return {
            "conversation_id": self.conversation_id,
            "message_id": self.message_id,
            "state": self.state,
            "sequence": self.sequence,
        }


@dataclass(frozen=True)
class ExitReceipt:
    conversation_id: str
    state: Literal["acknowledged", "complete", "failed"]
    detail: str = ""

    def as_dict(self) -> dict:
        return {"conversation_id": self.conversation_id, "state": self.state,
                "detail": self.detail}


@dataclass(frozen=True)
class TurnEvent:
    sequence: int
    conversation_id: str
    at: str
    kind: Literal["assistant_text", "activity", "user_receipt", "terminal", "error"]
    text: str = ""
    status: str | None = None
    message_id: str | None = None

    def as_dict(self) -> dict:
        return {
            "sequence": self.sequence,
            "conversation_id": self.conversation_id,
            "at": self.at,
            "kind": self.kind,
            "text": self.text,
            "status": self.status,
            "message_id": self.message_id,
        }


# ---------------------------------------------------------------------------
# Structured adapter transports (capability probes and turn argv only)
# ---------------------------------------------------------------------------


class AdapterTransport:
    name = ""
    protocol = ""

    def __init__(self, executable: str | None = None, secrets=()):
        self.executable = executable or self.name
        self.redact = ProcessRunner(secrets).redact
        self._capabilities: AdapterCapabilities | None = None

    # -- capability probe -------------------------------------------------
    def _capture(self, argv: list[str], timeout: float = 10) -> str:
        try:
            result = subprocess.run(
                executable_argv(argv),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise CapabilityError(
                f"{self.name} structured transport cannot be probed: {exc}") from exc
        if result.returncode:
            raise CapabilityError(
                f"{self.name} structured transport probe failed; verify the CLI installation")
        return result.stdout + result.stderr

    def capabilities(self) -> AdapterCapabilities:
        if self._capabilities is not None:
            return self._capabilities
        version = self._capture([self.executable, "--version"]).strip().splitlines()[0]
        features: list[str] = []
        missing: list[str] = []
        for feature, argv, token in self.probe_commands():
            try:
                text = self._capture(argv)
            except CapabilityError:
                missing.append(feature)
                continue
            if token in text:
                features.append(feature)
            else:
                missing.append(feature)
        supported = not missing
        detail = "" if supported else (
            f"{self.name} {version} lacks required structured features: {', '.join(missing)}")
        self._capabilities = AdapterCapabilities(
            self.name, version, supported, tuple(features), detail)
        return self._capabilities

    def probe_commands(self) -> tuple[tuple[str, list[str], str], ...]:
        raise NotImplementedError

    def require_supported(self) -> AdapterCapabilities:
        capabilities = self.capabilities()
        if not capabilities.supported:
            raise CapabilityError(
                capabilities.detail or f"{self.name} structured transport is unsupported",
                details={"adapter": self.name, "version": capabilities.version,
                         "features": list(capabilities.features)})
        return capabilities

    # -- model discovery --------------------------------------------------
    def list_models(self) -> list[ModelChoice]:
        raise CapabilityError(f"{self.name} does not expose an adapter-backed model catalog")

    # -- live turn --------------------------------------------------------
    def turn_argv(self, *, session_id: str | None, model: str,
                  reasoning: str | None, text: str) -> list[str]:
        raise NotImplementedError

    def parse_line(self, line: str) -> list[tuple[str, dict]]:
        """Parse one structured stdout line without persisting hidden reasoning."""
        raise NotImplementedError

    def session_from_event(self, event: dict) -> str | None:
        return None


class CodexTransport(AdapterTransport):
    name = "codex"
    protocol = "codex-exec-json-v1"

    def probe_commands(self):
        return (
            ("exec-json", [self.executable, "exec", "--help"], "--json"),
            ("exact-resume", [self.executable, "exec", "resume", "--help"], "--json"),
            ("app-server", [self.executable, "app-server", "--help"], "generate-json-schema"),
        )

    def list_models(self) -> list[ModelChoice]:
        # The app-server protocol's model/list is an offline catalog read; the
        # app-server help advertises protocol generation but not the method name,
        # so capability failure is explicit rather than guessed.
        capabilities = self.require_supported()
        if "app-server" not in capabilities.features:
            raise CapabilityError(
                "Installed Codex does not advertise the app-server protocol; "
                "model discovery is unavailable")
        request = {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "clientInfo": {"name": "orch", "version": "1"},
                "capabilities": {"experimentalApi": True},
            },
        }
        listing = {"jsonrpc": "2.0", "id": 2, "method": "model/list", "params": {}}
        try:
            child = subprocess.Popen(
                executable_argv([self.executable, "app-server"]),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                start_new_session=True,
            )
        except (OSError, ValueError) as exc:
            raise CapabilityError(f"Codex model discovery failed: {exc}") from exc
        try:
            assert child.stdin is not None and child.stdout is not None
            child.stdin.write(json.dumps(request) + "\n")
            child.stdin.flush()
            self._read_rpc(child.stdout, request_id=1)
            child.stdin.write(json.dumps(listing) + "\n")
            child.stdin.flush()
            response = self._read_rpc(child.stdout, request_id=2)
        finally:
            try:
                child.terminate()
                child.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                child.kill()
        data = response.get("result", {}).get("data")
        if not isinstance(data, list):
            raise CapabilityError("Codex app-server returned no model catalog")
        models = []
        for item in data:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            if item.get("hidden"):
                continue
            reasoning = tuple(
                str(option.get("reasoningEffort"))
                for option in item.get("supportedReasoningEfforts", [])
                if isinstance(option, dict) and option.get("reasoningEffort")
            )
            models.append(ModelChoice(
                id=str(item.get("model") or item["id"]),
                display_name=str(item.get("displayName") or item["id"]),
                provider="codex",
                reasoning_choices=reasoning,
                source="codex app-server model/list",
            ))
        if not models:
            raise CapabilityError("Codex model catalog is empty; no fallback catalog is assumed")
        return sorted(models, key=lambda model: model.id)

    @staticmethod
    def _read_rpc(stream, *, request_id: int) -> dict:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            line = stream.readline()
            if not line:
                break
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict) and value.get("id") == request_id:
                if "error" in value:
                    raise CapabilityError(
                        f"Codex app-server model discovery error: {value['error']}")
                return value
        raise CapabilityError("Codex app-server did not answer model discovery in time")

    def turn_argv(self, *, session_id, model, reasoning, text):
        self.require_supported()
        base = [self.executable, "exec"]
        if session_id:
            base += ["resume", session_id]
        argv = [*base, "--json", "--model", model]
        if reasoning:
            argv += ["--config", "model_reasoning_effort=" + json.dumps(reasoning)]
        # The prompt arrives on stdin so user text is never re-parsed as argv.
        argv.append("-")
        return executable_argv(argv)

    def session_from_event(self, event):
        value = event.get("thread_id") or event.get("session_id")
        return value if isinstance(value, str) and value else None

    def parse_line(self, line):
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            return []
        if not isinstance(item, dict):
            return []
        kind = item.get("type")
        if kind == "thread.started":
            return [("session", {"id": self.session_from_event(item)})]
        if kind == "error":
            message = item.get("message") or item.get("error") or "Codex reported an error"
            return [("error", {"text": str(message)})]
        if kind == "turn.completed":
            return [("terminal", {"status": "complete"})]
        if kind == "turn.failed":
            return [("error", {"text": "Codex turn failed"}),
                    ("terminal", {"status": "failed"})]
        if kind == "item.completed":
            return self._item(item.get("item"))
        if kind == "item.started":
            return self._activity(item.get("item"))
        return []

    def _activity(self, item):
        if not isinstance(item, dict):
            return []
        item_type = item.get("type")
        if item_type in {"command_execution", "mcp_tool_call", "file_change", "web_search"}:
            return [("activity", {"text": f"{item_type} started"})]
        return []

    def _item(self, item):
        if not isinstance(item, dict):
            return []
        item_type = item.get("type")
        if item_type == "agent_message":
            text = item.get("text")
            return [("assistant_text", {"text": text, "final": True})] if isinstance(text, str) else []
        if item_type == "reasoning":
            return []  # Hidden reasoning is never exposed.
        return self._activity(item)


class OpenCodeTransport(AdapterTransport):
    name = "opencode"
    protocol = "opencode-run-json-v1"

    def probe_commands(self):
        return (
            ("run-json", [self.executable, "run", "--help"], "--format"),
            ("exact-session", [self.executable, "run", "--help"], "--session"),
            ("model-catalog", [self.executable, "--help"], "models"),
            ("structured-server", [self.executable, "--help"], "acp"),
        )

    def list_models(self) -> list[ModelChoice]:
        capabilities = self.require_supported()
        if "model-catalog" not in capabilities.features:
            raise CapabilityError("Installed OpenCode does not expose its model catalog")
        text = self._capture([self.executable, "models"], timeout=30)
        models = []
        for line in text.splitlines():
            value = line.strip()
            if not value or "/" not in value or any(char.isspace() for char in value):
                continue
            provider, _ = value.split("/", 1)
            models.append(ModelChoice(
                id=value, display_name=value, provider=provider,
                reasoning_choices=(), source="opencode models"))
        if not models:
            raise CapabilityError("OpenCode model catalog is empty; no fallback catalog is assumed")
        return sorted({model.id: model for model in models}.values(), key=lambda model: model.id)

    def turn_argv(self, *, session_id, model, reasoning, text):
        self.require_supported()
        model_id = model if not reasoning else (
            model if "#" in model else f"{model}#{reasoning}")
        argv = [self.executable, "run", "--format", "json", "--model", model_id]
        if session_id:
            argv += ["--session", session_id]
        argv += ["--auto", text]
        return executable_argv(argv)

    def parse_line(self, line):
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            return []
        if not isinstance(item, dict):
            return []
        events: list[tuple[str, dict]] = []
        session = item.get("sessionID") or item.get("session_id")
        if isinstance(session, str) and session:
            events.append(("session", {"id": session}))
        part = item.get("part")
        if isinstance(part, dict):
            part_type = part.get("type")
            if part_type == "text" and isinstance(part.get("text"), str):
                events.append(("assistant_text", {"text": part["text"], "final": True}))
            elif part_type in {"tool", "step-start", "step-finish", "patch"}:
                name = part.get("tool") or part.get("type")
                events.append(("activity", {"text": f"{name} activity"}))
            elif part_type == "reasoning":
                pass
        error = item.get("error")
        if error:
            events.append(("error", {"text": str(error)}))
        if item.get("type") in {"done", "complete"}:
            events.append(("terminal", {"status": "complete"}))
        return events


def transport_for(adapter: str, executable: str | None = None, secrets=()) -> AdapterTransport:
    if adapter == "codex":
        return CodexTransport(executable, secrets)
    if adapter == "opencode":
        return OpenCodeTransport(executable, secrets)
    raise CapabilityError(f"Unsupported adapter: {adapter!r}")


# ---------------------------------------------------------------------------
# Durable broker and client
# ---------------------------------------------------------------------------


class ConversationBroker:
    """File-backed broker process serving one run data directory."""

    def __init__(self, root: Path, *, secret_values=(), transport_factory: Callable[[str], AdapterTransport] | None = None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        self.conversations = self.root / "conversations"
        self.conversations.mkdir(exist_ok=True)
        self.inbox = self.root / "inbox"
        self.inbox.mkdir(exist_ok=True)
        self.processed = self.root / "processed"
        self.processed.mkdir(exist_ok=True)
        self.log_path = self.root / "broker.log"
        self.token_path = self.root / "token"
        self.record_path = self.root / "broker.json"
        self.redact = ProcessRunner(secret_values).redact
        self.adapter_executables = self._load_adapter_executables()
        self.transport_factory = transport_factory or (
            lambda adapter: transport_for(
                adapter, self.adapter_executables.get(adapter), secret_values))
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None
        self._token = self._load_or_create_token()

    def _load_adapter_executables(self) -> dict[str, str]:
        path = self.root / "adapters.json"
        try:
            value = _read_json(path)
        except (OSError, json.JSONDecodeError):
            return {}
        return {str(key): str(item) for key, item in value.items()
                if isinstance(item, str) and item}

    # -- process lifecycle -------------------------------------------------
    def _load_or_create_token(self) -> str:
        if self.token_path.exists():
            return self.token_path.read_text(encoding="utf-8").strip()
        token = secrets.token_urlsafe(32)
        atomic_write(self.token_path, token + "\n")
        os.chmod(self.token_path, 0o600)
        return token

    def _write_broker_record(self) -> None:
        identity = psutil.Process(os.getpid())
        atomic_write(self.record_path, _json_dump({
            "version": BROKER_VERSION,
            "pid": os.getpid(),
            "create_time": identity.create_time(),
            "started_at": timestamp(),
        }))

    def serve_forever(self) -> None:
        self._write_broker_record()
        self._log("broker started")
        try:
            while not self._stop.is_set():
                self.poll_once()
                self._stop.wait(0.1)
        finally:
            self._log("broker stopped")
            self.record_path.unlink(missing_ok=True)

    def poll_once(self) -> None:
        for path in sorted(self.inbox.glob("*.json")):
            try:
                command = _read_json(path)
            except (OSError, json.JSONDecodeError):
                continue
            if command.get("token") != self._token:
                self._log("rejected unauthenticated broker command")
                path.unlink(missing_ok=True)
                continue
            target = self.processed / path.name
            try:
                os.replace(path, target)
            except OSError:
                continue
            self._handle(command)

    def stop(self) -> None:
        self._stop.set()

    # -- logging -----------------------------------------------------------
    def _log(self, message: str) -> None:
        line = f"{timestamp()} {self.redact(message)}\n"
        with self.log_path.open("a", encoding="utf-8") as stream:
            stream.write(line)

    # -- durable records ---------------------------------------------------
    def _record(self, conversation_id: str) -> Path:
        return self.conversations / f"{_safe_id(conversation_id)}.json"

    def load(self, conversation_id: str) -> dict:
        path = self._record(conversation_id)
        if not path.is_file():
            raise ConversationNotFound(f"Unknown conversation: {conversation_id}")
        return _read_json(path)

    def save(self, record: dict) -> None:
        record["updated_at"] = timestamp()
        atomic_write(self._record(record["id"]), _json_dump(record))

    def events_path(self, conversation_id: str) -> Path:
        return self.conversations / f"{_safe_id(conversation_id)}.events.ndjson"

    def append_event(self, conversation_id: str, kind: str, text: str = "",
                     status: str | None = None, message_id: str | None = None) -> TurnEvent:
        record = self.load(conversation_id)
        record["sequence"] = int(record.get("sequence", 0)) + 1
        event = TurnEvent(
            sequence=record["sequence"],
            conversation_id=conversation_id,
            at=timestamp(),
            kind=kind,  # type: ignore[arg-type]
            text=self.redact(text),
            status=status,
            message_id=message_id,
        )
        self.save(record)
        with self.events_path(conversation_id).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event.as_dict(), ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return event

    # -- command handling --------------------------------------------------
    def _handle(self, command: dict) -> None:
        op = command.get("op")
        if op == "stop":
            self._stop.set()
            return
        conversation_id = str(command.get("conversation_id") or "")
        if op == "send":
            self._handle_send(conversation_id, command)
        elif op == "exit":
            self._handle_exit(conversation_id, command)
        elif op == "cancel":
            self._handle_cancel(conversation_id)
        else:
            self._log(f"ignored unknown broker command {op!r}")

    def _handle_send(self, conversation_id: str, command: dict) -> None:
        record = self.load(conversation_id)
        if record["state"] in TERMINAL_STATES:
            self.append_event(conversation_id, "error", "conversation is not active",
                              status="failed", message_id=command.get("message_id"))
            return
        if record["state"] == "busy" or self._worker is not None:
            # Busy-agent messaging is parked: keep the edited text durably,
            # report saved (not consumed) and never promise a concurrent turn.
            parked = record.setdefault("parked_messages", [])
            parked.append({
                "message_id": command["message_id"],
                "text": command["text"],
                "at": timestamp(),
            })
            self.save(record)
            self.append_event(conversation_id, "activity",
                              "Agent is busy; your message is saved and not yet read.",
                              status="parked", message_id=command["message_id"])
            return
        record["state"] = "busy"
        record.setdefault("pending_messages", []).append({
            "message_id": command["message_id"], "text": command["text"],
            "at": timestamp()})
        self.save(record)
        self.append_event(conversation_id, "user_receipt", command["text"],
                          status="submitted", message_id=command["message_id"])
        self._worker = threading.Thread(
            target=self._run_turns, args=(conversation_id, command["model"],
                                          command.get("reasoning")),
            daemon=True)
        self._worker.start()

    def _handle_cancel(self, conversation_id: str) -> None:
        record = self.load(conversation_id)
        identity = record.get("process")
        if identity:
            try:
                pid = int(identity["pid"])
                process = psutil.Process(pid)
                if abs(process.create_time() - float(identity["create_time"])) < 0.01:
                    try:
                        os.killpg(os.getpgid(pid), signal.SIGTERM)
                    except (ProcessLookupError, PermissionError):
                        process.terminate()
                    psutil.wait_procs([process], timeout=3)
                    if process.is_running():
                        process.kill()
            except (psutil.Error, OSError, ValueError):
                pass
        record = self.load(conversation_id)
        record.pop("process", None)
        record["pending_messages"] = []
        record["state"] = "interrupted"
        record["last_error"] = "cancelled by operator"
        self.save(record)
        self.append_event(conversation_id, "error", "cancelled by operator",
                          status="interrupted")
        self.append_event(conversation_id, "terminal", "conversation interrupted",
                          status="interrupted")

    def _handle_exit(self, conversation_id: str, command: dict) -> None:
        record = self.load(conversation_id)
        if record["state"] in TERMINAL_STATES:
            self.append_event(conversation_id, "terminal", "conversation already ended",
                              status=record["state"])
            return
        record["state"] = "exiting"
        record["exit_requested_at"] = timestamp()
        self.save(record)
        self.append_event(conversation_id, "terminal", "exit requested", status="exiting")
        # A turn in flight finishes its current write, then the broker exits the
        # logical session. A failed transport exit stays honestly interrupted.
        self._worker = threading.Thread(
            target=self._finish_exit, args=(conversation_id,), daemon=True)
        self._worker.start()

    def _finish_exit(self, conversation_id: str) -> None:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            record = self.load(conversation_id)
            if record["state"] not in {"busy", "exiting"}:
                return
            if not record.get("pending_messages"):
                break
            time.sleep(0.1)
        record = self.load(conversation_id)
        record["state"] = "exited"
        record["exit_completed_at"] = timestamp()
        self.save(record)
        self.append_event(conversation_id, "terminal", "conversation exited",
                          status="exited")
        self._worker = None

    # -- turn execution ----------------------------------------------------
    def _run_turns(self, conversation_id: str, model: str,
                   reasoning: str | None) -> None:
        try:
            while True:
                record = self.load(conversation_id)
                pending = record.get("pending_messages") or []
                if not pending:
                    if record["state"] == "busy":
                        record["state"] = "ready"
                        self.save(record)
                    return
                message = pending.pop(0)
                record["pending_messages"] = pending
                self.save(record)
                self._run_one(conversation_id, message, model, reasoning)
                if self.load(conversation_id)["state"] in TERMINAL_STATES:
                    return
        finally:
            self._worker = None

    def _run_one(self, conversation_id: str, message: dict, model: str,
                 reasoning: str | None) -> None:
        record = self.load(conversation_id)
        transport = self.transport_factory(record["adapter"])
        prompt = message["text"]
        if not record.get("adapter_session_id"):
            retained = self._retained_prefix(record)
            if retained:
                prompt = retained + "\n\n" + prompt
        try:
            argv = transport.turn_argv(
                session_id=record.get("adapter_session_id"), model=model,
                reasoning=reasoning,
                text=prompt if record["adapter"] == "opencode" else message["text"])
        except BridgeError as exc:
            self._fail_turn(conversation_id, message, str(exc))
            return
        stdout_path = self.root / "turns" / f"{conversation_id}-{message['message_id']}.log"
        stdout_path.parent.mkdir(exist_ok=True)
        try:
            child = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                start_new_session=True,
                cwd=record.get("cwd") or None,
            )
        except (OSError, ValueError) as exc:
            self._fail_turn(conversation_id, message, f"adapter launch failed: {exc}")
            return
        record = self.load(conversation_id)
        identity = psutil.Process(child.pid)
        record["process"] = {"pid": child.pid, "create_time": identity.create_time()}
        self.save(record)
        assistant_text: list[str] = []
        pending_terminals: list[dict] = []
        final_seen = False
        exit_code = 1
        try:
            assert child.stdin is not None and child.stdout is not None
            # Codex reads the prompt from stdin; OpenCode already has it as argv.
            if record["adapter"] == "codex":
                child.stdin.write(prompt)
                child.stdin.close()
            for line in child.stdout:
                for kind, payload in transport.parse_line(line):
                    if kind == "session" and payload.get("id"):
                        record = self.load(conversation_id)
                        record["adapter_session_id"] = payload["id"]
                        self.save(record)
                    elif kind == "assistant_text" and payload.get("text"):
                        assistant_text.append(payload["text"])
                        self.append_event(conversation_id, "assistant_text",
                                          payload["text"], status="final" if payload.get("final") else None,
                                          message_id=message["message_id"])
                    elif kind == "activity":
                        self.append_event(conversation_id, "activity", payload.get("text", ""),
                                          message_id=message["message_id"])
                    elif kind == "error":
                        self.append_event(conversation_id, "error", payload.get("text", ""),
                                          status="failed", message_id=message["message_id"])
                    elif kind == "terminal":
                        final_seen = True
                        # Publish completion only after the exchange is durable.
                        pending_terminals.append(payload)
            exit_code = child.wait(timeout=5)
            stderr = child.stderr.read() if child.stderr else ""
        except (OSError, subprocess.SubprocessError) as exc:
            self._fail_turn(conversation_id, message, f"adapter transport failed: {exc}")
            self._terminate(child)
            return
        finally:
            child.stdout.close()
        record = self.load(conversation_id)
        record.pop("process", None)
        if exit_code != 0:
            detail = self.redact(stderr.strip())[-2000:] or "adapter process failed"
            # Fallback to a new tracked session only when an exact resume is
            # truly unsupported and retained records exist. Never fabricate
            # continuity and never silently use "--last".
            resume_attempt = bool(record.get("adapter_session_id"))
            unsupported = re.search(
                r"(?i)unsupported|unknown session|no such session|session not found|"
                r"cannot resume|resume failed", detail)
            if (resume_attempt and unsupported
                    and not record.get("resume_fallback_used")):
                record["resume_fallback_used"] = True
                record["resumed"] = False
                record["adapter_session_id"] = None
                record["state"] = "ready"
                self.save(record)
                self.append_event(
                    conversation_id, "activity",
                    "Exact session resume is unsupported; starting a new tracked session "
                    "with retained records.", status="resume_fallback")
                self._run_one(conversation_id, message, model, reasoning)
                return
            record["state"] = "interrupted"
            self.save(record)
            self.append_event(conversation_id, "error", detail,
                              status="failed", message_id=message["message_id"])
            self.append_event(conversation_id, "terminal", "turn interrupted",
                              status="interrupted", message_id=message["message_id"])
            return
        self._record_exchange(record, message, "".join(assistant_text), complete=True)
        record["state"] = "ready" if not final_seen or record["state"] == "busy" else record["state"]
        record["state"] = "ready"
        self.save(record)
        for payload in pending_terminals:
            self.append_event(conversation_id, "terminal", "turn complete",
                              status=payload.get("status", "complete"),
                              message_id=message["message_id"])

    def _fail_turn(self, conversation_id: str, message: dict, text: str) -> None:
        record = self.load(conversation_id)
        record["state"] = "failed"
        record["last_error"] = self.redact(text)
        self.save(record)
        self.append_event(conversation_id, "error", text, status="failed",
                          message_id=message["message_id"])
        self._record_exchange(record, message, "", complete=False)
        self.append_event(conversation_id, "terminal", "turn failed", status="failed",
                          message_id=message["message_id"])

    @staticmethod
    def _terminate(child) -> None:
        try:
            os.killpg(child.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()

    def _record_exchange(self, record: dict, message: dict, text: str,
                         *, complete: bool) -> None:
        exchanges = record.setdefault("exchanges", [])
        existing = next((item for item in exchanges
                         if item["user_message_id"] == message["message_id"]), None)
        if existing is None:
            exchanges.append({
                "user_message_id": message["message_id"],
                "user_text": self.redact(message["text"]),
                "assistant_text": self.redact(text) if text else None,
                "complete": complete,
            })
        else:
            existing["assistant_text"] = self.redact(text) if text else None
            existing["complete"] = complete
        # Only the last five user prompts and direct assistant replies survive.
        record["exchanges"] = exchanges[-RETAINED_EXCHANGES:]
        self.save(record)

    @staticmethod
    def _retained_prefix(record: dict) -> str:
        retained = [str(item) for item in record.get("retained_context", []) if item]
        for exchange in record.get("exchanges", [])[-RETAINED_EXCHANGES:]:
            retained.append(
                f"User: {exchange.get('user_text', '')}\n"
                f"Assistant: {exchange.get('assistant_text') or ''}")
        if not retained:
            return ""
        return "Retained context from the previous session:\n" + "\n\n".join(retained)


class BrokerClient:
    """Client for the independent broker; safe to use from UI or CLI processes."""

    def __init__(self, data_dir: Path, *, secret_values=(),
                 transport_factory: Callable[[str], AdapterTransport] | None = None,
                 broker_python: str | None = None,
                 adapter_executables: dict[str, str] | None = None):
        self.data_dir = Path(data_dir)
        self.root = self.data_dir / "broker"
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        self.adapter_executables = dict(adapter_executables or {})
        self.transport_factory = transport_factory or (
            lambda adapter: transport_for(
                adapter, self.adapter_executables.get(adapter), secret_values))
        self.broker_python = broker_python or sys.executable
        if self.adapter_executables:
            atomic_write(self.root / "adapters.json",
                         _json_dump(self.adapter_executables))
        self._token = self._token_value()

    # -- broker management -------------------------------------------------
    def _token_value(self) -> str:
        path = self.root / "token"
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
        token = secrets.token_urlsafe(32)
        atomic_write(path, token + "\n")
        os.chmod(path, 0o600)
        return token

    def _broker_alive(self) -> bool:
        record = self.root / "broker.json"
        if not record.is_file():
            return False
        try:
            value = _read_json(record)
            process = psutil.Process(int(value["pid"]))
            return abs(process.create_time() - float(value["create_time"])) < 0.01
        except (OSError, ValueError, KeyError, psutil.Error, json.JSONDecodeError):
            return False

    def ensure_broker(self) -> None:
        if self._broker_alive():
            return
        log = (self.root / "broker.log").open("a", encoding="utf-8")
        argv = [self.broker_python, "-m", "orch.conversations", "_broker",
                "--root", str(self.root)]
        subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            start_new_session=True, close_fds=True,
        )
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self._broker_alive():
                return
            time.sleep(0.05)
        raise BridgeError("Conversation broker did not start; sessions remain CLI-accessible")

    def stop_broker(self) -> None:
        if self._broker_alive():
            self._command({"op": "stop"})
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and self._broker_alive():
                time.sleep(0.05)

    def _command(self, payload: dict) -> None:
        self.ensure_broker()
        payload = {**payload, "token": self._token}
        name = f"{time.time_ns():020d}-{uuid.uuid4().hex}.json"
        atomic_write(self.root / "inbox" / name, _json_dump(payload))

    # -- bridge API --------------------------------------------------------
    def capabilities(self, adapter: str) -> AdapterCapabilities:
        return self.transport_factory(adapter).capabilities()

    def list_models(self, adapter: str) -> list[ModelChoice]:
        return self.transport_factory(adapter).list_models()

    def start(self, *, attempt_id: str, adapter: str, purpose: str,
              cwd: Path, model: str, reasoning: str | None = None,
              session_id: str | None = None,
              retained_context: list[str] | None = None) -> ConversationView:
        capabilities = self.transport_factory(adapter).capabilities()
        if not capabilities.supported:
            raise CapabilityError(capabilities.detail or "unsupported adapter")
        _safe_id(attempt_id)
        self.ensure_broker()
        conversation_id = f"conv-{uuid.uuid4().hex}"
        resumed = bool(session_id)
        now = timestamp()
        record = {
            "version": BROKER_VERSION,
            "id": conversation_id,
            "attempt_id": attempt_id,
            "purpose": purpose,
            "adapter": adapter,
            "adapter_session_id": session_id,
            "state": "ready",
            "resumed": resumed,
            "model": model,
            "reasoning": reasoning,
            "cwd": str(Path(cwd).resolve()),
            "created_at": now,
            "updated_at": now,
            "sequence": 0,
            "exchanges": [],
            "pending_messages": [],
            "parked_messages": [],
            "retained_context": list(retained_context or []),
            "last_error": None,
        }
        broker = ConversationBroker(self.root)
        broker.save(record)
        broker.append_event(conversation_id, "activity", "conversation ready",
                            status="ready")
        return ConversationView(conversation_id, attempt_id, adapter, session_id,
                                "ready", resumed)

    def attach(self, conversation_id: str) -> ConversationView:
        record = ConversationBroker(self.root).load(conversation_id)
        return ConversationView(record["id"], record["attempt_id"], record["adapter"],
                                record.get("adapter_session_id"), record["state"],
                                bool(record.get("resumed")))

    def send(self, conversation_id: str, message_id: str, text: str, *,
             model: str | None = None, reasoning: str | None = None) -> SendReceipt:
        record = ConversationBroker(self.root).load(conversation_id)
        if record["state"] in TERMINAL_STATES:
            raise ConversationBusy("Conversation is no longer active")
        busy = record["state"] in {"busy", "exiting"} or any(
            (self.root / "inbox").glob("*.json"))
        self._command({
            "op": "send", "conversation_id": conversation_id,
            "message_id": message_id, "text": text,
            "model": model or record["model"], "reasoning": reasoning,
        })
        sequence = int(record.get("sequence", 0))
        return SendReceipt(conversation_id, message_id, "busy" if busy else "accepted",
                           sequence)

    def cancel(self, conversation_id: str) -> None:
        ConversationBroker(self.root).load(conversation_id)
        self._command({"op": "cancel", "conversation_id": conversation_id})

    def request_exit(self, conversation_id: str) -> ExitReceipt:
        record = ConversationBroker(self.root).load(conversation_id)
        if record["state"] in TERMINAL_STATES:
            return ExitReceipt(conversation_id, "complete", "already ended")
        self._command({"op": "exit", "conversation_id": conversation_id})
        return ExitReceipt(conversation_id, "acknowledged", "exit requested")

    def history(self, conversation_id: str) -> list[dict]:
        record = ConversationBroker(self.root).load(conversation_id)
        return list(record.get("exchanges", []))[-RETAINED_EXCHANGES:]

    def events_since(self, conversation_id: str, after_sequence: int = 0) -> list[TurnEvent]:
        path = ConversationBroker(self.root).events_path(conversation_id)
        if not path.is_file():
            return []
        events = []
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue  # A partial line is discarded; replay resumes by cursor.
                if int(value.get("sequence", 0)) > after_sequence:
                    events.append(TurnEvent(**value))
        return events

    def subscribe(self, conversation_id: str, after_sequence: int = 0,
                  timeout: float = 0.0) -> Iterator[TurnEvent]:
        """Yield retained and live events; no mutation and no agent launch."""
        deadline = time.monotonic() + timeout if timeout else None
        cursor = after_sequence
        while True:
            events = self.events_since(conversation_id, cursor)
            for event in events:
                cursor = event.sequence
                yield event
            if deadline is not None and time.monotonic() >= deadline:
                return
            if deadline is None and not events:
                time.sleep(0.05)


ConversationBridge = BrokerClient


def _broker_main(root: Path) -> int:
    broker = ConversationBroker(root)
    try:
        broker.serve_forever()
    except KeyboardInterrupt:
        broker.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="orch-conversations")
    sub = parser.add_subparsers(dest="command", required=True)
    broker = sub.add_parser("_broker")
    broker.add_argument("--root", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "_broker":
        return _broker_main(args.root)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
