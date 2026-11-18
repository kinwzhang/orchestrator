"""Protocol-exact fake orch gateway CLI for version-1 golden fixtures.

Invoked as::

    python fake_cli.py --data-dir DIR --scenario CASE_ID gateway request --input -

The argv prefix stops before the literal ``gateway`` subcommand, exactly like the
production launcher. Requests are read from stdin, responses are one JSON line on
stdout, diagnostics go to stderr, and no model/provider process is started.
"""
from __future__ import annotations

import hashlib
import json
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[4] / "src"))

from orch.contracts import (
    MUTATING_OPERATIONS,
    ContractError,
    GatewayError,
    GatewayResponse,
    parse_gateway_request,
)

MAX_REQUEST = 1024 * 1024
ZERO_REQUEST = "00000000-0000-0000-0000-000000000000"
SCOPE_TOKEN = {
    "development.create": "registry",
    "settings.get": "config",
    "settings.models.set": "config",
    "settings.archive.set": "config",
}


def fail(message: str) -> None:
    print(message, file=sys.stderr)


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")


def canonical_hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def run_counter(token: object) -> tuple[str, int] | None:
    """Split an existing run-authority token into its run identity and counter."""
    if not isinstance(token, str):
        return None
    parts = token.rsplit(":", 2)
    if len(parts) != 3 or parts[0] != "run" or not parts[1] or not parts[2].isdigit():
        return None
    return parts[1], int(parts[2])


def typed_error(category: str, code: str, message: str, request_id: str) -> GatewayError:
    return GatewayError(category=category, code=code, message=message,
                        retryable=category in {"conflict", "approval_required",
                                               "infrastructure", "interrupted"},
                        details={})


def response(request_id: str, operation: str, *, run_id: str | None,
             revision: str | None, result: dict | None = None,
             error: GatewayError | None = None, replayed: bool = False) -> dict:
    value = GatewayResponse(
        version=1, request_id=request_id, operation=operation, run_id=run_id,
        revision=revision, replayed=replayed, result=result, error=error,
    )
    value.validate_result()
    return value.model_dump(mode="json")


def emit(payload: dict, status: int) -> int:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return status


def parse_argv(argv: list[str]) -> tuple[Path, str, str]:
    data_dir = None
    scenario = None
    rest: list[str] = []
    index = 0
    while index < len(argv):
        item = argv[index]
        if item == "--data-dir" and index + 1 < len(argv):
            data_dir = Path(argv[index + 1])
            index += 2
        elif item == "--scenario" and index + 1 < len(argv):
            scenario = argv[index + 1]
            index += 2
        elif item == "gateway":
            rest = argv[index + 1:]
            break
        else:
            raise SystemExit(f"unexpected argument: {item}")
    if data_dir is None or scenario is None:
        raise SystemExit("--data-dir and --scenario are required")
    if len(rest) != 3 or rest[0] not in {"request", "events"} or rest[1] != "--input" \
            or rest[2] != "-":
        raise SystemExit("gateway request|events --input -")
    return data_dir, scenario, rest[0]


def read_request_line() -> str:
    raw = sys.stdin.buffer.read(MAX_REQUEST + 1)
    if len(raw) > MAX_REQUEST:
        raise ContractError("gateway request exceeds 1 MiB")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ContractError("gateway request is not valid UTF-8") from exc


