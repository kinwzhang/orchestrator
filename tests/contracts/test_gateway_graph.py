"""Causal timeline graph contract tests (W01-owned, R3-01).

The shared status node carries immediate incoming causal edges separately from
hierarchical containment. These tests pin the legacy default, the valid
fork/join and retry snapshots that W03 and W04 consume, and every invalid graph
shape the contract must refuse.
"""
from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from orch.contracts import GatewayNode, GatewayResponse, GatewayStatus

GRAPH_CASES = ("status_get_fork_join", "status_get_retry", "status_get_legacy")


def make_node(node_id: str, predecessors: list[str] | None = None, **overrides) -> GatewayNode:
    values = {
        "id": node_id,
        "parent_id": None,
        "visit_id": f"visit-{node_id}",
        "attempt_id": None,
        "stage": "PLAN",
        "kind": "stage",
        "state": "complete",
        "started_at": "2026-11-16T00:00:00+00:00",
        "completed_at": "2026-11-16T00:01:00+00:00",
        "output_refs": [],
    }
    if predecessors is not None:
        values["predecessor_ids"] = predecessors
    values.update(overrides)
    return GatewayNode(**values)


def make_status(nodes: list[GatewayNode], current: str | None = None) -> GatewayStatus:
    return GatewayStatus(
        run={
            "id": "run-1", "slug": "demo", "project_root": "/tmp/project",
            "requirement_path": "/tmp/project/requirement.md",
            "original_target_ref": "main", "baseline_commit": "b" * 40,
            "phase": "RUNNING", "stage": "PREPARE", "revision": "run:run-1:7",
            "planning_ready": True, "execution_approved": True,
            "delivery_accepted": False, "finally_finished": False,
            "blocked_reason": None,
        },
        nodes=nodes,
        current_node_id=current,
    )


def graph(cases, case_id: str) -> GatewayStatus:
    return GatewayStatus.model_validate(cases[case_id]["response"]["result"])


def test_every_graph_golden_case_is_a_protocol_valid_response(gateway_v1_cases):
    for case_id in GRAPH_CASES:
        case = gateway_v1_cases[case_id]
        assert case["request"]["operation"] == "status.get", case_id
        response = GatewayResponse.model_validate(case["response"])
        response.validate_result()
        assert response.error is None, case_id


def test_legacy_snapshot_defaults_to_empty_and_keeps_unknown_gaps(gateway_v1_cases):
    case = gateway_v1_cases["status_get_legacy"]
    assert all("predecessor_ids" not in node for node in case["response"]["result"]["nodes"])
    status = graph(gateway_v1_cases, "status_get_legacy")
    assert [node.predecessor_ids for node in status.nodes] == [[], []]
    # The default is materialized only when re-serialized; loading never invents edges.
    dumped = status.model_dump(mode="json")
    assert all(node["predecessor_ids"] == [] for node in dumped["nodes"])
    assert status.current_node_id == "stage-prepare"


def test_fork_join_snapshot_links_parallel_attempts_to_their_join(gateway_v1_cases):
    status = graph(gateway_v1_cases, "status_get_fork_join")
    nodes = {node.id: node for node in status.nodes}
    assert len(nodes) == len(status.nodes)
    assert nodes["stage-plan"].predecessor_ids == []
    # Both attempts fork from the same evidenced prerequisite, not from each other.
    assert nodes["attempt-review-a1"].predecessor_ids == ["stage-plan"]
    assert nodes["attempt-review-a2"].predecessor_ids == ["stage-plan"]
    # The joined stage references every evidenced prerequisite completion in order.
    assert nodes["stage-review-1"].predecessor_ids == [
        "attempt-review-a1", "attempt-review-a2"]
    assert nodes["stage-prepare-1"].predecessor_ids == ["stage-review-1"]
    # Containment is not a causal edge.
    assert nodes["attempt-review-a1"].parent_id == "stage-plan"
    # An open frontier never invents a future completion edge.
    assert nodes["placeholder-merge"].predecessor_ids == []
    assert nodes["placeholder-merge"].state == "future"
    assert status.current_node_id == "stage-prepare-1"


