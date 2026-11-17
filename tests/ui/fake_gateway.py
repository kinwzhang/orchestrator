"""Multi-operation fake gateway for UI tests, built from W01 golden cases."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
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
    "node.output.read": "node_output_read_success",
    "audit.get": "audit_get_success",
    "audit.decide": "audit_decide_success",
    "integration.verify": "integration_verify_success",
    "integration.review": "integration_review_success",
    "integration.decide": "integration_decide_success",
    "archive.create": "archive_create_success",
    "cleanup.preview": "cleanup_preview_success",
    "cleanup.confirm": "cleanup_confirm_success",
}


def _write_request(data_dir: Path, request: dict) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    with (data_dir / "requests.ndjson").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(request, ensure_ascii=False) + "\n")


def _read_settings(data_dir: Path) -> dict:
    path = data_dir / "settings.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def _write_settings(data_dir: Path, value: dict) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "settings.json").write_text(
        json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


def _status_response(cases: dict, operation: str, data_dir: Path, request: dict) -> dict:
    role = os.environ.get("ORCH_FAKE_STATUS_CASE") or "success"
    by_run = json.loads(os.environ.get("ORCH_FAKE_STATUS_BY_RUN") or "{}")
    run_id = request.get("run_id")
    if run_id in by_run:
        role = by_run[run_id]
    case_id = role if role.startswith("status_get_") else f"status_get_{role}"
    case = cases.get(case_id)
    if case is None:
        case = cases["status_get_success"]
    golden = json.loads(json.dumps(case))
    status_file = os.environ.get("ORCH_FAKE_STATUS_FILE")
    if status_file:
        golden["response"]["result"] = json.loads(
            Path(status_file).read_text(encoding="utf-8"))
    plan_paths = json.loads(os.environ.get("ORCH_FAKE_PLAN_PATH_BY_RUN") or "{}")
    result = golden["response"]["result"]
    if run_id:
        result["run"]["id"] = run_id
    plan_document = result.get("plan_document")
    if run_id in plan_paths and isinstance(plan_document, dict):
        plan_document["document"]["path"] = plan_paths[run_id]
    watch_file = os.environ.get("ORCH_FAKE_WATCH_TEXT_FILE")
    if watch_file:
        result["watch_text"] = Path(watch_file).read_text(encoding="utf-8")
    if os.environ.get("ORCH_FAKE_WATCH_MUTATE_ON_REFRESH"):
        counter = data_dir / "status-observations"
        observations = int(counter.read_text(encoding="utf-8")) if counter.is_file() else 0
        observations += 1
        counter.write_text(str(observations), encoding="utf-8")
        snapshot = result.get("watch_snapshot")
        if snapshot and observations > 1:
            for row in snapshot.get("rows", []):
                cells = row.get("cells") or []
                if cells:
                    cells[-1] = f"{cells[-1]}\nrefresh observation {observations}"
    return golden


def _file_read_response(cases: dict, request: dict) -> dict:
    params = request.get("params") or {}
    kind = params.get("kind")
    case_id = "files_read_plan_success" if kind == "plan" else "files_read_success"
    golden = json.loads(json.dumps(cases[case_id]))
    result = golden["response"].get("result")
    if result:
        result["document"]["path"] = params.get("path", result["document"]["path"])
        if kind == "plan":
            result["text"] = os.environ.get("ORCH_FAKE_PLAN_TEXT", "# Plan\n")
        else:
            result["text"] = os.environ.get("ORCH_FAKE_FILE_TEXT", result["text"])
    return golden


def _file_save_response(cases: dict, request: dict) -> dict:
    if os.environ.get("ORCH_FAKE_SAVE_STALE"):
        return json.loads(json.dumps(cases["error_stale_document"]))
    golden = json.loads(json.dumps(cases["files_save_success"]))
    params = request.get("params") or {}
    text = str(params.get("text", ""))
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    result = golden["response"]["result"]
    result["document"] = {"path": params.get("path"), "sha256": digest}
    for update in result.get("answer_updates", []):
        update["document"] = {"path": params.get("path"), "sha256": digest}
    return golden


def _node_output_response(cases: dict, request: dict) -> dict:
    role = os.environ.get("ORCH_FAKE_OUTPUT_CASE") or "success"
    case_id = role if role.startswith("node_output_read_") else f"node_output_read_{role}"
    delay = int(os.environ.get("ORCH_FAKE_OUTPUT_DELAY_MS") or "0")
    if delay > 0:
        time.sleep(delay / 1000)
    golden = json.loads(json.dumps(cases.get(case_id, cases["node_output_read_success"])))
    params = request.get("params") or {}
    document = params.get("document") or {}
    result = golden["response"].get("result")
    if result:
        result["document"] = {
            "path": document.get("path"),
            "sha256": document.get("sha256"),
        }
        template = os.environ.get(
            "ORCH_FAKE_OUTPUT_TEXT",
            "# Recorded output\n\nDocument: {path}\nNode: {node_id}\n")
        result["text"] = template.format(
            path=document.get("path"), node_id=params.get("node_id"))
    return golden


def _echo_development_create(golden: dict, request: dict) -> None:
    params = request.get("params") or {}
    run = golden["response"]["result"]["run"]
    run["slug"] = params.get("slug", run["slug"])
    run["project_root"] = params.get("project_root", run["project_root"])
    run["requirement_path"] = params.get("requirement_path", run["requirement_path"])
    run["id"] = os.environ.get("ORCH_FAKE_CREATED_RUN_ID", "run-new")
    golden["response"]["result"]["run"] = run


def _development_list(golden: dict, data_dir: Path) -> None:
    developments = golden["response"]["result"]["developments"]
    extra = os.environ.get("ORCH_FAKE_EXTRA_SLUGS", "")
    for index, slug in enumerate(item.strip() for item in extra.split(",") if item.strip()):
        clone = json.loads(json.dumps(developments[0]))
        clone["id"] = f"run-extra-{index + 1}"
        clone["slug"] = slug
        developments.append(clone)
    golden["response"]["revision"] = "registry:3"
    _write_settings(data_dir, _read_settings(data_dir))  # ensure the directory exists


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
    _write_request(data_dir, request)
    operation = request.get("operation")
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
    cases = json.loads((FIXTURES / "cases.json").read_text(encoding="utf-8"))
    fail = os.environ.get("ORCH_FAKE_FAIL_OPERATION")
    fail_once = os.environ.get("ORCH_FAKE_FAIL_ONCE")
    marker = data_dir / f"failed-once-{fail_once}" if fail_once else None
    if fail and fail == operation:
        golden = json.loads(json.dumps(cases["error_capability_unavailable"]))
    elif fail_once and fail_once == operation and marker is not None and not marker.exists():
        marker.write_text("failed once", encoding="utf-8")
        golden = json.loads(json.dumps(cases["error_invalid_request"]))
    elif operation == "status.get":
        golden = _status_response(cases, operation, data_dir, request)
    elif operation == "files.read":
        golden = _file_read_response(cases, request)
    elif operation == "files.save":
        golden = _file_save_response(cases, request)
    elif operation == "node.output.read":
        golden = _node_output_response(cases, request)
    else:
        case_id = CASE_BY_OPERATION.get(operation)
        if case_id is None:
            golden = cases["error_invalid_request"]
        else:
            golden = json.loads(json.dumps(cases[case_id]))
    if operation == "development.create" and golden["response"].get("result"):
        _echo_development_create(golden, request)
    response = json.loads(json.dumps(golden["response"]))
    response["request_id"] = request.get("request_id", response["request_id"])
    response["run_id"] = request.get("run_id")
    response["operation"] = operation
    if operation == "development.list":
        _development_list(golden, data_dir)
        response = json.loads(json.dumps(golden["response"]))
        response["request_id"] = request.get("request_id", response["request_id"])
        response["run_id"] = request.get("run_id")
        response["operation"] = operation
    if operation == "models.catalog" and response.get("result"):
        response["result"]["adapter"] = request["params"]["adapter"]
    if operation == "files.pick" and response.get("result") and not response["result"]["cancelled"]:
        kind = request["params"].get("kind")
        response["result"]["path"] = {
            "project_directory": os.environ.get(
                "ORCH_FAKE_PROJECT_PATH", "/tmp/project"),
            "requirement_markdown": os.environ.get(
                "ORCH_FAKE_REQUIREMENT_PATH",
                "/home/example/project/feature_requirement/20261026_redis_live_session_chart.md"),
            "archive_directory": os.environ.get(
                "ORCH_FAKE_ARCHIVE_PATH", "/tmp/archive-selected"),
        }.get(kind, "/tmp/project")
    if operation == "settings.get" and response.get("result"):
        result = response["result"]
        scope = request["params"].get("scope", "global")
        result["scope"] = scope
        result["target_project"] = request["params"].get("target_project")
        stored = _read_settings(data_dir)
        if "archive_destination" in stored:
            result["archive_destination"] = stored["archive_destination"]
    if operation == "settings.archive.set" and response.get("result"):
        result = response["result"]
        result["scope"] = request["params"].get("scope", "global")
        result["target_project"] = request["params"].get("target_project")
        destination = request["params"].get("archive_destination")
        result["archive_destination"] = destination
        stored = _read_settings(data_dir)
        stored["archive_destination"] = destination
        _write_settings(data_dir, stored)
    sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
    return int(golden.get("exit_status", 0))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
