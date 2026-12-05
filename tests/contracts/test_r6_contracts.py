"""Round-six shared human-test feedback contracts (W01-owned).

These tests freeze the additive feedback context, status projection, read, save
and submit contracts, the conversation purpose binding and the shared golden
examples. Authoritative gate resolution, durable persistence and broker delivery
belong to the workflow workstream; connector geometry and the feedback editor
belong to the interface workstream.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from orch.contracts import (
    GATEWAY_OPERATIONS,
    MUTATING_OPERATIONS,
    NULL_REVISION_OPERATIONS,
    RUN_BOUND_OPERATIONS,
    ContractError,
    FeedbackContext,
    GatewayFeedbackGet,
    GatewayFeedbackObservation,
    GatewayFeedbackSave,
    GatewayFeedbackSubmit,
    GatewayRequest,
    GatewayResponse,
    GatewayStatus,
    gateway_exit_status,
    gateway_result_model,
    parse_gateway_request,
)

SHA = "a" * 64
ZERO = "0" * 64
CANDIDATE = "e" * 40
FEEDBACK_CASES = (
    "feedback_get_success",
    "feedback_get_empty",
    "feedback_save_first_version",
    "feedback_save_correction",
    "feedback_submit_success",
    "feedback_submit_conversation_unavailable",
    "feedback_stale_context",
    "feedback_context_unavailable",
    "feedback_save_stale_document",
    "feedback_submit_input_busy",
)
STATUS_CASES = (
    "status_get_feedback_current",
    "status_get_feedback_absent_answer",
    "status_get_feedback_unavailable",
    "status_get_legacy",
)


def context(**overrides) -> dict:
    value = {"node_id": "node-notify", "visit_id": "visit-notify-6",
             "candidate_sha": CANDIDATE, "cycle": 6}
    value.update(overrides)
    return value


def _plain(value):
    from collections.abc import Mapping
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    return value


def status_of(cases, case_id: str) -> GatewayStatus:
    return GatewayStatus.model_validate(cases[case_id]["response"]["result"])


def test_feedback_context_accepts_only_the_exact_identity():
    parsed = FeedbackContext.model_validate(context())
    assert parsed.cycle == 6
    assert parsed.candidate_sha == CANDIDATE
    for bad in (context(node_id=""), context(node_id="   "), context(visit_id=""),
                context(visit_id="  "), context(candidate_sha="E" * 40),
                context(candidate_sha="e" * 39), context(candidate_sha="e" * 41),
                context(cycle=0), context(cycle=-1)):
        with pytest.raises(ValidationError):
            FeedbackContext.model_validate(bad)
    with pytest.raises(ValidationError):
        FeedbackContext.model_validate(dict(context(), extra=True))
    with pytest.raises(ValidationError):
        FeedbackContext.model_validate({key: value for key, value in context().items()
                                        if key != "cycle"})


def test_feedback_context_never_treats_a_missing_gate_as_identity():
    with pytest.raises(ValidationError):
        FeedbackContext.model_validate(context(node_id=None))
    with pytest.raises(ValidationError):
        FeedbackContext.model_validate(context(candidate_sha=None))


def test_every_feedback_golden_is_a_protocol_valid_case(gateway_v1_cases):
    for case_id in FEEDBACK_CASES:
        case = gateway_v1_cases[case_id]
        request = GatewayRequest.model_validate(case["request"])
        response = GatewayResponse.model_validate(case["response"])
        response.validate_result()
        assert response.request_id == request.request_id, case_id
        assert gateway_exit_status(response.error) == case["exit_status"], case_id


def test_feedback_operations_are_registered_with_the_right_revision_rules():
    for operation in ("feedback.get", "feedback.save", "feedback.submit"):
        assert operation in GATEWAY_OPERATIONS
        assert operation in RUN_BOUND_OPERATIONS
        assert operation not in NULL_REVISION_OPERATIONS
    assert "feedback.get" not in MUTATING_OPERATIONS
    assert "feedback.save" in MUTATING_OPERATIONS
    assert "feedback.submit" in MUTATING_OPERATIONS
    assert gateway_result_model("feedback.get") is GatewayFeedbackGet
    assert gateway_result_model("feedback.save") is GatewayFeedbackSave
    assert gateway_result_model("feedback.submit") is GatewayFeedbackSubmit


def test_feedback_requests_require_the_run_and_their_revision(gateway_v1_cases):
    for case_id in FEEDBACK_CASES:
        request = _plain(gateway_v1_cases[case_id]["request"])
        assert request["run_id"] == "run-1", case_id
        operation = request["operation"]
        if operation == "feedback.get":
            assert request["expected_revision"] is None, case_id
        else:
            assert request["expected_revision"], case_id
    success = _plain(gateway_v1_cases["feedback_get_success"]["request"])
    with pytest.raises(ContractError):
        parse_gateway_request(json.dumps(dict(success, run_id=None)))
    with pytest.raises(ContractError):
        parse_gateway_request(json.dumps(dict(success, expected_revision="run:run-1:7")))
    save = _plain(gateway_v1_cases["feedback_save_first_version"]["request"])
    with pytest.raises(ContractError):
        parse_gateway_request(json.dumps(dict(save, expected_revision=None)))


def test_feedback_request_params_are_strict(gateway_v1_cases):
    request = _plain(gateway_v1_cases["feedback_save_first_version"]["request"])
    for params in (
        dict(request["params"], expected_document_sha256="A" * 64),
        dict(request["params"], expected_document_sha256="a" * 63),
        dict(request["params"], prior_answer_version=0),
        dict(request["params"], context=context(cycle=0)),
        dict(request["params"], context=context(candidate_sha="short")),
        {key: value for key, value in request["params"].items() if key != "context"},
        dict(request["params"], extra="field"),
    ):
        with pytest.raises(ContractError, match="invalid gateway request"):
            parse_gateway_request(json.dumps(dict(request, params=params)))

    submit = _plain(gateway_v1_cases["feedback_submit_success"]["request"])
    for params in (
        dict(submit["params"], answer_version=0),
        dict(submit["params"], answer_version=1, conversation_id="   "),
        dict(submit["params"], extra=True),
    ):
        with pytest.raises(ContractError, match="invalid gateway request"):
            parse_gateway_request(json.dumps(dict(submit, params=params)))


def test_first_feedback_save_requires_the_zero_hash_and_no_prior_version(gateway_v1_cases):
    params = gateway_v1_cases["feedback_save_first_version"]["request"]["params"]
    assert params["expected_document_sha256"] == ZERO
    assert params["prior_answer_version"] is None
    assert params["text"] == "first line\n\nsecond line\n"

    correction = gateway_v1_cases["feedback_save_correction"]["request"]["params"]
    assert correction["expected_document_sha256"] == SHA
    assert correction["prior_answer_version"] == 1


def test_status_feedback_projection_is_optional_and_defaults_to_null():
    status = GatewayStatus.model_validate({"run": {
        "id": "run-1", "slug": "demo", "project_root": "/tmp/project",
        "requirement_path": "/tmp/project/req.md", "original_target_ref": "main",
        "baseline_commit": "b" * 40, "phase": "NOTIFY", "stage": "AWAITING_TEST",
        "revision": "run:run-1:1", "planning_ready": True,
        "execution_approved": True, "delivery_accepted": False,
        "finally_finished": False, "blocked_reason": None}})
    assert status.testing_feedback is None
    assert "testing_feedback" not in status.model_dump(exclude_defaults=True)


def test_legacy_status_has_no_feedback_projection(gateway_v1_cases):
    case = gateway_v1_cases["status_get_legacy"]
    assert "testing_feedback" not in case["response"]["result"]
    assert status_of(gateway_v1_cases, "status_get_legacy").testing_feedback is None


def test_explicitly_unavailable_gate_stays_null(gateway_v1_cases):
    case = gateway_v1_cases["status_get_feedback_unavailable"]
    assert "testing_feedback" in case["response"]["result"]
    assert status_of(gateway_v1_cases, "status_get_feedback_unavailable").testing_feedback is None


def test_current_gate_projection_binds_its_context_and_saved_answer(gateway_v1_cases):
    status = status_of(gateway_v1_cases, "status_get_feedback_current")
    projection = status.testing_feedback
    assert projection is not None
    assert projection.context == FeedbackContext.model_validate(context())
    assert projection.document is not None
    assert projection.document.path.endswith("/testing-feedback.md")
    assert projection.answer is not None
    assert projection.answer.question_id == "testing_feedback"
    assert projection.answer.answer_version == 1
    assert projection.answer.delivery["state"] == "saved"
    assert status.current_node_id == "node-1"
    node = next(item for item in status.nodes if item.id == "node-1")
    assert node.state == "complete"


def test_current_gate_projection_can_exist_before_any_saved_answer(gateway_v1_cases):
    projection = status_of(gateway_v1_cases, "status_get_feedback_absent_answer").testing_feedback
    assert projection is not None
    assert projection.document is not None
    assert projection.answer is None


def test_projection_refuses_a_foreign_answer_or_blank_context(gateway_v1_cases):
    observation = gateway_v1_cases["status_get_feedback_current"]["response"]["result"][
        "testing_feedback"]
    answer = _plain(observation["answer"])
    document = _plain(observation["document"])
    with pytest.raises(ValidationError):
        GatewayFeedbackObservation.model_validate(
            {"context": context(), "document": document,
             "answer": dict(answer, question_id="Q004")})
    with pytest.raises(ValidationError):
        GatewayFeedbackObservation.model_validate(
            {"context": context(), "document": None, "answer": answer})
    with pytest.raises(ValidationError):
        GatewayFeedbackObservation.model_validate(
            {"context": context(node_id=""), "document": document, "answer": None})
    with pytest.raises(ValidationError):
        GatewayFeedbackObservation.model_validate(
            {"context": context(), "document": document, "answer": answer,
             "active": True})


def test_feedback_get_reads_the_canonical_document(gateway_v1_cases):
    case = gateway_v1_cases["feedback_get_success"]
    result = GatewayFeedbackGet.model_validate(case["response"]["result"])
    assert result.context.node_id == "node-notify"
    assert result.document is not None
    assert result.document.path.endswith("/testing-feedback.md")
    assert result.text.startswith("# Testing feedback")
    assert result.answer is not None
    assert result.answer.document.path == result.document.path


def test_absent_feedback_document_is_empty_and_creates_nothing(gateway_v1_cases):
    result = GatewayFeedbackGet.model_validate(
        gateway_v1_cases["feedback_get_empty"]["response"]["result"])
    assert result.document is None
    assert result.text == ""
    assert result.answer is None
    with pytest.raises(ValidationError):
        GatewayFeedbackGet.model_validate(
            {"context": context(), "document": None, "text": "stale text",
             "answer": None})


def test_feedback_save_returns_a_saved_version_and_never_a_turn(gateway_v1_cases):
    result = GatewayFeedbackSave.model_validate(
        gateway_v1_cases["feedback_save_first_version"]["response"]["result"])
    assert result.answer.question_id == "testing_feedback"
    assert result.answer.delivery["state"] == "saved"
    assert result.answer.delivery["conversation_id"] is None
    assert result.answer.answer_version == 1
    assert result.answer.raw_response == "first line\n\nsecond line\n"
    with pytest.raises(ValidationError):
        GatewayFeedbackSave.model_validate(
            {"context": context(),
             "answer": dict(_plain(gateway_v1_cases["feedback_save_first_version"]
                                   ["response"]["result"]["answer"]),
                            question_id="Q004")})
    submitted = _plain(gateway_v1_cases["feedback_submit_success"]["response"]["result"][
        "answer"])
    with pytest.raises(ValidationError):
        GatewayFeedbackSave.model_validate({"context": context(), "answer": submitted})


def test_correction_keeps_the_visible_text_and_advances_one_version(gateway_v1_cases):
    result = GatewayFeedbackSave.model_validate(
        gateway_v1_cases["feedback_save_correction"]["response"]["result"])
    assert result.answer.answer_version == 2
    assert result.answer.raw_response == "corrected wording\n"
    assert gateway_v1_cases["feedback_save_correction"]["request"]["params"][
        "prior_answer_version"] == 1


def test_feedback_submit_marks_submitted_only_with_an_accepted_conversation(
        gateway_v1_cases):
    accepted = GatewayFeedbackSubmit.model_validate(
        gateway_v1_cases["feedback_submit_success"]["response"]["result"])
    assert accepted.answer.delivery["state"] == "submitted"
    assert accepted.conversation is not None
    assert accepted.conversation.id == "conv-feedback"
    assert accepted.conversation.resumed is False

    unavailable = GatewayFeedbackSubmit.model_validate(
        gateway_v1_cases["feedback_submit_conversation_unavailable"]["response"]["result"])
    assert unavailable.conversation is None
    assert unavailable.answer.delivery["state"] == "saved"
    assert "submitted" not in json.dumps(unavailable.answer.delivery)


def test_feedback_submit_shape_refuses_a_false_claim(gateway_v1_cases):
    result = _plain(gateway_v1_cases["feedback_submit_success"]["response"]["result"])
    with pytest.raises(ValidationError):
        GatewayFeedbackSubmit.model_validate(dict(result, conversation=None))
    saved = _plain(gateway_v1_cases[
        "feedback_submit_conversation_unavailable"]["response"]["result"]["answer"])
    with pytest.raises(ValidationError):
        GatewayFeedbackSubmit.model_validate(
            {"context": context(), "answer": saved, "conversation": result["conversation"]})
    with pytest.raises(ValidationError):
        GatewayFeedbackSubmit.model_validate(
            {"context": context(),
             "answer": dict(saved, delivery={"id": "d1", "state": "consumed",
                                             "conversation_id": None}),
             "conversation": None})


def test_feedback_errors_reuse_existing_categories_and_codes(gateway_v1_cases):
    stale = gateway_v1_cases["feedback_stale_context"]["response"]["error"]
    assert stale["category"] == "conflict"
    assert stale["code"] == "stale_revision"
    assert stale["retryable"] is True
    stale_document = gateway_v1_cases["feedback_save_stale_document"]["response"]["error"]
    assert stale_document["category"] == "conflict"
    assert stale_document["code"] == "stale_document"
    busy = gateway_v1_cases["feedback_submit_input_busy"]["response"]["error"]
    assert busy["category"] == "conflict"
    assert busy["code"] == "input_busy"
    unavailable = gateway_v1_cases["feedback_context_unavailable"]["response"]["error"]
    assert unavailable["category"] == "validation"
    assert unavailable["code"] == "invalid_request"


def test_conversation_start_binds_feedback_purpose_to_its_context(gateway_v1_cases):
    feedback = gateway_v1_cases["conversation_start_feedback_success"]["request"]["params"]
    assert feedback["purpose"] == "testing_feedback"
    assert feedback["feedback_context"] == context()
    planning = gateway_v1_cases["conversation_start_success"]["request"]["params"]
    assert "feedback_context" not in planning

    request = _plain(gateway_v1_cases["conversation_start_feedback_success"]["request"])
    for params in (
        {"purpose": "testing_feedback", "adapter": "opencode", "resume_id": None},
        {"purpose": "testing_feedback", "adapter": "opencode", "resume_id": None,
         "feedback_context": None},
        {"purpose": "planning", "adapter": "opencode", "resume_id": None,
         "feedback_context": context()},
        {"purpose": "testing_feedback", "adapter": "opencode", "resume_id": None,
         "feedback_context": context(cycle=0)},
    ):
        with pytest.raises(ContractError, match="invalid gateway request"):
            parse_gateway_request(json.dumps(dict(request, params=params)))


def test_planning_answer_cases_are_unchanged(gateway_v1_cases):
    saved = gateway_v1_cases["answers_save_success"]["response"]["result"]["answer"]
    assert saved["question_id"] == "Q004"
    notify = gateway_v1_cases["answers_notify_success"]["response"]["result"]["answer"]
    assert notify["question_id"] == "Q004"
    assert gateway_v1_cases["answers_save_success"]["request"]["params"][
        "question_id"] == "Q004"


def test_shared_feedback_fixture_exposes_every_role(gateway_v1_feedback_cases):
    assert set(gateway_v1_feedback_cases) == {
        "current", "absent_answer", "unavailable", "legacy", "get_success",
        "get_empty", "save_first", "save_correction", "submit_accepted",
        "submit_unavailable", "stale_context", "invalid_context",
        "stale_document", "input_busy", "status_external_change",
        "status_legacy", "external_change", "missing_file", "no_history",
        "legacy_get", "save_after_external_change"}
    for role, case in gateway_v1_feedback_cases.items():
        assert case["request"]["run_id"] == "run-1", role


def test_published_schemas_carry_the_feedback_contracts():
    fixtures = Path(__file__).resolve().parent / "fixtures" / "gateway_v1"
    graph = json.loads((fixtures / "graph.schema.json").read_text(encoding="utf-8"))
    assert "testing_feedback" not in graph.get("required", [])
    assert graph["properties"]["testing_feedback"].get("default") is None
    assert graph == GatewayStatus.model_json_schema()
    assert "FeedbackContext" in graph["$defs"]
    definition = graph["$defs"]["FeedbackContext"]
    assert set(definition["properties"]) == {"node_id", "visit_id", "candidate_sha", "cycle"}
    assert set(definition["required"]) == {"node_id", "visit_id", "candidate_sha", "cycle"}

    request = json.loads((fixtures / "request.schema.json").read_text(encoding="utf-8"))
    assert request == GatewayRequest.model_json_schema()
    operations = request["properties"]["operation"]["enum"]
    assert {"feedback.get", "feedback.save", "feedback.submit"} <= set(operations)


def test_every_feedback_status_golden_remains_contract_valid(gateway_v1_cases):
    for case_id in STATUS_CASES:
        case = gateway_v1_cases[case_id]
        response = GatewayResponse.model_validate(case["response"])
        response.validate_result()
        assert response.error is None, case_id


def _run_fake(handle, mode: str, request: dict) -> tuple[int, str]:
    argv = [*handle.argv_prefix, "gateway", mode, "--input", "-"]
    result = subprocess.run(argv, check=False, input=json.dumps(_plain(request)).encode("utf-8"),
                            capture_output=True, timeout=60)
    return result.returncode, result.stdout.decode("utf-8")


def test_fake_transport_serves_feedback_read_save_and_submit(gateway_fake_cli,
                                                             gateway_v1_cases):
    for case_id in ("feedback_get_success", "feedback_get_empty"):
        handle = gateway_fake_cli(case_id)
        status, stdout = _run_fake(handle, "request",
                                   gateway_v1_cases[case_id]["request"])
        assert status == 0, case_id
        response = GatewayResponse.model_validate(json.loads(stdout))
        response.validate_result()
        expected = _plain(gateway_v1_cases[case_id]["response"]["result"])
        assert response.result == expected, case_id

    handle = gateway_fake_cli("feedback_save_first_version")
    request = gateway_v1_cases["feedback_save_first_version"]["request"]
    status, stdout = _run_fake(handle, "request", request)
    assert status == 0
    first = GatewayResponse.model_validate(json.loads(stdout))
    first.validate_result()
    assert first.replayed is False
    status, stdout = _run_fake(handle, "request", request)
    assert status == 0
    replay = GatewayResponse.model_validate(json.loads(stdout))
    assert replay.replayed is True
    assert replay.result == first.result

    changed = _plain(request)
    changed["params"]["text"] = "different wording\n"
    status, stdout = _run_fake(handle, "request", changed)
    assert status == 3
    assert GatewayResponse.model_validate(json.loads(stdout)).error.code == (
        "idempotency_conflict")

    handle = gateway_fake_cli("feedback_submit_success")
    status, stdout = _run_fake(handle, "request",
                               gateway_v1_cases["feedback_submit_success"]["request"])
    assert status == 0
    submitted = GatewayResponse.model_validate(json.loads(stdout))
    submitted.validate_result()
    assert submitted.result["answer"]["delivery"]["state"] == "submitted"


def test_fake_transport_serves_feedback_failures(gateway_fake_cli, gateway_v1_cases):
    for case_id, exit_status, code in (
            ("feedback_stale_context", 3, "stale_revision"),
            ("feedback_context_unavailable", 2, "invalid_request"),
            ("feedback_save_stale_document", 3, "stale_document"),
            ("feedback_submit_input_busy", 3, "input_busy")):
        handle = gateway_fake_cli(case_id)
        status, stdout = _run_fake(handle, "request",
                                   gateway_v1_cases[case_id]["request"])
        assert status == exit_status, case_id
        error = GatewayResponse.model_validate(json.loads(stdout)).error
        assert error is not None and error.code == code, case_id
