"""Real headless Chrome DOM tests for the delivered UI modules."""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
REPORTED_REQUIREMENT = (
    "/home/example/project/feature_requirement/"
    "20261026_redis_live_session_chart.md")
REPORTED_SLUG = "20261026-redis-live-session-chart"
WATCH_COLUMNS = [
    "Agent", "Status", "Attempt", "Provider", "Model", "Elapsed",
    "Last activity (local)", "Checks", "Output",
]


def chrome_executable() -> str | None:
    for name in CHROME_CANDIDATES:
        found = shutil.which(name)
        if found:
            return found
    return None


def prepare_environment(monkeypatch, *, fail_operation=None, status_case=None,
                        requirement_path=None, extra_slugs=None,
                        fail_once=None, status_file=None,
                        mutate_on_refresh=False, external_edit=None,
                        external_after_save=None, drop_feedback_version=False,
                        drop_run_revision=False, competing_write_after_save=None,
                        delay_operation=None, delay_seconds=None, delay_from=None):
    if fail_operation:
        monkeypatch.setenv("ORCH_FAKE_FAIL_OPERATION", fail_operation)
    else:
        monkeypatch.delenv("ORCH_FAKE_FAIL_OPERATION", raising=False)
    if status_case:
        monkeypatch.setenv("ORCH_FAKE_STATUS_CASE", status_case)
    else:
        monkeypatch.delenv("ORCH_FAKE_STATUS_CASE", raising=False)
    monkeypatch.delenv("ORCH_FAKE_WATCH_TEXT_FILE", raising=False)
    if requirement_path:
        monkeypatch.setenv("ORCH_FAKE_REQUIREMENT_PATH", requirement_path)
    else:
        monkeypatch.delenv("ORCH_FAKE_REQUIREMENT_PATH", raising=False)
    if extra_slugs:
        monkeypatch.setenv("ORCH_FAKE_EXTRA_SLUGS", extra_slugs)
    else:
        monkeypatch.delenv("ORCH_FAKE_EXTRA_SLUGS", raising=False)
    if fail_once:
        monkeypatch.setenv("ORCH_FAKE_FAIL_ONCE", fail_once)
    else:
        monkeypatch.delenv("ORCH_FAKE_FAIL_ONCE", raising=False)
    if status_file:
        monkeypatch.setenv("ORCH_FAKE_STATUS_FILE", str(status_file))
    else:
        monkeypatch.delenv("ORCH_FAKE_STATUS_FILE", raising=False)
    if mutate_on_refresh:
        monkeypatch.setenv("ORCH_FAKE_WATCH_MUTATE_ON_REFRESH", "1")
    else:
        monkeypatch.delenv("ORCH_FAKE_WATCH_MUTATE_ON_REFRESH", raising=False)
    if external_edit is not None:
        monkeypatch.setenv("ORCH_FAKE_FEEDBACK_EXTERNAL_EDIT", external_edit)
        monkeypatch.setenv("ORCH_FAKE_FEEDBACK_EXTERNAL_EDIT_AFTER_SAVE",
                           str(external_after_save or 0))
    else:
        monkeypatch.delenv("ORCH_FAKE_FEEDBACK_EXTERNAL_EDIT", raising=False)
        monkeypatch.delenv("ORCH_FAKE_FEEDBACK_EXTERNAL_EDIT_AFTER_SAVE",
                           raising=False)
    if drop_feedback_version:
        monkeypatch.setenv("ORCH_FAKE_FEEDBACK_GET_DROP_VERSION", "1")
    else:
        monkeypatch.delenv("ORCH_FAKE_FEEDBACK_GET_DROP_VERSION", raising=False)
    if drop_run_revision:
        monkeypatch.setenv("ORCH_FAKE_DROP_RUN_REVISION", "1")
    else:
        monkeypatch.delenv("ORCH_FAKE_DROP_RUN_REVISION", raising=False)
    if competing_write_after_save:
        monkeypatch.setenv("ORCH_FAKE_COMPETING_WRITE_AFTER_SAVE",
                           str(competing_write_after_save))
    else:
        monkeypatch.delenv("ORCH_FAKE_COMPETING_WRITE_AFTER_SAVE", raising=False)
    if delay_operation:
        monkeypatch.setenv("ORCH_FAKE_DELAY_OPERATION", delay_operation)
        monkeypatch.setenv("ORCH_FAKE_DELAY_SECONDS", str(delay_seconds or 1.5))
        monkeypatch.setenv("ORCH_FAKE_DELAY_FROM", str(delay_from or 1))
    else:
        monkeypatch.delenv("ORCH_FAKE_DELAY_OPERATION", raising=False)
        monkeypatch.delenv("ORCH_FAKE_DELAY_SECONDS", raising=False)
        monkeypatch.delenv("ORCH_FAKE_DELAY_FROM", raising=False)


def run_scenario(harness, scenario: str, tmp_path: Path, monkeypatch,
                 fail_operation: str | None = None, status_case: str | None = None,
                 requirement_path: str | None = None,
                 extra_slugs: str | None = None, fail_once: str | None = None,
                 status_file: Path | None = None,
                 mutate_on_refresh: bool = False,
                 external_edit: str | None = None,
                 external_after_save: int | None = None,
                 drop_feedback_version: bool = False,
                 drop_run_revision: bool = False,
                 competing_write_after_save: int | None = None,
                 delay_operation: str | None = None,
                 delay_seconds: float | None = None,
                 delay_from: int | None = None) -> dict:
    chrome = chrome_executable()
    if chrome is None:
        pytest.skip("Chrome/Chromium headless prerequisite is not installed")
    prepare_environment(
        monkeypatch, fail_operation=fail_operation, status_case=status_case,
        requirement_path=requirement_path, extra_slugs=extra_slugs,
        fail_once=fail_once, status_file=status_file,
        mutate_on_refresh=mutate_on_refresh, external_edit=external_edit,
        external_after_save=external_after_save,
        drop_feedback_version=drop_feedback_version,
        drop_run_revision=drop_run_revision,
        competing_write_after_save=competing_write_after_save,
        delay_operation=delay_operation, delay_seconds=delay_seconds,
        delay_from=delay_from)
    user_data = tmp_path / f"chrome-{scenario}"
    user_data.mkdir()
    url = f"{harness.base_url}/harness/runtime.html?scenario={scenario}"
    command = [
        chrome,
        "--headless",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        f"--user-data-dir={user_data}",
        "--virtual-time-budget=30000",
        "--dump-dom",
        url,
    ]
    completed = subprocess.run(
        command, capture_output=True, text=True, timeout=120, check=False)
    assert completed.returncode == 0, completed.stderr[-3000:]
    match = re.search(r'<pre id="results">(.*?)</pre>', completed.stdout, re.DOTALL)
    assert match, "The harness did not publish a result element"
    payload = json.loads(html.unescape(match.group(1)))
    assert payload.get("pass") is True, json.dumps(payload, indent=2)
    return payload


def node_ids(gateway_v1_graph_cases, role: str) -> list[str]:
    return [node["id"] for node in gateway_v1_graph_cases[role]["response"]["result"]["nodes"]]


def _plain(value):
    if isinstance(value, dict) or hasattr(value, "items"):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _node(node_id, stage, *, preds=(), kind="attempt", state="complete",
          attempt=None, visit=None, started="2026-11-16T00:00:00+00:00",
          completed="2026-11-16T00:01:00+00:00", outputs=()):
    return {
        "attempt_id": attempt,
        "completed_at": completed,
        "id": node_id,
        "kind": kind,
        "output_refs": list(outputs),
        "parent_id": None,
        "predecessor_ids": list(preds),
        "stage": stage,
        "started_at": started,
        "state": state,
        "visit_id": visit or node_id,
    }


