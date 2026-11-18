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


FEEDBACK_DOCUMENT_PATH = "/tmp/orch-gateway/testing-feedback.md"

AUTHORITY_MUTATIONS = {
    "answers.notify", "answers.save", "archive.create", "audit.decide", "chat.send",
    "cleanup.confirm", "conversation.exit", "conversation.finish_planning",
    "conversation.start", "feedback.save", "feedback.submit", "files.save",
    "integration.decide", "integration.review", "integration.verify", "workflow.action",
}
AUTHORITY_READS = {"status.get", "feedback.get"}
# A submission records delivery without advancing durable run state in the
# reproduced cycle-seven table; the other run mutations advance it.
NON_ADVANCING_MUTATIONS = {"feedback.submit"}


def _authority_path(data_dir: Path) -> Path:
    return data_dir / "run-authority.json"


def _read_authority(data_dir: Path) -> dict:
    path = _authority_path(data_dir)
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def _write_authority(data_dir: Path, value: dict) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    _authority_path(data_dir).write_text(json.dumps(value), encoding="utf-8")


def _authority_sequence(data_dir: Path, run_id: str) -> int:
    authority = _read_authority(data_dir)
    if run_id not in authority:
        authority[run_id] = int(os.environ.get("ORCH_FAKE_RUN_AUTHORITY_START") or "7")
        _write_authority(data_dir, authority)
    return int(authority[run_id])


def _authority_token(run_id: str, sequence: int) -> str:
    return f"run:{run_id}:{sequence}"



def _feedback_state_path(data_dir: Path) -> Path:
    return data_dir / "feedback.json"


