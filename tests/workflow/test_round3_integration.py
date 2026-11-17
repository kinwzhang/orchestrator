"""Round-three accounting audit, gateway and retention integration tests."""
from __future__ import annotations

import json
from pathlib import Path

from orch.accounting_audit import (
    audit_is_current,
    compute_audit,
    evidence_digest,
    load_audit,
)
from orch.cli import main
from orch.contracts import (
    AssignmentState,
    Discussion,
    FeatureSpec,
    IssueState,
    Manifest,
    RepairOutcome,
    RunState,
    WorkerSpec,
    write_markdown,
)
from orch.reporting import gateway_agent_activity, gateway_nodes, gateway_planner_sessions
from orch.store import StateStore, atomic_write


def _state(**updates) -> RunState:
    values = {"run_id": "demo-1", "slug": "demo", "phase": "RUNNING", "stage": "WORK"}
    values.update(updates)
    return RunState(**values)


def _gateway_run(tmp_path: Path) -> tuple[StateStore, Path]:
    store = StateStore(tmp_path / "state")
    plan = tmp_path / "plan"
    plan.mkdir()
    write_markdown(plan / "feature.md", FeatureSpec(
        slug="demo", target_project=tmp_path, requirement=tmp_path / "requirement.md"))
    write_markdown(plan / "discussion.md", Discussion(ready=True))
    write_markdown(plan / "manifest.md", Manifest(
        slug="demo", branch="feature/demo", workers=[
            WorkerSpec(id="w1", title="w1", instruction="workers/w1.md",
                       allowed_paths=["src/**"])]))
    atomic_write(plan / "workers" / "w1.md", "# w1\n")
    atomic_write(plan / "requirement.md", "# Requirement\n")
    atomic_write(tmp_path / "requirement.md", "# Requirement\n")
    (store.data_dir / "features").mkdir(parents=True)
    (store.data_dir / "features" / "demo.json").write_text(json.dumps({
        "slug": "demo", "run_id": "demo-1", "repo": str(tmp_path),
        "plan": str(plan), "status": "ready"}), encoding="utf-8")
    atomic_write(store.run_dir("demo-1") / "state.json", _state().model_dump_json())
    store.save(_state())
    return store, plan


def _request(store: StateStore, operation: str, params=None, *, run_id="demo-1",
             revision=None, request_id="11111111-1111-4111-8111-111111111111"):
    payload = {"version": 1, "request_id": request_id, "operation": operation,
               "run_id": run_id, "expected_revision": revision, "params": params or {}}
    path = store.data_dir / "request.json"
    atomic_write(path, json.dumps(payload))
    return path


def test_clean_audit_binds_outcomes_and_persists_report(tmp_path):
    outcome = RepairOutcome(assignment_id="i-0", repair_ordinal=1,
                            outcome="unsuccessful", review_transaction="t1",
                            reviewer_role="code", charged_failed_repair=True,
                            charged_review_round=True)
    state = _state(issues={
        "i": IssueState(id="i", worker="w1", root_issue_id="i", status="in_repair",
                        assignments=[AssignmentState(
                            assignment_id="i-0", repairs=1, failed_repairs=1,
                            review_rounds=1, assessed_repairs=1,
                            failed_repair_ordinals=[1], outcomes=[outcome])]),
    })
    store = StateStore(tmp_path / "state")
    store.save(state)
    audit, report = compute_audit(store, store.load("demo-1"), candidate_commit="a" * 40)
    assert audit.result == "clean"
    assert report.is_file()
    assert "Repairs" not in report.read_text()  # report uses exact counter keys
    assert audit.expected_counts["repairs:i-0"] == 1
    assert audit.recorded_counts["failed_repairs:i-0"] == 1
    assert load_audit(store, "demo-1").audit_id == audit.audit_id
    assert audit_is_current(store, store.load("demo-1"), audit)