def _ref(name, digest):
    return {"path": f"/tmp/orch-runs/run-1/round-1/handover/{name}",
            "sha256": digest * 64}


def failure_result(gateway_v1_graph_cases) -> dict:
    result = _plain(gateway_v1_graph_cases["fork_join"]["response"]["result"])
    result["nodes"] = [
        _node("stage-plan", "PLAN", preds=(), kind="stage", attempt="a1", visit="v1"),
        _node("attempt-review-a1", "REVIEW", preds=("stage-plan",),
              attempt="a1", state="complete"),
        _node("attempt-review-a2", "REVIEW", preds=("stage-plan",),
              attempt="a2", state="failed"),
        _node("attempt-escalation", "REVIEW", preds=("attempt-review-a2",),
              attempt="a2-escalation", state="failed"),
        _node("stage-review-1", "REVIEW", preds=("attempt-review-a1",),
              kind="stage", visit="visit-2"),
        _node("stage-prepare-1", "PREPARE", preds=("stage-review-1",),
              kind="stage", state="running", visit="visit-3", completed=None),
    ]
    result["current_node_id"] = "stage-prepare-1"
    return result


def tie_frontier_result(gateway_v1_graph_cases) -> dict:
    """Equal-length alternatives plus two concurrent current frontiers.

    The shared fork/join run fields, actions and activity are reused; only the
    evidenced node chain differs, so the browser exercises the documented tie
    and concurrent-frontier rules rather than a private result shape.
    """
    result = _plain(gateway_v1_graph_cases["fork_join"]["response"]["result"])
    result["nodes"] = [
        _node("stage-plan", "PLAN", preds=(), kind="stage", attempt="a1", visit="v1"),
        _node("attempt-alpha-a1", "REVIEW", preds=("stage-plan",),
              attempt="alpha-a1", started="2026-11-16T00:02:00+00:00"),
        _node("attempt-beta-b1", "REVIEW", preds=("stage-plan",),
              attempt="beta-b1", started="2026-11-16T00:02:00+00:00"),
        _node("stage-join-1", "REVIEW", preds=("attempt-alpha-a1", "attempt-beta-b1"),
              kind="stage", visit="visit-2"),
        _node("stage-active-a", "PREPARE", preds=("stage-join-1",),
              kind="stage", state="running", visit="visit-3",
              started="2026-11-16T00:05:00+00:00", completed=None),
        _node("stage-active-b", "PREPARE", preds=("stage-join-1",),
              kind="stage", state="running", visit="visit-4",
              started="2026-11-16T00:07:00+00:00", completed=None),
    ]
    result["current_node_id"] = None
    return result


def output_result(gateway_v1_graph_cases) -> dict:
    result = _plain(gateway_v1_graph_cases["fork_join"]["response"]["result"])
    refs = {
        "attempt-review-a1": _ref("w03-attempt-a1.md", "a"),
        "attempt-review-a2": _ref("w03-attempt-a2.md", "b"),
        "stage-review-1": _ref("verdict-review-1.md", "c"),
    }
    for node in result["nodes"]:
        node["output_refs"] = [refs[node["id"]]] if node["id"] in refs else []
    return result


def deep_result(gateway_v1_graph_cases) -> dict:
    result = _plain(gateway_v1_graph_cases["fork_join"]["response"]["result"])
    nodes = [_node("stage-plan", "PLAN", preds=(), kind="stage", attempt="a1", visit="v1")]
    previous = "stage-plan"
    for index in range(11):
        node_id = f"stage-chain-{index}"
        active = index == 10
        nodes.append(_node(
            node_id, f"CHAIN{index}", preds=(previous,), kind="attempt",
            attempt=f"chain-{index}", state="running" if active else "complete",
            started=f"2026-11-16T00:{index:02d}:00+00:00",
            completed=None if active else f"2026-11-16T00:{index:02d}:30+00:00"))
        if index % 3 == 1:
            nodes.append(_node(
                f"stage-branch-{index}", f"BRANCH{index}", preds=(previous,),
                attempt=f"branch-{index}", state="complete",
                started=f"2026-11-16T00:{index:02d}:10+00:00",
                completed=f"2026-11-16T00:{index:02d}:40+00:00"))
        previous = node_id
    result["nodes"] = nodes
    result["current_node_id"] = previous
    return result


def roster_result(gateway_v1_watch_cases, count: int) -> dict:
    result = _plain(
        gateway_v1_watch_cases["over_five_lines"]["response"]["result"])
    columns = ["Agent", "Status", "Attempt", "Provider", "Model", "Elapsed",
               "Last activity (local)", "Checks", "Output"]
    rows = []
    for index in range(count):
        if index == 0:
            output = json.dumps({
                "jsonrpc": "2.0", "method": "agent/output",
                "params": {"text": "unbroken-roster " + "x" * 900},
            })
        elif index == 1:
            output = "\n".join(f"roster line {line}" for line in range(1, 13))
        elif index == 2:
            output = ""
        else:
            output = f"agent-{index} finished its checks"
        rows.append({
            "attempt_id": f"attempt-{index}",
            "cells": [
                f"worker-agent-with-a-long-name-{index}", "running",
                f"attempt-{index}",
                f"very-long-provider-label-{index}-acme-international",
                f"extremely-long-model-identifier-{index}-preview-build",
                "1m 5s", "2026-11-17 11:09:59", "2/2", output,
            ],
            "logical_id": f"agent-{index}",
        })
    result["watch_snapshot"] = {"columns": columns, "rows": rows}
    result["watch_text"] = "\n".join(
        f"agent-{index} running" for index in range(count))
    return result


def feedback_status(feedback_cases, role: str) -> dict:
    """A feedback status projection over an evidenced NOTIFY gate.

    The shared golden supplies the authoritative context, document and answer.
    Only the evidenced node chain and the run phase are arranged so the current
    card is the NOTIFY gate, with an older same-label NOTIFY visit beside it.
    """
    result = _plain(feedback_cases[role]["response"]["result"])
    observation = result.get("testing_feedback")
    context = (observation or {}).get("context") or {
        "candidate_sha": "e" * 40,
        "cycle": 6,
        "node_id": "node-notify",
        "visit_id": "visit-notify-6",
    }
    nodes = [
        _node("stage-plan", "PLAN", preds=(), kind="stage", attempt="a1", visit="v1"),
        _node("node-notify-old", "NOTIFY", preds=("stage-plan",), kind="stage",
              state="complete", attempt="a-old", visit="visit-notify-old"),
        _node(context["node_id"], "NOTIFY", preds=("stage-plan",), kind="stage",
              state="human_required", attempt="a-notify",
              visit=context["visit_id"], completed=None),
    ]
    result["nodes"] = nodes
    result["current_node_id"] = context["node_id"]
    result["run"]["stage"] = "NOTIFY"
    result["run"]["phase"] = "AWAITING_TEST"
    return result