def _read_feedback_state(data_dir: Path) -> dict | None:
    path = _feedback_state_path(data_dir)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def _write_feedback_state(data_dir: Path, value: dict) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    _feedback_state_path(data_dir).write_text(
        json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _feedback_history(data_dir: Path) -> dict:
    """Durable version history for the fake canonical feedback document.

    The fake mirrors the production recovery contract: an external edit changes
    the canonical bytes without creating a version, the last saved version stays
    addressable, and only matching bytes expose a saved answer.
    """
    state = _read_feedback_state(data_dir)
    if not state:
        return {"context": None, "current_text": "", "current_hash": None,
                "versions": [], "external_base": [], "saves": 0,
                "external_applied": False}
    if "versions" not in state:
        versions = []
        if state.get("hash"):
            versions.append({
                "version": int(state.get("version") or 1),
                "text": state.get("text", ""),
                "hash": state.get("hash"),
                "delivery": state.get("delivery", "saved"),
                "conversation_id": None,
            })
        state = {
            "context": state.get("context"),
            "current_text": state.get("text", ""),
            "current_hash": state.get("hash"),
            "versions": versions,
            "external_base": [],
            "saves": 0,
            "external_applied": False,
        }
    state.setdefault("external_base", [])
    state.setdefault("saves", 0)
    state.setdefault("external_applied", False)
    return state


def _maybe_external_edit(state: dict, data_dir: Path) -> dict:
    text = os.environ.get("ORCH_FAKE_FEEDBACK_EXTERNAL_EDIT")
    if text is None:
        return state
    threshold = int(os.environ.get("ORCH_FAKE_FEEDBACK_EXTERNAL_EDIT_AFTER_SAVE") or "0")
    if state.get("saves", 0) < threshold or state.get("external_applied"):
        return state
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    state["external_base"].append({
        "text": state.get("current_text", ""),
        "hash": state.get("current_hash"),
    })
    state["current_text"] = text
    state["current_hash"] = digest
    state["external_applied"] = True
    _write_feedback_state(data_dir, state)
    return state


def _feedback_answer_from(state: dict, version: dict, cases: dict) -> dict:
    answer = json.loads(json.dumps(cases["feedback_get_success"]["response"]
                                   ["result"]["answer"]))
    answer["answer_version"] = version["version"]
    answer["raw_response"] = version["text"]
    answer["document"] = {"path": FEEDBACK_DOCUMENT_PATH, "sha256": version["hash"]}
    answer["delivery"] = {
        "conversation_id": version.get("conversation_id"),
        "id": answer["delivery"]["id"],
        "state": version.get("delivery", "saved"),
    }
    return answer


def _feedback_case(cases: dict, role: str, prefix: str) -> dict:
    if role:
        case_id = role if role.startswith((prefix, "feedback_")) else f"{prefix}{role}"
        if case_id in cases:
            return json.loads(json.dumps(cases[case_id]))
        return json.loads(json.dumps(cases[f"feedback_{role}"]))
    return None


def _feedback_get_response(cases: dict, request: dict, data_dir: Path) -> dict:
    delay = int(os.environ.get("ORCH_FAKE_FEEDBACK_GET_DELAY_MS") or "0")
    if delay > 0:
        time.sleep(delay / 1000)
    params = request.get("params") or {}
    context = params.get("context")
    role = os.environ.get("ORCH_FAKE_FEEDBACK_GET_CASE")
    chosen = _feedback_case(cases, role, "feedback_get_") if role else None
    if chosen is not None:
        if chosen["response"].get("result"):
            chosen["response"]["result"]["context"] = context
        return chosen
    state = _maybe_external_edit(_feedback_history(data_dir), data_dir)
    if not state["versions"] and state["current_hash"] is None:
        # No durable fake history yet: serve the shared canonical golden so the
        # fixture-supplied gate and document agree.
        golden = json.loads(json.dumps(cases["feedback_get_success"]))
        golden["response"]["result"]["context"] = context
        if os.environ.get("ORCH_FAKE_FEEDBACK_GET_DROP_VERSION"):
            golden["response"]["result"].pop("latest_answer_version", None)
            golden["response"]["result"]["answer"] = None
        return golden
    golden = json.loads(json.dumps(cases["feedback_get_success"]))
    result = golden["response"]["result"]
    result["context"] = context
    result["text"] = state["current_text"]
    result["document"] = (
        {"path": FEEDBACK_DOCUMENT_PATH, "sha256": state["current_hash"]}
        if state["current_hash"] else None)
    versions = state["versions"]
    result["latest_answer_version"] = versions[-1]["version"] if versions else None
    matching = next(
        (version for version in reversed(versions)
         if version["hash"] == state["current_hash"]), None)
    result["answer"] = (
        _feedback_answer_from(state, matching, cases) if matching else None)
    if os.environ.get("ORCH_FAKE_FEEDBACK_GET_DROP_VERSION"):
        result.pop("latest_answer_version", None)
        result["answer"] = None
    return golden


def _feedback_save_response(cases: dict, request: dict, data_dir: Path) -> dict:
    role = os.environ.get("ORCH_FAKE_FEEDBACK_SAVE_CASE")
    if role:
        chosen = _feedback_case(cases, role, "feedback_save_")
        if chosen is not None:
            return chosen
    params = request.get("params") or {}
    text = str(params.get("text", ""))
    prior = params.get("prior_answer_version")
    expected = params.get("expected_document_sha256")
    state = _feedback_history(data_dir)
    versions = state["versions"]
    if not versions and expected and expected != "0" * 64:
        # A fixture-supplied canonical document was not written by this fake;
        # seed the base version the caller observed so versioned recovery can be
        # exercised without inventing a corpus.
        base_version = int(prior) if prior else 1
        versions.append({
            "version": base_version,
            "text": "",
            "hash": expected,
            "delivery": "saved",
            "conversation_id": None,
        })
        state["versions"] = versions
        state["current_text"] = ""
        state["current_hash"] = expected
    latest = versions[-1]["version"] if versions else None
    if expected != state["current_hash"] and not (
            state["current_hash"] is None and expected == "0" * 64):
        return json.loads(json.dumps(cases["error_stale_document"]))
    if prior != latest:
        return json.loads(json.dumps(cases["error_stale_revision"]))
    case_id = "feedback_save_first_version" if prior is None else "feedback_save_correction"
    golden = json.loads(json.dumps(cases[case_id]))
    result = golden["response"]["result"]
    result["context"] = params.get("context")
    version_number = (int(prior) if prior else 0) + 1
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    answer = result["answer"]
    answer["answer_version"] = version_number
    answer["raw_response"] = text
    answer["document"] = {"path": FEEDBACK_DOCUMENT_PATH, "sha256": digest}
    answer["delivery"] = {
        "conversation_id": None,
        "id": answer["delivery"]["id"],
        "state": "saved",
    }
    versions.append({
        "version": version_number,
        "text": text,
        "hash": digest,
        "delivery": "saved",
        "conversation_id": None,
    })
    state["versions"] = versions
    state["context"] = params.get("context")
    state["current_text"] = text
    state["current_hash"] = digest
    state["saves"] = int(state.get("saves", 0)) + 1
    _write_feedback_state(data_dir, state)
    _maybe_external_edit(state, data_dir)
    return golden


def _feedback_submit_response(cases: dict, request: dict, data_dir: Path) -> dict:
    role = os.environ.get("ORCH_FAKE_FEEDBACK_SUBMIT_CASE")
    chosen = _feedback_case(cases, role, "feedback_submit_") if role else None
    if chosen is not None:
        golden = chosen
        if golden["response"].get("result"):
            golden["response"]["result"]["context"] = (
                request.get("params") or {}).get("context")
        return golden
    golden = json.loads(json.dumps(cases["feedback_submit_success"]))
    result = golden["response"]["result"]
    params = request.get("params") or {}
    result["context"] = params.get("context")
    state = _feedback_history(data_dir)
    wanted = int(params.get("answer_version") or 1)
    version = next(
        (item for item in state["versions"] if item["version"] == wanted), None)
    if version is None:
        return json.loads(json.dumps(cases["error_stale_revision"]))
    version["delivery"] = "submitted"
    version["conversation_id"] = result["conversation"]["id"]
    _write_feedback_state(data_dir, state)
    answer = result["answer"]
    answer["answer_version"] = version["version"]
    answer["raw_response"] = version["text"]
    answer["document"] = {"path": FEEDBACK_DOCUMENT_PATH, "sha256": version["hash"]}
    answer["delivery"] = {
        "conversation_id": result["conversation"]["id"],
        "id": answer["delivery"]["id"],
        "state": "submitted",
    }
    return golden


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


def _authority_precheck(cases: dict, request: dict, data_dir: Path) -> dict | None:
    run_id = request.get("run_id")
    operation = request.get("operation")
    if not run_id or operation not in AUTHORITY_MUTATIONS:
        return None
    if os.environ.get("ORCH_FAKE_DROP_RUN_REVISION"):
        return None
    current = _authority_sequence(data_dir, run_id)
    expected = request.get("expected_revision")
    if expected is not None and expected != _authority_token(run_id, current):
        refused = json.loads(json.dumps(cases["error_stale_revision"]))
        refused["response"]["run_id"] = run_id
        return refused
    return None


def _apply_authority(cases: dict, request: dict, golden: dict, data_dir: Path) -> dict:
    """Model durable run authority for the shared gateway cases.

    A read reports the authority of its own coherent observation. A successful
    mutation must carry the current authority; startup and other advancing
    mutations report and persist the post-effect counter. An old or mismatched
    expected revision is refused as stale, so a browser that submits with the
    pre-start token fails exactly like the reported production defect.
    """
    run_id = request.get("run_id")
    operation = request.get("operation")
    if os.environ.get("ORCH_FAKE_DROP_RUN_REVISION"):
        response = golden.get("response") or {}
        if operation == "development.list":
            result = response.get("result") or {}
            for development in result.get("developments") or []:
                if isinstance(development, dict):
                    development.pop("revision", None)
            return golden
        response.pop("revision", None)
        result = response.get("result")
        if isinstance(result, dict) and isinstance(result.get("run"), dict):
            result["run"].pop("revision", None)
        return golden
    if not run_id:
        return golden
    response = golden.get("response") or {}
    if response.get("error"):
        return golden
    if operation in AUTHORITY_READS:
        sequence = _authority_sequence(data_dir, run_id)
        response["revision"] = _authority_token(run_id, sequence)
        result = response.get("result")
        if operation == "status.get" and isinstance(result, dict):
            run = result.get("run")
            if isinstance(run, dict):
                run["revision"] = response["revision"]
        return golden
    if operation not in AUTHORITY_MUTATIONS:
        return golden
    current = _authority_sequence(data_dir, run_id)
    expected = request.get("expected_revision")
    if expected is not None and expected != _authority_token(run_id, current):
        refused = json.loads(json.dumps(cases["error_stale_revision"]))
        refused["response"]["run_id"] = run_id
        return refused
    if operation not in NON_ADVANCING_MUTATIONS:
        current += 1
        authority = _read_authority(data_dir)
        authority[run_id] = current
        _write_authority(data_dir, authority)
    response["revision"] = _authority_token(run_id, current)
    threshold = int(os.environ.get("ORCH_FAKE_COMPETING_WRITE_AFTER_SAVE") or "0")
    if operation == "feedback.save" and threshold > 0:
        marker = data_dir / "competing-authority-applied"
        history = _feedback_history(data_dir)
        if history.get("saves", 0) >= threshold and not marker.exists():
            authority = _read_authority(data_dir)
            authority[run_id] = current + 1
            _write_authority(data_dir, authority)
            marker.write_text("competing writer advanced authority", encoding="utf-8")
    return golden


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
    # An optional deliberately slow observation lets a test prove that a late
    # reply carrying an older snapshot cannot replace newer authority or bytes.
    observed_authority = None
    delay_operation = os.environ.get("ORCH_FAKE_DELAY_OPERATION")
    if delay_operation and delay_operation == operation:
        counter_path = data_dir / f"delay-count-{operation.replace('.', '-')}"
        count = int(counter_path.read_text()) if counter_path.is_file() else 0
        count += 1
        counter_path.write_text(str(count), encoding="utf-8")
        delay_from = int(os.environ.get("ORCH_FAKE_DELAY_FROM") or "0")
        seconds = float(os.environ.get("ORCH_FAKE_DELAY_SECONDS") or "0")
        run_id = request.get("run_id")
        if seconds > 0 and count == delay_from and run_id:
            observed_authority = _authority_token(
                run_id, _authority_sequence(data_dir, run_id))
            time.sleep(seconds)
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
    refused = _authority_precheck(cases, request, data_dir)
    if refused is not None:
        golden = refused
    elif fail and fail == operation:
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
    elif operation == "feedback.get":
        golden = _feedback_get_response(cases, request, data_dir)
    elif operation == "feedback.save":
        golden = _feedback_save_response(cases, request, data_dir)
    elif operation == "feedback.submit":
        golden = _feedback_submit_response(cases, request, data_dir)
    elif operation == "conversation.start" and (
            (request.get("params") or {}).get("purpose") == "testing_feedback"):
        golden = json.loads(json.dumps(cases["conversation_start_feedback_success"]))
    else:
        case_id = CASE_BY_OPERATION.get(operation)
        if case_id is None:
            golden = cases["error_invalid_request"]
        else:
            golden = json.loads(json.dumps(cases[case_id]))
    if operation == "development.create" and golden["response"].get("result"):
        _echo_development_create(golden, request)
    golden = _apply_authority(cases, request, golden, data_dir)
    response = json.loads(json.dumps(golden["response"]))
    response["request_id"] = request.get("request_id", response["request_id"])
    response["run_id"] = request.get("run_id")
    response["operation"] = operation
    if observed_authority is not None and operation in AUTHORITY_READS:
        # The delayed observation reports the authority it saw before sleeping,
        # exactly like a late reply produced from an older coherent read.
        response["revision"] = observed_authority
        if operation == "status.get" and isinstance(response.get("result"), dict):
            run = response["result"].get("run")
            if isinstance(run, dict):
                run["revision"] = observed_authority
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
