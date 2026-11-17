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
                        mutate_on_refresh=False):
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


def run_scenario(harness, scenario: str, tmp_path: Path, monkeypatch,
                 fail_operation: str | None = None, status_case: str | None = None,
                 requirement_path: str | None = None,
                 extra_slugs: str | None = None, fail_once: str | None = None,
                 status_file: Path | None = None,
                 mutate_on_refresh: bool = False) -> dict:
    chrome = chrome_executable()
    if chrome is None:
        pytest.skip("Chrome/Chromium headless prerequisite is not installed")
    prepare_environment(
        monkeypatch, fail_operation=fail_operation, status_case=status_case,
        requirement_path=requirement_path, extra_slugs=extra_slugs,
        fail_once=fail_once, status_file=status_file,
        mutate_on_refresh=mutate_on_refresh)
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
        "join is horizontally between its branch centers",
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
    assert "extra node stays in its branch lane" in names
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
        assert "long output preview uses at most five lines including the marker" in names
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