def test_audit_detects_unsupported_increment_and_duplicate_charge(tmp_path):
    state = _state(issues={
        "i": IssueState(id="i", worker="w1", root_issue_id="i", status="in_repair",
                        assignments=[AssignmentState(
                            assignment_id="i-0", repairs=2, failed_repairs=2,
                            review_rounds=0, failed_repair_ordinals=[1, 1])]),
    })
    store = StateStore(tmp_path / "state")
    store.save(state)
    audit, _ = compute_audit(store, state, candidate_commit="a" * 40)
    kinds = {item.kind for item in audit.discrepancies}
    assert audit.result == "discrepant"
    assert "duplicate_failed_charge" in kinds
    assert "failed_charge_mismatch" in kinds
    # No retained outcome, dispatch or check evidence proves the expected
    # count, so absence is reported as inconclusive rather than an expected zero.
    assert "counter_outcome_mismatch" not in kinds
    assert "repairs:i-0" not in audit.expected_counts


def test_audit_invalidates_when_relevant_evidence_changes(tmp_path):
    state = _state()
    store = StateStore(tmp_path / "state")
    store.save(state)
    audit, _ = compute_audit(store, state, candidate_commit="a" * 40)
    assert audit_is_current(store, state, audit)
    store.event("demo-1", "dispatch_intent", agent="w1", attempt="w1-1-1")
    assert not audit_is_current(store, store.load("demo-1"), audit)
    assert evidence_digest(store.load("demo-1"), store.events("demo-1")) != audit.evidence_digest


def test_audit_detects_retained_worker_redispatched(tmp_path):
    state = _state(issues={}, workers={"w1": {"status": "running", "attempt": 1,
                                            "attempt_id": "w1-1-1"}})
    state.artifacts["worker_continuation"] = json.dumps({
        "w1": {"continuation": "retain_complete", "retained_handover": "h.md",
               "reviewed_commit": "b" * 40, "retained_content_hashes": {}}})
    store = StateStore(tmp_path / "state")
    store.save(state)
    store.event("demo-1", "feature_reopened", notes="n.md")
    store.event("demo-1", "dispatch_intent", agent="w1", attempt="w1-2-1")
    audit, _ = compute_audit(store, state, candidate_commit="a" * 40)
    kinds = {item.kind for item in audit.discrepancies}
    assert "retained_worker_redispatched" in kinds
    assert "retention_redispatched" in kinds


def test_planner_sessions_and_activity_use_terminal_evidence_only(tmp_path):
    state = _state(workers={"planner": {"status": "done", "attempt": 1,
                                        "attempt_id": "planner-1-1",
                                        "started_at": "2026-11-16T00:00:00+00:00"}})
    store = StateStore(tmp_path / "state")
    store.save(state)
    store.event("demo-1", "dispatch_intent", agent="planner", attempt="planner-1-1",
                role="planner")
    events = store.events("demo-1")
    sessions = gateway_planner_sessions(state, events)
    assert sessions[0]["attempt_id"] == "planner-1-1"
    assert sessions[0]["completed_at"] is None
    activity = gateway_agent_activity(state, events)
    # A persisted terminal worker status is shown, but no completion time is
    # invented without a durable terminal event.
    assert activity[0]["status"] == "done"
    assert activity[0]["completed_at"] is None
    store.event("demo-1", "process_completed", agent="planner", attempt="planner-1-1",
                exit_code=0)
    state = store.load("demo-1")
    sessions = gateway_planner_sessions(state, store.events("demo-1"))
    assert sessions[0]["completed_at"] is not None
    activity = gateway_agent_activity(state, store.events("demo-1"))
    assert activity[0]["status"] == "done"


def test_gateway_nodes_distinguish_attempts_and_placeholders(tmp_path):
    state = _state(stage="CHECK")
    store = StateStore(tmp_path / "state")
    store.save(state)
    store.event("demo-1", "transition", phase="RUNNING", stage="WORK", cycle=1)
    store.event("demo-1", "dispatch_intent", agent="w1", attempt="w1-1-1", role="worker")
    store.event("demo-1", "agent_completed", agent="w1", attempt="w1-1-1")
    events = store.events("demo-1")
    nodes = gateway_nodes(state, events)
    attempt = next(node for node in nodes if node.kind == "attempt")
    assert attempt.state == "complete"
    assert attempt.attempt_id == "w1-1-1"
    assert any(node.kind == "placeholder" and node.state == "future" for node in nodes)


