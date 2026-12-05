"""Round-four reviewer terminal projection, accounting and retention regressions."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from orch.accounting_audit import compute_audit
from orch.contracts import (
    AssignmentState,
    EvidenceConflictError,
    IssueState,
    LifecycleTransition,
    RunState,
    SystemCheckOutcome,
    WorkerSpec,
    record_system_check_outcome,
)
from orch.git_ops import WorkerWorkspace, git, head
from orch.reporting import gateway_agent_activity, terminal_attempt_projection
from orch.store import StateStore
from orch.watch import status_table, watch_rows
from orch.workflow import Engine, Escalation


def _transition(to_status="finished", evidence=("worker-check:w1:round-1:pass",)):
    return LifecycleTransition(
        issue_id="check-w1", from_status="in_repair", to_status=to_status,
        guard="system_check_identity+system_check_evidence",
        evidence=list(evidence))


def _system_issue(identity="check-w1", *, repairs=1, failed=0, ordinals=None,
                  passed=True):
    return IssueState(
        id=identity, worker="w1", root_issue_id=identity, status="in_repair",
        owner_role="system",
        assignments=[AssignmentState(
            assignment_id=f"{identity}:0", repairs=repairs, failed_repairs=failed,
            failed_repair_ordinals=list(ordinals if ordinals is not None
                                        else ([1] if failed else [])))],
        lifecycle_history=[_transition()] if passed else [])


def _state(workers=None, issues=None):
    return RunState(run_id="demo-1", slug="demo", phase="RUNNING", stage="REVIEW",
                    workers=workers or {}, issues=issues or {})


# ---------------------------------------------------------------------------
# R4-05: terminal evidence wins over stale worker fields in every read path
# ---------------------------------------------------------------------------

def test_terminal_completion_freezes_watch_and_gateway_for_stale_worker(tmp_path):
    store = StateStore(tmp_path / "state")
    state = _state(workers={"review-code": {
        "status": "running", "attempt": 3, "attempt_id": "review-code-3-3",
        "started_at": "2026-11-16T00:00:00+00:00", "activity": "2026-11-16T00:00:00+00:00",
        "provider": "stub", "model": "fake", "checks": "pass", "log": "",
    }})
    store.save(state)
    store.event("demo-1", "dispatch_intent", agent="review-code",
                attempt="review-code-3-3")
    store.event("demo-1", "process_completed", agent="review-code",
                attempt="review-code-3-3", exit_code=0, duration_seconds=366.6655,
                time="2026-11-16T00:06:06.665500+00:00")
    events = store.events("demo-1")

    projected = terminal_attempt_projection(state, events, "review-code")
    assert projected["status"] == "done"
    assert projected["duration_seconds"] == pytest.approx(366.6655)

    rows = watch_rows(store, "demo-1")
    assert rows[0]["attempt_id"] == "review-code-3-3"
    assert rows[0]["cells"][1] == "done"
    assert float(rows[0]["cells"][5]) == pytest.approx(366.7)

    activity = gateway_agent_activity(state, events)
    assert activity[0]["status"] == "done"
    assert activity[0]["duration_seconds"] == pytest.approx(366.6655)

    # Rendering the table is read-only.
    before = (store.run_dir("demo-1") / "state.json").read_bytes()
    status_table(store, "demo-1")
    assert (store.run_dir("demo-1") / "state.json").read_bytes() == before


def test_older_completion_never_stops_a_newer_attempt(tmp_path):
    store = StateStore(tmp_path / "state")
    state = _state(workers={"w1": {
        "status": "running", "attempt": 2, "attempt_id": "w1-1-2",
        "started_at": "2026-11-16T00:00:00+00:00"}})
    store.save(state)
    store.event("demo-1", "agent_completed", agent="w1", attempt="w1-1-1",
                exit_code=0, duration_seconds=5.0)
    events = store.events("demo-1")
    projected = terminal_attempt_projection(state, events, "w1")
    assert projected["attempt_id"] == "w1-1-2"
    assert projected["status"] == "running"
    assert projected["completed_at"] is None
    assert projected["duration_seconds"] is None


# ---------------------------------------------------------------------------
# R4-06: system-check outcomes, once-only charges and evidence-only audit
# ---------------------------------------------------------------------------

class _CheckRecorder:
    """Minimal surface used by the engine's system-check evidence helpers."""

    _ensure_assignment_identity = Engine._ensure_assignment_identity
    _charge_failed_repair_once = Engine._charge_failed_repair_once
    _record_system_check_result = Engine._record_system_check_result

    def __init__(self, state):
        self.state = state
        self.events = []

    def event(self, kind, **details):
        self.events.append({"kind": kind, **details})


