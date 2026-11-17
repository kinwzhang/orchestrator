"""Version-1 gateway contract and fake-CLI protocol tests (W01-owned)."""
from __future__ import annotations

import json
import subprocess

from orch.contracts import (
    GATEWAY_OPERATIONS,
    GatewayEvent,
    GatewayRequest,
    GatewayResponse,
    gateway_exit_status,
)


def test_every_golden_request_and_response_matches_contract(gateway_v1_cases):
    for case_id, case in gateway_v1_cases.items():
        request = GatewayRequest.model_validate(case["request"])
        response = GatewayResponse.model_validate(case["response"])
        response.validate_result()
        assert response.request_id == request.request_id, case_id
        expected = gateway_exit_status(response.error)
        assert expected == case["exit_status"], case_id


def test_every_stream_frame_matches_contract(gateway_v1_streams):
    for case_id, case in gateway_v1_streams.items():
        request = GatewayRequest.model_validate(case["request"])
        assert request.operation == "events.subscribe", case_id
        for frame in case["frames"]:
            GatewayEvent.model_validate(frame)
        assert case["frames"][0]["kind"] == "open"
        assert case["frames"][-1]["kind"] == "end"


def test_error_cases_cover_every_stable_code(gateway_v1_cases):
    from orch.contracts import GATEWAY_ERROR_CODES
    codes = {case["response"]["error"]["code"] for case in gateway_v1_cases.values()
             if case["response"]["error"]}
    assert set(GATEWAY_ERROR_CODES) <= codes


def test_operations_have_run_bound_revision_rules(gateway_v1_cases):
    from orch.contracts import MUTATING_OPERATIONS, NULL_REVISION_OPERATIONS, RUN_BOUND_OPERATIONS
    for case in gateway_v1_cases.values():
        request = case["request"]
        operation = request["operation"]
        if operation in RUN_BOUND_OPERATIONS:
            assert request["run_id"], operation
        if operation in NULL_REVISION_OPERATIONS:
            assert request["expected_revision"] is None, operation
        if operation in MUTATING_OPERATIONS:
            assert request["expected_revision"], operation


def _plain(value):
    from collections.abc import Mapping
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    return value


def run_fake(handle, mode: str, request: dict | None = None,
             raw: str | None = None) -> tuple[int, str, str]:
    argv = [*handle.argv_prefix, "gateway", mode, "--input", "-"]
    text = raw if raw is not None else json.dumps(_plain(request))
    result = subprocess.run(argv, check=False, input=text.encode("utf-8"),
                            capture_output=True, timeout=60)
    return result.returncode, result.stdout.decode("utf-8"), result.stderr.decode("utf-8")


def test_fake_cli_request_response_and_replay(gateway_fake_cli, gateway_v1_cases):
    handle = gateway_fake_cli("answers_save_success")
    request = gateway_v1_cases["answers_save_success"]["request"]
    status, stdout, stderr = run_fake(handle, "request", request)
    assert status == 0, stderr
    assert stdout.count("\n") == 1
    response = GatewayResponse.model_validate(json.loads(stdout))
    response.validate_result()
    assert response.replayed is False
    assert response.result["answer"]["raw_response"] == (
        gateway_v1_cases["answers_save_success"]["response"]["result"]["answer"]["raw_response"])
    assert handle.request_log.is_file()
    assert handle.state_path.is_file()

    status, stdout, _ = run_fake(handle, "request", request)
    assert status == 0
    replay = GatewayResponse.model_validate(json.loads(stdout))
    assert replay.replayed is True
    assert replay.result == response.result
    assert replay.revision == response.revision


def test_fake_cli_changed_payload_is_idempotency_conflict(gateway_fake_cli,
                                                         gateway_v1_cases):
    handle = gateway_fake_cli("answers_save_success")
    request = _plain(gateway_v1_cases["answers_save_success"]["request"])
    assert run_fake(handle, "request", request)[0] == 0
    changed = _plain(request)
    changed["params"]["raw_response"] = "different text"
    status, stdout, _ = run_fake(handle, "request", changed)
    assert status == 3
    response = GatewayResponse.model_validate(json.loads(stdout))
    assert response.error.code == "idempotency_conflict"


def test_fake_cli_rejects_stale_revision(gateway_fake_cli, gateway_v1_cases):
    handle = gateway_fake_cli("answers_save_success")
    request = _plain(gateway_v1_cases["answers_save_success"]["request"])
    request["expected_revision"] = "run:run-1:99"
    status, stdout, _ = run_fake(handle, "request", request)
    assert status == 3
    response = GatewayResponse.model_validate(json.loads(stdout))
    assert response.error.code == "stale_revision"


def test_fake_cli_unknown_scenario_fails_validation(gateway_fake_cli,
                                                   gateway_v1_cases):
    handle = gateway_fake_cli("status_get_success")
    request = gateway_v1_cases["status_get_success"]["request"]
    argv = [*handle.argv_prefix, "gateway", "request", "--input", "-"]
    # Replace the scenario by building a second handle for the same request is not
    # possible; instead an unsupported version is a protocol-level validation case.
    bad = _plain(request)
    bad["version"] = 2
    result = subprocess.run(argv, check=False, input=json.dumps(bad).encode("utf-8"),
                            capture_output=True, timeout=60)
    assert result.returncode == 2
    response = GatewayResponse.model_validate(json.loads(result.stdout))
    assert response.error.category == "validation"


def test_fake_cli_rejects_duplicate_json_keys(gateway_fake_cli):
    handle = gateway_fake_cli("status_get_success")
    raw = '{"version":1,"version":1}'
    status, stdout, _ = run_fake(handle, "request", raw=raw)
    assert status == 2
    response = GatewayResponse.model_validate(json.loads(stdout))
    assert response.error.code == "invalid_request"


def test_fake_cli_stream_frames_are_protocol_exact(gateway_fake_cli,
                                                   gateway_v1_streams):
    handle = gateway_fake_cli("journal_open_event_heartbeat_end")
    request = gateway_v1_streams["journal_open_event_heartbeat_end"]["request"]
    status, stdout, stderr = run_fake(handle, "events", request)
    assert status == 0, stderr
    lines = [line for line in stdout.splitlines() if line.strip()]
    frames = [GatewayEvent.model_validate(json.loads(line)) for line in lines]
    assert [frame.kind for frame in frames] == ["open", "event", "event",
                                                "heartbeat", "end"]
    assert frames[-1].payload["reason"] == "completed"


def test_fake_cli_gap_then_replay(gateway_fake_cli, gateway_v1_streams):
    handle = gateway_fake_cli("conversation_gap_then_replay")
    request = gateway_v1_streams["conversation_gap_then_replay"]["request"]
    status, stdout, _ = run_fake(handle, "events", request)
    assert status == 0
    frames = [GatewayEvent.model_validate(json.loads(line))
              for line in stdout.splitlines() if line.strip()]
    gap = next(frame for frame in frames if frame.kind == "gap")
    assert gap.payload["code"] == "cursor_gap"
    assert any(frame.kind == "event" for frame in frames[frames.index(gap) + 1:])


def test_all_gateway_operations_are_named():
    assert len(GATEWAY_OPERATIONS) == 33
    assert len(set(GATEWAY_OPERATIONS)) == 33