def test_gateway_status_read_is_pure_and_exposes_run_revision(tmp_path, capsys):
    store, _ = _gateway_run(tmp_path)
    before = (store.run_dir("demo-1") / "state.json").read_bytes()
    path = _request(store, "status.get")
    code = main(["--data-dir", str(store.data_dir), "gateway", "request", "--input",
                 str(path)])
    captured = capsys.readouterr()
    assert code == 0, (captured.out, captured.err)
    response = json.loads(captured.out)
    assert response["result"]["run"]["revision"] == "run:demo-1:1"
    assert response["result"]["run"]["stage"] == "WORK"
    assert (store.run_dir("demo-1") / "state.json").read_bytes() == before


def test_gateway_status_exposes_structured_watch_snapshot(tmp_path, capsys):
    store, _ = _gateway_run(tmp_path)
    state = store.load("demo-1")
    state.workers = {"w1": {
        "status": "running", "attempt": 2, "attempt_id": "w1-1-2",
        "started_at": "2026-11-16T00:00:00+00:00",
        "activity": "2026-11-16T00:00:00+00:00", "provider": "stub",
        "model": "fake", "checks": "pass", "log": "",
    }}
    store.save(state)
    store.event("demo-1", "process_completed", agent="w1", attempt="w1-1-2",
                exit_code=0, duration_seconds=12.5)
    before = (store.run_dir("demo-1") / "state.json").read_bytes()
    path = _request(store, "status.get")
    assert main(["--data-dir", str(store.data_dir), "gateway", "request", "--input",
                 str(path)]) == 0
    response = json.loads(capsys.readouterr().out)
    snapshot = response["result"]["watch_snapshot"]
    assert snapshot["columns"] == ["Agent", "Status", "Attempt", "Provider", "Model",
                                   "Elapsed", "Last activity (local)", "Checks", "Output"]
    assert snapshot["rows"][0]["logical_id"] == "w1"
    assert snapshot["rows"][0]["attempt_id"] == "w1-1-2"
    assert snapshot["rows"][0]["cells"][1] == "done"
    assert float(snapshot["rows"][0]["cells"][5]) == 12.5
    assert len(snapshot["rows"][0]["cells"]) == 9
    # Reading status never saves state or advances the workflow.
    assert (store.run_dir("demo-1") / "state.json").read_bytes() == before


def test_gateway_stale_revision_and_unknown_operation_exit_codes(tmp_path, capsys):
    store, _ = _gateway_run(tmp_path)
    path = _request(store, "workflow.action", {"action": "pause", "notes_document": None},
                    revision="run:demo-1:99")
    code = main(["--data-dir", str(store.data_dir), "gateway", "request", "--input",
                 str(path)])
    captured = capsys.readouterr()
    assert code == 3
    assert json.loads(captured.out)["error"]["code"] == "stale_revision"
    bad = store.data_dir / "bad.json"
    atomic_write(bad, json.dumps({"version": 1, "request_id": "not-a-uuid",
                                  "operation": "status.get", "run_id": "demo-1",
                                  "expected_revision": None, "params": {}}))
    code = main(["--data-dir", str(store.data_dir), "gateway", "request", "--input",
                 str(bad)])
    assert code == 2


def test_gateway_mutation_replay_returns_original_response(tmp_path, capsys):
    store, _ = _gateway_run(tmp_path)
    current = store.load("demo-1")
    path = _request(store, "answers.save", {
        "question_id": "Q001", "raw_response": "line one\n\nline two\n",
        "prior_answer_version": None, "expected_document_sha256": "0" * 64},
        revision=f"run:demo-1:{current.revision}")
    args = ["--data-dir", str(store.data_dir), "gateway", "request", "--input", str(path)]
    assert main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["result"]["answer"]["raw_response"] == "line one\n\nline two\n"
    revision = first["revision"]
    # Same request identity is replayed rather than re-executed.
    assert main(args) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["replayed"] is True
    assert second["result"] == first["result"]
    assert revision == second["revision"]


def test_gateway_events_replays_journal_and_ends(tmp_path, capsys):
    store, _ = _gateway_run(tmp_path)
    store.event("demo-1", "transition", phase="RUNNING", stage="WORK", cycle=1)
    path = _request(store, "events.subscribe", {"source": "journal",
                                                "conversation_id": None, "after": None})
    assert main(["--data-dir", str(store.data_dir), "gateway", "events", "--input",
                 str(path)]) == 0
    frames = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert frames[0]["kind"] == "open"
    assert frames[-1]["kind"] == "end"
    assert any(frame["kind"] == "event" and frame["payload"]["type"] == "transition"
               for frame in frames)


