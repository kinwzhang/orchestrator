#!/usr/bin/env python3
"""Stub Codex/OpenCode structured CLI used only by tests; no model calls."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path


def capture(argv: list[str], stdin_text: str = "") -> None:
    target = os.environ.get("STUB_LOG")
    if not target:
        return
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"argv": argv, "stdin": stdin_text}) + "\n")


def emit(value: dict) -> None:
    sys.stdout.write(json.dumps(value, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def app_server() -> int:
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        method = request.get("method")
        if method == "initialize":
            sys.stdout.write(json.dumps({
                "jsonrpc": "2.0", "id": request.get("id"),
                "result": {"userAgent": "stub-app-server/1.0"}}) + "\n")
            sys.stdout.flush()
        elif method == "model/list":
            sys.stdout.write(json.dumps({
                "jsonrpc": "2.0", "id": request.get("id"),
                "result": {"data": [
                    {"id": "alpha", "model": "alpha", "displayName": "Alpha",
                     "hidden": False,
                     "supportedReasoningEfforts": [
                         {"reasoningEffort": "low"}, {"reasoningEffort": "high"}]},
                    {"id": "beta", "model": "beta", "displayName": "Beta",
                     "hidden": False, "supportedReasoningEfforts": []},
                    {"id": "hidden-model", "model": "hidden-model",
                     "displayName": "Hidden", "hidden": True,
                     "supportedReasoningEfforts": []},
                ]}}) + "\n")
            sys.stdout.flush()
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        return 2
    mode = os.environ.get("STUB_TURN_MODE", "ok")
    if argv == ["--version"]:
        print("stub-agent 9.9.9")
        return 0
    if argv == ["app-server", "--help"]:
        print("app-server commands: model/list generate-json-schema daemon")
        return 0
    if argv == ["app-server"]:
        capture(argv)
        return app_server()
    if argv in (["exec", "--help"], ["exec", "resume", "--help"]):
        print("--json --model --sandbox --output-last-message resume")
        return 0
    if argv == ["run", "--help"]:
        print("--format --model --session --auto --standalone")
        return 0
    if argv == ["--help"]:
        print("subcommands: models acp api serve run session")
        return 0
    if argv == ["models"]:
        print("stub-provider/alpha")
        print("stub-provider/beta")
        return 0
    if argv[0] == "exec":
        time.sleep(float(os.environ.get("STUB_SLEEP", "0")))
        resumed = "resume" in argv
        stdin_text = sys.stdin.read()
        capture(argv, stdin_text)
        if mode == "resume_unsupported" and resumed:
            print("unknown session: cannot resume", file=sys.stderr)
            return 4
        if mode == "fail":
            print("adapter exploded with sk-abcdefghijklmnop", file=sys.stderr)
            return 3
        emit({"type": "thread.started", "thread_id": "session-abc" if not resumed else argv[2]})
        emit({"type": "item.completed", "item": {
            "type": "reasoning", "text": "HIDDEN-REASONING-MARKER"}})
        emit({"type": "item.started", "item": {"type": "command_execution"}})
        reply = os.environ.get("STUB_REPLY", f"reply to {stdin_text.strip()}")
        emit({"type": "item.completed", "item": {
            "type": "agent_message", "text": reply}})
        emit({"type": "turn.completed"})
        return 0
    if argv[0] == "run":
        time.sleep(float(os.environ.get("STUB_SLEEP", "0")))
        session = None
        if "--session" in argv:
            session = argv[argv.index("--session") + 1]
        text = argv[-1]
        capture(argv, "")
        if mode == "resume_unsupported" and session:
            print("session not found", file=sys.stderr)
            return 4
        if mode == "fail":
            print("adapter exploded with sk-abcdefghijklmnop", file=sys.stderr)
            return 3
        emit({"sessionID": session or "session-open-1"})
        emit({"part": {"type": "reasoning", "text": "HIDDEN-REASONING-MARKER"}})
        emit({"part": {"type": "tool", "tool": "shell"}})
        emit({"part": {"type": "text",
                       "text": os.environ.get("STUB_REPLY", f"reply to {text}")}})
        emit({"type": "done"})
        return 0
    print(f"unexpected stub argv: {argv}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
