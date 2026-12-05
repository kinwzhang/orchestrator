"""Markdown reports generated from recorded facts, never code-quality judgments."""
import re
from collections import defaultdict
from datetime import datetime
from io import StringIO
from pathlib import Path

from rich.console import Console
from rich.table import Table
from rich.text import Text

from orch.contracts import RunState
from orch.store import atomic_write

# Untrusted values may reach a terminal through state, handovers or summaries.
# Strip ANSI/OSC/control sequences and always render through literal Text so
# Rich markup in stored content is never interpreted.
_OSC_SEQUENCE = re.compile(r"\x1b\][^\x07]*(?:\x07|\x1b\\)")
_ANSI_SEQUENCE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_SHORT_SUMMARY_LIMIT = 100
_NO_TIMESTAMP = "—"
_UNVERIFIED_TIMESTAMP = "unavailable (unverified timestamp)"
_UNKNOWN = "unknown"


def _safe_text(value) -> str:
    text = "" if value is None else str(value)
    text = _OSC_SEQUENCE.sub("", text)
    text = _ANSI_SEQUENCE.sub("", text)
    return "".join(c for c in text if c in "\n\t" or ord(c) >= 32 and ord(c) != 127)


def _localize(moment: datetime) -> datetime:
    """Conversion seam: use the system zone applicable to this instant.

    ``astimezone`` with no argument asks the platform for the local offset that
    applies to the specific instant, so it is portable and honours daylight
    transitions. Tests may replace this function to control the boundary.
    """
    return moment.astimezone()


def format_local_timestamp(value, *, localize=None) -> str:
    """Display one stored structured instant in system-local time.

    Persisted values stay untouched. Absent values use an em dash; malformed,
    unsafe or timezone-naive legacy values are reported as unavailable rather
    than assumed to be UTC or echoed back to the terminal. The returned text
    includes seconds and a colon-separated numeric UTC offset.
    """
    text = "" if value is None else _safe_text(value).strip()
    if not text:
        return _NO_TIMESTAMP
    try:
        moment = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return _UNVERIFIED_TIMESTAMP
    if moment.tzinfo is None or moment.utcoffset() is None:
        return _UNVERIFIED_TIMESTAMP
    convert = localize or _localize
    try:
        local = convert(moment)
    except (OverflowError, OSError, ValueError):
        return _UNVERIFIED_TIMESTAMP
    if local.tzinfo is None or local.utcoffset() is None:
        return _UNVERIFIED_TIMESTAMP
    return local.isoformat(sep=" ", timespec="seconds")


def _identity_value(value) -> str | None:
    if not isinstance(value, str):
        return None
    text = _safe_text(value).strip()
    return text or None


def attempt_identity(info: dict, attempt_id) -> tuple[str, str]:
    """Return the recorded provider and model for exactly one attempt.

    This reads only invocation evidence captured at the adapter boundary. It
    never consults current preferences, role defaults or display names. Missing,
    malformed, mismatched or conflicting evidence is reported as unknown; a
    known model is still shown when only its provider is unqualified.
    """
    if not isinstance(info, dict) or not isinstance(attempt_id, str):
        return (_UNKNOWN, _UNKNOWN)
    mapping = info.get("invocation_attempts")
    if not isinstance(mapping, dict):
        return (_UNKNOWN, _UNKNOWN)
    entry = mapping.get(attempt_id)
    if not isinstance(entry, dict) or entry.get("evidence_status") != "recorded":
        return (_UNKNOWN, _UNKNOWN)
    recorded_id = entry.get("attempt_id")
    if recorded_id is not None and recorded_id != attempt_id:
        return (_UNKNOWN, _UNKNOWN)
    provider = _identity_value(entry.get("provider")) or _UNKNOWN
    model = _identity_value(entry.get("model")) or _UNKNOWN
    if provider.casefold() == _UNKNOWN:
        provider = _UNKNOWN
    return (provider, model)