def test_gateway_development_list_and_settings_reads(tmp_path, capsys):
    store, _plan = _gateway_run(tmp_path)
    path = _request(store, "development.list", run_id=None)
    assert main(["--data-dir", str(store.data_dir), "gateway", "request", "--input",
                 str(path)]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["result"]["developments"][0]["id"] == "demo-1"
    path = _request(store, "settings.get", {"scope": "repo",
                                            "target_project": str(tmp_path)},
                    run_id=None)
    assert main(["--data-dir", str(store.data_dir), "gateway", "request", "--input",
                 str(path)]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["result"]["scope"] == "repo"
    assert settings["result"]["config_revision"].startswith("config:")


def test_gateway_files_read_and_save_round_trip(tmp_path, capsys):
    import hashlib

    store, plan = _gateway_run(tmp_path)
    requirement = plan / "requirement.md"
    read = _request(store, "files.read", {"kind": "requirement",
                                          "path": str(requirement)})
    assert main(["--data-dir", str(store.data_dir), "gateway", "request", "--input",
                 str(read)]) == 0
    result = json.loads(capsys.readouterr().out)["result"]
    assert result["editable"] is True
    digest = hashlib.sha256(requirement.read_bytes()).hexdigest()
    state = store.load("demo-1")
    save = _request(store, "files.save", {
        "kind": "requirement", "path": str(requirement),
        "text": "# Requirement\n\nUpdated.\n", "expected_document_sha256": digest},
        revision=f"run:demo-1:{state.revision}")
    assert main(["--data-dir", str(store.data_dir), "gateway", "request", "--input",
                 str(save)]) == 0
    assert requirement.read_text(encoding="utf-8").endswith("Updated.\n")


def test_ui_command_starts_the_loopback_console(tmp_path, monkeypatch, capsys):
    store, _ = _gateway_run(tmp_path)
    captured = {}

    def fake_serve_ui(*, data_dir, host, port):
        captured.update({"data_dir": data_dir, "host": host, "port": port})

    monkeypatch.setattr("orch.ui.serve_ui", fake_serve_ui)
    code = main(["--data-dir", str(store.data_dir), "ui", "--host", "127.0.0.1",
                 "--port", "0"])
    assert code == 0
    assert captured["host"] == "127.0.0.1"
    assert captured["data_dir"] == store.data_dir


def test_validate_package_draft_never_claims_readiness(tmp_path, capsys):
    plan, _ = tmp_path / "plan", None
    plan.mkdir()
    write_markdown(plan / "feature.md", FeatureSpec(
        slug="demo", target_project=tmp_path, requirement=plan / "requirement.md"))
    write_markdown(plan / "discussion.md", Discussion(ready=False,
                                                     blocking_questions=["Q1"]))
    write_markdown(plan / "manifest.md", Manifest(
        slug="demo", branch="feature/demo", workers=[
            WorkerSpec(id="w1", title="w1", instruction="workers/w1.md",
                       allowed_paths=["src/**"])]))
    for name, text in {"requirement.md": "# R\n",
                       "plan.md": "# Plan\n\n" + "\n\n".join(
                           f"## {title}\n\nContent." for title in (
                               "Status and requirement-gap assessment",
                               "Scope and decisions",
                               "Repository assessment and retained work",
                               "Delivery order and exact ownership",
                               "Interfaces",
                               "Acceptance criteria",
                               "Verification and operator acceptance",
                               "Risks and continuation")) + "\n",
                       "reviewer.md": "# C\n", "doc-reviewer.md": "# D\n"}.items():
        atomic_write(plan / name, text)
    atomic_write(plan / "workers" / "w1.md", "# W\n")
    code = main(["validate", "package", str(plan), "--draft"])
    assert code == 0
    assert "Valid package" in capsys.readouterr().out


# -- R3 causal timeline projection ------------------------------------------


def _events(store: StateStore) -> list[dict]:
    return store.events("demo-1")


def _node(nodes, node_id):
    return next(node for node in nodes if node.id == node_id)


def test_timeline_forks_parallel_attempts_and_joins_their_completions(tmp_path):
    state = _state(stage="REVIEW")
    store = StateStore(tmp_path / "state")
    store.save(state)
    store.event("demo-1", "transition", phase="RUNNING", stage="WORK", cycle=1)
    store.event("demo-1", "dispatch_intent", agent="w1", attempt="w1-1-1", role="worker")
    store.event("demo-1", "dispatch_intent", agent="w2", attempt="w2-1-1", role="worker")
    store.event("demo-1", "agent_completed", agent="w1", attempt="w1-1-1")
    store.event("demo-1", "agent_completed", agent="w2", attempt="w2-1-1")
    store.event("demo-1", "transition", phase="RUNNING", stage="REVIEW", cycle=1)
    store.event("demo-1", "dispatch_intent", agent="code", attempt="code-1-1",
                role="code_reviewer")
    store.event("demo-1", "agent_completed", agent="code", attempt="code-1-1")
    store.event("demo-1", "transition", phase="RUNNING", stage="MERGE", cycle=1)
    nodes = gateway_nodes(state, _events(store))

    work = _node(nodes, "stage-work-1")
    review = _node(nodes, "stage-review-2")
    merge = _node(nodes, "stage-merge-3")
    first = _node(nodes, "attempt-w1-1-1")
    second = _node(nodes, "attempt-w2-1-1")
    reviewer = _node(nodes, "attempt-code-1-1")

    # Work follows the completed planning visit; parallel attempts then fork
    # from that same evidenced stage, not from each other.
    assert work.predecessor_ids == ["stage-plan"]
    assert first.predecessor_ids == ["stage-work-1"]
    assert second.predecessor_ids == ["stage-work-1"]
    assert first.parent_id == second.parent_id == "stage-work-1"
    # The join names both completions, in stable event order.
    assert review.predecessor_ids == ["attempt-w1-1-1", "attempt-w2-1-1"]
    assert reviewer.predecessor_ids == ["stage-review-2"]
    assert merge.predecessor_ids == ["attempt-code-1-1"]
    # Every referenced edge exists inside the snapshot and no cycle is possible.
    ids = {node.id for node in nodes}
    for node in nodes:
        assert set(node.predecessor_ids) <= ids
        assert node.id not in node.predecessor_ids


def test_timeline_retry_follows_its_own_failed_attempt(tmp_path):
    state = _state(stage="REVIEW")
    store = StateStore(tmp_path / "state")
    store.save(state)
    store.event("demo-1", "transition", phase="RUNNING", stage="WORK", cycle=1)
    store.event("demo-1", "dispatch_intent", agent="w1", attempt="w1-1-1", role="worker")
    store.event("demo-1", "agent_failed", agent="w1", attempt="w1-1-1", error="failed")
    store.event("demo-1", "dispatch_intent", agent="w1", attempt="w1-1-2", role="worker")
    store.event("demo-1", "agent_failed", agent="w1", attempt="w1-1-2", error="failed again")
    store.event("demo-1", "dispatch_intent", agent="w1", attempt="w1-1-3", role="worker")
    store.event("demo-1", "agent_completed", agent="w1", attempt="w1-1-3")
    store.event("demo-1", "transition", phase="RUNNING", stage="REVIEW", cycle=1)
    nodes = gateway_nodes(state, _events(store))

    first = _node(nodes, "attempt-w1-1-1")
    second = _node(nodes, "attempt-w1-1-2")
    third = _node(nodes, "attempt-w1-1-3")
    review = _node(nodes, "stage-review-2")
    assert (first.kind, second.kind, third.kind) == ("attempt", "retry", "retry")
    assert (first.state, second.state, third.state) == ("failed", "failed", "complete")
    assert first.predecessor_ids == ["stage-work-1"]
    assert second.predecessor_ids == ["attempt-w1-1-1"]
    assert third.predecessor_ids == ["attempt-w1-1-2"]
    # Only the successful retry is completion evidence for the next stage.
    assert review.predecessor_ids == ["attempt-w1-1-3"]


def test_timeline_reopened_stage_gets_distinct_visits_and_bound_edges(tmp_path):
    state = _state(stage="WORK")
    store = StateStore(tmp_path / "state")
    store.save(state)
    store.event("demo-1", "transition", phase="RUNNING", stage="WORK", cycle=1)
    store.event("demo-1", "dispatch_intent", agent="w1", attempt="w1-1-1", role="worker")
    store.event("demo-1", "agent_completed", agent="w1", attempt="w1-1-1")
    store.event("demo-1", "transition", phase="RUNNING", stage="CHECK", cycle=1)
    store.event("demo-1", "transition", phase="RUNNING", stage="WORK", cycle=2)
    store.event("demo-1", "dispatch_intent", agent="w1", attempt="w1-2-1", role="worker")
    nodes = gateway_nodes(state, _events(store))

    first = _node(nodes, "stage-work-1")
    check = _node(nodes, "stage-check-2")
    reopened = _node(nodes, "stage-work-3")
    assert first.visit_id == "visit-1"
    assert reopened.visit_id == "visit-3"
    assert first.id != reopened.id
    assert check.predecessor_ids == ["attempt-w1-1-1"]
    assert reopened.predecessor_ids == ["stage-check-2"]
    retried = _node(nodes, "attempt-w1-2-1")
    # A fresh dispatch in the reopened visit is contained by that visit; it does
    # not claim the old completed attempt as a causal predecessor.
    assert retried.parent_id == "stage-work-3"
    assert retried.predecessor_ids == ["stage-work-3"]


def test_timeline_legacy_state_without_journal_evidence_invents_no_edges(tmp_path):
    state = _state(phase="DRAFT", stage="WORK")
    store = StateStore(tmp_path / "state")
    store.save(state)
    nodes = gateway_nodes(state, _events(store))
    stages = [node for node in nodes if node.kind == "stage"]
    assert len(stages) == 1
    assert stages[0].stage == "WORK"
    assert stages[0].predecessor_ids == []
    assert all(node.kind != "attempt" for node in nodes)


def test_attempt_output_refs_are_bound_to_the_dispatching_attempt(tmp_path):
    state = _state(stage="CHECK")
    store = StateStore(tmp_path / "state")
    store.save(state)
    old_output = tmp_path / "old-output.md"
    atomic_write(old_output, "# Old handover\n")
    state = store.load("demo-1")
    state.workers = {"w1": {"status": "done", "attempt_id": "w1-1-2",
                            "output": str(tmp_path / "new-output.md")}}
    state = store.save(state)
    store.event("demo-1", "transition", phase="RUNNING", stage="WORK", cycle=1)
    store.event("demo-1", "dispatch_intent", agent="w1", attempt="w1-1-1",
                role="worker", output=str(old_output))
    nodes = gateway_nodes(state, _events(store))
    attempt = _node(nodes, "attempt-w1-1-1")
    assert len(attempt.output_refs) == 1
    assert Path(attempt.output_refs[0].path) == old_output.resolve()
    # The current worker row names another attempt, so it never leaks here.
    assert all(Path(ref.path) != tmp_path / "new-output.md"
               for ref in attempt.output_refs)


def test_reviewer_activity_uses_terminal_evidence_in_either_result_order(tmp_path):
    from orch.reporting import gateway_agent_activity

    for index, order in enumerate((("agent_completed", "process_completed"),
                                   ("process_completed", "agent_completed"))):
        state = _state(stage="REVIEW")
        state.workers = {"code-reviewer": {
            "status": "done", "role": "code_reviewer", "attempt": 1,
            "attempt_id": "code-reviewer-1-1"}}
        store = StateStore(tmp_path / f"state-{index}")
        store.save(state)
        store.event("demo-1", "transition", phase="RUNNING", stage="REVIEW", cycle=1)
        store.event("demo-1", "dispatch_intent", agent="code-reviewer",
                    attempt="code-reviewer-1-1", role="code_reviewer")
        for kind in order:
            store.event("demo-1", kind, agent="code-reviewer",
                        attempt="code-reviewer-1-1")
        events = store.events("demo-1")
        activity = gateway_agent_activity(state, events)
        reviewer = next(item for item in activity
                        if item["attempt_id"] == "code-reviewer-1-1")
        assert reviewer["status"] == "done"
        assert reviewer["completed_at"] is not None
        # Replaying the same projection is stable and never invents a new time.
        assert gateway_agent_activity(state, events) == activity
        nodes = gateway_nodes(state, events)
        # A completed review attempt stays distinct from stage advancement.
        assert _node(nodes, "attempt-code-reviewer-1-1").state == "complete"
        assert _node(nodes, "stage-review-1").state == "running"
        assert _node(nodes, "stage-review-1").completed_at is None
