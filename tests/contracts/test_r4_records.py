"""Round-four shared watch and system-check records (W01-owned).

These tests pin the optional structured watch snapshot, its exact column and
cell contract, the 0/5/>5-line output examples consumed by the interface
workstream, and the separate attempt-bound system-check outcome records. Absent
legacy data keeps its neutral default and is never reconstructed or backfilled.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from orch.contracts import (
    WATCH_SNAPSHOT_COLUMNS,
    AssignmentState,
    ContractError,
    EvidenceConflictError,
    GatewayResponse,
    GatewayStatus,
    GatewayWatchRow,
    GatewayWatchSnapshot,
    IssueState,
    ReviewerProvenance,
    SystemCheckOutcome,
    assess_repair_outcome,
    record_system_check_outcome,
)

WATCH_CASES = (
    "status_get_watch_empty",
    "status_get_watch_five_lines",
    "status_get_watch_over_five_lines",
)


def watch_row(logical_id: str = "planner", attempt_id: str | None = "a1",
              output: str = "line") -> dict:
    cells = [logical_id, "done", attempt_id or "—", "codex", "provider/model",
             "12.5s", "2026-11-16 09:00:00 +08:00", "ok", output]
    return {"logical_id": logical_id, "attempt_id": attempt_id, "cells": cells}


def make_snapshot(**overrides) -> GatewayWatchSnapshot:
    values = {
        "columns": list(WATCH_SNAPSHOT_COLUMNS),
        "rows": [watch_row()],
    }
    values.update(overrides)
    return GatewayWatchSnapshot(**values)


def load_status(cases, case_id: str) -> GatewayStatus:
    return GatewayStatus.model_validate(cases[case_id]["response"]["result"])


def test_every_watch_golden_case_is_a_protocol_valid_response(gateway_v1_cases):
    for case_id in WATCH_CASES:
        case = gateway_v1_cases[case_id]
        assert case["request"]["operation"] == "status.get", case_id
        response = GatewayResponse.model_validate(case["response"])
        response.validate_result()
        assert response.error is None, case_id


def test_legacy_status_defaults_to_no_snapshot(gateway_v1_cases):
    case = gateway_v1_cases["status_get_legacy"]
    assert "watch_snapshot" not in case["response"]["result"]
    status = load_status(gateway_v1_cases, "status_get_legacy")
    assert status.watch_snapshot is None
    # The legacy console text remains the complete ordinary watch rendering.
    assert status.watch_text


def test_watch_snapshot_declares_exactly_nine_literal_columns(gateway_v1_cases):
    for case_id in WATCH_CASES:
        status = load_status(gateway_v1_cases, case_id)
        assert status.watch_snapshot is not None, case_id
        assert tuple(status.watch_snapshot.columns) == WATCH_SNAPSHOT_COLUMNS
        for row in status.watch_snapshot.rows:
            assert len(row.cells) == len(WATCH_SNAPSHOT_COLUMNS), case_id
            assert all(isinstance(cell, str) for cell in row.cells), case_id


def test_output_cells_cover_zero_five_and_more_than_five_lines(gateway_v1_cases):
    empty = load_status(gateway_v1_cases, "status_get_watch_empty")
    five = load_status(gateway_v1_cases, "status_get_watch_five_lines")
    many = load_status(gateway_v1_cases, "status_get_watch_over_five_lines")
    output_index = WATCH_SNAPSHOT_COLUMNS.index("Output")
    assert empty.watch_snapshot.rows[0].cells[output_index].splitlines() == []
    assert len(five.watch_snapshot.rows[0].cells[output_index].splitlines()) == 5
    many_lines = many.watch_snapshot.rows[0].cells[output_index].splitlines()
    assert len(many_lines) == 8
    # The wire keeps complete output; the interface owns the five-line preview.
    assert many_lines[-1] == "trace line 8"
    # A null attempt is a valid row identity for a non-attempt agent column.
    assert many.watch_snapshot.rows[1].attempt_id is None


def test_watch_text_remains_separate_from_the_table(gateway_v1_cases):
    status = load_status(gateway_v1_cases, "status_get_watch_over_five_lines")
    assert "trace line 8" in status.watch_text
    assert status.watch_text != status.watch_snapshot.rows[0].cells[-1]


def test_shared_watch_fixture_exposes_the_required_roles(gateway_v1_watch_cases):
    assert set(gateway_v1_watch_cases) == {
        "legacy", "empty_output", "five_lines", "over_five_lines"}
    for role, case in gateway_v1_watch_cases.items():
        assert case["request"]["operation"] == "status.get", role


def test_watch_schema_is_optional_in_the_published_graph(gateway_v1_cases):
    fixtures = Path(__file__).resolve().parent / "fixtures" / "gateway_v1"
    schema = json.loads((fixtures / "graph.schema.json").read_text(encoding="utf-8"))
    field = schema["properties"]["watch_snapshot"]
    assert "watch_snapshot" not in schema.get("required", [])
    assert field.get("default") is None
    snapshot = schema["$defs"]["GatewayWatchSnapshot"]
    assert "columns" in snapshot["properties"]
    assert "rows" in snapshot["properties"]
    row = schema["$defs"]["GatewayWatchRow"]
    assert set(row["properties"]) == {"logical_id", "attempt_id", "cells"}
    assert schema == GatewayStatus.model_json_schema()


def test_wrong_column_set_is_refused():
    with pytest.raises(ValidationError, match="declared watch columns"):
        make_snapshot(columns=["Agent", "Status"])


def test_wrong_cell_count_is_refused():
    row = watch_row()
    row["cells"] = row["cells"][:-1]
    with pytest.raises(ValidationError, match="exactly 9 cells"):
        make_snapshot(rows=[row])


def test_duplicate_row_identity_is_refused():
    with pytest.raises(ValidationError, match="repeats row identity"):
        make_snapshot(rows=[watch_row(), watch_row()])


def test_same_logical_id_different_attempt_is_accepted():
    snapshot = make_snapshot(rows=[watch_row("w01", "a1"), watch_row("w01", "a2")])
    assert len(snapshot.rows) == 2


def test_empty_logical_identifier_is_refused():
    with pytest.raises(ValidationError):
        GatewayWatchRow(logical_id="", attempt_id=None, cells=[""] * 9)


def test_non_string_cell_is_refused():
    cells = ["planner", "done", "a1", "codex", "provider/model",
             "12.5s", "2026-11-16 09:00:00 +08:00", "ok", "output"]
    cells[5] = 12.5
    with pytest.raises(ValidationError):
        GatewayWatchRow(logical_id="planner", attempt_id="a1", cells=cells)


def test_unknown_watch_fields_are_refused():
    with pytest.raises(ValidationError):
        GatewayWatchSnapshot(columns=list(WATCH_SNAPSHOT_COLUMNS),
                             rows=[watch_row()], extra=True)


def _plain(value):
    from collections.abc import Mapping
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    return value


def test_fake_transport_serves_each_watch_snapshot(gateway_fake_cli, gateway_v1_cases):
    for case_id in WATCH_CASES:
        handle = gateway_fake_cli(case_id)
        argv = [*handle.argv_prefix, "gateway", "request", "--input", "-"]
        request = _plain(gateway_v1_cases[case_id]["request"])
        result = subprocess.run(argv, check=False, input=json.dumps(request).encode("utf-8"),
                                capture_output=True, timeout=60)
        assert result.returncode == 0, result.stderr
        response = GatewayResponse.model_validate(json.loads(result.stdout))
        response.validate_result()
        expected = gateway_v1_cases[case_id]["response"]["result"]
        assert response.result["watch_snapshot"] == _plain(expected)["watch_snapshot"]
        assert response.result["watch_text"] == expected["watch_text"]


def system_check(**overrides) -> SystemCheckOutcome:
    values = {
        "operation_id": "system-check:run-1:i1:i1:0:1:a1",
        "run_id": "run-1",
        "cycle": 4,
        "worker": "w1",
        "attempt_id": "a1",
        "issue_id": "i1",
        "assignment_id": "i1:0",
        "repair_ordinal": 1,
        "result": "unsuccessful",
        "charged_failed_repair": True,
        "evidence": ["journal:event:1", "check:exit:1"],
        "recorded_at": "2026-11-16T00:00:00+00:00",
    }
    values.update(overrides)
    return SystemCheckOutcome(**values)


def issue_with(repairs: int = 1, *, failed_ordinals=None,
               check_outcomes=None, status: str = "in_repair") -> IssueState:
    return IssueState(
        id="i1", worker="w1", root_issue_id="i1", status=status,
        assignments=[AssignmentState(
            assignment_id="i1:0", repairs=repairs,
            failed_repair_ordinals=list(failed_ordinals or []),
            system_check_outcomes=list(check_outcomes or []))],
    )


def provenance(transaction: str = "review-result:t1") -> ReviewerProvenance:
    return ReviewerProvenance(
        reviewer_role="code", attempt_id="review-a1", candidate_sha="a" * 40,
        verdict_sha256="b" * 64, evidence_digest="c" * 64,
        verdict_path="round-1/verdict-code.md", transaction=transaction,
        ownership_valid=True, dispatch_evidence=True, completion_evidence=True,
    )


def test_legacy_assignment_defaults_to_no_system_check_outcomes():
    assignment = AssignmentState(assignment_id="i1:0")
    assert assignment.system_check_outcomes == []
    assert assignment.model_dump(mode="json")["system_check_outcomes"] == []


def test_valid_system_check_outcome_binds_identity_and_attempt():
    outcome = system_check()
    assert outcome.result == "unsuccessful"
    assert outcome.charged_failed_repair is True


def test_system_check_operation_identity_must_match_its_parts():
    with pytest.raises(ValidationError, match="operation_id"):
        system_check(operation_id="system-check:run-2:i1:i1:0:1:a1")


def test_successful_system_check_cannot_charge_a_failure():
    with pytest.raises(ValidationError, match="successful system check"):
        system_check(result="successful", charged_failed_repair=True)


@pytest.mark.parametrize("value", [
    "2026-11-16T00:00:00+08:00",
    "2026-11-16 00:00:00",
    "not-a-timestamp",
])
def test_system_check_recorded_at_must_be_explicit_utc(value):
    with pytest.raises(ValidationError, match="timestamp"):
        system_check(recorded_at=value)


def test_system_check_requires_evidence_and_positive_ordinal():
    with pytest.raises(ValidationError):
        system_check(evidence=[])
    with pytest.raises(ValidationError):
        system_check(repair_ordinal=0)


def test_recording_is_idempotent_for_identical_evidence():
    issue = issue_with()
    assert record_system_check_outcome(issue, system_check()) is True
    replay = system_check(recorded_at="2026-11-16T00:00:05+00:00")
    assert record_system_check_outcome(issue, replay) is False
    assert len(issue.assignments[-1].system_check_outcomes) == 1


def test_conflicting_evidence_for_same_operation_is_refused():
    issue = issue_with()
    record_system_check_outcome(issue, system_check())
    conflict = system_check(evidence=["journal:event:1", "check:exit:9"])
    with pytest.raises(EvidenceConflictError, match="different evidence"):
        record_system_check_outcome(issue, conflict)
    assert len(issue.assignments[-1].system_check_outcomes) == 1


def test_system_check_cannot_claim_an_undispatched_repair():
    issue = issue_with(repairs=0)
    with pytest.raises(ContractError, match="only 0 repairs"):
        record_system_check_outcome(issue, system_check())


def test_system_check_must_name_the_matching_issue_and_worker():
    issue = issue_with()
    with pytest.raises(ContractError, match="different issue"):
        record_system_check_outcome(
            issue, system_check(
                issue_id="i2",
                operation_id="system-check:run-1:i2:i1:0:1:a1"))
    with pytest.raises(ContractError, match="different worker"):
        record_system_check_outcome(issue, system_check(worker="w2"))
    assert issue.assignments[-1].system_check_outcomes == []


def test_system_check_cannot_charge_an_ordinal_a_review_already_charged():
    issue = issue_with(failed_ordinals=[1])
    with pytest.raises(EvidenceConflictError, match="already charged by a review"):
        record_system_check_outcome(issue, system_check())
    assert issue.assignments[-1].system_check_outcomes == []


def test_review_cannot_charge_an_ordinal_a_system_check_already_charged():
    issue = issue_with(check_outcomes=[system_check()])
    before = issue.model_dump(mode="json")
    with pytest.raises(EvidenceConflictError, match="already charged by a deterministic"):
        assess_repair_outcome(issue, "i1", provenance())
    assert issue.model_dump(mode="json") == before


def test_successful_system_check_does_not_block_a_review_round():
    issue = issue_with(check_outcomes=[
        system_check(result="successful", charged_failed_repair=False)])
    charge = assess_repair_outcome(issue, "i1", provenance(), resolved=True)
    assert charge.assessment == "resolved"
    assert issue.assignments[-1].review_rounds == 1


def test_assignment_refuses_two_conflicting_charges_for_one_ordinal():
    with pytest.raises(ValidationError, match="both charge"):
        AssignmentState(
            assignment_id="i1:0", repairs=1, failed_repair_ordinals=[1],
            system_check_outcomes=[system_check()])


def test_assignment_refuses_a_repeated_operation_identity():
    with pytest.raises(ValidationError, match="repeat an operation identity"):
        AssignmentState(assignment_id="i1:0", repairs=1,
                        system_check_outcomes=[system_check(), system_check()])


def test_assignment_refuses_an_outcome_for_another_assignment():
    with pytest.raises(ValidationError, match="different assignment"):
        AssignmentState(
            assignment_id="i1:1", repairs=1,
            system_check_outcomes=[system_check(assignment_id="i1:0")])


def test_system_check_records_survive_a_durable_state_round_trip(orch_store):
    from orch.contracts import RunState

    issue = issue_with()
    assert record_system_check_outcome(issue, system_check()) is True
    state = RunState(run_id="run-1", slug="demo", issues={"i1": issue})
    orch_store.save(state)
    loaded = orch_store.load("run-1")
    retained = loaded.issues["i1"].assignments[-1].system_check_outcomes
    assert len(retained) == 1
    assert retained[0] == system_check()


def test_legacy_issue_state_loads_without_system_check_history():
    issue = IssueState.model_validate({
        "id": "i1", "worker": "w1", "root_issue_id": "i1", "status": "finished",
        "assignments": [{"assignment_id": "i1:0", "repairs": 1,
                         "failed_repairs": 0, "review_rounds": 1,
                         "failed_repair_ordinals": []}],
    })
    assert issue.assignments[-1].system_check_outcomes == []
    assert "system_check_outcomes" not in issue.model_dump(exclude_defaults=True)["assignments"][0]