def dense_result(gateway_v1_graph_cases) -> dict:
    """Dense evidence graph: unequal forks, several joins, retry, failure and a
    long edge that must route around intervening node bodies."""
    result = _plain(gateway_v1_graph_cases["fork_join"]["response"]["result"])
    result["nodes"] = [
        _node("stage-plan", "PLAN", preds=(), kind="stage", attempt="a1", visit="v1"),
        _node("stage-design", "DESIGN", preds=("stage-plan",), kind="stage",
              attempt="d1", visit="v-design"),
        _node("attempt-a1", "CODE", preds=("stage-design",), attempt="a1"),
        _node("attempt-a2", "CODE", preds=("stage-design",), attempt="a2",
              state="failed"),
        _node("attempt-a2-retry", "CODE", preds=("attempt-a2",), kind="retry",
              attempt="a2-retry"),
        _node("attempt-b1", "CODE", preds=("stage-design",), attempt="b1"),
        _node("stage-join-1", "CHECK", preds=("attempt-a1", "attempt-b1"),
              kind="stage", visit="v-join-1"),
        _node("stage-join-2", "CHECK", preds=(
            "attempt-a1", "attempt-b1", "attempt-a2-retry"),
              kind="stage", visit="v-join-2"),
        _node("stage-review", "REVIEW", preds=("stage-join-1", "stage-join-2"),
              kind="stage", visit="v-review"),
        _node("attempt-review-long", "REVIEW", preds=(
            "stage-plan", "stage-review"), attempt="long-review"),
    ]
    result["current_node_id"] = "attempt-review-long"
    return result


def review_merge_result(gateway_v1_graph_cases) -> dict:
    """The actual reported local shape: upstream stage, REVIEW, two parallel
    reviewers, MERGE, the current NOTIFY and the recorded investigator branch."""
    result = _plain(gateway_v1_graph_cases["fork_join"]["response"]["result"])
    result["nodes"] = [
        _node("stage-upstream", "WORK", preds=(), kind="stage", attempt="a1",
              visit="v-upstream"),
        _node("stage-review", "REVIEW", preds=("stage-upstream",), kind="stage",
              attempt="r1", visit="v-review"),
        _node("attempt-code", "REVIEW", preds=("stage-review",), attempt="code",
              visit="v-code"),
        _node("attempt-docs", "REVIEW", preds=("stage-review",), attempt="docs",
              visit="v-docs"),
        _node("attempt-investigate", "REVIEW", preds=("stage-review",),
              attempt="investigate", state="failed", visit="v-investigate"),
        _node("stage-merge", "MERGE", preds=("attempt-code", "attempt-docs"),
              kind="stage", attempt="m1", visit="v-merge"),
        _node("stage-notify", "NOTIFY", preds=("stage-merge",), kind="stage",
              attempt="n1", visit="v-notify", state="complete"),
    ]
    result["current_node_id"] = "stage-notify"
    return result


def write_status(tmp_path: Path, name: str, result: dict) -> Path:
    path = tmp_path / f"{name}-status.json"
    path.write_text(json.dumps(result), encoding="utf-8")
    return path


def feedback_status_file(tmp_path: Path, name: str, feedback_cases, role: str) -> Path:
    return write_status(tmp_path, name, feedback_status(feedback_cases, role))


def suffix_result(gateway_v1_graph_cases) -> dict:
    """A hidden deep branch reachable only by a long edge from the root, so the
    router must leave the main spine and route around intervening bodies."""
    result = _plain(gateway_v1_graph_cases["fork_join"]["response"]["result"])
    nodes = [_node("stage-plan", "PLAN", preds=(), kind="stage", attempt="a1", visit="v1")]
    previous = "stage-plan"
    for index in range(3):
        node_id = f"stage-main-{index}"
        nodes.append(_node(node_id, f"MAIN{index}", preds=(previous,), kind="stage",
                           attempt=f"m{index}", visit=f"v-main-{index}"))
        previous = node_id
    nodes.append(_node("stage-side-entry", "SIDE", preds=("stage-plan",),
                       kind="stage", attempt="s0", visit="v-side-0"))
    nodes.append(_node("stage-side-deep", "SIDE", preds=(
        "stage-side-entry", "stage-main-1"), kind="stage", attempt="s1",
        visit="v-side-1"))
    nodes.append(_node("stage-final", "FINAL", preds=(
        "stage-main-2", "stage-side-deep"), kind="stage", attempt="f1",
        visit="v-final", state="running", completed=None))
    result["nodes"] = nodes
    result["current_node_id"] = "stage-final"
    return result


def derived_unequal_case(gateway_v1_graph_cases) -> dict:
    """A deeper fork branch built on the shared fork/join snapshot.

    The node shape and identifiers follow the shared golden case; only one
    evidence-valid extra attempt and the join's prerequisite list are added, so
    the browser geometry can be exercised with unequal branch depths without
    inventing a private result shape.
    """
    case = _plain(gateway_v1_graph_cases["fork_join"])
    nodes = case["response"]["result"]["nodes"]
    extra = {
        "attempt_id": "a1b",
        "completed_at": "2026-11-16T00:01:00+00:00",
        "id": "attempt-review-a1b",
        "kind": "attempt",
        "output_refs": [],
        "parent_id": "stage-plan",
        "predecessor_ids": ["attempt-review-a1"],
        "stage": "REVIEW",
        "started_at": "2026-11-16T00:00:00+00:00",
        "state": "complete",
        "visit_id": "attempt-review-a1b",
    }
    nodes.insert(2, extra)
    for node in nodes:
        if node["id"] == "stage-review-1":
            node["predecessor_ids"] = ["attempt-review-a1b", "attempt-review-a2"]
    return case["response"]["result"]


def test_ui_shell_vertical_graph_selection_next_and_legacy_refresh(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases):
    payload = run_scenario(ui_server, "shell", tmp_path, monkeypatch,
                           status_case="fork_join")
    assert all(item["ok"] for item in payload["results"])
    operations = [item["operation"] for item in ui_server.request_log()]
    assert "development.list" in operations
    assert "status.get" in operations
    assert operations.count("workflow.action") == 1
    fork = gateway_v1_graph_cases["fork_join"]["response"]["result"]
    assert fork["current_node_id"] == "stage-prepare-1"
    assert node_ids(gateway_v1_graph_cases, "fork_join") == [
        "stage-plan", "attempt-review-a1", "attempt-review-a2",
        "stage-review-1", "stage-prepare-1", "placeholder-merge"]


def test_fork_join_dom_draws_measured_connectors(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases):
    payload = run_scenario(ui_server, "graph_fork_join", tmp_path, monkeypatch,
                           status_case="fork_join")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "fork branches sit side by side on one row",
        "join sits below both branches",
        "longest evidenced path is the left-aligned spine",
        "dead-end branch stays right of the main spine",
        "spine join stays aligned with the left lane",
        "visible directed connector count matches evidence edges",
        "each connector starts at a measured predecessor bottom",
        "arrow marker definition is present",
        "no timeline node overlaps",
        "narrow layout scrolls horizontally instead of flattening causality",
    ):
        assert expected in names
    nodes = gateway_v1_graph_cases["fork_join"]["response"]["result"]["nodes"]
    by_id = {node["id"]: node for node in nodes}
    assert list(by_id["stage-review-1"]["predecessor_ids"]) == [
        "attempt-review-a1", "attempt-review-a2"]
    assert list(by_id["attempt-review-a1"]["predecessor_ids"]) == ["stage-plan"]