def test_initial_check_failure_records_no_outcome_and_repair_records_once():
    issue = _system_issue(repairs=1, failed=0)
    recorder = _CheckRecorder(_state(issues={"check-w1": issue}))
    # A dispatched repair that passed records exactly one successful outcome.
    assert recorder._record_system_check_result(
        "check-w1", attempt_id="w1-1-2", result="successful")
    assert not recorder._record_system_check_result(
        "check-w1", attempt_id="w1-1-2", result="successful")
    outcomes = issue.assignments[0].system_check_outcomes
    assert len(outcomes) == 1
    assert outcomes[0].repair_ordinal == 1
    assert outcomes[0].charged_failed_repair is False

    # A failed repair charges its ordinal once; a replay is idempotent.
    assert recorder._charge_failed_repair_once(issue)
    assert not recorder._charge_failed_repair_once(issue)
    assert issue.assignments[0].failed_repairs == 1
    assert issue.assignments[0].failed_repair_ordinals == [1]

    # An initial failure has no repair ordinal and therefore no outcome.
    initial = _system_issue("check-w1", repairs=0, failed=0)
    recorder.state.issues["check-w1"] = initial
    assert not recorder._record_system_check_result(
        "check-w1", attempt_id="w1-1-1", result="unsuccessful")


def test_unsuccessful_repair_outcome_matches_the_charged_ordinal(tmp_path):
    issue = _system_issue("check-w1", repairs=1, failed=1, ordinals=[1])
    recorder = _CheckRecorder(_state(issues={"check-w1": issue}))
    assert recorder._record_system_check_result(
        "check-w1", attempt_id="w1-1-2", result="unsuccessful")
    outcome = issue.assignments[0].system_check_outcomes[0]
    assert outcome.result == "unsuccessful"
    assert outcome.charged_failed_repair is False  # the ordinal carries the charge
    store = StateStore(tmp_path / "state")
    state = _state(issues={"check-w1": issue})
    store.save(state)
    audit, _ = compute_audit(store, state, candidate_commit="a" * 40)
    assert audit.expected_counts["repairs:check-w1:0"] == 1
    assert audit.expected_counts["failed_repairs:check-w1:0"] == 1
    assert audit.result == "clean"


def test_conflicting_system_check_replay_is_refused():
    issue = _system_issue()
    outcome = SystemCheckOutcome(
        operation_id="system-check:demo-1:check-w1:check-w1:0:1:w1-1-2",
        run_id="demo-1", cycle=1, worker="w1", attempt_id="w1-1-2",
        issue_id="check-w1", assignment_id="check-w1:0", repair_ordinal=1,
        result="successful", evidence=["check-pass"])
    assert record_system_check_outcome(issue, outcome)
    conflicting = outcome.model_copy(update={"result": "unsuccessful",
                                             "charged_failed_repair": True})
    with pytest.raises(EvidenceConflictError):
        record_system_check_outcome(issue, conflicting)


def test_four_historical_check_sequences_are_reconstructed_from_evidence(tmp_path):
    from orch.contracts import ActivityRecord

    store = StateStore(tmp_path / "state")
    issues = {
        "check-w1": _system_issue("check-w1", repairs=1, failed=1, ordinals=[1]),
        "check-w2": _system_issue("check-w2", repairs=1, failed=0),
        "check-w3": _system_issue("check-w3", repairs=1, failed=0),
        "check-w4": _system_issue("check-w4", repairs=1, failed=0),
    }
    state = _state(issues=issues)
    state.activity = [
        ActivityRecord(
            activity_id=f"dispatch:{identity}:2", kind="dispatch", issue_id=identity,
            assignment_id=f"{identity}:0", attempt=2)
        for identity in issues
    ]
    store.save(state)
    audit, report = compute_audit(store, state, candidate_commit="a" * 40)
    kinds = {item.kind for item in audit.discrepancies}
    for identity in issues:
        # Each dispatch proves one actual repair. The recorded successful check
        # proves no failed repair; the w1 failed charge is therefore wrong
        # rather than both counters being assumed zero from empty outcomes.
        assert audit.expected_counts[f"repairs:{identity}:0"] == 1
        assert audit.expected_counts[f"failed_repairs:{identity}:0"] == 0
    assert "unsupported_failed_repair_charge" in kinds
    assert "counter_outcome_mismatch" in kinds
    assert "check-w1:0" in report.read_text(encoding="utf-8")


