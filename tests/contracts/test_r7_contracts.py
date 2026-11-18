"""Round-seven feedback recovery observation contracts (W01-owned).

These tests freeze the optional ``latest_answer_version`` recovery metadata on
the feedback read and status projection, the strict matching-answer rule, the
raw externally changed, missing-file, no-history and legacy examples, and the
shared fixtures consumers must reuse. Durable version storage, the production
gateway handlers, synchronization UI and broker delivery belong to the other
workstreams and are not implemented here.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from orch.contracts import (
    ContractError,
    GatewayFeedbackGet,
    GatewayFeedbackObservation,
    GatewayFeedbackSave,
    GatewayRequest,
    GatewayResponse,
    GatewayStatus,
    parse_gateway_request,
)

SHA = "a" * 64
EXTERNAL_SHA = "d" * 64
CANDIDATE = "e" * 40
NEW_RECOVERY_CASES = (
    "status_get_feedback_external_change",
    "status_get_feedback_legacy",
    "feedback_get_external_change",
    "feedback_get_missing_file",
    "feedback_get_no_history",
    "feedback_get_legacy",
    "feedback_save_after_external_change",
)


def context() -> dict:
    return {"node_id": "node-notify", "visit_id": "visit-notify-6",
            "candidate_sha": CANDIDATE, "cycle": 6}


def _plain(value):
    from collections.abc import Mapping
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    return value


def result_of(cases, case_id: str) -> dict:
    return _plain(cases[case_id]["response"]["result"])


def get_of(cases, case_id: str) -> GatewayFeedbackGet:
    return GatewayFeedbackGet.model_validate(cases[case_id]["response"]["result"])


def status_of(cases, case_id: str) -> GatewayStatus:
    return GatewayStatus.model_validate(cases[case_id]["response"]["result"])


def test_latest_answer_version_is_optional_positive_or_null():
    base = result_of_shape()
    assert GatewayFeedbackGet.model_validate(base).latest_answer_version is None
    for value in (1, 2, 9):
        parsed = GatewayFeedbackGet.model_validate(
            dict(base, latest_answer_version=value))
        assert parsed.latest_answer_version == value
    explicit_null = GatewayFeedbackGet.model_validate(
        dict(base, latest_answer_version=None))
    assert explicit_null.latest_answer_version is None
    for bad in (0, -1, 1.5, "1", True):
        with pytest.raises(ValidationError):
            GatewayFeedbackGet.model_validate(dict(base, latest_answer_version=bad))


def result_of_shape() -> dict:
    return {"context": context(), "document": None, "text": "", "answer": None}


def test_new_matching_read_carries_the_latest_durable_version(gateway_v1_cases):
    result = get_of(gateway_v1_cases, "feedback_get_success")
    assert result.document is not None
    assert result.answer is not None
    assert result.latest_answer_version == 1
    assert result.answer.answer_version == result.latest_answer_version
    assert result.answer.document.sha256 == result.document.sha256


def test_external_change_suppresses_only_the_matching_answer(gateway_v1_cases):
    result = get_of(gateway_v1_cases, "feedback_get_external_change")
    assert result.document is not None
    assert result.document.sha256 == EXTERNAL_SHA
    assert result.document.sha256 != SHA
    assert "externally edited line one" in result.text
    assert result.answer is None
    assert result.latest_answer_version == 1

    projection = status_of(
        gateway_v1_cases, "status_get_feedback_external_change").testing_feedback
    assert projection is not None
    assert projection.document is not None
    assert projection.document.sha256 == EXTERNAL_SHA
    assert projection.answer is None
    assert projection.latest_answer_version == 1


def test_missing_file_keeps_durable_history_while_no_history_stays_null(gateway_v1_cases):
    missing = get_of(gateway_v1_cases, "feedback_get_missing_file")
    assert missing.document is None
    assert missing.text == ""
    assert missing.answer is None
    assert missing.latest_answer_version == 1

    fresh = get_of(gateway_v1_cases, "feedback_get_no_history")
    assert fresh.document is not None
    assert fresh.answer is None
    assert fresh.latest_answer_version is None


def test_legacy_metadata_is_unknown_not_version_zero(gateway_v1_cases):
    legacy = gateway_v1_cases["feedback_get_legacy"]["response"]["result"]
    assert "latest_answer_version" not in legacy
    parsed = get_of(gateway_v1_cases, "feedback_get_legacy")
    assert parsed.answer is not None
    assert parsed.answer.answer_version == 1
    assert parsed.latest_answer_version is None
    assert "latest_answer_version" not in parsed.model_dump(exclude_unset=True)

    projection_case = gateway_v1_cases["status_get_feedback_legacy"]["response"]["result"]
    assert "latest_answer_version" not in projection_case["testing_feedback"]
    projection = status_of(gateway_v1_cases, "status_get_feedback_legacy").testing_feedback
    assert projection is not None
    assert projection.answer is not None
    assert projection.latest_answer_version is None


def test_a_matching_answer_must_agree_with_the_latest_version(gateway_v1_cases):
    answer = _plain(
        gateway_v1_cases["feedback_get_success"]["response"]["result"]["answer"])
    document = _plain(
        gateway_v1_cases["feedback_get_success"]["response"]["result"]["document"])
    with pytest.raises(ValidationError):
        GatewayFeedbackGet.model_validate(
            {"context": context(), "document": document, "text": "text\n",
             "answer": answer, "latest_answer_version": 2})
    with pytest.raises(ValidationError):
        GatewayFeedbackObservation.model_validate(
            {"context": context(), "document": document, "answer": answer,
             "latest_answer_version": 2})
    # A null version with a matching answer is an older observation shape; it is
    # tolerated so legacy records load, but a present version never disagrees.
    legacy_shaped = GatewayFeedbackGet.model_validate(
        {"context": context(), "document": document, "text": "text\n",
         "answer": answer, "latest_answer_version": None})
    assert legacy_shaped.answer is not None


def test_save_after_external_change_uses_new_hash_and_prior_history(gateway_v1_cases):
    params = gateway_v1_cases["feedback_save_after_external_change"]["request"]["params"]
    assert params["expected_document_sha256"] == EXTERNAL_SHA
    assert params["prior_answer_version"] == 1
    saved = GatewayFeedbackSave.model_validate(
        gateway_v1_cases["feedback_save_after_external_change"]["response"]["result"])
    assert saved.answer.answer_version == 2
    assert saved.answer.raw_response == "kept local draft after external edit\n"
    assert saved.answer.delivery["state"] == "saved"


def test_stale_context_error_is_unchanged(gateway_v1_cases):
    error = gateway_v1_cases["feedback_stale_context"]["response"]["error"]
    assert error["category"] == "conflict"
    assert error["code"] == "stale_revision"
    assert error["retryable"] is True


def test_every_new_recovery_golden_is_protocol_valid(gateway_v1_cases):
    for case_id in NEW_RECOVERY_CASES:
        case = gateway_v1_cases[case_id]
        request = GatewayRequest.model_validate(case["request"])
        response = GatewayResponse.model_validate(case["response"])
        response.validate_result()
        assert response.request_id == request.request_id, case_id
        assert response.error is None, case_id


def test_shared_recovery_roles_are_exposed(gateway_v1_feedback_cases):
    for role in ("external_change", "status_external_change", "missing_file",
                 "no_history", "legacy_get", "status_legacy",
                 "save_after_external_change", "stale_context"):
        assert role in gateway_v1_feedback_cases
        assert gateway_v1_feedback_cases[role]["request"]["run_id"] == "run-1", role


def test_published_schemas_carry_the_optional_recovery_field():
    fixtures = Path(__file__).resolve().parent / "fixtures" / "gateway_v1"
    graph = json.loads((fixtures / "graph.schema.json").read_text(encoding="utf-8"))
    assert graph == GatewayStatus.model_json_schema()
    observation = graph["$defs"]["GatewayFeedbackObservation"]
    assert "latest_answer_version" not in observation.get("required", [])
    version_schema = observation["properties"]["latest_answer_version"]
    assert version_schema.get("default") is None

    response = json.loads((fixtures / "response.schema.json").read_text(encoding="utf-8"))
    assert response == GatewayResponse.model_json_schema()
    get_schema = GatewayFeedbackGet.model_json_schema()
    assert "latest_answer_version" not in get_schema.get("required", [])
    assert get_schema["properties"]["latest_answer_version"].get("default") is None


def _run_fake(handle, mode: str, request: dict) -> tuple[int, str]:
    argv = [*handle.argv_prefix, "gateway", mode, "--input", "-"]
    result = subprocess.run(argv, check=False,
                            input=json.dumps(_plain(request)).encode("utf-8"),
                            capture_output=True, timeout=60)
    return result.returncode, result.stdout.decode("utf-8")


def test_fake_transport_serves_recovery_and_legacy_observations(gateway_fake_cli,
                                                               gateway_v1_cases):
    for case_id in ("feedback_get_external_change", "feedback_get_missing_file",
                    "feedback_get_no_history", "feedback_get_legacy"):
        handle = gateway_fake_cli(case_id)
        status, stdout = _run_fake(
            handle, "request", gateway_v1_cases[case_id]["request"])
        assert status == 0, case_id
        response = GatewayResponse.model_validate(json.loads(stdout))
        response.validate_result()
        assert response.result == result_of(gateway_v1_cases, case_id), case_id

    handle = gateway_fake_cli("feedback_save_after_external_change")
    status, stdout = _run_fake(
        handle, "request",
        gateway_v1_cases["feedback_save_after_external_change"]["request"])
    assert status == 0
    saved = GatewayResponse.model_validate(json.loads(stdout))
    saved.validate_result()
    assert saved.result["answer"]["answer_version"] == 2


def test_recovery_request_params_stay_strict(gateway_v1_cases):
    request = _plain(
        gateway_v1_cases["feedback_save_after_external_change"]["request"])
    for params in (
            dict(request["params"], expected_document_sha256="D" * 64),
            dict(request["params"], expected_document_sha256="d" * 63),
            dict(request["params"], prior_answer_version=0),
            dict(request["params"], nullable_answer_version=True)):
        with pytest.raises(ContractError, match="invalid gateway request"):
            parse_gateway_request(json.dumps(dict(request, params=params)))