def test_unequal_depth_parallel_branches_converge(ui_server, tmp_path, monkeypatch,
                                                  gateway_v1_graph_cases):
    status_file = tmp_path / "unequal-status.json"
    status_file.write_text(
        json.dumps(derived_unequal_case(gateway_v1_graph_cases)), encoding="utf-8")
    payload = run_scenario(ui_server, "graph_unequal", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "branch with an extra node runs deeper" in names
    assert "longest deep branch becomes the left spine" in names
    assert "the shorter branch remains right of the spine" in names
    assert "unequal branches converge on the shared join" in names
    assert "six evidence connectors are drawn" in names
    assert "frontier has no fabricated successor" in names


def test_retry_and_legacy_graphs_use_shared_snapshots(ui_server, tmp_path, monkeypatch,
                                                      gateway_v1_graph_cases):
    run_scenario(ui_server, "graph_retry", tmp_path, monkeypatch, status_case="retry")
    assert [node["kind"] for node in gateway_v1_graph_cases["retry"]["response"]["result"]["nodes"]][1:4] == [
        "attempt", "retry", "retry"]
    run_scenario(ui_server, "graph_legacy", tmp_path, monkeypatch, status_case="legacy")
    legacy_nodes = gateway_v1_graph_cases["legacy"]["response"]["result"]["nodes"]
    assert all("predecessor_ids" not in node for node in legacy_nodes)


def test_node_selection_visibility_across_current_and_history(ui_server, tmp_path,
                                                              monkeypatch):
    run_scenario(ui_server, "graph_selection", tmp_path, monkeypatch,
                 status_case="fork_join")
    run_scenario(ui_server, "node_interaction_planner", tmp_path, monkeypatch)


def test_detail_and_status_layout_independent_scrolling(ui_server, tmp_path, monkeypatch):
    payload = run_scenario(ui_server, "status_panel", tmp_path, monkeypatch,
                           status_case="fork_join")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "node detail is to the right of the bounded timeline",
        "timeline does not take the whole width",
        "status panel is collapsed at first",
        "expanded status is capped at a quarter of the viewport",
        "timeline height is not consumed by the floating status",
        "narrow layout keeps horizontal graph scrolling",
    ):
        assert expected in names


@pytest.mark.parametrize(("fixture_role", "status_case", "scenario", "expected_lines"), [
    ("empty_output", "watch_empty", "watch_zero", 0),
    ("five_lines", "watch_five_lines", "watch_five", 5),
    ("over_five_lines", "watch_over_five_lines", "watch_over", 8),
])
def test_watch_table_output_previews_and_frozen_overlay(
        ui_server, tmp_path, monkeypatch, gateway_v1_watch_cases,
        fixture_role, status_case, scenario, expected_lines):
    payload = run_scenario(ui_server, scenario, tmp_path, monkeypatch,
                           status_case=status_case)
    snapshot = gateway_v1_watch_cases[fixture_role]["response"]["result"]["watch_snapshot"]
    assert list(snapshot["columns"]) == WATCH_COLUMNS
    assert payload["results"]
    if expected_lines == 8:
        text = snapshot["rows"][0]["cells"][-1]
        assert len(text.split("\n")) == 8
    if status_case == "watch_over_five_lines":
        names = {item["name"] for item in payload["results"] if item["ok"]}
        assert "long output preview uses one compact visual line" in names
        assert "long output is marked as compacted for display" in names
        assert "refresh cannot mutate the frozen overlay" in names
        assert "pointer movement into the overlay keeps it open" in names
        assert "Escape closes the overlay" in names


def test_legacy_status_labels_watch_table_unavailable(ui_server, tmp_path, monkeypatch):
    payload = run_scenario(ui_server, "watch_unavailable", tmp_path, monkeypatch,
                           status_case="legacy")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "legacy snapshot labels the watch table unavailable" in names
    assert "no invented table rows for a legacy snapshot" in names


def test_overlay_stays_frozen_while_table_refreshes(ui_server, tmp_path, monkeypatch):
    payload = run_scenario(ui_server, "overlay_refresh", tmp_path, monkeypatch,
                           status_case="watch_over_five_lines",
                           mutate_on_refresh=True)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "frozen overlay was not mutated by refresh" in names
    assert "table reflects a later observation" in names
    assert "reopened overlay uses the fresh observation" in names
    assert "refresh never advances the workflow" in names


def test_elapsed_policy_with_deterministic_clock(ui_server, tmp_path, monkeypatch):
    run_scenario(ui_server, "elapsed_running", tmp_path, monkeypatch,
                 status_case="fork_join")


def test_settings_archive_save_and_reload_without_selected_development(
        ui_server, tmp_path, monkeypatch):
    run_scenario(ui_server, "settings_archive_global", tmp_path, monkeypatch)
    archive_requests = [
        item for item in ui_server.request_log()
        if item["operation"] == "settings.archive.set"
    ]
    assert len(archive_requests) == 1
    request = archive_requests[0]
    assert request["run_id"] is None
    assert request["params"]["scope"] == "global"
    assert request["params"]["target_project"] is None
    assert request["params"]["archive_destination"] == "/tmp/archive-selected"
    assert request["expected_revision"]


def test_new_development_slug_paths_and_idempotent_retry(ui_server, tmp_path,
                                                         monkeypatch):
    run_scenario(ui_server, "new_development_slug", tmp_path, monkeypatch,
                 requirement_path=REPORTED_REQUIREMENT,
                 fail_once="development.create")
    creates = [
        item for item in ui_server.request_log()
        if item["operation"] == "development.create"
    ]
    assert len(creates) == 2
    assert creates[0]["request_id"] == creates[1]["request_id"]
    params = creates[1]["params"]
    assert params["slug"] == REPORTED_SLUG
    assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", params["slug"])
    assert params["requirement_path"] == REPORTED_REQUIREMENT
    assert params["project_root"] == "/tmp/project"
    assert creates[1]["run_id"] is None
    assert creates[1]["expected_revision"] == "registry:3"
    assert [item["operation"] for item in ui_server.request_log()].count(
        "conversation.start") == 1


def test_slug_collision_gets_distinct_valid_slug(ui_server, tmp_path, monkeypatch):
    run_scenario(ui_server, "slug_collision", tmp_path, monkeypatch,
                 requirement_path=REPORTED_REQUIREMENT,
                 extra_slugs=REPORTED_SLUG)
    creates = [
        item for item in ui_server.request_log()
        if item["operation"] == "development.create"
    ]
    assert len(creates) == 1
    assert creates[0]["params"]["slug"] == f"{REPORTED_SLUG}-2"
    assert creates[0]["params"]["requirement_path"] == REPORTED_REQUIREMENT


def test_new_development_chat_save_send_and_approval(ui_server, tmp_path, monkeypatch):
    run_scenario(ui_server, "new_development", tmp_path, monkeypatch)
    operations = [item["operation"] for item in ui_server.request_log()]
    for operation in ("development.create", "conversation.start", "answers.save",
                      "chat.send", "conversation.finish_planning", "conversation.exit",
                      "events.subscribe"):
        assert operation in operations
    assert operations.count("chat.send") == 1
    picks = [item for item in ui_server.request_log() if item["operation"] == "files.pick"]
    assert [item["params"]["kind"] for item in picks] == [
        "project_directory", "requirement_markdown"]


def test_settings_display_edit_catalog_and_archive_picker(ui_server, tmp_path, monkeypatch):
    run_scenario(ui_server, "settings", tmp_path, monkeypatch)
    operations = [item["operation"] for item in ui_server.request_log()]
    assert operations.count("settings.get") == 1
    assert operations.count("models.catalog") == 2
    assert operations.count("settings.models.set") == 1
    assert operations.count("settings.archive.set") == 1
    archive = next(item for item in ui_server.request_log()
                   if item["operation"] == "settings.archive.set")
    assert archive["run_id"] is None
    assert archive["params"]["archive_destination"] == "/tmp/archive-selected"


