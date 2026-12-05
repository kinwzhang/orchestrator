"""Round-five shared plan-reference and node-output contracts (W01-owned).

These tests pin the optional canonical plan reference on status, the strict
read-only node output read operation, and the shared goldens for approved,
unapproved, unavailable and legacy plan observations plus successful, stale,
unrecorded and missing output reads. The handlers that resolve runs, nodes and
files belong to the workflow and interface workstreams.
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
    GatewayError,
    GatewayNodeOutput,
    GatewayPlanDocument,
    GatewayResponse,
    GatewayStatus,
    Ref,
    gateway_exit_status,
    gateway_result_model,
    parse_gateway_request,
)

SHA = "a" * 64
OTHER = "d" * 64
PLAN_CASES = (
    "status_get_plan_approved",
    "status_get_plan_unapproved_draft",
    "status_get_plan_approval_unavailable",
    "status_get_plan_missing",
)
NODE_OUTPUT_CASES = (
    "node_output_read_success",
    "node_output_read_historical_attempt",
    "node_output_read_stale_document",
    "node_output_read_unrecorded_reference",
    "node_output_read_missing_file",
)


def plan_ref(sha: str = SHA) -> Ref:
    return Ref(path="/tmp/project/.plans/demo/plan.md", sha256=sha)


def load_status(cases, case_id: str) -> GatewayStatus:
    return GatewayStatus.model_validate(cases[case_id]["response"]["result"])


def _plain(value):
    from collections.abc import Mapping
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    return value


def test_every_plan_golden_is_a_protocol_valid_status(gateway_v1_cases):
    for case_id in PLAN_CASES:
        case = gateway_v1_cases[case_id]
        assert case["request"]["operation"] == "status.get", case_id
        response = GatewayResponse.model_validate(case["response"])
        response.validate_result()
        assert response.error is None, case_id


def test_plan_document_is_optional_and_defaults_to_null():
    status = GatewayStatus.model_validate({"run": {
        "id": "run-1", "slug": "demo", "project_root": "/tmp/project",
        "requirement_path": "/tmp/project/req.md", "original_target_ref": "main",
        "baseline_commit": "b" * 40, "phase": "RUNNING", "stage": "PLAN",
        "revision": "run:run-1:1", "planning_ready": True,
        "execution_approved": False, "delivery_accepted": False,
        "finally_finished": False, "blocked_reason": None}})
    assert status.plan_document is None
    assert "plan_document" not in status.model_dump(exclude_defaults=True)


def test_legacy_status_omits_plan_metadata_without_fallback(gateway_v1_cases):
    case = gateway_v1_cases["status_get_legacy"]
    assert "plan_document" not in case["response"]["result"]
    assert load_status(gateway_v1_cases, "status_get_legacy").plan_document is None


def test_missing_plan_metadata_is_explicit_null(gateway_v1_cases):
    status = load_status(gateway_v1_cases, "status_get_plan_missing")
    assert status.plan_document is None
    assert "plan_document" in gateway_v1_cases["status_get_plan_missing"]["response"]["result"]


def test_approved_observation_matches_the_recorded_approval_hash(gateway_v1_cases):
    status = load_status(gateway_v1_cases, "status_get_plan_approved")
    assert status.plan_document is not None
    assert status.plan_document.document.sha256 == SHA
    assert status.plan_document.approved_sha256 == status.plan_document.document.sha256


def test_changed_draft_is_not_labelled_approved(gateway_v1_cases):
    status = load_status(gateway_v1_cases, "status_get_plan_unapproved_draft")
    assert status.plan_document is not None
    assert status.plan_document.approved_sha256 == OTHER
    assert status.plan_document.approved_sha256 != status.plan_document.document.sha256


def test_unavailable_approval_identity_stays_null(gateway_v1_cases):
    status = load_status(gateway_v1_cases, "status_get_plan_approval_unavailable")
    assert status.plan_document is not None
    assert status.plan_document.approved_sha256 is None
    assert status.plan_document.document.sha256 == SHA


def test_plan_document_refuses_a_bad_approval_hash():
    with pytest.raises(ValidationError, match="approved_sha256"):
        GatewayPlanDocument(document=plan_ref(), approved_sha256="A" * 64)
    with pytest.raises(ValidationError, match="approved_sha256"):
        GatewayPlanDocument(document=plan_ref(), approved_sha256="a" * 63)


def test_plan_document_requires_a_complete_reference():
    with pytest.raises(ValidationError):
        GatewayPlanDocument(approved_sha256=SHA)
    with pytest.raises(ValidationError):
        GatewayPlanDocument(document={"path": "relative/plan.md", "sha256": SHA})


def test_plan_document_refuses_unknown_fields():
    with pytest.raises(ValidationError):
        GatewayPlanDocument(document=plan_ref(), approved_sha256=SHA, approved=True)


def test_published_graph_schema_keeps_plan_metadata_optional():
    fixtures = Path(__file__).resolve().parent / "fixtures" / "gateway_v1"
    schema = json.loads((fixtures / "graph.schema.json").read_text(encoding="utf-8"))
    assert "plan_document" not in schema.get("required", [])
    assert schema["properties"]["plan_document"].get("default") is None
    definition = schema["$defs"]["GatewayPlanDocument"]
    assert set(definition["properties"]) == {"document", "approved_sha256"}
    assert schema == GatewayStatus.model_json_schema()


def test_shared_plan_fixture_exposes_every_role(gateway_v1_plan_cases):
    assert set(gateway_v1_plan_cases) == {
        "approved", "unapproved_draft", "approval_unavailable", "missing", "legacy"}
    for role, case in gateway_v1_plan_cases.items():
        assert case["request"]["operation"] == "status.get", role


def test_every_node_output_golden_is_a_protocol_valid_case(gateway_v1_cases):
    for case_id in NODE_OUTPUT_CASES:
        case = gateway_v1_cases[case_id]
        assert case["request"]["operation"] == "node.output.read", case_id
        response = GatewayResponse.model_validate(case["response"])
        response.validate_result()
        assert gateway_exit_status(response.error) == case["exit_status"], case_id


def test_node_output_read_is_run_bound_read_only_with_null_revision():
    assert "node.output.read" in GATEWAY_OPERATIONS
    assert "node.output.read" in RUN_BOUND_OPERATIONS
    assert "node.output.read" not in MUTATING_OPERATIONS
    assert "node.output.read" not in NULL_REVISION_OPERATIONS


def test_node_output_success_reads_one_coherent_document(gateway_v1_cases):
    case = gateway_v1_cases["node_output_read_success"]
    result = GatewayNodeOutput.model_validate(case["response"]["result"])
    assert result.editable is False
    assert result.document.sha256 == SHA
    assert result.document.path == "/tmp/orch-gateway/w01-10.md"
    assert result.text.startswith("# Handover")
    assert gateway_result_model("node.output.read") is GatewayNodeOutput


def test_node_output_historical_attempt_keeps_its_own_document(gateway_v1_cases):
    case = gateway_v1_cases["node_output_read_historical_attempt"]
    result = GatewayNodeOutput.model_validate(case["response"]["result"])
    assert result.document.path.endswith("/round-1/handover/w01-3.md")
    assert result.document.path != "/tmp/orch-gateway/w01-10.md"
    assert "Earlier attempt output" in result.text
    assert case["request"]["params"]["node_id"] == "attempt-code-a1"


def test_node_output_result_can_never_be_editable():
    with pytest.raises(ValidationError):
        GatewayNodeOutput(document=plan_ref(), text="x", editable=True)
    with pytest.raises(ValidationError):
        GatewayNodeOutput(document=plan_ref(), editable=False)
    with pytest.raises(ValidationError):
        GatewayNodeOutput(document=plan_ref(), text=1)


def test_node_output_request_requires_run_and_null_revision(gateway_v1_cases):
    request = _plain(gateway_v1_cases["node_output_read_success"]["request"])
    assert request["run_id"] == "run-1"
    assert request["expected_revision"] is None
    missing_run = dict(request, run_id=None)
    with pytest.raises(ContractError):
        parse_gateway_request(json.dumps(missing_run))
    with_revision = dict(request, expected_revision="run:run-1:7")
    with pytest.raises(ContractError):
        parse_gateway_request(json.dumps(with_revision))


def test_node_output_request_refuses_empty_or_malformed_selectors(gateway_v1_cases):
    request = _plain(gateway_v1_cases["node_output_read_success"]["request"])
    for params in (
        {"node_id": "", "document": request["params"]["document"]},
        {"node_id": "   ", "document": request["params"]["document"]},
        {"document": request["params"]["document"]},
        {"node_id": "node-1", "document": {"path": "relative.md", "sha256": SHA}},
        {"node_id": "node-1", "document": request["params"]["document"], "extra": 1},
    ):
        with pytest.raises(ContractError, match="invalid gateway request"):
            parse_gateway_request(json.dumps(dict(request, params=params)))


def test_node_output_errors_use_the_shared_categories(gateway_v1_cases):
    stale = gateway_v1_cases["node_output_read_stale_document"]["response"]["error"]
    assert stale["category"] == "conflict"
    assert stale["code"] == "stale_document"
    assert stale["retryable"] is True
    for case_id in ("node_output_read_unrecorded_reference",
                    "node_output_read_missing_file"):
        error = gateway_v1_cases[case_id]["response"]["error"]
        assert error["category"] == "validation", case_id
        assert error["code"] == "invalid_request", case_id


def test_shared_node_output_fixture_exposes_every_role(gateway_v1_node_output_cases):
    assert set(gateway_v1_node_output_cases) == {
        "success", "historical_attempt", "stale_document", "unrecorded_reference",
        "missing_file"}
    for role, case in gateway_v1_node_output_cases.items():
        assert case["request"]["operation"] == "node.output.read", role
        assert case["request"]["expected_revision"] is None, role


def test_plan_kind_file_read_keeps_the_existing_result_shape(gateway_v1_cases):
    case = gateway_v1_cases["files_read_plan_success"]
    assert case["request"]["operation"] == "files.read"
    response = GatewayResponse.model_validate(case["response"])
    response.validate_result()
    assert case["request"]["params"]["kind"] == "plan"
    assert set(response.result) == {"document", "text", "editable"}


def test_every_status_golden_remains_contract_valid(gateway_v1_cases):
    for case_id, case in gateway_v1_cases.items():
        if case["request"]["operation"] != "status.get":
            continue
        if case["response"]["result"] is None:
            assert case["response"]["error"] is not None, case_id
            continue
        status = GatewayStatus.model_validate(case["response"]["result"])
        assert status.run.id == "run-1", case_id


def test_fake_transport_serves_node_output_and_its_errors(gateway_fake_cli,
                                                         gateway_v1_cases):
    success = gateway_fake_cli("node_output_read_success")
    request = _plain(gateway_v1_cases["node_output_read_success"]["request"])
    argv = [*success.argv_prefix, "gateway", "request", "--input", "-"]
    result = subprocess.run(argv, check=False, input=json.dumps(request).encode("utf-8"),
                            capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr
    response = GatewayResponse.model_validate(json.loads(result.stdout))
    response.validate_result()
    assert response.result["editable"] is False
    assert response.result["document"]["sha256"] == SHA

    replay = subprocess.run(argv, check=False, input=json.dumps(request).encode("utf-8"),
                            capture_output=True, timeout=60)
    assert replay.returncode == 0
    assert GatewayResponse.model_validate(json.loads(replay.stdout)).replayed is True

    for case_id, status in (("node_output_read_stale_document", 3),
                            ("node_output_read_unrecorded_reference", 2),
                            ("node_output_read_missing_file", 2)):
        handle = gateway_fake_cli(case_id)
        argv = [*handle.argv_prefix, "gateway", "request", "--input", "-"]
        payload = _plain(gateway_v1_cases[case_id]["request"])
        run = subprocess.run(argv, check=False, input=json.dumps(payload).encode("utf-8"),
                             capture_output=True, timeout=60)
        assert run.returncode == status, case_id
        error = GatewayResponse.model_validate(json.loads(run.stdout)).error
        assert error is not None, case_id


def test_fake_transport_serves_every_plan_observation(gateway_fake_cli,
                                                      gateway_v1_cases):
    for case_id in PLAN_CASES:
        handle = gateway_fake_cli(case_id)
        argv = [*handle.argv_prefix, "gateway", "request", "--input", "-"]
        request = _plain(gateway_v1_cases[case_id]["request"])
        result = subprocess.run(argv, check=False, input=json.dumps(request).encode("utf-8"),
                                capture_output=True, timeout=60)
        assert result.returncode == 0, case_id
        response = GatewayResponse.model_validate(json.loads(result.stdout))
        response.validate_result()
        expected = _plain(gateway_v1_cases[case_id]["response"]["result"])
        assert response.result["plan_document"] == expected["plan_document"], case_id


def test_node_output_error_model_round_trips():
    error = GatewayError(category="conflict", code="stale_document",
                         message="hash changed", retryable=True)
    assert GatewayError.model_validate(error.model_dump()) == error