def test_finished_issue_counters_survive_an_unrelated_check_failure(tmp_path):
    from orch.contracts import ActivityRecord

    store = StateStore(tmp_path / "state")
    finished = _system_issue("check-w1", repairs=1, failed=0)
    unrelated = _system_issue("check-w2", repairs=1, failed=0)
    state = _state(issues={"check-w1": finished, "check-w2": unrelated})
    state.activity = [
        ActivityRecord(activity_id="dispatch:check-w1:2", kind="dispatch",
                       issue_id="check-w1", assignment_id="check-w1:0", attempt=2),
        ActivityRecord(activity_id="dispatch:check-w2:2", kind="dispatch",
                       issue_id="check-w2", assignment_id="check-w2:0", attempt=2),
    ]
    store.save(state)
    before = state.issues["check-w1"].model_dump(mode="json")
    compute_audit(store, state, candidate_commit="a" * 40)
    after = store.load("demo-1").issues["check-w1"].model_dump(mode="json")
    assert after == before
    assert after["assignments"][0]["repairs"] == 1
    assert after["assignments"][0]["failed_repairs"] == 0


def test_missing_evidence_is_inconclusive_not_zero(tmp_path):
    store = StateStore(tmp_path / "state")
    state = _state(issues={"i": IssueState(
        id="i", worker="w1", root_issue_id="i", status="in_repair",
        assignments=[AssignmentState(assignment_id="i-0", repairs=1)])})
    store.save(state)
    audit, _ = compute_audit(store, state, candidate_commit="a" * 40)
    assert "repairs:i-0" not in audit.expected_counts
    assert "counter_outcome_mismatch" not in {item.kind for item in audit.discrepancies}
    assert audit.result in {"inconclusive", "discrepant"}


def test_unrelated_failure_gets_distinct_lineage_not_finished_alias():
    base = _system_issue("check-w2", repairs=1, failed=0)
    base.status = "finished"
    state = _state(issues={"check-w2": base})
    state.round = 3
    world = SimpleNamespace(state=state)
    worker = SimpleNamespace(id="w2")
    issue = Engine._active_check_issue(
        world, worker, "check-w2", 3,
        "unrelated failure", ["worker-check-failure:w2:round-3"])
    assert issue.id == "check-w2-r3-3"
    assert issue.id != base.id
    assert issue.parent_issue_id == "check-w2"
    assert issue.depth == 1
    assert base.assignments[0].repairs == 1
    assert base.assignments[0].failed_repairs == 0
    # A finished issue cannot be charged by a later attempt.
    assert Engine._charge_failed_repair_once(world, base, 3) is False


def test_changed_candidate_or_events_invalidates_clean_audit(tmp_path):
    from orch.accounting_audit import audit_is_current

    issue = _system_issue("check-w1", repairs=1, failed=0)
    outcome = SystemCheckOutcome(
        operation_id="system-check:demo-1:check-w1:check-w1:0:1:w1-1-2",
        run_id="demo-1", cycle=1, worker="w1", attempt_id="w1-1-2",
        issue_id="check-w1", assignment_id="check-w1:0", repair_ordinal=1,
        result="successful", evidence=["check-pass"])
    record_system_check_outcome(issue, outcome)
    store = StateStore(tmp_path / "state")
    state = _state(issues={"check-w1": issue})
    store.save(state)
    audit, _ = compute_audit(store, state, candidate_commit="a" * 40)
    assert audit_is_current(store, state, audit, candidate_commit="a" * 40)
    assert not audit_is_current(store, state, audit, candidate_commit="b" * 40)
    store.event("demo-1", "worker_check_failed", agent="w1", issue="check-w1")
    assert not audit_is_current(store, store.load("demo-1"), audit)