def test_model_capability_failure_popup_blocks_save(ui_server, tmp_path, monkeypatch):
    run_scenario(ui_server, "capability_failure", tmp_path, monkeypatch,
                 fail_operation="models.catalog")
    operations = [item["operation"] for item in ui_server.request_log()]
    assert "settings.models.set" not in operations


def test_failed_escalation_branch_stays_right_and_connected(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases):
    status_file = write_status(
        tmp_path, "failure", failure_result(gateway_v1_graph_cases))
    payload = run_scenario(ui_server, "spine_failure", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "main spine excludes the failed dead-end branch",
        "failed branch is right of the maintained spine",
        "failed escalation remains attached to its known predecessor",
        "connector from root to failed branch is drawn",
        "failed branch is labelled off the main path",
        "no fabricated successor is attached to the frontier",
    ):
        assert expected in names
    observed = [item for item in ui_server.request_log()
                if item["operation"] == "status.get"]
    assert observed and observed[0]["run_id"] == "run-1"


def test_equal_paths_and_concurrent_frontiers_are_deterministic(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases):
    status_file = write_status(
        tmp_path, "tie", tie_frontier_result(gateway_v1_graph_cases))
    payload = run_scenario(ui_server, "graph_tie_frontier", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "equal-length paths break the tie by stable id order",
        "chosen equal-length alternative becomes the left spine",
        "unchosen equal alternative stays right of the spine",
        "concurrent foreground picks the latest evidenced frontier",
        "other concurrent branch stays visible and labelled active",
        "concurrent branch stays right of the primary frontier",
        "refresh keeps equal-path lane assignment deterministic",
        "resize keeps equal-path lane assignment deterministic",
        "wide resize preserves the same spine and endpoint",
    ):
        assert expected in names


def test_scroll_and_selection_survive_refresh_and_async_detail(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases):
    status_file = write_status(
        tmp_path, "deep", deep_result(gateway_v1_graph_cases))
    payload = run_scenario(ui_server, "scroll_selection", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "deep graph scrolls vertically",
        "parallel branches force horizontal scrolling",
        "refresh preserves the timeline vertical viewport",
        "refresh preserves the timeline horizontal viewport",
        "refresh preserves the selected historical node",
        "selecting another node does not jump to the top",
        "explicit return selects the current node",
    ):
        assert expected in names


def test_recorded_markdown_output_viewer_uses_historical_attempt(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases):
    status_file = write_status(
        tmp_path, "outputs", output_result(gateway_v1_graph_cases))
    payload = run_scenario(ui_server, "node_output_viewer", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "viewer renders the historical attempt's own document",
        "viewer states the read is read-only",
        "opening output preserved the timeline viewport",
        "historical selection reads its own earlier attempt document",
        "viewer shows the newly selected attempt's content",
        "a node without recorded output shows an explicit unavailable state",
    ):
        assert expected in names
    reads = [item for item in ui_server.request_log()
             if item["operation"] == "node.output.read"]
    assert [item["params"]["document"]["path"] for item in reads] == [
        "/tmp/orch-runs/run-1/round-1/handover/w03-attempt-a1.md",
        "/tmp/orch-runs/run-1/round-1/handover/w03-attempt-a2.md",
    ]
    assert [item["expected_revision"] for item in reads] == [None, None]


@pytest.mark.parametrize("output_case", [
    "missing_file", "stale_document", "unrecorded_reference"])
def test_recorded_output_errors_are_reported_without_mutation(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases, output_case):
    monkeypatch.setenv("ORCH_FAKE_OUTPUT_CASE", output_case)
    status_file = write_status(
        tmp_path, "outputs", output_result(gateway_v1_graph_cases))
    payload = run_scenario(ui_server, "node_output_error", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "missing, stale or unrecorded output is reported inline" in names
    assert "output error does not open a workflow-changing popup" in names
    operations = [item["operation"] for item in ui_server.request_log()]
    assert operations.count("node.output.read") == 1
    assert "workflow.action" not in operations


def test_plan_header_action_reads_canonical_plan_and_revision(
        ui_server, tmp_path, monkeypatch):
    payload = run_scenario(ui_server, "plan_panel", tmp_path, monkeypatch,
                           status_case="plan_approved")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "approved-plan action sits on the development header line",
        "approved-plan action wraps accessibly on a narrow screen",
        "plan read uses the status canonical path",
        "plan read never guesses the project-root plan",
        "matching hash is labelled the approved revision",
        "plan viewer exposes the observed and approved hashes",
    ):
        assert expected in names
    reads = [item for item in ui_server.request_log()
             if item["operation"] == "files.read"]
    assert reads and reads[-1]["params"]["path"] == "/tmp/orch-gateway/plan.md"
    assert reads[-1]["expected_revision"] is None
    assert reads[-1]["run_id"] == "run-1"


def test_changed_plan_draft_is_not_labelled_approved(
        ui_server, tmp_path, monkeypatch):
    payload = run_scenario(ui_server, "plan_panel", tmp_path, monkeypatch,
                           status_case="plan_unapproved_draft")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "different current content is labelled an unapproved draft" in names
    assert "matching hash is labelled the approved revision" not in names


def test_unavailable_approval_identity_stays_honest(
        ui_server, tmp_path, monkeypatch):
    payload = run_scenario(ui_server, "plan_panel", tmp_path, monkeypatch,
                           status_case="plan_approval_unavailable")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "unavailable approval identity is not labelled approved" in names


def test_missing_plan_metadata_never_falls_back_to_project_root(
        ui_server, tmp_path, monkeypatch):
    payload = run_scenario(ui_server, "plan_panel", tmp_path, monkeypatch,
                           status_case="plan_missing")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "missing plan metadata makes no fallback read" in names
    assert "missing plan metadata is explained in place" in names
    operations = [item["operation"] for item in ui_server.request_log()]
    assert "files.read" not in operations


def test_plan_save_uses_observed_hash_and_never_claims_approval(
        ui_server, tmp_path, monkeypatch):
    payload = run_scenario(ui_server, "plan_save", tmp_path, monkeypatch,
                           status_case="plan_approved")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "plan save uses the observed document hash, never a zero hash" in names
    assert "saving changed content never claims approval" in names
    saves = [item for item in ui_server.request_log()
             if item["operation"] == "files.save"]
    assert saves and saves[0]["params"]["expected_document_sha256"] == "a" * 64
    assert saves[0]["params"]["path"] == "/tmp/orch-gateway/plan.md"


def test_stale_plan_save_reports_conflict_without_false_approval(
        ui_server, tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_FAKE_SAVE_STALE", "1")
    payload = run_scenario(ui_server, "plan_save_stale", tmp_path, monkeypatch,
                           status_case="plan_approved")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "stale save reports a typed conflict" in names
    assert "stale save keeps the previously observed revision" in names


def test_two_developments_read_their_own_canonical_plan(
        ui_server, tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_FAKE_STATUS_BY_RUN", json.dumps({
        "run-1": "status_get_plan_approved",
        "run-extra-1": "status_get_plan_unapproved_draft",
    }))
    monkeypatch.setenv("ORCH_FAKE_PLAN_PATH_BY_RUN", json.dumps({
        "run-1": "/tmp/orch-runs/run-1/.plans/demo/plan.md",
        "run-extra-1": "/tmp/orch-runs/run-extra-1/.plans/demo/plan.md",
    }))
    payload = run_scenario(ui_server, "plan_two_developments", tmp_path, monkeypatch,
                           extra_slugs="second-development")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "second development reads its own canonical plan" in names
    assert "first development reads only its own canonical plan" in names
    reads = [item["params"]["path"] for item in ui_server.request_log()
             if item["operation"] == "files.read"]
    assert reads == [
        "/tmp/orch-runs/run-extra-1/.plans/demo/plan.md",
        "/tmp/orch-runs/run-1/.plans/demo/plan.md",
    ]