def test_retry_snapshot_follows_the_failed_attempt_and_reopens_a_new_visit(gateway_v1_cases):
    status = graph(gateway_v1_cases, "status_get_retry")
    nodes = {node.id: node for node in status.nodes}
    assert nodes["attempt-code-a1"].predecessor_ids == ["stage-plan"]
    assert nodes["attempt-code-a2"].predecessor_ids == ["attempt-code-a1"]
    assert nodes["attempt-code-a2"].kind == "retry"
    assert nodes["attempt-code-a2"].state == "failed"
    assert nodes["attempt-code-a3"].predecessor_ids == ["attempt-code-a2"]
    # Every attempt keeps its own durable identity; no visit is reused.
    assert len({node.visit_id for node in status.nodes}) == len(status.nodes)
    # Reopened stages are distinct visits, and the last stage is the joined successor.
    assert nodes["stage-review-2"].predecessor_ids == ["attempt-code-a3"]


def test_graph_schema_publishes_the_additive_field():
    from pathlib import Path

    fixtures = Path(__file__).resolve().parent / "fixtures" / "gateway_v1"
    schema = json.loads((fixtures / "graph.schema.json").read_text(encoding="utf-8"))
    node_schema = schema["$defs"]["GatewayNode"]
    field = node_schema["properties"]["predecessor_ids"]
    assert field["type"] == "array"
    assert field["items"]["type"] == "string"
    # A defaulted field is not required; missing legacy data loads as an empty list.
    assert "predecessor_ids" not in node_schema.get("required", [])
    # The generated schema is regenerated from the live contract, not hand edited.
    assert schema == GatewayStatus.model_json_schema()


def test_legacy_node_without_the_field_loads_with_the_default():
    node = GatewayNode(
        id="node-1", visit_id="v1", stage="PLAN", kind="stage", state="complete")
    assert node.predecessor_ids == []


def test_self_edge_is_refused():
    with pytest.raises(ValidationError, match="self-edge"):
        make_node("a", ["a"])


def test_duplicate_edge_is_refused():
    with pytest.raises(ValidationError, match="duplicate edge"):
        make_node("b", ["a", "a"])


def test_empty_predecessor_identifier_is_refused():
    with pytest.raises(ValidationError, match="non-empty strings"):
        make_node("b", [""])


def test_dangling_reference_is_refused():
    with pytest.raises(ValidationError, match="dangling predecessor"):
        make_status([make_node("a"), make_node("b", ["missing"])])


def test_directed_cycle_is_refused():
    with pytest.raises(ValidationError, match="directed cycle"):
        make_status([make_node("a", ["b"]), make_node("b", ["a"])])


def test_duplicate_node_identity_is_refused():
    with pytest.raises(ValidationError, match="unique ids"):
        make_status([make_node("a"), make_node("a")])


def test_current_node_must_reference_the_snapshot():
    with pytest.raises(ValidationError, match="current_node_id"):
        make_status([make_node("a")], current="missing")


def test_valid_linear_and_parallel_graphs_are_accepted():
    status = make_status(
        [make_node("a"), make_node("b", ["a"]), make_node("c", ["a"]),
         make_node("d", ["b", "c"])], current="d")
    assert [node.predecessor_ids for node in status.nodes] == [[], ["a"], ["a"], ["b", "c"]]


def test_shared_graph_fixture_exposes_all_timeline_roles(gateway_v1_graph_cases):
    assert set(gateway_v1_graph_cases) == {"baseline", "fork_join", "retry", "legacy"}
    for role, case in gateway_v1_graph_cases.items():
        assert case["request"]["operation"] == "status.get", role


def _plain(value):
    from collections.abc import Mapping
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    return value


def test_fake_transport_serves_each_graph_snapshot(gateway_fake_cli, gateway_v1_cases):
    import subprocess

    for case_id in GRAPH_CASES:
        handle = gateway_fake_cli(case_id)
        argv = [*handle.argv_prefix, "gateway", "request", "--input", "-"]
        request = _plain(gateway_v1_cases[case_id]["request"])
        result = subprocess.run(argv, check=False, input=json.dumps(request).encode("utf-8"),
                                capture_output=True, timeout=60)
        assert result.returncode == 0, result.stderr
        response = GatewayResponse.model_validate(json.loads(result.stdout))
        response.validate_result()
        expected = gateway_v1_cases[case_id]["response"]["result"]
        assert response.result["nodes"] == _plain(expected)["nodes"], case_id