def test_stored_system_outcome_counts_as_proven_and_cannot_double_charge(tmp_path):
    issue = _system_issue(repairs=1, failed=0)
    outcome = SystemCheckOutcome(
        operation_id="system-check:demo-1:check-w1:check-w1:0:1:w1-1-2",
        run_id="demo-1", cycle=1, worker="w1", attempt_id="w1-1-2",
        issue_id="check-w1", assignment_id="check-w1:0", repair_ordinal=1,
        result="successful", evidence=["check-pass"])
    record_system_check_outcome(issue, outcome)
    store = StateStore(tmp_path / "state")
    state = _state(issues={"check-w1": issue})
    store.save(state)
    audit, _ = compute_audit(store, state, candidate_commit="a" * 40)
    assert audit.expected_counts["repairs:check-w1:0"] == 1
    assert audit.expected_counts["failed_repairs:check-w1:0"] == 0
    assert audit.result == "clean"


# ---------------------------------------------------------------------------
# R4-07: retain_complete never invokes an adapter and validates provenance
# ---------------------------------------------------------------------------

@dataclass
class _RetentionWorld:
    state: RunState
    record: SimpleNamespace
    events: list
    _retained_worker_problems = Engine._retained_worker_problems

    def event(self, kind, **details):
        self.events.append({"kind": kind, **details})

    def save(self):
        pass


def _retention_world(tmp_path, *, retain_handover=True, content="answer = 42\n"):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "Test")
    (repo / "app.py").write_text(content)
    git(repo, "add", ".")
    git(repo, "commit", "-m", "reviewed work")
    sha = head(repo)
    guide = tmp_path / "w02-2.md"
    if retain_handover:
        guide.write_text(
            "---\nagent: w2\nround: 2\nstatus: done\nfiles_changed: [app.py]\n"
            "docs_changed: []\nchecks_run: []\n---\n\n## Interfaces and contracts\n\n"
            "Archive integration is complete.\n", encoding="utf-8")
    worker = WorkerSpec(
        id="w2", title="archive", instruction="workers/w2.md", allowed_paths=["app.py"],
        continuation="retain_complete", retained_handover=str(guide),
        reviewed_commit=sha,
        retained_content_hashes={"app.py": hashlib.sha256((repo / "app.py").read_bytes()).hexdigest()})
    state = _state(workers={"w2": {"status": "running", "checked": False, "attempt": 2,
                                   "attempt_id": "w2-3-3", "sha": sha}})
    layout = SimpleNamespace(workers={"w2": WorkerWorkspace(
        "w2", repo, "orch/demo/run/w2", sha)})
    world = _RetentionWorld(state, layout, [])
    world.manifest = SimpleNamespace(workers=[worker])
    return world, worker, sha


def test_retained_worker_is_marked_complete_without_invocation(tmp_path):
    world, worker, sha = _retention_world(tmp_path)
    Engine.retain_worker(world, worker)
    info = world.state.workers["w2"]
    assert info["checked"] is True and info["status"] == "done"
    assert info["attempt"] == 2  # no attempt increment
    assert all(event["kind"] != "dispatch_intent" for event in world.events)
    assert world.events[0]["kind"] == "retention_validated"
    assert world.events[0]["sha"] == sha


def test_retained_content_drift_stops_before_invocation(tmp_path):
    world, worker, _sha = _retention_world(tmp_path)
    (Path(world.record.workers["w2"].path) / "app.py").write_text("drifted = 1\n")
    with pytest.raises(Escalation, match="retained content drifted"):
        Engine.retain_worker(world, worker)


def test_missing_retained_handover_stops_before_invocation(tmp_path):
    world, worker, _sha = _retention_world(tmp_path, retain_handover=False)
    with pytest.raises(Escalation, match="retained handover is missing"):
        Engine.retain_worker(world, worker)


def test_retention_audits_every_reopen_interval(tmp_path):
    store = StateStore(tmp_path / "state")
    sha = "b" * 40
    state = _state(workers={"w2": {"status": "done", "attempt": 3,
                                   "attempt_id": "w2-3-3", "checked": True, "sha": sha}})
    state.artifacts["worker_continuation"] = json.dumps({
        "w2": {"continuation": "retain_complete", "retained_handover": "h.md",
               "reviewed_commit": sha, "retained_content_hashes": {}}})
    store.save(state)
    store.event("demo-1", "feature_reopened", notes="reopen-3.md")
    store.event("demo-1", "dispatch_intent", agent="w2", attempt="w2-3-3")
    store.event("demo-1", "feature_reopened", notes="reopen-4.md")
    audit, _ = compute_audit(store, store.load("demo-1"), candidate_commit="a" * 40)
    redispatch = [item for item in audit.discrepancies
                  if item.kind == "retained_worker_redispatched"]
    assert redispatch and redispatch[0].event_ids