def test_status_panel_shows_complete_roster_at_desktop_sizes(
        ui_server, tmp_path, monkeypatch, gateway_v1_watch_cases):
    status_file = write_status(
        tmp_path, "roster", roster_result(gateway_v1_watch_cases, 8))
    payload = run_scenario(ui_server, "status_compact", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for width, height in ((1440, 900), (1920, 1080)):
        assert f"status panel stays within a quarter viewport at {width}x{height}" in names
        assert f"all agent rows are visible without scrolling at {width}x{height}" in names
        assert f"long provider and model labels stay on one compact line at {width}x{height}" in names
        assert f"output preview is capped to one visual line at {width}x{height}" in names
        assert f"overlay retains the full unbroken observation at {width}x{height}" in names


def test_status_panel_grows_and_scrolls_on_short_screen(
        ui_server, tmp_path, monkeypatch, gateway_v1_watch_cases):
    status_file = write_status(
        tmp_path, "roster-large", roster_result(gateway_v1_watch_cases, 40))
    payload = run_scenario(ui_server, "status_small", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "short viewport grows the panel beyond the quarter cap",
        "grown panel remains bounded by the viewport",
        "collapse control stays reachable at a short viewport",
        "larger roster remains scrollable rather than silently clipped",
        "all larger-roster rows exist in the table",
        "the last agent row is reachable by scrolling",
        "grown panel can still be collapsed",
    ):
        assert expected in names


def test_late_output_reply_is_discarded_after_development_switch(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases):
    monkeypatch.setenv("ORCH_FAKE_OUTPUT_DELAY_MS", "600")
    status_file = write_status(
        tmp_path, "outputs", output_result(gateway_v1_graph_cases))
    payload = run_scenario(ui_server, "delayed_output_switch", tmp_path, monkeypatch,
                           status_file=status_file, extra_slugs="second-development")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "late output reply for the previous development is discarded" in names


def test_dense_routing_keeps_every_edge_visible_and_obstacle_free(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases):
    status_file = write_status(
        tmp_path, "dense", dense_result(gateway_v1_graph_cases))
    payload = run_scenario(ui_server, "graph_dense", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "dense graph renders every evidenced connection",
        "visible directed connector count matches evidence edges",
        "every relationship keeps its own visible arrowhead",
        "no routed segment passes through a node body",
        "incoming relationships use distinct arrival ports with arrow clearance",
        "unrelated collinear segments use separate tracks",
        "every measured crossing carries a visible bridge gap",
        "fork branches leave distinct source ports",
        "dense graph includes a long edge spanning several ranks",
        "retry and failed branches stay visible and connected",
        "selection never changes lane or port policy",
        "refresh preserves every routed edge and track",
        "narrow resize keeps the same routing policy",
        "scrolling with frequent rewrites keeps the viewport",
    ):
        assert expected in names


def test_long_side_edge_routes_around_spine_bodies(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases):
    status_file = write_status(
        tmp_path, "obstacle", suffix_result(gateway_v1_graph_cases))
    payload = run_scenario(ui_server, "graph_obstacle", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "side entry routes around the spine instead of through it",
        "deep join edge avoids intervening node bodies",
        "side branch stays right of the maintained spine",
        "side deep node converges on the final join",
    ):
        assert expected in names


def test_current_human_test_gate_offers_versioned_feedback(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    status_file = feedback_status_file(
        tmp_path, "feedback", gateway_v1_feedback_cases, "current")
    payload = run_scenario(ui_server, "feedback_gate", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "current human-test node is selected",
        "gate node says it is awaiting human testing",
        "testing feedback panel is visible",
        "planner chat controls are not offered at the human-test gate",
        "no Next button appears at the human-test gate",
        "feedback read sends the exact status gate identity",
        "editor loads the full canonical feedback document",
        "historical NOTIFY visit hides active controls",
        "historical NOTIFY visit is labelled read-only",
        "unsaved draft survives selection away and back",
        "auto refresh never overwrites the unsaved draft",
        "first save uses the observed canonical hash and prior version",
        "save reports a saved version, not submission or acceptance",
        "Send first saves changed text before submitting",
        "Send uses a testing-feedback purpose conversation with the gate context",
        "submit carries the exact durable saved version and conversation",
        "submitted feedback is labelled submitted but not accepted",
        "feedback actions never approve, accept, advance or dispatch",
    ):
        assert expected in names
    operations = [item["operation"] for item in ui_server.request_log()]
    assert operations.count("feedback.get") == 1
    assert operations.count("feedback.save") == 2
    assert operations.count("feedback.submit") == 1
    assert "workflow.action" not in operations
    assert "conversation.finish_planning" not in operations
    assert "answers.save" not in operations


def test_unavailable_human_test_identity_has_no_controls(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    status_file = feedback_status_file(
        tmp_path, "feedback-unavailable", gateway_v1_feedback_cases, "unavailable")
    payload = run_scenario(ui_server, "feedback_unavailable", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "no authoritative gate keeps the interaction hidden" in names
    assert "unavailable human-test identity is explained honestly" in names
    assert "no feedback read is invented for an unavailable gate" in names
    assert "unavailable gate offers no Next or Approve controls" in names


def test_feedback_first_creation_uses_zero_hash_and_absent_document(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    monkeypatch.setenv("ORCH_FAKE_FEEDBACK_GET_CASE", "get_empty")
    status_file = feedback_status_file(
        tmp_path, "feedback-absent", gateway_v1_feedback_cases, "current")
    payload = run_scenario(ui_server, "feedback_absent_document", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "absent canonical document is an empty coherent observation" in names
    assert "first creation uses the zero hash and no prior version" in names
    assert "first save starts at version one" in names


def test_feedback_save_works_when_model_capability_is_missing(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    status_file = feedback_status_file(
        tmp_path, "feedback-capability", gateway_v1_feedback_cases, "current")
    payload = run_scenario(ui_server, "feedback_capability", tmp_path, monkeypatch,
                           status_file=status_file,
                           fail_operation="conversation.start")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "Send saves before attempting a conversation" in names
    assert "capability failure does not claim submission" in names
    assert "capability failure preserves the saved and edited text" in names


def test_busy_feedback_conversation_preserves_saved_version(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    monkeypatch.setenv("ORCH_FAKE_FEEDBACK_SUBMIT_CASE", "input_busy")
    status_file = feedback_status_file(
        tmp_path, "feedback-busy", gateway_v1_feedback_cases, "current")
    payload = run_scenario(ui_server, "feedback_busy", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "busy submission reports the parked conversation honestly" in names
    assert "busy submission keeps the saved version and draft" in names
    assert "busy submission is not labelled submitted" in names


def test_stale_feedback_save_reports_conflict_and_keeps_draft(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    monkeypatch.setenv("ORCH_FAKE_FEEDBACK_SAVE_CASE", "stale_document")
    status_file = feedback_status_file(
        tmp_path, "feedback-stale", gateway_v1_feedback_cases, "current")
    payload = run_scenario(ui_server, "feedback_stale", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "stale feedback save reports a typed conflict" in names
    assert "stale save retains the unsaved draft" in names
    assert "reload after a conflict keeps the draft and refreshes the document" in names


def test_stale_gate_context_is_reported_without_lifecycle_change(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    monkeypatch.setenv("ORCH_FAKE_FEEDBACK_GET_CASE", "stale_context")
    status_file = feedback_status_file(
        tmp_path, "feedback-stale-context", gateway_v1_feedback_cases, "current")
    payload = run_scenario(ui_server, "feedback_stale_context", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "stale gate context is reported as a typed conflict" in names
    assert "stale gate context keeps the editor available without claiming current" in names


def test_restarted_browser_reloads_durable_feedback_version(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    status_file = feedback_status_file(
        tmp_path, "feedback", gateway_v1_feedback_cases, "current")
    run_scenario(ui_server, "feedback_gate", tmp_path, monkeypatch,
                 status_file=status_file)
    payload = run_scenario(ui_server, "feedback_reload", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "a restarted browser reloads the durable feedback text" in names
    assert "a restarted browser reloads the canonical saved version" in names


def test_delayed_feedback_reply_cannot_replace_another_development(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    monkeypatch.setenv("ORCH_FAKE_FEEDBACK_GET_DELAY_MS", "600")
    status_file = feedback_status_file(
        tmp_path, "feedback-delayed", gateway_v1_feedback_cases, "current")
    payload = run_scenario(ui_server, "feedback_delayed_switch", tmp_path, monkeypatch,
                           status_file=status_file, extra_slugs="second-development")
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "late feedback reply for the previous development cannot replace the new editor" in names


def test_review_merge_routing_is_direct_and_locally_traceable(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases):
    status_file = write_status(
        tmp_path, "review-merge", review_merge_result(gateway_v1_graph_cases))
    payload = run_scenario(ui_server, "routing_review_merge", tmp_path, monkeypatch,
                           status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "aligned upstream to REVIEW takes one direct segment",
        "clear aligned neighbor ports take one straight downward segment",
        "local offsets route in-gap with at most two bends",
        "REVIEW forks to both reviewers without detours",
        "two reviewer inputs reach MERGE on distinct arrival arrows",
        "MERGE inputs stay short and locally traceable",
        "MERGE to NOTIFY avoids a left gutter U-turn",
        "clear local paths never travel through a gutter",
        "recorded investigator branch remains attached",
        "routed bounds stay inside the scrollable canvas",
        "edge tracing emphasises its source and target",
        "edge tracing never recenters the timeline",
        "edge tracing releases its emphasis",
        "orthogonal route segments connect end to end",
        "no routed segment passes through a node body",
    ):
        assert expected in names


def test_external_edit_recovery_refreshes_hash_version_and_send(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    status_file = feedback_status_file(
        tmp_path, "feedback-recovery", gateway_v1_feedback_cases, "current")
    payload = run_scenario(
        ui_server, "feedback_recovery", tmp_path, monkeypatch,
        status_file=status_file,
        external_edit="# Testing feedback\n\nexternal edit one\n\nexternal edit two\n",
        external_after_save=1)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "recovery starts from the canonical saved version",
        "initial save records version two",
        "reload refreshes the hash even when no answer matches",
        "reload keeps the latest saved version independent of the hash",
        "external canonical text is shown without a false saved answer",
        "reload does not create a saved version",
        "save after recovery uses the refreshed hash and prior version",
        "save after recovery does not claim submission or acceptance",
        "Send after recovery submits the exact new version once",
        "recovery actions never approve or advance the workflow",
    ):
        assert expected in names
    operations = [item["operation"] for item in ui_server.request_log()]
    assert "workflow.action" not in operations
    assert "conversation.finish_planning" not in operations


def test_external_edit_keeps_dirty_draft_with_explicit_choice(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    status_file = feedback_status_file(
        tmp_path, "feedback-conflict", gateway_v1_feedback_cases, "current")
    payload = run_scenario(
        ui_server, "feedback_external_conflict", tmp_path, monkeypatch,
        status_file=status_file,
        external_edit="# Testing feedback\n\nexternal bytes while drafting\n",
        external_after_save=1)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "external bytes are observed without a matching answer",
        "reload retains a dirty draft instead of overwriting it",
        "external divergence offers an explicit keep or replace choice",
        "keeping the draft closes the conflict without discarding text",
        "replacing with canonical preserves recoverable draft history",
        "the replaced draft can be restored against the new base",
        "conflict handling never saves or approves automatically",
    ):
        assert expected in names


def test_legacy_feedback_metadata_blocks_null_version_retry(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    status_file = feedback_status_file(
        tmp_path, "feedback-legacy", gateway_v1_feedback_cases, "status_legacy")
    payload = run_scenario(
        ui_server, "feedback_legacy_metadata", tmp_path, monkeypatch,
        status_file=status_file, drop_feedback_version=True)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    assert "legacy metadata is reported as unknown, not version zero" in names
    assert "legacy unknown version blocks a null-version retry" in names
    assert "no save is attempted for unknown legacy metadata" in names
    assert "feedback.save" not in [item["operation"]
                                   for item in ui_server.request_log()]


def test_first_send_adopts_startup_authority_and_saves_next_version(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    status_file = feedback_status_file(
        tmp_path, "feedback-authority", gateway_v1_feedback_cases, "current")
    payload = run_scenario(ui_server, "feedback_authority_sequence",
                           tmp_path, monkeypatch, status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "initial browser authority matches the status observation",
        "first save request uses the observed pre-save authority",
        "first save applies its post-effect authority before returning",
        "Send awaits conversation startup authority before submitting",
        "startup cannot stale its own first Send",
        "Send submits exactly the durable saved version once",
        "save after Send uses current authority and advances one version",
        "the full sequence never needed a manual conflict reload",
    ):
        assert expected in names
    log = ui_server.request_log()
    saves = [item for item in log if item["operation"] == "feedback.save"]
    starts = [item for item in log if item["operation"] == "conversation.start"]
    submits = [item for item in log if item["operation"] == "feedback.submit"]
    assert [item["expected_revision"] for item in saves] == [
        "run:run-1:7", "run:run-1:9"]
    assert [item["expected_revision"] for item in starts] == ["run:run-1:8"]
    assert [item["expected_revision"] for item in submits] == ["run:run-1:9"]
    state = json.loads((ui_server.fake_dir / "feedback.json").read_text(encoding="utf-8"))
    versions = state["versions"]
    assert [version["version"] for version in versions] == [1, 2, 3]
    assert versions[1]["delivery"] == "submitted"
    assert versions[1]["text"] == "authority sequence version one"
    assert versions[2]["delivery"] == "saved"
    assert versions[2]["text"] == "authority sequence version two"
    assert "workflow.action" not in [item["operation"] for item in log]


def test_duplicate_feedback_clicks_reuse_one_action_and_conversation(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    status_file = feedback_status_file(
        tmp_path, "feedback-duplicate", gateway_v1_feedback_cases, "current")
    payload = run_scenario(ui_server, "feedback_authority_duplicate",
                           tmp_path, monkeypatch, status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "duplicate Save clicks issue one write",
        "duplicate Send clicks issue one submission",
        "existing conversation is reused without another startup",
        "background status refresh cannot regress authority",
        "duplicate controls never duplicate a model turn",
    ):
        assert expected in names
    log = ui_server.request_log()
    assert len([item for item in log if item["operation"] == "feedback.save"]) == 2
    assert len([item for item in log if item["operation"] == "feedback.submit"]) == 2
    assert len([item for item in log if item["operation"] == "conversation.start"]) == 1
    submit_ids = [item["request_id"] for item in log
                  if item["operation"] == "feedback.submit"]
    assert len(set(submit_ids)) == 2


def test_competing_writer_requires_reload_then_explicit_save(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    status_file = feedback_status_file(
        tmp_path, "feedback-authority-conflict", gateway_v1_feedback_cases, "current")
    payload = run_scenario(
        ui_server, "feedback_authority_conflict", tmp_path, monkeypatch,
        status_file=status_file, competing_write_after_save=1)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "successful prior Save remains durable before the conflict",
        "a genuine competing writer refuses the stale effect",
        "stale authority keeps the durable saved version",
        "stale authority keeps the unsaved draft and base",
        "stale authority grants no new mutation authority",
        "Reload refreshes run authority, hash and latest version",
        "Reload keeps the draft for explicit reconciliation",
        "explicit Save after Reload uses refreshed authority without a loop",
        "conflict recovery never auto-submits or approves",
    ):
        assert expected in names
    log = ui_server.request_log()
    saves = [item for item in log if item["operation"] == "feedback.save"]
    assert [item["expected_revision"] for item in saves] == [
        "run:run-1:7", "run:run-1:8", "run:run-1:9"]
    state = json.loads((ui_server.fake_dir / "feedback.json").read_text(encoding="utf-8"))
    assert [version["version"] for version in state["versions"]] == [1, 2, 3]
    assert state["versions"][1]["text"] == "conflict durable version one"
    assert state["versions"][2]["text"] == "conflict retained draft two"
    assert not [item for item in log if item["operation"] == "feedback.submit"]
    assert not [item for item in log if item["operation"] == "workflow.action"]


def test_missing_run_authority_never_invents_a_mutation_token(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    status_file = feedback_status_file(
        tmp_path, "feedback-authority-legacy", gateway_v1_feedback_cases, "current")
    payload = run_scenario(
        ui_server, "feedback_authority_legacy", tmp_path, monkeypatch,
        status_file=status_file, drop_run_revision=True)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "a read without run authority is not guessed as a token",
        "unknown run authority disables dependent mutations",
        "unknown authority sends no save or submission",
        "explicit Reload still cannot invent missing authority",
        "legacy authority never approves, advances or dispatches",
    ):
        assert expected in names
    log = ui_server.request_log()
    assert not [item for item in log if item["operation"] == "feedback.save"]
    assert not [item for item in log if item["operation"] == "feedback.submit"]
    assert not [item for item in log if item["operation"] == "conversation.start"]


def test_late_reload_observation_cannot_replace_newer_save(
        ui_server, tmp_path, monkeypatch, gateway_v1_feedback_cases):
    status_file = feedback_status_file(
        tmp_path, "feedback-authority-delayed", gateway_v1_feedback_cases, "current")
    payload = run_scenario(
        ui_server, "feedback_authority_delayed_read", tmp_path, monkeypatch,
        status_file=status_file, delay_operation="feedback.get",
        delay_seconds=1.6, delay_from=2)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "delayed-read baseline save uses current authority",
        "save after an in-flight reload uses current authority",
        "late reload observation never replaces newer authority",
        "late reload observation never replaces saved bytes",
        "late reload observation never replaces saved version",
        "late reload observation keeps authority current",
        "late reload observation leaves Save available",
        "explicit reload after a discarded reply still refreshes",
        "delayed observation never duplicates a write or model turn",
    ):
        assert expected in names
    log = ui_server.request_log()
    saves = [item for item in log if item["operation"] == "feedback.save"]
    assert [item["expected_revision"] for item in saves] == [
        "run:run-1:7", "run:run-1:8"]
    state = json.loads((ui_server.fake_dir / "feedback.json").read_text(encoding="utf-8"))
    assert [version["version"] for version in state["versions"]] == [1, 2, 3]
    assert state["versions"][2]["text"] == "delayed read version two"
    assert not [item for item in log if item["operation"] == "workflow.action"]


def test_reported_cycle_seven_graph_has_no_left_detour_or_false_join(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases):
    status_file = write_status(
        tmp_path, "cycle7-reported", review_merge_result(gateway_v1_graph_cases))
    payload = run_scenario(ui_server, "routing_cycle7_reported",
                           tmp_path, monkeypatch, status_file=status_file)
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "every reported cycle-seven relationship is present",
        "reported fork and join relationships never travel through a gutter",
        "reported local relationships stay short and traceable",
        "no reported relationship turns left of its own endpoints",
        "MERGE to NOTIFY has no left-viewport U-turn",
        "both reviewers reach MERGE on their own visible arrowhead",
        "recorded investigator branch remains attached and directed",
        "reported graph keeps connectors visible at the scroll origin",
        "reported graph keeps every arrowhead after horizontal scrolling",
        "selection does not change the reported route policy",
        "refresh does not change the reported route policy",
        "narrow resize keeps the reported route policy",
        "reported routes and arrowheads stay inside the scrollable canvas",
        "wide resize restores the same reported route policy",
    ):
        assert expected in names
    log = ui_server.request_log()
    assert not [item for item in log if item["operation"] == "workflow.action"]



def test_retained_production_history_does_not_reserve_unused_gutters(
        ui_server, tmp_path, monkeypatch, gateway_v1_graph_cases):
    from orch.contracts import RunState
    try:
        from orch.reporting import gateway_nodes
    except ImportError:
        pytest.skip(
            "W04-owned production-history projection is not present in this "
            "worker checkout; the integrated candidate exercises this scenario")

    history = json.loads((Path(__file__).parent / "fixtures"
                          / "retained_timeline_history.json").read_text())
    nodes = gateway_nodes(RunState(**history["state"]), history["events"])
    result = _plain(gateway_v1_graph_cases["fork_join"]["response"]["result"])
    result["nodes"] = [node.model_dump(mode="json") for node in nodes]
    # Use the evidenced final NOTIFY rather than assuming an ordinal forever.
    result["current_node_id"] = next(node.id for node in reversed(nodes)
                                     if node.kind == "stage" and node.stage == "NOTIFY")
    status_file = write_status(tmp_path, "retained-production-history", result)
    payload = run_scenario(ui_server, "routing_retained_history", tmp_path,
                           monkeypatch, status_file=status_file)
    assert payload["pass"]
    names = {item["name"] for item in payload["results"] if item["ok"]}
    for expected in (
        "retained history has every original node",
        "main spine does not reserve gutters for every historical edge",
        "both current reviewers follow their actual stage row",
        "current reviewer joins locally instead of across old history",
        "cross-cycle worker input stays traceable in its necessary gutter",
        "MERGE join keeps distinct arrival arrows for both reviewers",
        "CHECK join keeps all four recorded predecessors",
        "CHECK join keeps four distinct arrival arrows",
        "CHECK join horizontals never share a track",
        "CHECK arrivals never cut across a peer arrival stub",
        "CHECK join members never cross each other",
        "selecting the repaired reviewer keeps the route policy",
        "refresh preserves the repaired route policy",
        "narrow layout keeps every retained node",
        "narrow resize keeps the repaired route policy",
        "wide resize restores the repaired route policy",
    ):
        assert expected in names