def main(argv: list[str]) -> int:
    data_dir, scenario, mode = parse_argv(argv)
    cases = load_json(HERE / "cases.json")
    streams = load_json(HERE / "streams.json")
    log_path = data_dir / "requests.ndjson"
    state_path = data_dir / "fake_state.json"
    data_dir.mkdir(parents=True, exist_ok=True)

    text = read_request_line()
    if mode == "request":
        try:
            request = parse_gateway_request(text)
        except ContractError as exc:
            request_id = ZERO_REQUEST
            try:
                candidate = json.loads(text)
                if isinstance(candidate, dict) and isinstance(candidate.get("request_id"), str):
                    uuid.UUID(candidate["request_id"])
                    request_id = candidate["request_id"]
            except (ValueError, TypeError, KeyError):
                request_id = ZERO_REQUEST
            error = typed_error("validation", "invalid_request", str(exc), request_id)
            operation = "unknown"
            try:
                operation = json.loads(text).get("operation", "unknown")
            except (ValueError, TypeError, KeyError):
                operation = "unknown"
            return emit(response(request_id, str(operation), run_id=None, revision=None,
                                 error=error), 2)

        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(request.model_dump(mode="json"),
                                    ensure_ascii=False) + "\n")

        if scenario not in cases:
            error = typed_error("validation", "invalid_request",
                                "unknown fake scenario", request.request_id)
            return emit(response(request.request_id, request.operation,
                                 run_id=request.run_id, revision=None, error=error), 2)

        state = (load_json(state_path) if state_path.exists()
                 else {"run": "run:run-1:7", "registry": "registry:3",
                       "config": "config:" + "c" * 64, "receipts": {}})
        payload = request.model_dump(mode="json")
        digest = canonical_hash(payload)
        receipts = state.setdefault("receipts", {})
        existing = receipts.get(request.request_id)
        if existing is not None:
            if existing["hash"] != digest:
                error = typed_error("conflict", "idempotency_conflict",
                                    "request identity reused with different content",
                                    request.request_id)
                return emit(response(request.request_id, request.operation,
                                     run_id=request.run_id, revision=None, error=error), 3)
            replay = json.loads(json.dumps(existing["response"]))
            replay["replayed"] = True
            return emit(replay, 0)

        golden = cases[scenario]
        # A caller cannot borrow a golden success with a stale authority token.
        if request.operation in {"development.create"}:
            token = state["registry"]
        elif request.operation.startswith("settings."):
            token = state["config"]
        elif request.operation in {
                "status.get", "workflow.action", "conversation.start",
                "conversation.finish_planning", "conversation.exit", "chat.send",
                "answers.save", "answers.notify", "feedback.save", "feedback.submit",
                "files.save", "audit.decide",
                "integration.verify", "integration.review", "integration.decide",
                "archive.create", "cleanup.preview", "cleanup.confirm"}:
            token = state["run"]
        else:
            token = None
        if token is not None and request.expected_revision not in {None, token}:
            error = typed_error("conflict", "stale_revision",
                                "expected revision is stale", request.request_id)
            return emit(response(request.request_id, request.operation,
                                 run_id=request.run_id, revision=token, error=error), 3)

        result = json.loads(json.dumps(golden["response"]))
        result["request_id"] = request.request_id
        result["run_id"] = request.run_id
        if result.get("error") is None:
            reported = run_counter(result.get("revision"))
            current = run_counter(state.get("run"))
            if (request.operation in MUTATING_OPERATIONS
                    and reported is not None and current is not None
                    and reported[0] == current[0] and reported[1] >= current[1]):
                # A successful run mutation adopts the reported authority, and an
                # older reported token never rolls the fixture's state back.
                state["run"] = result["revision"]
            receipts[request.request_id] = {"hash": digest, "response": result}
            write_json(state_path, state)
            return emit(result, 0)
        return emit(result, int(golden["exit_status"]))

    # events mode
    if scenario not in streams:
        # Subscribe is a normal request/error response, never a partial stream.
        try:
            request = parse_gateway_request(text)
        except ContractError:
            request = None
        request_id = request.request_id if request else ZERO_REQUEST
        error = typed_error("validation", "invalid_request",
                            "unknown fake stream scenario", request_id)
        return emit(response(request_id, "events.subscribe", run_id=None,
                             revision=None, error=error), 2)
    frames = streams[scenario]["frames"]
    for frame in frames:
        sys.stdout.write(json.dumps(frame, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except BrokenPipeError:
        raise SystemExit(7) from None
