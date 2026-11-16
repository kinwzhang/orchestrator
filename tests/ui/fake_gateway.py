"""Multi-operation fake gateway for UI tests, built from W01 golden cases."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parent / "contracts" / "fixtures" / "gateway_v1"

CASE_BY_OPERATION = {
    "operation.receipt": "operation_receipt_success",
    "development.list": "development_list_success",
    "development.create": "development_create_success",
    "status.get": "status_get_success",
    "workflow.action": "workflow_action_success",
    "conversation.start": "conversation_start_success",
    "conversation.attach": "conversation_attach_success",
    "conversation.history": "conversation_history_success",
    "conversation.finish_planning": "conversation_finish_planning_success",
    "conversation.exit": "conversation_exit_success",
    "chat.send": "chat_send_success",
    "answers.save": "answers_save_success",
    "answers.notify": "answers_notify_success",
    "models.catalog": "models_catalog_success",
    "settings.get": "settings_get_success",
    "settings.models.set": "settings_models_set_success",
    "settings.archive.set": "settings_archive_set_success",
    "files.pick": "files_pick_success",
    "files.read": "files_read_success",
    "files.save": "files_save_success",
    "audit.get": "audit_get_success",
    "audit.decide": "audit_decide_success",
    "integration.verify": "integration_verify_success",
    "integration.review": "integration_review_success",
    "integration.decide": "integration_decide_success",
    "archive.create": "archive_create_success",
    "cleanup.preview": "cleanup_preview_success",
    "cleanup.confirm": "cleanup_confirm_success",
}


def main(argv: list[str]) -> int:
    if len(argv) != 4 or argv[0] != "gateway" or argv[2] != "--input" or argv[3] != "-":
        return 2
    mode = argv[1]
    raw = sys.stdin.read()
    try:
        request = json.loads(raw)
    except json.JSONDecodeError:
        return 2
    data_dir = Path(os.environ.get("ORCH_FAKE_DATA_DIR", HERE))
    data_dir.mkdir(parents=True, exist_ok=True)
    with (data_dir / "requests.ndjson").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(request, ensure_ascii=False) + "\n")
    if mode == "events":
        streams = json.loads((FIXTURES / "streams.json").read_text(encoding="utf-8"))
        frames = streams["journal_open_event_heartbeat_end"]["frames"]
        output = []
        for frame in frames:
            value = dict(frame)
            value["request_id"] = request.get("request_id", value["request_id"])
            output.append(value)
        for frame in output:
            sys.stdout.write(json.dumps(frame, ensure_ascii=False) + "\n")
        return 0
    operation = request.get("operation")
    fail = os.environ.get("ORCH_FAKE_FAIL_OPERATION")
    cases = json.loads((FIXTURES / "cases.json").read_text(encoding="utf-8"))
    if fail and fail == operation:
        golden = cases["error_capability_unavailable"]
    else:
        case_id = CASE_BY_OPERATION.get(operation)
        if case_id is None:
            golden = cases["error_invalid_request"]
        else:
            golden = cases[case_id]
    response = json.loads(json.dumps(golden["response"]))
    response["request_id"] = request.get("request_id", response["request_id"])
    response["run_id"] = request.get("run_id")
    response["operation"] = operation
    if operation == "development.list":
        response["revision"] = "registry:3"
    if operation == "models.catalog" and response.get("result"):
        response["result"]["adapter"] = request["params"]["adapter"]
    if operation == "files.pick" and response.get("result") and not response["result"]["cancelled"]:
        kind = request["params"].get("kind")
        response["result"]["path"] = {
            "project_directory": "/tmp/project",
            "requirement_markdown": "/tmp/project/req.md",
            "archive_directory": "/tmp/archives",
        }.get(kind, "/tmp/project")
    if operation == "settings.get" and response.get("result"):
        response["result"]["scope"] = request["params"].get("scope", "global")
    sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
    return int(golden.get("exit_status", 0))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
