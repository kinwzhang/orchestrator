"""Deterministic accounting audit and bounded investigation records.

The audit is a read-only reconciliation of the persisted issue/assignment
counters, retained actual outcomes and attempt-correlated journal evidence.
It never rewrites counters. A discrepancy is reported, and an optional
bounded investigator may analyse the relevant evidence; neither path grants
approval or waives a mandatory check.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from orch.contracts import (
    AccountingAudit,
    AccountingDiscrepancy,
    AttemptRecord,
    ContractError,
    HumanDecision,
    InvestigationRecord,
    Manifest,
    RunState,
)
from orch.store import StateStore, atomic_write, timestamp

AUDIT_RECORD = "accounting-audit"
DECISION_RECORD = "audit-decision"
INVESTIGATION_RECORD = "audit-investigation"

# Event kinds that describe durable accounting-relevant outcomes. The audit
# record itself (and presentation-only reports) are deliberately excluded so
# persisting the audit cannot invalidate its own binding.
_RELEVANT_EVENTS = frozenset({
    "dispatch_intent", "dispatch_blocked", "dispatch_waiting",
    "agent_completed", "agent_failed", "process_started", "process_completed",
    "worker_check_failed", "review_role_completed", "review_result_accepted",
    "review_result_rejected", "review_issue_scoped_escalations",
    "dual_role_review_passed", "rework_issued", "integration_check_rework",
    "transition", "feature_reopened", "human_disposition", "resumed",
    "awaiting_human_test", "escalated", "run_stopped",
})


def _digest(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def relevant_events(events: list[dict]) -> list[dict]:
    # Evidence-only roles never change repair accounting. Excluding their own
    # dispatch evidence keeps one stable audit binding across the investigator
    # and impact review they trigger, so neither can invalidate its own audit.
    evidence_only = {"investigator", "final-impact", "final_impact"}
    return [event for event in events
            if event.get("kind") in _RELEVANT_EVENTS
            and event.get("agent") not in evidence_only
            and event.get("role") not in evidence_only]


def relevant_projection(state: RunState, events: list[dict]) -> dict:
    """A stable projection of every input this audit examines.

    Excludes generated reports, audit records and presentation-only renderings
    so that writing the audit report cannot change the projection it binds to.
    """
    issues = {}
    for identity, issue in sorted(state.issues.items()):
        issues[identity] = {
            "lifecycle": issue.lifecycle,
            "worker": issue.worker,
            "root": issue.root_issue_id,
            "parent": issue.parent_issue_id,
            "depth": issue.depth,
            "attempt": issue.attempt,
            "assignments": [
                {
                    "assignment_id": assignment.assignment_id,
                    "repairs": assignment.repairs,
                    "failed_repairs": assignment.failed_repairs,
                    "review_rounds": assignment.review_rounds,
                    "assessed_repairs": assignment.assessed_repairs,
                    "failed_repair_ordinals": assignment.failed_repair_ordinals,
                    "outcomes": [
                        outcome.model_dump(mode="json") for outcome in assignment.outcomes
                    ],
                    "system_check_outcomes": [
                        outcome.model_dump(mode="json")
                        for outcome in assignment.system_check_outcomes
                    ],
                }
                for assignment in issue.assignments
            ],
        }
    workers = {
        name: {
            "attempt": info.get("attempt"),
            "attempt_id": info.get("attempt_id"),
            "status": info.get("status"),
            "checked": info.get("checked"),
            "sha": info.get("sha"),
        }
        for name, info in sorted(state.workers.items())
    }
    activity = sorted(
        (record.model_dump(mode="json") for record in state.activity),
        key=lambda item: item.get("activity_id", ""),
    )
    return {
        "round": state.round,
        "phase": state.phase,
        "stage": state.stage,
        "candidate": (state.candidate or {}).get("sha"),
        "issues": issues,
        "workers": workers,
        "activity": activity,
        "events": [
            {key: event.get(key) for key in ("id", "kind", "agent", "attempt", "issue", "role")}
            for event in relevant_events(events)
        ],
    }


def evidence_digest(state: RunState, events: list[dict]) -> str:
    return _digest(relevant_projection(state, events))


def _expected_from_outcomes(assignment) -> dict[str, int]:
    """Counters proven by retained review and system-check outcomes.

    A review outcome and a system-check outcome can describe the same repair
    ordinal; the union counts it once. Failed charges are deduplicated the same
    way so neither path can double-charge.
    """
    outcomes = assignment.outcomes
    system = assignment.system_check_outcomes
    repairs = {outcome.repair_ordinal for outcome in outcomes
               if outcome.repair_ordinal > 0}
    repairs |= {outcome.repair_ordinal for outcome in system}
    failed = {outcome.repair_ordinal for outcome in outcomes
              if outcome.charged_failed_repair}
    failed |= {outcome.repair_ordinal for outcome in system
               if outcome.charged_failed_repair}
    # A system check can record an unsuccessful repair while the canonical
    # failed ordinal carries the budget charge. Count it only when that
    # retained ordinal proves the charge, never from absence.
    retained_failed = set(assignment.failed_repair_ordinals or [])
    failed |= {outcome.repair_ordinal for outcome in system
               if outcome.result == "unsuccessful"
               and outcome.repair_ordinal in retained_failed}
    return {
        "repairs": len(repairs),
        "failed_repairs": len(failed),
        "review_rounds": len({outcome.review_transaction for outcome in outcomes
                              if outcome.charged_review_round}),
    }


def compute_audit(store: StateStore, state: RunState, *, candidate_commit: str) -> tuple[
        AccountingAudit, Path]:
    """Reconcile counters against durable outcomes and journal evidence."""
    events = store.events(state.run_id)
    discrepancies: list[AccountingDiscrepancy] = []
    expected: dict[str, int] = {}
    recorded: dict[str, int] = {}
    event_ids: set[int] = set()
    attempt_ids: set[str] = set()
    inconclusive = False

    ids_seen: set[int] = set()
    duplicated_ids: set[int] = set()
    for event in events:
        identity = event.get("id")
        if not isinstance(identity, int):
            continue
        if identity in ids_seen:
            duplicated_ids.add(identity)
        ids_seen.add(identity)
    for identity in sorted(duplicated_ids):
        discrepancies.append(AccountingDiscrepancy(
            kind="duplicate_event_id",
            detail=f"Journal event ID {identity} appears more than once",
            event_ids=[identity],
        ))

    dispatch_attempts: dict[str, set[str]] = {}
    for event in events:
        if event.get("kind") == "dispatch_intent":
            attempt = event.get("attempt")
            if isinstance(attempt, str):
                attempt_ids.add(attempt)
                dispatch_attempts.setdefault(str(event.get("agent")), set()).add(attempt)
            if isinstance(event.get("id"), int):
                event_ids.add(event["id"])

    finished_events: dict[str, int] = {}
    for event in events:
        if (event.get("kind") == "human_disposition"
                and event.get("to_status") == "finished"
                and isinstance(event.get("issue"), str)
                and isinstance(event.get("id"), int)):
            finished_events[event["issue"]] = event["id"]

    for identity, issue in sorted(state.issues.items()):
        if issue.root_issue_id not in state.issues:
            discrepancies.append(AccountingDiscrepancy(
                kind="lineage_missing_root", issue_id=identity,
                detail=f"Issue {identity} names missing root {issue.root_issue_id}",
            ))
        if issue.parent_issue_id is not None and issue.parent_issue_id not in state.issues:
            discrepancies.append(AccountingDiscrepancy(
                kind="lineage_missing_parent", issue_id=identity,
                detail=f"Issue {identity} names missing parent {issue.parent_issue_id}",
            ))
        if issue.depth > 2:
            discrepancies.append(AccountingDiscrepancy(
                kind="lineage_depth", issue_id=identity,
                detail=f"Issue {identity} has depth {issue.depth}; observing depth 3 escalates",
            ))
        for index, assignment in enumerate(issue.assignments):
            assignment_id = assignment.assignment_id or f"{identity}:{index}"
            if assignment.assignment_id is None:
                inconclusive = True
            recorded_repairs = assignment.repairs
            recorded_failed = assignment.failed_repairs
            recorded_rounds = assignment.review_rounds
            recorded[f"repairs:{assignment_id}"] = recorded_repairs
            recorded[f"failed_repairs:{assignment_id}"] = recorded_failed
            recorded[f"review_rounds:{assignment_id}"] = recorded_rounds
            has_outcomes = bool(assignment.outcomes or assignment.system_check_outcomes)
            derived: dict[str, int] = {}
            proven_failed = False
            if has_outcomes:
                counted = _expected_from_outcomes(assignment)
                derived["repairs"] = counted["repairs"]
                derived["failed_repairs"] = counted["failed_repairs"]
                derived["review_rounds"] = counted["review_rounds"]
                proven_failed = True
            else:
                # Historical records may predate retained outcomes. Journal and
                # activity evidence prove an actual dispatched repair; absence is
                # never silently converted into an expected zero.
                dispatches = [record for record in state.activity
                              if record.issue_id == identity
                              and record.assignment_id == assignment_id
                              and record.kind == "dispatch"]
                if dispatches:
                    derived["repairs"] = len(dispatches)
                    event_ids.update(
                        event["id"] for event in events
                        if event.get("kind") == "worker_check_failed"
                        and event.get("agent") == issue.worker
                        and isinstance(event.get("id"), int))
                    passed = any(
                        "pass" in " ".join(transition.evidence)
                        for transition in issue.lifecycle_history
                        if transition.to_status == "finished")
                    if passed:
                        derived["failed_repairs"] = 0
                        proven_failed = True
                elif recorded_repairs or recorded_failed or recorded_rounds:
                    inconclusive = True
            for counter, value in derived.items():
                expected[f"{counter}:{assignment_id}"] = value
            if (proven_failed and derived.get("failed_repairs") == 0
                    and recorded_failed > 0 and assignment.failed_repair_ordinals):
                discrepancies.append(AccountingDiscrepancy(
                    kind="unsupported_failed_repair_charge", issue_id=identity,
                    detail=(f"Assignment {assignment_id} charges failed repair ordinal(s) "
                            f"{sorted(assignment.failed_repair_ordinals)} although the "
                            "retained check evidence records a successful repair"),
                ))

            ordinals = [outcome.repair_ordinal for outcome in assignment.outcomes]
            duplicates = sorted({value for value in ordinals if ordinals.count(value) > 1})
            if duplicates:
                discrepancies.append(AccountingDiscrepancy(
                    kind="duplicate_repair_outcome", issue_id=identity,
                    detail=f"Assignment {assignment_id} repeats repair ordinals {duplicates}",
                ))
            failed_ordinals = assignment.failed_repair_ordinals or []
            if len(failed_ordinals) != len(set(failed_ordinals)):
                discrepancies.append(AccountingDiscrepancy(
                    kind="duplicate_failed_charge", issue_id=identity,
                    detail=f"Assignment {assignment_id} repeats failed repair ordinals",
                ))
            if recorded_failed != len(set(failed_ordinals)):
                discrepancies.append(AccountingDiscrepancy(
                    kind="failed_charge_mismatch", issue_id=identity,
                    detail=(f"Assignment {assignment_id} records {recorded_failed} failed "
                            f"repairs but retains {len(set(failed_ordinals))} ordinals"),
                ))
            if any(ordinal < 1 or ordinal > recorded_repairs for ordinal in failed_ordinals):
                discrepancies.append(AccountingDiscrepancy(
                    kind="failed_charge_out_of_range", issue_id=identity,
                    detail=(f"Assignment {assignment_id} charges a failed repair outside its "
                            "recorded repairs"),
                ))
            dispatch_count = sum(1 for record in state.activity
                                 if record.issue_id == identity
                                 and record.assignment_id == assignment_id
                                 and record.kind == "dispatch")
            if dispatch_count > recorded_repairs:
                discrepancies.append(AccountingDiscrepancy(
                    kind="unsupported_repair_increment", issue_id=identity,
                    detail=(f"Assignment {assignment_id} has {dispatch_count} recorded dispatch "
                            f"activities but only {recorded_repairs} repairs"),
                ))
            repairs_disagree = ("repairs" in derived
                                and derived["repairs"] != recorded_repairs)
            failed_disagree = (proven_failed
                               and derived.get("failed_repairs") != recorded_failed)
            if repairs_disagree or failed_disagree:
                discrepancies.append(AccountingDiscrepancy(
                    kind="counter_outcome_mismatch", issue_id=identity,
                    detail=(f"Assignment {assignment_id} counters (repairs={recorded_repairs}, "
                            f"failed={recorded_failed}) disagree with retained or journal "
                            f"evidence (repairs={derived.get('repairs', 'unavailable')}, "
                            f"failed={derived.get('failed_repairs', 'unavailable')})"),
                ))
            if identity in finished_events:
                finish_id = finished_events[identity]
                later = [event for event in events
                         if event.get("issue") == identity and event.get("kind") == "human_disposition"
                         and isinstance(event.get("id"), int) and event["id"] > finish_id]
                if later:
                    discrepancies.append(AccountingDiscrepancy(
                        kind="charge_after_finish", issue_id=identity,
                        detail=f"Issue {identity} has accounting changes after it finished",
                        event_ids=[event["id"] for event in later],
                    ))
        recorded[f"assignments:{identity}"] = len(issue.assignments)
        recorded[f"reassignments:{identity}"] = max(0, len(issue.assignments) - 1)
        if len(issue.assignments) - 1 > 1:
            discrepancies.append(AccountingDiscrepancy(
                kind="reassignment_limit", issue_id=identity,
                detail=f"Issue {identity} exceeds one reassignment",
            ))
        expected[f"assignments:{identity}"] = len(issue.assignments)
        expected[f"reassignments:{identity}"] = max(0, len(issue.assignments) - 1)

    for worker_id, info in sorted(state.workers.items()):
        attempt = info.get("attempt")
        if isinstance(attempt, int) and attempt > 0:
            recorded[f"attempts:{worker_id}"] = attempt
            observed = dispatch_attempts.get(worker_id, set())
            expected[f"attempts:{worker_id}"] = len(observed) or attempt
            if observed and len(observed) != attempt:
                discrepancies.append(AccountingDiscrepancy(
                    kind="attempt_evidence_mismatch",
                    detail=(f"Worker {worker_id} records attempt {attempt} but journal "
                            f"retains {len(observed)} distinct dispatch attempts"),
                    attempt_id=info.get("attempt_id"),
                ))
            if not observed and attempt:
                inconclusive = True

    _check_retention(state, events, discrepancies)

    result = "discrepant" if discrepancies else ("inconclusive" if inconclusive else "clean")
    audit = AccountingAudit(
        audit_id=f"audit-{state.run_id}-{state.revision}",
        candidate_commit=candidate_commit,
        state_revision=state.revision,
        evidence_digest=evidence_digest(state, events),
        result=result,
        expected_counts=dict(sorted(expected.items())),
        recorded_counts=dict(sorted(recorded.items())),
        discrepancies=discrepancies,
        event_ids=sorted(event_ids),
        attempt_ids=sorted(attempt_ids),
    )
    report = _write_report(store, state, audit, events)
    store.save_record(state.run_id, AUDIT_RECORD, audit)
    return audit, report


def _check_retention(state: RunState, events: list[dict], discrepancies: list) -> None:
    """Audit every reopen interval, not only the latest one.

    An earlier redispatch of a retained worker stays visible after a later
    reopen. Each interval between consecutive reopen events is checked against
    the approved retained inventory, so new planning cannot hide the violation.
    """
    reopens = sorted(event.get("id") for event in events
                     if event.get("kind") == "feature_reopened"
                     and isinstance(event.get("id"), int))
    if not reopens:
        return
    specs = _manifest_specs(state)
    for worker_id, spec in specs.items():
        if spec.get("continuation") != "retain_complete":
            continue
        retained_handover = spec.get("retained_handover")
        if not retained_handover:
            discrepancies.append(AccountingDiscrepancy(
                kind="retention_provenance",
                detail=f"Retained worker {worker_id} has no retained handover reference",
            ))
        info = state.workers.get(worker_id, {})
        if not info.get("checked") or info.get("status") != "done":
            discrepancies.append(AccountingDiscrepancy(
                kind="retention_redispatched",
                detail=f"Retained worker {worker_id} is not recorded as complete after reopen",
            ))
        if spec.get("reviewed_commit") and info.get("sha") != spec.get("reviewed_commit"):
            discrepancies.append(AccountingDiscrepancy(
                kind="retention_commit_mismatch",
                detail=f"Retained worker {worker_id} commit does not match its reviewed commit",
            ))
        intervals = []
        for index, reopen in enumerate(reopens):
            end = reopens[index + 1] if index + 1 < len(reopens) else None
            intervals.append((reopen, end))
        for reopen, end in intervals:
            later_dispatches = [event for event in events
                                if event.get("agent") == worker_id
                                and event.get("kind") == "dispatch_intent"
                                and isinstance(event.get("id"), int)
                                and event["id"] > reopen
                                and (end is None or event["id"] < end)]
            if later_dispatches:
                discrepancies.append(AccountingDiscrepancy(
                    kind="retained_worker_redispatched",
                    detail=(f"Retained worker {worker_id} was redispatched after reopen "
                            f"interval beginning at event {reopen}"),
                    event_ids=[event["id"] for event in later_dispatches],
                ))


def _manifest_specs(state: RunState) -> dict[str, dict]:
    """Read retained worker declarations from the approved manifest snapshot.

    The run state does not carry manifest worker specs, so the CLI records the
    continuation inventory once at approval. When it is unavailable the audit
    reports nothing rather than inventing retention.
    """
    raw = state.artifacts.get("worker_continuation")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): value for key, value in data.items() if isinstance(value, dict)}


def _write_report(store: StateStore, state: RunState, audit: AccountingAudit,
                  events: list[dict]) -> Path:
    run_dir = store.run_dir(state.run_id)
    lines = [
        f"# Accounting audit: {audit.audit_id}",
        "",
        f"Result: {audit.result}",
        f"Candidate: {audit.candidate_commit}",
        f"State revision: {audit.state_revision}",
        f"Evidence digest: {audit.evidence_digest}",
        f"Recorded at: {audit.recorded_at}",
        "",
        "## Expected versus recorded",
        "",
        "| Counter | Expected | Recorded |",
        "|---|---|---|",
    ]
    for key in sorted(set(audit.expected_counts) | set(audit.recorded_counts)):
        lines.append(f"| {key} | {audit.expected_counts.get(key, 'unavailable')} | "
                     f"{audit.recorded_counts.get(key, 'unavailable')} |")
    lines.extend(["", "## Discrepancies", ""])
    if audit.discrepancies:
        for item in audit.discrepancies:
            suffix = f" (attempt {item.attempt_id})" if item.attempt_id else ""
            lines.append(f"- {item.kind}: {item.detail}{suffix}")
    else:
        lines.append("No discrepancies were detected.")
    lines.extend(["", "## Evidence references", ""])
    if audit.event_ids:
        lines.append("Journal event IDs: " + ", ".join(str(item) for item in audit.event_ids))
    else:
        lines.append("No accounting-relevant journal events were available.")
    if audit.attempt_ids:
        lines.append("Attempt IDs: " + ", ".join(audit.attempt_ids))
    lines.extend([
        "",
        ("This audit does not rewrite counters, grant approval, waive a failed mandatory "
         "check, reset a budget or resolve an escalation."),
        "",
    ])
    path = run_dir / "audit.md"
    atomic_write(path, "\n".join(lines))
    return path


def audit_is_current(store: StateStore, state: RunState, audit: AccountingAudit,
                     candidate_commit: str | None = None) -> bool:
    """An audit is current only while its evidence projection is unchanged.

    Passing the candidate also refuses a clean conclusion produced for a
    different assembled candidate even when all counters happen to match.
    """
    if candidate_commit is not None and audit.candidate_commit != candidate_commit:
        return False
    events = store.events(state.run_id)
    return evidence_digest(state, events) == audit.evidence_digest


def load_audit(store: StateStore, run_id: str) -> AccountingAudit | None:
    path = store.run_dir(run_id) / f"{AUDIT_RECORD}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ContractError(f"{path}: corrupt accounting audit: {exc}") from exc
    return AccountingAudit.model_validate(data)


def investigation_id_for(audit: AccountingAudit) -> str:
    """One stable investigation identity per evidence binding."""
    return f"investigation-{audit.evidence_digest[:16]}"


def investigation_is_current(store: StateStore, state: RunState,
                             audit: AccountingAudit) -> InvestigationRecord | None:
    """Return the completed investigation already bound to this evidence, if any."""
    record = load_investigation(store, state.run_id)
    if record is None or record.evidence_digest != audit.evidence_digest:
        return None
    if record.status != "complete" or not record.output_ref:
        return None
    output = Path(record.output_ref)
    if not output.is_file():
        return None
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    return record if digest == record.output_hash else None


def _investigation_intent(store: StateStore, state: RunState,
                          audit: AccountingAudit) -> dict | None:
    for event in store.events(state.run_id):
        if (event.get("kind") == "audit_investigation_intent"
                and event.get("evidence_digest") == audit.evidence_digest):
            return event
    return None


def investigation_state(store: StateStore, state: RunState,
                        audit: AccountingAudit) -> tuple[str, InvestigationRecord | None]:
    """Resolve the one bounded investigation for this evidence binding.

    Returns ``complete`` with the retained record, ``pending`` when a dispatch
    was already requested but has no terminal evidence yet, and ``absent`` when
    no attempt exists. A pending binding is never dispatched a second time.
    """
    current = investigation_is_current(store, state, audit)
    if current is not None:
        return "complete", current
    intent = _investigation_intent(store, state, audit)
    if intent is None:
        return "absent", None
    completed = [
        event for event in store.events(state.run_id)
        if event.get("kind") == "agent_completed"
        and event.get("agent") == "investigator"
        and isinstance(event.get("id"), int)
        and event["id"] > intent.get("id", 0)
    ]
    output = store.run_dir(state.run_id) / "investigation.md"
    if completed and output.is_file():
        attempt_id = (state.workers.get("investigator", {}).get("attempt_id")
                      or "investigator")
        record = record_investigation(store, state, audit, attempt_id=attempt_id,
                                      output=output)
        return "complete", record
    return "pending", None


def record_investigation(store: StateStore, state: RunState, audit: AccountingAudit,
                         *, attempt_id: str, output: Path,
                         status: str | None = None) -> InvestigationRecord:
    digest = hashlib.sha256(output.read_bytes()).hexdigest() if output.is_file() else None
    if status is None:
        status = "complete" if digest else "failed"
    record = InvestigationRecord(
        investigation_id=investigation_id_for(audit),
        audit_id=audit.audit_id,
        evidence_digest=audit.evidence_digest,
        attempt_id=attempt_id,
        status=status,
        output_ref=str(output) if output.is_file() else None,
        output_hash=digest,
    )
    store.save_record(state.run_id, INVESTIGATION_RECORD, record)
    return record


def investigation_inputs(store: StateStore, state: RunState, audit: AccountingAudit) -> Path:
    """Write the evidence-only packet a bounded investigator may read."""
    run_dir = store.run_dir(state.run_id)
    events = relevant_events(store.events(state.run_id))
    packet = run_dir / "investigation-input.md"
    lines = [
        f"# Accounting investigation input: {audit.audit_id}",
        "",
        f"Audit result: {audit.result}",
        f"Evidence digest: {audit.evidence_digest}",
        "",
        "## Discrepancies",
        "",
    ]
    lines.extend(f"- {item.kind}: {item.detail}" for item in audit.discrepancies)
    if not audit.discrepancies:
        lines.append("No discrepancies were recorded; this investigation was requested explicitly.")
    lines.extend(["", "## Attempt-correlated evidence", ""])
    for event in events:
        lines.append(
            f"- {event.get('id')}: {event.get('kind')} agent={event.get('agent')} "
            f"attempt={event.get('attempt')} issue={event.get('issue')}")
    lines.extend([
        "",
        ("You may not edit implementation, plans, counters, state or journal, dispatch "
         "workers, waive a failed mandatory check or grant approval. Write only your "
         "investigation report."),
        "",
    ])
    atomic_write(packet, "\n".join(lines))
    return packet


def record_human_decision(store: StateStore, state: RunState, audit: AccountingAudit, *,
                          action: str, reason: str, operator: str) -> HumanDecision:
    decision = HumanDecision(
        actor=operator, rationale=reason, audit_hash=audit.evidence_digest, action=action)
    store.save_record(state.run_id, DECISION_RECORD, decision)
    return decision


def load_decision(store: StateStore, run_id: str) -> HumanDecision | None:
    path = store.run_dir(run_id) / f"{DECISION_RECORD}.json"
    if not path.exists():
        return None
    try:
        return HumanDecision.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, ValueError) as exc:
        raise ContractError(f"{path}: corrupt audit decision: {exc}") from exc


def load_investigation(store: StateStore, run_id: str) -> InvestigationRecord | None:
    path = store.run_dir(run_id) / f"{INVESTIGATION_RECORD}.json"
    if not path.exists():
        return None
    try:
        return InvestigationRecord.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, ValueError) as exc:
        raise ContractError(f"{path}: corrupt investigation record: {exc}") from exc


def attempt_record(state: RunState, *, attempt_id: str, kind: str, issue_id: str | None = None,
                   assignment_id: str | None = None, repair_ordinal: int = 0) -> AttemptRecord:
    return AttemptRecord(
        attempt_id=attempt_id, run_id=state.run_id, round=state.round, issue_id=issue_id,
        assignment_id=assignment_id, repair_ordinal=repair_ordinal, kind=kind,
        started_at=timestamp(),
    )


def close_attempt(record: AttemptRecord, outcome: str) -> AttemptRecord:
    return record.model_copy(update={
        "completed_at": datetime.now(UTC).isoformat(),
        "outcome": outcome if outcome in {"complete", "failed", "interrupted", "unknown"}
        else "unknown",
    })


def record_worker_continuation(manifest: Manifest, state: RunState) -> None:
    """Persist the approved continuation inventory for later audit use."""
    state.artifacts["worker_continuation"] = json.dumps(
        {
            worker.id: {
                "continuation": worker.continuation,
                "retained_handover": worker.retained_handover,
                "reviewed_commit": worker.reviewed_commit,
                "retained_content_hashes": worker.retained_content_hashes,
            }
            for worker in manifest.workers
        },
        sort_keys=True,
    )
