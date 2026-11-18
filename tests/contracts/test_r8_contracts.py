"""Round-eight authoritative run-revision envelope contracts (W01-owned).

These tests freeze the existing version-one envelope semantics reported by the
cycle-seven retest: a successful run-scoped response reports the current observed
run authority, a conversation start reports its post-effect revision rather than the
token it was given, a coherent feedback/status read reports the authority of its own
observation, older null-revision observations stay readable without granting
mutation authority, and a persisted replay keeps its original revision.

The production gateway handlers, durable revision writers, browser authority
adoption and ordering belongs to the workflow and interface workstreams; this module
only freezes the shared language, generated examples, fake command and schemas.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from orch.contracts import (
    RUN_AUTHORITY_OPERATIONS,
    ContractError,
    GatewayResponse,
    parse_gateway_request,
)

REVISION = "run:run-1:7"
REVISION_AFTER = "run:run-1:8"


def _plain(value):
    from collections.abc import Mapping
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    return value


def _run_fake(handle, request: dict) -> tuple[int, str, str]:
    argv = [*handle.argv_prefix, "gateway", "request", "--input", "-"]
    proc = subprocess.run(argv, check=False,
                          input=json.dumps(_plain(request)).encode("utf-8"),
                          capture_output=True, timeout=60)
    return (proc.returncode, proc.stdout.decode("utf-8"),
            proc.stderr.decode("utf-8"))


def test_post_start_reports_the_persisted_post_effect_revision(
        gateway_v1_authority_cases):
    case = gateway_v1_authority_cases["post_start"]
    request = case["request"]
    response = GatewayResponse.model_validate(case["response"])
    assert request["operation"] == "conversation.start"
    assert request["expected_revision"] == REVISION
    assert response.revision == REVISION_AFTER
    assert response.revision != request["expected_revision"]
    assert response.run_id == request["run_id"]
    assert response.replayed is False
    assert response.error is None


def test_coherent_reads_report_the_authority_of_their_own_observation(
        gateway_v1_authority_cases):
    status_case = gateway_v1_authority_cases["status"]
    status_request = status_case["request"]
    status_response = GatewayResponse.model_validate(status_case["response"])
    # Reads still send a null expected revision but report observed authority.
    assert status_request["expected_revision"] is None
    assert status_response.revision == status_case["response"]["result"]["run"]["revision"]

    feedback_case = gateway_v1_authority_cases["feedback_reload"]
    feedback_request = feedback_case["request"]
    feedback_response = GatewayResponse.model_validate(feedback_case["response"])
    assert feedback_request["expected_revision"] is None
    assert feedback_response.revision == REVISION
    assert feedback_response.result["context"]["candidate_sha"] == "e" * 40


def test_legacy_null_revision_is_readable_but_grants_no_authority(
        gateway_v1_cases, gateway_v1_authority_cases):
    legacy = gateway_v1_authority_cases["legacy_null_revision"]
    response = GatewayResponse.model_validate(legacy["response"])
    assert response.revision is None
    assert response.error is None

    mutation = _plain(gateway_v1_cases["feedback_save_correction"]["request"])
    with pytest.raises(ContractError, match="invalid gateway request"):
        parse_gateway_request(json.dumps(dict(mutation, expected_revision=None)))
    with pytest.raises(ContractError, match="invalid gateway request"):
        parse_gateway_request(json.dumps(dict(mutation, expected_revision="")))


def test_replay_keeps_its_original_revision_and_operation(
        gateway_v1_authority_cases):
    case = gateway_v1_authority_cases["replay"]
    request = case["request"]
    response = GatewayResponse.model_validate(case["response"])
    assert response.replayed is True
    assert response.revision == request["expected_revision"] == REVISION
    assert response.operation == request["operation"] == "feedback.save"
    assert response.result["answer"]["answer_version"] == 1


def test_empty_authority_revision_is_never_accepted(gateway_v1_cases):
    base = _plain(gateway_v1_cases["status_get_success"]["response"])
    with pytest.raises(ValidationError):
        GatewayResponse.model_validate(dict(base, revision=""))


def test_declared_authority_operations_keep_their_own_domains():
    assert {"conversation.start", "feedback.get", "feedback.save", "status.get"} <= (
        RUN_AUTHORITY_OPERATIONS)
    assert "development.create" not in RUN_AUTHORITY_OPERATIONS
    assert not any(operation.startswith("settings.")
                   for operation in RUN_AUTHORITY_OPERATIONS)


def test_every_authority_golden_uses_the_existing_envelope(gateway_v1_authority_cases):
    for role, case in gateway_v1_authority_cases.items():
        response = GatewayResponse.model_validate(case["response"])
        response.validate_result()
        assert set(case["response"]) == {
            "version", "request_id", "operation", "run_id", "revision",
            "replayed", "result", "error"}, role


def test_fake_cli_adopts_reported_authority_after_a_start(
        gateway_fake_cli, gateway_v1_cases):
    handle = gateway_fake_cli("conversation_start_success")
    start = gateway_v1_cases["conversation_start_success"]["request"]
    status, stdout, stderr = _run_fake(handle, start)
    assert status == 0, stderr
    started = GatewayResponse.model_validate(json.loads(stdout))
    assert started.revision == REVISION_AFTER

    # The next dependent mutation uses the authority the start actually reported.
    follow = _plain(gateway_v1_cases["feedback_save_correction"]["request"])
    follow["expected_revision"] = REVISION_AFTER
    status, stdout, stderr = _run_fake(handle, follow)
    assert status == 0, stderr
    saved = GatewayResponse.model_validate(json.loads(stdout))
    assert saved.error is None
    assert saved.request_id == follow["request_id"]

    # The pre-start token no longer authorizes another mutation.
    stale = _plain(gateway_v1_cases["feedback_save_after_external_change"]["request"])
    stale["expected_revision"] = REVISION
    status, stdout, _ = _run_fake(handle, stale)
    assert status == 3
    refused = GatewayResponse.model_validate(json.loads(stdout))
    assert refused.error.code == "stale_revision"
    assert refused.result is None


def test_fake_cli_keeps_duplicate_request_authority_historical(
        gateway_fake_cli, gateway_v1_cases):
    handle = gateway_fake_cli("conversation_start_success")
    start = gateway_v1_cases["conversation_start_success"]["request"]
    assert _run_fake(handle, start)[0] == 0
    status, stdout, _ = _run_fake(handle, start)
    assert status == 0
    replay = GatewayResponse.model_validate(json.loads(stdout))
    assert replay.replayed is True
    assert replay.revision == REVISION_AFTER
    assert replay.result == gateway_v1_cases["conversation_start_success"]["response"]["result"]


def test_published_response_schema_carries_only_a_real_or_absent_revision():
    fixtures = Path(__file__).resolve().parent / "fixtures" / "gateway_v1"
    response = json.loads((fixtures / "response.schema.json").read_text(encoding="utf-8"))
    assert response == GatewayResponse.model_json_schema()
    revision = response["properties"]["revision"]
    assert "revision" not in response.get("required", [])
    assert revision.get("default") is None
    assert revision["anyOf"][0]["minLength"] == 1


def test_shared_authority_roles_are_exposed(gateway_v1_authority_cases):
    for role in ("post_start", "feedback_reload", "status",
                 "legacy_null_revision", "replay"):
        assert role in gateway_v1_authority_cases
        assert gateway_v1_authority_cases[role]["request"]["run_id"] == "run-1", role