def _short(value, limit: int = _SHORT_SUMMARY_LIMIT) -> str:
    text = " ".join(_safe_text(value).split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def _table(title: str, columns, rows) -> Table:
    table = Table(title=Text(_safe_text(title)), show_lines=False)
    for column in columns:
        table.add_column(_safe_text(column))
    for row in rows:
        table.add_row(*(Text(_safe_text(value)) for value in row))
    return table


def _field_table(title: str, pairs) -> Table:
    return _table(title, ("Field", "Value"), pairs)


def _render(parts, width: int) -> str:
    buffer = StringIO()
    console = Console(file=buffer, width=max(20, int(width)),
                      force_terminal=False, color_system=None, highlight=False)
    for part in parts:
        console.print(part)
    return buffer.getvalue().rstrip("\n")


_HUMAN_ACTIONS = {
    "APPROVE": "Review the plan, then run orch approve",
    "HUMAN_TEST": "Test the feature branch, then run orch done",
    "RESUME": "Review the blocker or pause, then run orch resume",
    "NONE": "No further action; the run is complete or aborted",
}


def _checks_text(info: dict) -> str:
    """Only claim checks for the current attempt when completion was recorded."""
    checks = info.get("checks")
    if info.get("checked") is True:
        return _safe_text(checks) if checks not in (None, "") else "recorded"
    if checks not in (None, ""):
        return "not confirmed for this attempt"
    return "pending"


def _invocation_text(provider: str, model: str) -> str:
    if provider == _UNKNOWN and model == _UNKNOWN:
        return _UNKNOWN
    return f"{provider} / {model}"


def _worker_rows(state: RunState):
    rows = []
    for name in sorted(state.workers):
        info = state.workers[name]
        provider, model = attempt_identity(info, info.get("attempt_id"))
        rows.append((
            name,
            info.get("role", "unrecorded"),
            info.get("status", "pending"),
            info.get("attempt", 0),
            _invocation_text(provider, model),
            _checks_text(info),
            format_local_timestamp(info.get("activity")),
        ))
    return rows


def _attempt_sort_key(attempt_id: str):
    return [int(part) if part.isdigit() else part
            for part in re.split(r"(\d+)", str(attempt_id))]


def _attempt_rows(state: RunState):
    """Enumerate retained invocation evidence plus each current attempt."""
    rows = []
    for name in sorted(state.workers):
        info = state.workers[name]
        mapping = info.get("invocation_attempts")
        if not isinstance(mapping, dict):
            mapping = {}
        attempt_ids = set(mapping)
        current = info.get("attempt_id")
        if isinstance(current, str) and current:
            attempt_ids.add(current)
        for attempt_id in sorted(attempt_ids, key=_attempt_sort_key):
            entry = mapping.get(attempt_id)
            provider, model = attempt_identity(info, attempt_id)
            adapter = _identity_value(entry.get("adapter")) if isinstance(entry, dict) else None
            if isinstance(entry, dict) and entry.get("evidence_status") == "recorded":
                evidence = "recorded"
            elif isinstance(entry, dict):
                evidence = "conflicting (shown as unknown)"
            else:
                evidence = "unknown"
            rows.append((name, attempt_id, adapter or _UNKNOWN, provider, model, evidence))
    return rows


def _dependency_lookup(state: RunState) -> dict:
    if state.dependency_record is None:
        return {}
    return {item.dependent_issue_id: item for item in state.dependency_record.dependencies}


def _deferred_stages(issue) -> list[str]:
    stages = set()
    for transition in issue.lifecycle_history:
        for evidence in transition.evidence:
            if evidence.startswith("deferred-stage:"):
                stages.add(evidence.split(":", 1)[1])
    return sorted(stages)


def _issue_rows(state: RunState, dependencies: dict):
    rows, details, long_summaries = [], [], []
    for identity in sorted(state.issues):
        issue = state.issues[identity]
        legacy = f" (legacy {issue.legacy_status})" if issue.legacy_status else ""
        deferred = _deferred_stages(issue)
        deferral = f" (deferred for {', '.join(deferred)})" if deferred else ""
        summary = " ".join(_safe_text(issue.summary).split())
        if len(summary) > _SHORT_SUMMARY_LIMIT:
            long_summaries.append((identity, summary))
        rows.append((
            identity,
            f"{issue.lifecycle}{legacy}{deferral}",
            issue.attempt,
            issue.reassignments,
            issue.worker,
            _short(summary) or "no summary recorded",
        ))
        dependency = dependencies.get(identity)
        waits = []
        if dependency is not None:
            waits = sorted(set(dependency.prerequisite_issue_ids)
                           | set(dependency.verification_prerequisites))
        assignments = []
        for number, assignment in enumerate(issue.assignments, start=1):
            assignments.append(
                f"assignment {number}: {assignment.repairs} repairs, "
                f"{assignment.failed_repairs} failed, {assignment.review_rounds} review rounds")
        parts = [
            f"root {issue.root_issue_id}",
            f"parent {issue.parent_issue_id or 'none'}",
            f"depth {issue.depth}",
            f"owner role {issue.owner_role or 'unrecorded'}",
            f"waits on {', '.join(waits) if waits else 'nothing declared'}",
            "; ".join(assignments) if assignments else "no assignments recorded",
        ]
        details.append(f"- {identity}: " + "; ".join(parts))
    return rows, details, long_summaries


def _application_rows(state: RunState):
    rows, gaps = [], []
    for identity in sorted(state.review_applications):
        application = state.review_applications[identity]
        state_label = "complete" if application.complete else "pending"
        rows.append((
            identity,
            application.reviewer_role,
            f"{len(application.applied_entry_ids)}/{len(application.entries)}",
            application.next_entry_index,
            state_label,
        ))
        for entry in application.entries:
            if entry.state != "applied":
                gaps.append(
                    f"- {identity}: waiting to apply entry {entry.entry_id} "
                    f"at position {entry.order_index}")
    return rows, gaps


def _dependency_rows(state: RunState):
    record = state.dependency_record
    if record is None:
        return []
    rows = []
    for item in sorted(record.dependencies, key=lambda entry: entry.dependent_issue_id):
        waits = sorted(set(item.prerequisite_issue_ids) | set(item.verification_prerequisites))
        rows.append((
            item.dependent_issue_id,
            ", ".join(waits) if waits else "nothing declared",
            ", ".join(item.shared_resource_paths) if item.shared_resource_paths else "none",
            ", ".join(item.verification_prerequisites) if item.verification_prerequisites
            else "none",
        ))
    return rows


def _render_agents(state: RunState, width: int):
    rows = _worker_rows(state)
    if not rows:
        return [Text("Agents: no agents recorded.")]
    columns = ("Agent", "Role", "Status", "Attempt", "Invocation", "Checks",
               "Activity (local)")
    if width < 72:
        parts = [Text("Agents", style="bold")]
        for row in rows:
            parts.append(_field_table(f"Agent: {row[0]}", zip(columns[1:], row[1:])))
        return parts
    return [Text("Agents", style="bold"), _table("", columns, rows)]


def _render_attempts(state: RunState, width: int):
    rows = _attempt_rows(state)
    if not rows:
        return []
    columns = ("Agent", "Attempt", "Adapter", "Provider", "Model", "Evidence")
    parts = [Text("Attempt invocations (recorded at the adapter boundary; "
                  "current preferences are never used)", style="bold")]
    if width < 100:
        for row in rows:
            parts.append(_field_table(f"Attempt: {row[1]} ({row[0]})",
                                      zip(columns[2:], row[2:])))
    else:
        parts.append(_table("", columns, rows))
    return parts


def _render_issues(state: RunState, width: int):
    dependencies = _dependency_lookup(state)
    rows, details, long_summaries = _issue_rows(state, dependencies)
    if not rows:
        return [Text("Issues: no issues recorded.")]
    columns = ("ID", "Lifecycle", "Attempt", "Reassignments", "Owner", "Summary")
    if width < 100:
        parts = [Text("Issues", style="bold")]
        for row in rows:
            parts.append(_field_table(f"Issue: {row[0]}", zip(columns[1:], row[1:])))
    else:
        parts = [Text("Issues", style="bold"), _table("", columns, rows)]
    if details:
        parts.append(Text("Issue details", style="bold"))
        parts.extend(Text(line) for line in details)
    if long_summaries:
        parts.append(Text("Full issue summaries", style="bold"))
        parts.extend(Text(f"- {identity}: {summary}")
                     for identity, summary in long_summaries)
    return parts


def _render_applications(state: RunState, width: int):
    rows, gaps = _application_rows(state)
    if not rows:
        return []
    columns = ("Application", "Role", "Applied", "Next entry", "State")
    parts = [Text("Review applications (application progress is separate from issue lifecycle)",
                  style="bold")]
    if width < 100:
        for row in rows:
            parts.append(_field_table(f"Application: {row[0]}", zip(columns[1:], row[1:])))
    else:
        parts.append(_table("", columns, rows))
    if gaps:
        parts.append(Text("Pending application entries", style="bold"))
        parts.extend(Text(line) for line in gaps)
    return parts


def _render_dependencies(state: RunState, width: int):
    rows = _dependency_rows(state)
    if not rows:
        return []
    columns = ("Dependent issue", "Waits on", "Shared paths", "Verification waits")
    parts = [Text("Dependency record", style="bold")]
    if width < 100:
        for row in rows:
            parts.append(_field_table(f"Dependent issue: {row[0]}", zip(columns[1:], row[1:])))
    else:
        parts.append(_table("", columns, rows))
    return parts


def render_status(state: RunState, *, plan_path, run_path, width: int = 100,
                  detail: bool = True) -> str:
    """Render one already-loaded run as terminal-safe plain text.

    Reads nothing and mutates nothing. ``detail`` selects the full operator view
    with agent, issue and application sections; the compact view is the run
    summary used for the no-slug multi-run overview.
    """
    from orch.workflow import next_action

    action = next_action(state)
    parts = []
    if state.error:
        parts.append(Text(_safe_text(f"Blocker: {state.error}")))
    summary = [
        ("Slug", state.slug),
        ("Phase", state.phase),
        ("Stage", state.stage),
        ("Cycle", state.round),
        ("Next action", action),
    ]
    human_action = _HUMAN_ACTIONS.get(action)
    if human_action:
        summary.append(("Human action", human_action))
    summary.extend((
        ("Run started (local)", format_local_timestamp(state.started_at)),
        ("Last updated (local)", format_local_timestamp(state.updated_at)),
    ))
    summary.extend((("Plan", plan_path), ("Run", run_path)))
    parts.append(_field_table(f"Run summary: {state.slug}", summary))
    if detail:
        parts.append(Text(""))
        parts.extend(_render_agents(state, width))
        attempts = _render_attempts(state, width)
        if attempts:
            parts.append(Text(""))
            parts.extend(attempts)
        parts.append(Text(""))
        parts.extend(_render_issues(state, width))
        applications = _render_applications(state, width)
        if applications:
            parts.append(Text(""))
            parts.extend(applications)
        dependencies = _render_dependencies(state, width)
        if dependencies:
            parts.append(Text(""))
            parts.extend(dependencies)
    else:
        attempts = _render_attempts(state, width)
        if attempts:
            parts.append(Text(""))
            parts.extend(attempts)
    return _render(parts, width)


# ---------------------------------------------------------------------------
# I9 observation projections: durable state and journal become typed status
# ---------------------------------------------------------------------------

_CANONICAL_STAGES = ("PLAN", "PREPARE", "WORK", "CHECK", "REVIEW", "MERGE", "NOTIFY")
_COMPLETION_KINDS = {"agent_completed", "process_completed", "planning_exited",
                     "review_role_completed"}
_FAILURE_KINDS = {"agent_failed", "worker_check_failed", "planning_launch_failed"}
_INTERRUPTION_KINDS = {"planning_interrupted", "interrupted_job_reconciled", "run_stopped"}


def run_revision(state: RunState) -> str:
    return f"run:{state.run_id}:{state.revision}"


def _event_time(event: dict) -> str | None:
    value = event.get("time")
    return value if isinstance(value, str) else None


def _events_for_attempt(events: list[dict], attempt_id: str) -> list[dict]:
    return [event for event in events if event.get("attempt") == attempt_id]


def _attempt_status(events: list[dict], attempt_id: str, fallback: str | None) -> str:
    related = _events_for_attempt(events, attempt_id)
    if any(event.get("kind") in _FAILURE_KINDS for event in related):
        return "failed"
    if any(event.get("kind") in _INTERRUPTION_KINDS for event in related):
        return "interrupted"
    if any(event.get("kind") in _COMPLETION_KINDS for event in related):
        return "done"
    return fallback or "running"


def _completed_at(events: list[dict], attempt_id: str) -> str | None:
    """Only a durable terminal event proves completion; never invent a time."""
    for event in _ordered_events(events):
        if (event.get("attempt") == attempt_id
                and event.get("kind") in _COMPLETION_KINDS | _FAILURE_KINDS | _INTERRUPTION_KINDS):
            return _event_time(event)
    return None


def _terminal_duration(events: list[dict], attempt_id: str) -> float | None:
    """Freeze elapsed time from the exact terminal event for that attempt."""
    for event in _ordered_events(events):
        if event.get("attempt") != attempt_id:
            continue
        if event.get("kind") not in _COMPLETION_KINDS | _FAILURE_KINDS | _INTERRUPTION_KINDS:
            continue
        value = event.get("duration_seconds")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def terminal_attempt_projection(state: RunState, events: list[dict],
                                logical_id: str) -> dict | None:
    """One read-only worker observation shared by status, watch and gateway.

    A completion event bound to the persisted attempt wins over stale running
    fields. An event for an older attempt never terminates a newer attempt. A
    missing terminal event leaves completion unavailable rather than inventing
    one from the current clock.
    """
    info = state.workers.get(logical_id)
    if not isinstance(info, dict):
        return None
    attempt_id = info.get("attempt_id")
    if not isinstance(attempt_id, str):
        return None
    status = _attempt_status(events, attempt_id, info.get("status"))
    if info.get("status") in {"interrupted", "failed"} and status == "running":
        status = info["status"]
    duration = _terminal_duration(events, attempt_id)
    if duration is None and status in {"done", "failed", "interrupted"}:
        recorded = info.get("duration_seconds")
        if (info.get("attempt_id") == attempt_id
                and isinstance(recorded, (int, float))
                and not isinstance(recorded, bool)):
            duration = float(recorded)
    return {
        "logical_id": logical_id,
        "attempt_id": attempt_id,
        "status": status,
        "started_at": info.get("started_at") if info.get("attempt_id") == attempt_id else None,
        "completed_at": _completed_at(events, attempt_id),
        "duration_seconds": duration,
    }


def _ordered_events(events: list[dict]) -> list[dict]:
    """Stable journal order; the numeric event id is authoritative."""
    def key(event: dict):
        value = event.get("id")
        ordinal = value if isinstance(value, int) and not isinstance(value, bool) else 0
        return (ordinal, str(event.get("time") or ""))
    return sorted(events, key=key)


def attempt_output_paths(state: RunState, events: list[dict],
                         attempt_id: str) -> list[Path]:
    """Recorded output targets of exactly this attempt, in stable order.

    The dispatch intent is durable evidence written before the process starts;
    the persisted worker row is consulted only when it still names the same
    attempt identity. A path is returned whether or not the file still exists so
    a later read can distinguish a removed document from an unrecorded one.
    """
    candidates: list[object] = []
    for event in _ordered_events(events):
        if (event.get("kind") == "dispatch_intent"
                and event.get("attempt") == attempt_id):
            candidates.append(event.get("output"))
    for info in state.workers.values():
        if info.get("attempt_id") == attempt_id:
            candidates.append(info.get("output"))
            break
    paths: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        try:
            resolved = Path(candidate).resolve()
        except (OSError, RuntimeError):
            continue
        key = str(resolved)
        if key not in seen:
            seen.add(key)
            paths.append(resolved)
    return paths


def _attempt_output_refs(state: RunState, events: list[dict], attempt_id: str,
                         event: dict) -> list[dict]:
    """Evidence bound to this exact attempt, never to a later replacement.

    The dispatch intent records the output path before the process starts; the
    persisted worker row is consulted only when it still names the same attempt
    identity. A missing file stays an honest empty list.
    """
    import hashlib

    paths = attempt_output_paths(state, events, attempt_id)
    if not paths and isinstance(event.get("output"), str):
        paths = [Path(event["output"])]
    for path in paths:
        if not path.is_file():
            continue
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
        return [{"path": str(path.resolve()), "sha256": digest}]
    return []


def stage_visits(state: RunState, events: list[dict]) -> list[dict]:
    """Reconstruct evidenced stage visits with their lifecycle cycle.

    A visit is entered only by a recorded transition event. ``cycle`` is the
    lifecycle cycle recorded with that exact transition, so a later gate can
    never be confused with a same-named visit from another cycle. Historical
    visits keep their recorded identity and are never rewritten.
    """
    events = _ordered_events(events)
    visits: list[dict] = []
    current_visit: dict | None = None
    visit_count = 0

    def close_visit(moment: str | None):
        nonlocal current_visit
        if current_visit is not None and current_visit["completed_at"] is None:
            current_visit["completed_at"] = moment or current_visit["started_at"]
            current_visit["state"] = "complete"
        current_visit = None

    planned = any(event.get("agent") == "planner" for event in events) or state.phase in {
        "DISCUSSING", "PLAN_READY", "APPROVED", "RUNNING", "AWAITING_TEST", "DONE"}
    if planned:
        planner_events = [event for event in events if event.get("agent") == "planner"
                          and event.get("kind") in {"dispatch_intent", "process_started",
                                                    "planning_exited", "planning_interrupted"}]
        started = next((_event_time(event) for event in planner_events
                        if event.get("kind") in {"dispatch_intent", "process_started"}), None)
        completed = next((_event_time(event) for event in reversed(planner_events)
                          if event.get("kind") in {"planning_exited", "planning_interrupted"}),
                         None)
        state_name = "complete" if completed else ("running" if state.phase == "DISCUSSING"
                                                   else "complete")
        current_visit = {
            "id": "stage-plan", "stage": "PLAN", "visit_id": "plan-1",
            "started_at": started, "completed_at": completed, "state": state_name,
            "start_event_id": None, "predecessor_ids": [], "cycle": state.round,
        }
        visits.append(current_visit)
        if completed:
            current_visit = None

    for event in events:
        if event.get("kind") != "transition":
            continue
        stage = event.get("stage")
        if not isinstance(stage, str) or stage not in _CANONICAL_STAGES:
            continue
        moment = _event_time(event)
        if current_visit is not None and current_visit["stage"] == stage:
            continue
        close_visit(moment)
        visit_count += 1
        current_visit = {
            "id": f"stage-{stage.lower()}-{visit_count}",
            "stage": stage,
            "visit_id": f"visit-{visit_count}",
            "started_at": moment, "completed_at": None, "state": "running",
            "start_event_id": event.get("id"), "predecessor_ids": [],
            "cycle": (event.get("cycle") if isinstance(event.get("cycle"), int)
                      and not isinstance(event.get("cycle"), bool) else None),
        }
        visits.append(current_visit)

    if not visits and state.stage in _CANONICAL_STAGES:
        visit_count += 1
        current_visit = {
            "id": f"stage-{state.stage.lower()}-{visit_count}",
            "stage": state.stage, "visit_id": f"visit-{visit_count}",
            "started_at": state.started_at, "completed_at": None, "state": "running",
            "start_event_id": None, "predecessor_ids": [], "cycle": state.round,
        }
        visits.append(current_visit)
    return visits


def gateway_nodes(state: RunState, events: list[dict]) -> list:
    from orch.contracts import GatewayNode

    events = _ordered_events(events)
    visits = stage_visits(state, events)

    # Attempts are bound to the visit that was active at dispatch time, never
    # to whichever stage happens to be running when the snapshot is rendered.
    attempts: list[dict] = []
    by_logical: dict[str, dict] = {}
    active: dict | None = visits[0] if visits and visits[0]["id"] == "stage-plan" else None
    visit_index = 0 if active is not None else -1
    for event in events:
        while (visit_index + 1 < len(visits)
               and visits[visit_index + 1].get("start_event_id") is not None
               and visits[visit_index + 1]["start_event_id"] == event.get("id")):
            visit_index += 1
            active = visits[visit_index]
        if event.get("kind") != "dispatch_intent":
            continue
        logical = event.get("agent")
        attempt_id = event.get("attempt")
        if not isinstance(logical, str) or not isinstance(attempt_id, str):
            continue
        related = _events_for_attempt(events, attempt_id)
        failed = any(item.get("kind") in _FAILURE_KINDS for item in related)
        interrupted = any(item.get("kind") in _INTERRUPTION_KINDS for item in related)
        complete = any(item.get("kind") in _COMPLETION_KINDS for item in related)
        node_state = ("failed" if failed else "interrupted" if interrupted
                      else "complete" if complete else "running")
        prior = by_logical.get(logical)
        attempt = {
            "id": f"attempt-{attempt_id}",
            "logical": logical,
            "attempt_id": attempt_id,
            "visit_id": f"attempt-{attempt_id}",
            "parent_id": active["id"] if active is not None else None,
            "stage": event.get("role") or logical,
            "kind": ("retry" if prior is not None and active is not None
                     and prior["parent_id"] == active["id"] else "attempt"),
            "state": node_state,
            "started_at": _event_time(event),
            "completed_at": _completed_at(events, attempt_id),
            "previous_id": prior["id"] if prior is not None else None,
            "previous_state": prior["state"] if prior is not None else None,
            "previous_parent": prior["parent_id"] if prior is not None else None,
            "start_event_id": event.get("id"),
            "output_refs": _attempt_output_refs(state, events, attempt_id, event),
        }
        if prior is None:
            attempt["predecessor_ids"] = ([active["id"]] if active is not None else [])
        elif active is not None and prior["parent_id"] == active["id"]:
            # Retry history is causal within one stage visit. A reopened visit
            # has its own prerequisites even when an earlier attempt was left
            # interrupted: using that old attempt alone bypasses the new stage
            # and pulls a later reviewer above its contemporaneous peers.
            attempt["predecessor_ids"] = [prior["id"]]
        else:
            attempt["predecessor_ids"] = ([active["id"]] if active is not None else [])
        attempts.append(attempt)
        by_logical[logical] = attempt

    for index, visit in enumerate(visits):
        if index == 0:
            visit["predecessor_ids"] = []
            continue
        previous = visits[index - 1]
        latest: dict[str, dict] = {}
        for attempt in attempts:
            if attempt["parent_id"] == previous["id"]:
                latest[attempt["logical"]] = attempt
        joined = [attempt["id"] for attempt in attempts
                  if attempt["parent_id"] == previous["id"]
                  and latest.get(attempt["logical"]) is attempt
                  and attempt["state"] == "complete"]
        # A join names every evidenced completion; with no attempt evidence the
        # sequence falls back to the previous visit rather than an invented node.
        visit["predecessor_ids"] = joined or [previous["id"]]

    # A stage that was never observed is a future placeholder, not an edge.
    nodes = [GatewayNode(**{**{key: value for key, value in visit.items()
                               if key not in {"start_event_id", "cycle"}},
                            "parent_id": None, "attempt_id": None,
                            "kind": "stage"}) for visit in visits]
    nodes.extend(GatewayNode(**{
        key: value for key, value in attempt.items()
        if key not in {"logical", "previous_id", "previous_state", "previous_parent",
                       "start_event_id"}
    }) for attempt in attempts)

    attempt_by_attempt_id = {attempt["attempt_id"]: attempt for attempt in attempts}
    visit_by_id = {visit["id"]: visit for visit in visits}

    def _event_id(event: dict) -> int | None:
        value = event.get("id")
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    def _visit_at(event: dict) -> dict | None:
        """The evidenced stage visit active at this event, if it is known.

        A visit is entered by a recorded transition event; only an event whose
        ordinal falls inside that visit's interval is bound. A missing or
        ambiguous interval stays unbound rather than being inferred from stage
        labels or array adjacency.
        """
        event_id = _event_id(event)
        if event_id is None:
            return None
        active = None
        for visit in visits:
            start = visit.get("start_event_id")
            if not isinstance(start, int) or isinstance(start, bool):
                continue
            if start <= event_id:
                active = visit
        return active

    def _bound_attempt(event: dict, *, by_agent: bool = False) -> dict | None:
        """The exact attempt a failure event names, never merely the latest one.

        ``attempt``/``attempt_id`` are explicit operation identities. A check
        failure records only its worker identity, so for that event the latest
        recorded attempt of the same worker node is the bound one; when no such
        attempt exists the binding stays unknown.
        """
        related = attempt_by_attempt_id.get(event.get("attempt")) or (
            attempt_by_attempt_id.get(event.get("attempt_id")))
        if related is not None or not by_agent:
            return related
        logical = event.get("agent")
        event_id = _event_id(event)
        if not isinstance(logical, str) or event_id is None:
            return None
        candidates = [attempt for attempt in attempts
                      if attempt["logical"] == logical
                      and isinstance(attempt.get("start_event_id"), int)
                      and not isinstance(attempt.get("start_event_id"), bool)
                      and attempt["start_event_id"] <= event_id]
        return candidates[-1] if candidates else None

    failure_node_kinds = {"escalated", "worker_check_failed", "review_role_escalated"}
    for event in events:
        kind = event.get("kind")
        if kind not in _INTERRUPTION_KINDS | failure_node_kinds:
            continue
        if _event_id(event) is None:
            continue
        related = _bound_attempt(event, by_agent=(kind == "worker_check_failed"))
        parent = visit_by_id.get(related["parent_id"]) if related else None
        if parent is None:
            parent = _visit_at(event)
        predecessors = [related["id"]] if related is not None else (
            [parent["id"]] if parent is not None else [])
        node_id = (f"interruption-{_event_id(event)}" if kind in _INTERRUPTION_KINDS
                   else f"failure-{_event_id(event)}")
        nodes.append(GatewayNode(
            id=node_id,
            parent_id=parent["id"] if parent is not None else None,
            visit_id=node_id,
            attempt_id=(related["attempt_id"] if related is not None else None),
            stage="INTERRUPTION" if kind in _INTERRUPTION_KINDS else "FAILURE",
            kind="interruption" if kind in _INTERRUPTION_KINDS else "failure",
            state="interrupted" if kind in _INTERRUPTION_KINDS else "failed",
            started_at=_event_time(event), completed_at=_event_time(event),
            predecessor_ids=predecessors))
    visited = {node.stage for node in nodes if node.kind == "stage"}
    for stage in _CANONICAL_STAGES:
        if stage in visited:
            continue
        nodes.append(GatewayNode(
            id=f"placeholder-{stage.lower()}", parent_id=None,
            visit_id=f"placeholder-{stage.lower()}", attempt_id=None,
            stage=stage, kind="placeholder", state="future",
            started_at=None, completed_at=None))
    return nodes


def gateway_planner_sessions(state: RunState, events: list[dict]) -> list[dict]:
    sessions: dict[str, dict] = {}
    for event in events:
        if event.get("agent") != "planner":
            continue
        attempt = event.get("attempt")
        if not isinstance(attempt, str):
            continue
        entry = sessions.setdefault(attempt, {
            "attempt_id": attempt, "started_at": None, "completed_at": None})
        if (entry["started_at"] is None
                and event.get("kind") in {"dispatch_intent", "process_started"}):
            entry["started_at"] = _event_time(event)
        if event.get("kind") in {"planning_exited", "planning_interrupted", "process_completed"}:
            entry["completed_at"] = _event_time(event)
    planner = state.workers.get("planner", {})
    attempt_id = planner.get("attempt_id")
    if isinstance(attempt_id, str) and attempt_id not in sessions:
        sessions[attempt_id] = {
            "attempt_id": attempt_id,
            "started_at": planner.get("started_at"),
            "completed_at": None,
        }
    for entry in sessions.values():
        if (entry["completed_at"] is None and entry["attempt_id"] == attempt_id
                and planner.get("status") in {"done", "failed", "interrupted"}):
            entry["completed_at"] = _completed_at(events, attempt_id)
        if entry["started_at"] is None:
            entry["started_at"] = None
    return [sessions[key] for key in sorted(sessions)]


def gateway_agent_activity(state: RunState, events: list[dict]) -> list[dict]:
    activity = []
    for logical_id in sorted(state.workers):
        projected = terminal_attempt_projection(state, events, logical_id)
        if projected is None:
            continue
        activity.append(projected)
    return activity


def gateway_actions(state: RunState) -> list:
    from orch.contracts import GatewayAction

    actions = []
    if state.phase in {"DRAFT", "DISCUSSING"}:
        actions.append(GatewayAction(id="next", enabled=True))
    elif state.phase == "PLAN_READY":
        actions.append(GatewayAction(id="approve_execution", enabled=True))
    elif state.phase in {"APPROVED", "RUNNING"}:
        actions.append(GatewayAction(id="next", enabled=True))
        actions.append(GatewayAction(id="pause", enabled=True))
    elif state.phase == "AWAITING_TEST":
        actions.append(GatewayAction(
            id="accept_delivery", enabled=True, reason="Delivery acceptance is an explicit human action"))
    elif state.phase in {"PAUSED", "ESCALATED"}:
        actions.append(GatewayAction(
            id="resume", enabled=bool(state.approved_hashes),
            reason=(None if state.approved_hashes
                    else "Execution approval is not recorded")))
    else:
        actions.append(GatewayAction(
            id="reopen", enabled=True,
            reason="Finished or aborted run; reopen with operator notes"))
    return actions


def plan_observation(state: RunState, plan: Path | None) -> dict | None:
    """The canonical plan document of this run and its recorded approval hash.

    The document is the registered plan folder's own Markdown file, never the
    project root, the launch directory or another development's plan. The
    approval hash is read from the recorded approval inputs of this exact path
    and is never replaced by the current content hash. Missing metadata stays
    an honest absence instead of a fallback.
    """
    import hashlib

    if plan is None:
        return None
    try:
        path = (Path(plan) / "plan.md").resolve()
        raw = path.read_bytes()
    except (OSError, RuntimeError):
        return None
    digest = hashlib.sha256(raw).hexdigest()
    approved = None
    if state.approved_hashes:
        approved = state.approved_hashes.get(str(path))
    return {"document": {"path": str(path), "sha256": digest},
            "approved_sha256": approved}


def feedback_context_key(context: object) -> str:
    """Stable storage key for one exact feedback gate identity."""
    import hashlib
    import json

    payload = json.dumps(context, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def feedback_record_path(run_dir: Path) -> Path:
    return Path(run_dir) / "feedback.json"


def feedback_document_path(run_dir: Path) -> Path:
    return Path(run_dir) / "testing-feedback.md"


def load_feedback_record(run_dir: Path) -> dict:
    """Read the durable feedback version store; absence is an empty record."""
    import json

    path = feedback_record_path(run_dir)
    if not path.is_file():
        return {"revision": 0, "contexts": {}}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"revision": 0, "contexts": {}}
    return value if isinstance(value, dict) else {"revision": 0, "contexts": {}}


def human_test_gate(state: RunState, events: list[dict]) -> dict | None:
    """The exact authoritative current AWAITING_TEST / NOTIFY gate, if evidenced.

    Authority comes from the recorded lifecycle phase, the latest transition
    visit and its recorded cycle. Browser selection, node order, Git HEAD and
    timestamps are never consulted. An absent or ambiguous identity stays
    unavailable rather than being synthesized.
    """
    import re

    if state.phase != "AWAITING_TEST" or state.stage != "NOTIFY":
        return None
    candidate = (state.candidate or {}).get("sha")
    if not isinstance(candidate, str) or not re.fullmatch(r"[0-9a-f]{40}", candidate):
        return None
    visits = stage_visits(state, events)
    if not visits:
        return None
    latest = visits[-1]
    if latest.get("stage") != "NOTIFY":
        return None
    if latest.get("cycle") != state.round:
        return None
    if not isinstance(latest.get("start_event_id"), int):
        return None
    return {"node_id": latest["id"], "visit_id": latest["visit_id"],
            "candidate_sha": candidate, "cycle": state.round}


def feedback_observation(state: RunState, events: list[dict],
                         run_dir: Path | None) -> dict | None:
    """Read-only status projection of the current gate; never writes evidence.

    The canonical document is the run's own feedback record. The latest durable
    version for this exact context is reported independently of whether its
    saved answer still matches the bytes currently on disk. A saved answer is
    projected only when it describes exactly the observed document; a changed or
    removed document is shown honestly without a borrowed answer. Reading never
    creates a version or writes the record.
    """
    import hashlib

    gate = human_test_gate(state, events)
    if gate is None or run_dir is None:
        return None
    document = feedback_document_path(run_dir)
    document_ref = None
    digest = None
    if document.is_file():
        try:
            raw = document.read_bytes()
        except OSError:
            raw = None
        if raw is not None:
            digest = hashlib.sha256(raw).hexdigest()
            document_ref = {"path": str(document.resolve()), "sha256": digest}
    record = load_feedback_record(run_dir)
    entry = (record.get("contexts") or {}).get(feedback_context_key(gate)) or {}
    versions = entry.get("versions") or []
    latest_version = None
    if versions and isinstance(versions[-1], dict):
        latest_version = versions[-1].get("answer_version")
    answer = None
    if document_ref is not None and versions:
        latest = dict(versions[-1])
        saved_document = latest.get("document") or {}
        if saved_document.get("sha256") == digest:
            latest["document"] = dict(document_ref)
            answer = latest
    return {"context": gate, "document": document_ref, "answer": answer,
            "latest_answer_version": latest_version}


def gateway_status(state: RunState, *, events: list[dict], feature=None, closure=None,
                   audit=None, plan: Path | None = None,
                   run_dir: Path | None = None) -> object:
    from orch.contracts import GatewayRun, GatewayStatus

    events = events or []
    audit_result = getattr(audit, "result", None) if audit is not None else None
    closed = bool(closure and closure.get("finally_finished"))
    accepted = bool(state.phase == "DONE" or (closure and closure.get("delivery_accepted")))
    workspace = state.workspace or {}
    run = GatewayRun(
        id=state.run_id,
        slug=state.slug,
        project_root=str(workspace.get("repo") or Path.cwd()),
        requirement_path=str(getattr(feature, "requirement", "") or
                             Path(str(workspace.get("repo") or "")) / "requirement.md"),
        original_target_ref=str(getattr(feature, "base_branch", "main")),
        baseline_commit=str(workspace.get("base_sha") or "0" * 40),
        phase=state.phase,
        stage=state.stage,
        revision=run_revision(state),
        planning_ready=state.phase not in {"DRAFT", "DISCUSSING"},
        execution_approved=bool(state.approved_hashes),
        delivery_accepted=accepted,
        finally_finished=closed,
        blocked_reason=state.error if state.error else None,
    )
    open_issues = sum(1 for issue in state.issues.values()
                      if issue.lifecycle not in {"finished"})
    blocked = sum(1 for issue in state.issues.values()
                  if issue.lifecycle in {"escalated", "ambiguous"})
    nodes = gateway_nodes(state, events)
    observation = feedback_observation(state, events, run_dir)
    current = next((node for node in reversed(nodes)
                    if node.kind == "stage" and node.state == "running"), None)
    if observation is not None:
        gate_node_id = observation["context"]["node_id"]
        nodes = [node.model_copy(update={"state": "human_required"})
                 if node.id == gate_node_id else node for node in nodes]
        current = next(node for node in nodes if node.id == gate_node_id)
    return GatewayStatus(
        run=run,
        actions=gateway_actions(state),
        nodes=nodes,
        current_node_id=current.id if current else None,
        issues_summary={"open": open_issues, "blocked": blocked,
                        "integrity": audit_result},
        planner_sessions=gateway_planner_sessions(state, events),
        agent_activity=gateway_agent_activity(state, events),
        watch_text=f"{state.phase} / {state.stage}",
        plan_document=plan_observation(state, plan),
        testing_feedback=observation,
    )


def _metrics(value: dict, prefix: str = ""):
    for name, item in value.items():
        key = f"{prefix}.{name}" if prefix else name
        if isinstance(item, dict):
            yield from _metrics(item, key)
        elif isinstance(item, (int, float)) and not isinstance(item, bool):
            yield key, item


def render_report(state: RunState, events: list[dict]) -> str:
    calls = [e for e in events if e.get("kind") == "agent_completed"]
    seconds = sum(e.get("duration_seconds", 0) for e in calls)
    totals = defaultdict(float)
    exposed = 0
    for call in calls:
        usage = call.get("usage") or {}
        if usage:
            exposed += 1
        for name, value in _metrics(usage):
            totals[name] += value
    lines = [f"# Feature report: {state.slug}", "", f"Phase: {state.phase}",
             f"Stage: {state.stage}; cycle: {state.round}", "",
             f"Candidate: {state.candidate.get('sha', 'not assembled')}",
             f"Agent calls: {len(calls)}; recorded agent time: {seconds:.2f} seconds.",
             f"Usage exposed for {exposed}/{len(calls)} calls; unknown usage is not zero.", ""]
    if totals:
        lines += ["## Recorded usage totals", "", "These sum matching metric names only; provider units may differ.", ""]
        lines += [f"- {name}: {value:g}" for name, value in sorted(totals.items())]
        lines.append("")
    if state.error:
        lines += ["## Blocker", "", state.error, ""]
    lines += ["## Assignments", ""]
    for name, info in state.workers.items():
        lines.append(f"- {name}: {info.get('status', 'pending')}; handover: {info.get('handover', 'none')}")
    lines += ["", "## Issues", ""]
    for issue in state.issues.values():
        legacy = f"; legacy {issue.legacy_status}" if issue.legacy_status else ""
        lines.append(
            f"- {issue.id} ({issue.lifecycle}{legacy}, root {issue.root_issue_id}, "
            f"depth {issue.depth}): {issue.summary}")
        for index, assignment in enumerate(issue.assignments, 1):
            lines.append(f"  - Assignment {index}: {assignment.repairs} repairs, {assignment.failed_repairs} failed repairs, {assignment.review_rounds} review rounds.")
    if state.review_applications:
        lines += ["", "## Review applications", ""]
        for application in state.review_applications.values():
            lines.append(
                f"- {application.application_id} ({application.reviewer_role}, "
                f"transaction {application.transaction}): "
                f"{len(application.applied_entry_ids)}/{len(application.entries)} entries "
                f"applied; next {application.next_entry_index}; "
                f"{'complete' if application.complete else 'incomplete'}.")
    if state.dependency_record is not None:
        lines += ["", "## Dependency record", ""]
        lines.append(
            f"- plan {state.dependency_record.plan_version}; "
            f"{len(state.dependency_record.dependencies)} dependent issue(s).")
        for item in state.dependency_record.dependencies:
            waits = sorted(set(item.prerequisite_issue_ids)
                           | set(item.verification_prerequisites))
            lines.append(
                f"  - {item.dependent_issue_id}: waits on "
                f"{', '.join(waits) if waits else 'nothing declared'}"
                + (f"; shared {', '.join(item.shared_resource_paths)}"
                   if item.shared_resource_paths else ""))
    lines += ["", "## Usage by call", ""]
    for call in calls:
        lines.append(f"- {call.get('agent')} ({call.get('model', 'unknown model')}): {call.get('duration_seconds', 0):.2f}s; usage: {call.get('usage') or 'unavailable'}")
    lines += ["", "## Human test and evidence", "",
              "Read the code review verdict's Manual test notes and test the feature branch.",
              "See checklist.md, issues.md and activity_log.md in the run directory for dispatches, reviews, rework and recovery.",
              "Only the feature branch is a permitted promotion target. Human testing is required before closing the feature.", ""]
    return "\n".join(lines)


def write_report(state: RunState, events: list[dict], run_dir: Path, plan: Path) -> None:
    report = render_report(state, events)
    atomic_write(run_dir / "REPORT.md", report)
    atomic_write(plan / "report.md", report)
