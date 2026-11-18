"""Command-line lifecycle controls. All feature-specific inputs live in Markdown."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import portalocker

from orch.config import ConfigResolution, effective_feature, resolve_config
from orch.contracts import (
    GATEWAY_OPERATIONS,
    ContractError,
    Discussion,
    FeatureSpec,
    Handover,
    Manifest,
    RunState,
    Verdict,
    read_markdown,
    write_markdown,
)
from orch.reporting import render_status
from orch.store import StateStore, atomic_write, timestamp
from orch.workflow import (
    Engine,
    approval_hashes,
    next_action,
    record_invocation_identity,
    recover_review_batch,
    validate_plan,
)


def parser():
    root = argparse.ArgumentParser(prog="orch", description="Markdown-driven local delivery",
                                   allow_abbrev=False)
    root.add_argument("--data-dir", type=Path, help="Override platform state directory")
    root.add_argument(
        "--global-models", action="store_true",
        help="Use global model preferences instead of repository role overrides")
    commands = root.add_subparsers(dest="command", required=True)
    new = commands.add_parser("new", help="Create a feature checkout and Markdown settings")
    new.add_argument("slug")
    new.add_argument("--target", type=Path, default=Path.cwd())
    new.add_argument("--requirement", type=Path)
    new.add_argument("--base", default="main")
    for name in ("plan", "approve", "run", "next", "pause", "resume", "done", "abort", "clean"):
        command = commands.add_parser(name)
        command.add_argument("slug")
    watch = commands.add_parser("watch")
    watch.add_argument("slug", nargs="?")
    watch.add_argument("--once", action="store_true")
    watch.add_argument("--json", action="store_true",
                       help="Print one structured status projection and exit")
    status = commands.add_parser("status")
    status.add_argument("slug", nargs="?")
    status.add_argument("--json", action="store_true",
                        help="Print the structured status projection")
    reopen = commands.add_parser("reopen")
    reopen.add_argument("slug")
    reopen.add_argument("notes_file", type=Path)
    gateway = commands.add_parser("gateway", allow_abbrev=False,
                                  help="Versioned structured gateway (request/events)")
    gateway_commands = gateway.add_subparsers(dest="gateway_command", required=True)
    for name in ("request", "events"):
        entry = gateway_commands.add_parser(name, allow_abbrev=False)
        entry.add_argument("--input", default="-")
    ui = commands.add_parser("ui", allow_abbrev=False,
                             help="Serve the local loopback Web UI")
    ui.add_argument("--host", default="127.0.0.1")
    ui.add_argument("--port", type=int, default=0)
    audit = commands.add_parser("audit", allow_abbrev=False,
                                help="Inspect or decide the deterministic accounting audit")
    audit_commands = audit.add_subparsers(dest="audit_command", required=True)
    audit_show = audit_commands.add_parser("show", allow_abbrev=False)
    audit_show.add_argument("slug")
    audit_decide = audit_commands.add_parser("decide", allow_abbrev=False)
    audit_decide.add_argument("slug")
    audit_decide.add_argument("--action", required=True,
                              choices=["accept_integrity_risk", "request_investigation",
                                       "reopen_in_scope"])
    audit_decide.add_argument("--operator", required=True)
    audit_decide.add_argument("--reason", required=True)
    audit_investigate = audit_commands.add_parser("investigate", allow_abbrev=False)
    audit_investigate.add_argument("slug")
    recover = commands.add_parser(
        "recover-review",
        help="Audited recovery of a partially applied legacy cross-role review batch",
    )
    recover.add_argument("slug")
    recover.add_argument("--operator", required=True)
    recover.add_argument("--reason", required=True)
    recover.add_argument("--dry-run", action="store_true")
    validate = commands.add_parser("validate", help="Validate a Markdown contract")
    validate.add_argument("kind", choices=["feature", "manifest", "discussion", "handover",
                                           "verdict", "package"])
    validate.add_argument("file", type=Path)
    validate.add_argument("--draft", action="store_true",
                          help="Check all package contents without claiming readiness")
    models = commands.add_parser("models", allow_abbrev=False,
                                 help="Inspect or change model preferences")
    model_commands = models.add_subparsers(dest="models_command", required=True)
    show = model_commands.add_parser("show", allow_abbrev=False)
    selectors = show.add_mutually_exclusive_group()
    selectors.add_argument("--target", type=Path)
    selectors.add_argument("--feature")
    change = model_commands.add_parser("set", allow_abbrev=False)
    change.add_argument("role")
    change.add_argument("--model")
    change.add_argument("--reasoning")
    change.add_argument("--scope", choices=["global", "repo"], default="global")
    change.add_argument("--target", type=Path)
    return root


def registry_path(store, slug):
    # Reuse the store's validated run ID rule for slugs supplied by CLI.
    store.run_dir(slug)
    return store.data_dir / "features" / f"{slug}.json"


def registry(store):
    directory = store.data_dir / "features"
    return [json.loads(p.read_text()) for p in sorted(directory.glob("*.json"))]


def locate(store, slug=None):
    entries = registry(store)
    if slug:
        matches = [entry for entry in entries if entry["slug"] == slug or entry["run_id"] == slug]
    else:
        matches = entries[-1:]
    if len(matches) != 1:
        raise ContractError(f"Unknown or ambiguous feature: {slug}")
    return matches[0]


def context(store, slug, global_models=False):
    from orch.models import consent_resolution
    entry = locate(store, slug)
    source = Path(entry["plan"]) / "feature.md"
    feature, _ = read_markdown(source, FeatureSpec)
    resolution = consent_resolution(
        Path(entry["repo"]), global_models=global_models, feature_path=source)
    if global_models:
        # Announce the invocation-local selection before any lifecycle action
        # or dispatch can use it. Inspection paths print the same notice in
        # their preference view.
        print("Model selection: global preferences (--global-models); "
              "repository model overrides are ignored for this command.")
    feature = effective_feature(feature, resolution.config, source)
    state = store.load(entry["run_id"])
    return entry, feature, state, resolution


def new_feature(store, args, *, announce: bool = True):
    from orch.git_ops import GitWorkspace
    path = registry_path(store, args.slug)
    existing = json.loads(path.read_text()) if path.exists() else None
    if existing and existing.get("status") != "creating":
        raise ContractError(f"Feature already exists: {args.slug}")
    target = args.target.resolve()
    requirement = args.requirement.resolve() if args.requirement else target / "requirement.md"
    feature = FeatureSpec(slug=args.slug, target_project=target, requirement=requirement,
                          base_branch=args.base)
    run_id = existing["run_id"] if existing else f"{args.slug}-{uuid.uuid4().hex[:8]}"
    plan = store.run_dir(run_id) / "worktrees" / "feature" / ".plans" / args.slug
    entry = {"slug": args.slug, "run_id": run_id, "repo": str(target), "plan": str(plan),
             "status": "creating"}
    if existing and (existing["repo"] != str(target) or existing["plan"] != str(plan)):
        raise ContractError("Interrupted creation must resume with the original target")
    atomic_write(path, json.dumps(entry, indent=2))
    workspace = GitWorkspace(target, store.run_dir(run_id)).prepare(feature)
    plan = workspace.feature_path / ".plans" / args.slug
    plan.mkdir(parents=True, exist_ok=True)
    if not (plan / "feature.md").exists():
        write_markdown(plan / "feature.md", feature, "# Feature settings\n\nEdit these settings before planning.\n")
    if (plan / "requirement.md").exists():
        pass
    elif requirement.exists():
        shutil.copyfile(requirement, plan / "requirement.md")
    else:
        atomic_write(plan / "requirement.md", "# Requirement\n\nDescribe the feature and acceptance criteria.\n")
    if not (plan / "discussion.md").exists():
        write_markdown(plan / "discussion.md", Discussion(), "# Discussion\n\nRecord decisions as they are made.\n")
    state = store.load(run_id) if (store.run_dir(run_id) / "state.json").exists() else RunState(run_id=run_id, slug=args.slug, workspace=workspace.to_dict())
    state = store.save(state)
    entry["status"] = "ready"
    atomic_write(path, json.dumps(entry, indent=2))
    store.event(run_id, "feature_created", branch=workspace.feature_branch, plan=str(plan))
    if announce:
        print(plan / "feature.md")
    return state


_PLANNER_TERMINAL_EVENTS = {
    "process_completed",
    "planning_exited",
    "planning_interrupted",
    "planning_launch_failed",
}


def _planner_attempt_has_terminal_evidence(events, attempt, after_id):
    """Only terminal evidence recorded after the specific dispatch intent counts.

    A completion from an earlier launch must never resolve a later dispatch,
    even when legacy or corrupted state repeats an attempt ID.
    """
    related = [event for event in events
               if event.get("agent") == "planner" and event.get("attempt") == attempt
               and event.get("id", 0) > after_id]
    if any(event.get("kind") == "planning_launch_failed" for event in related):
        return True
    starts = set()
    for event in sorted(related, key=lambda item: item.get("id", 0)):
        pid, create_time = event.get("pid"), event.get("create_time")
        identity = (pid, create_time)
        if (event.get("kind") == "process_started" and isinstance(pid, int)
                and isinstance(create_time, (int, float)) and create_time > 0):
            starts.add(identity)
        elif (event.get("kind") == "process_completed"
              and isinstance(pid, int)
              and isinstance(create_time, (int, float))
              and create_time > 0
              and identity in starts):
            return True
    return False


def _planner_next_attempt(events, planner):
    """Return a persisted counter that never reuses an attempt seen on disk."""
    stored = planner.get("attempt")
    counter = stored if isinstance(stored, int) and not isinstance(stored, bool) and stored > 0 else 0
    observed = 0
    for event in events:
        if event.get("agent") != "planner":
            continue
        attempt_id = event.get("attempt")
        if not isinstance(attempt_id, str):
            continue
        match = re.fullmatch(r"planner-\d+-(\d+)", attempt_id)
        if match:
            observed = max(observed, int(match.group(1)))
    return max(counter, observed) + 1


def _planner_recovery_escalation(store, state, attempts, reason):
    names = ", ".join(attempts) if attempts else "unidentified legacy attempt"
    message = f"Planner dispatch {names} is unresolved ({reason}); refusing to launch Codex"
    if state.phase != "ESCALATED":
        state.previous_phase = state.phase
    state.phase = "ESCALATED"
    state.error = message
    store.save(state)
    store.event(state.run_id, "planner_recovery_escalated", attempts=attempts, reason=reason)
    raise ContractError(message)


def reconcile_planner_dispatches(store, state):
    """Only terminal, attempt-correlated evidence permits another planner launch.

    This intentionally never terminates an unresolved planner. A missing or
    stale PID is not proof that its process tree ended, and process identity by
    itself is not completion evidence.
    """
    import psutil

    events = store.events(state.run_id)
    planner_events = [event for event in events if event.get("agent") == "planner"]
    intents = [event for event in planner_events if event.get("kind") == "dispatch_intent"]
    attempts_by_key = {}
    ambiguous = {}
    legacy_pending = False
    unresolved = []

    for intent in intents:
        attempt = intent.get("attempt")
        if isinstance(attempt, str) and attempt:
            attempts_by_key.setdefault(attempt, []).append(intent)
            continue

        # Pre-repair planner events lack attempt IDs. Pair them in journal order
        # only; if their boundaries overlap or no terminal record follows, fail
        # closed rather than borrowing another attempt's PID or completion.
        if legacy_pending:
            unresolved.append(f"legacy-intent-{intent.get('id')}")
        legacy_pending = True
        for event in planner_events:
            if event.get("id", 0) <= intent.get("id", 0):
                continue
            if event.get("attempt") is None and event.get("kind") in _PLANNER_TERMINAL_EVENTS:
                legacy_pending = False
                break
            if event.get("kind") == "dispatch_intent" and event.get("agent") == "planner":
                break
        if legacy_pending:
            unresolved.append(f"legacy-intent-{intent.get('id')}")

    for attempt, attempt_intents in attempts_by_key.items():
        if len(attempt_intents) > 1:
            # Repeated dispatch IDs cannot identify one owner. Legacy or
            # corrupted journals fail closed instead of borrowing completion
            # evidence across occurrences.
            ambiguous[attempt] = "dispatch ID repeats in persisted evidence"
            unresolved.append(attempt)
            continue
        intent = attempt_intents[0]
        if not _planner_attempt_has_terminal_evidence(
                planner_events, attempt, intent.get("id", 0)):
            unresolved.append(attempt)

    # A start event without an intent cannot establish which planner attempt
    # owns it. It must never be adopted as authority for a new invocation.
    for event in planner_events:
        if event.get("kind") != "process_started":
            continue
        attempt = event.get("attempt")
        if isinstance(attempt, str):
            if attempt not in attempts_by_key:
                unresolved.append(attempt)
        else:
            legacy_intents = [
                intent for intent in intents
                if not isinstance(intent.get("attempt"), str)
                and intent.get("id", 0) < event.get("id", 0)
            ]
            legacy_intent = max(legacy_intents, key=lambda item: item.get("id", 0), default=None)
            if legacy_intent is None or any(
                prior.get("kind") in _PLANNER_TERMINAL_EVENTS
                and prior.get("attempt") is None
                and legacy_intent.get("id", 0) < prior.get("id", 0) < event.get("id", 0)
                for prior in planner_events
            ):
                unresolved.append("unmatched-process-start")

    planner = state.workers.get("planner", {})
    current_attempt = planner.get("uncertain_attempt_id") or planner.get("attempt_id")
    current_identity = None
    if (current_attempt and planner.get("process_attempt_id") == current_attempt
            and isinstance(planner.get("process"), dict)):
        current_identity = {**planner["process"], "attempt": current_attempt}

    if (planner.get("status") in {"running", "starting", "uncertain"} and current_attempt
            and current_attempt not in attempts_by_key):
        # State is written before the dispatch-intent event. Therefore an
        # attempt with no intent is known not to have reached Popen unless a
        # process identity was already persisted, which is inconsistent.
        if (planner.get("process_attempt_id") == current_attempt
                or planner.get("uncertain_attempt_id") == current_attempt):
            _planner_recovery_escalation(
                store, state, [current_attempt],
                "attempt-specific process evidence exists without its dispatch intent",
            )
        planner.update(status="interrupted", process=None, process_attempt_id=None)
        state = store.save(state)
        store.event(state.run_id, "planning_launch_not_started", attempt=current_attempt)

    if unresolved:
        unresolved = sorted(set(unresolved))
        evidence = []
        for attempt in unresolved:
            if attempt in ambiguous:
                evidence.append(f"{attempt}: {ambiguous[attempt]}; cannot choose an owner")
                continue
            attempt_intents = attempts_by_key.get(attempt, [])
            after_id = attempt_intents[0].get("id", 0) if attempt_intents else 0
            # Only evidence from this dispatch occurrence may describe it.
            related = [event for event in planner_events
                       if event.get("attempt") == attempt and event.get("id", 0) > after_id]
            identities = [
                {"pid": event.get("pid"), "create_time": event.get("create_time"),
                 "source": "process_started"}
                for event in related if event.get("kind") == "process_started"
            ]
            if current_identity and current_identity.get("attempt") == attempt:
                identities.append({**current_identity, "source": "saved_state"})
            if not identities:
                evidence.append(f"{attempt}: no matching durable process identity")
                continue
            for identity in identities:
                pid, create_time = identity.get("pid"), identity.get("create_time")
                if not isinstance(pid, int) or not isinstance(create_time, (int, float)) or create_time <= 0:
                    evidence.append(f"{attempt}: invalid identity evidence")
                    continue
                try:
                    observed = psutil.Process(pid)
                    if abs(observed.create_time() - create_time) > 0.01:
                        evidence.append(f"{attempt}: process identity no longer matches")
                    elif observed.status() == psutil.STATUS_ZOMBIE:
                        evidence.append(f"{attempt}: process exited without terminal evidence")
                    else:
                        evidence.append(f"{attempt}: matching process may still be active")
                except psutil.NoSuchProcess:
                    evidence.append(f"{attempt}: process is absent but terminal evidence is missing")
                except psutil.Error:
                    evidence.append(f"{attempt}: process identity cannot be verified")
        _planner_recovery_escalation(store, state, unresolved, "; ".join(evidence))

    return state


def plan_feature(store, entry, feature, state):
    import psutil

    from orch.agents import AgentRequest, CodexAdapter
    from orch.platform_support import executable_argv
    # Reconcile before writing a new instruction or changing planner state. This
    # path is shared by both `orch plan` and `orch resume` from DISCUSSING.
    state = reconcile_planner_dispatches(store, state)
    plan = Path(entry["plan"])
    planner = state.workers.setdefault("planner", {})
    attempt = _planner_next_attempt(store.events(state.run_id), planner)
    attempt_id = f"planner-{state.round}-{attempt}"
    instruction = store.run_dir(state.run_id) / f"planning-instruction-{attempt_id}.md"
    model = feature.models.resolve("planner")
    template = Path(__file__).parent / "templates" / "planner.md"
    body = template.read_text() if template.exists() else "Maintain discussion.md and write all plan artifacts."
    atomic_write(instruction, f"# Planning session\n\nCanonical plan folder: {plan}\nRequirement: {plan / 'requirement.md'}\nDiscussion: {plan / 'discussion.md'}\n\n{body}\n")
    state.phase = "DISCUSSING"
    state = store.save(state)
    request = AgentRequest(role="planner", logical_id="planner", attempt_id=attempt_id,
                           instruction_file=instruction, output_file=plan / "plan.md",
                           cwd=Path(state.workspace["feature_path"]), model=model,
                           writable_roots=(plan,))
    adapter = CodexAdapter()
    argv = adapter.interactive_argv(request)
    identity = adapter.invocation_identity(request)
    planner = state.workers.setdefault("planner", {})
    planner.update(status="running", role="planner", attempt=attempt, attempt_id=attempt_id,
                   started_at=timestamp(), output=str(request.output_file))
    planner.pop("process", None)
    planner.pop("process_attempt_id", None)
    state = store.save(state)
    store.event(state.run_id, "dispatch_intent", agent="planner", attempt=attempt_id,
                role="planner", model=model.model, instruction=str(instruction),
                output=str(request.output_file))

    def stop_owned_process(process, identity):
        """Stop only the planner process tree whose creation identity was recorded."""
        parent = psutil.Process(identity["pid"])
        if abs(parent.create_time() - identity["create_time"]) > 0.01:
            raise ContractError("Planner process identity changed; refusing to terminate it")
        processes = [*parent.children(recursive=True), parent]
        for child in reversed(processes):
            try:
                child.terminate()
            except psutil.NoSuchProcess:
                pass
        _, alive = psutil.wait_procs(processes, timeout=1.0)
        for child in alive:
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass
        process.wait()

    info = state.workers.setdefault("planner", {})
    info.update(status="running", role="planner", attempt=attempt, attempt_id=attempt_id,
                started_at=timestamp())
    record_invocation_identity(info, "planner", attempt_id, {
        "logical_id": "planner", "attempt_id": attempt_id, **identity})
    state = store.save(state)
    store.event(state.run_id, "invocation_identity", agent="planner", attempt=attempt_id,
                adapter=identity["adapter"], provider=identity["provider"],
                model=identity["model"], evidence_status="recorded")
    kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    try:
        process = subprocess.Popen(executable_argv(argv), cwd=request.cwd, **kwargs)
    except OSError:
        info = state.workers["planner"]
        info["status"] = "failed"
        store.save(state)
        store.event(state.run_id, "planning_launch_failed", agent="planner", attempt=attempt_id,
                    error="Popen failed before creating a process")
        raise
    try:
        created = psutil.Process(process.pid).create_time()
    except psutil.Error as exc:
        info = state.workers["planner"]
        info.update(status="uncertain", uncertain_attempt_id=attempt_id,
                    process={"pid": process.pid, "create_time": None},
                    process_attempt_id=attempt_id)
        state.phase = "ESCALATED"
        state.previous_phase = "DISCUSSING"
        state.error = f"Planner {attempt_id} started but its process identity cannot be verified"
        state = store.save(state)
        store.event(state.run_id, "planning_identity_uncertain", agent="planner",
                    attempt=attempt_id, pid=process.pid, error=str(exc))
        raise ContractError(state.error) from exc
    if created <= 0:
        info = state.workers["planner"]
        info.update(status="uncertain", uncertain_attempt_id=attempt_id,
                    process={"pid": process.pid, "create_time": created},
                    process_attempt_id=attempt_id)
        state.phase = "ESCALATED"
        state.previous_phase = "DISCUSSING"
        state.error = f"Planner {attempt_id} started without a verifiable process identity"
        state = store.save(state)
        store.event(state.run_id, "planning_identity_uncertain", agent="planner",
                    attempt=attempt_id, pid=process.pid, create_time=created)
        raise ContractError(state.error)
    identity = {"pid": process.pid, "create_time": created}
    info = state.workers["planner"]
    info["process"] = identity
    info["process_attempt_id"] = attempt_id
    state = store.save(state)
    store.event(state.run_id, "process_started", agent="planner", attempt=attempt_id, **identity)

    interrupted = None
    try:
        while process.poll() is None:
            control_path = store.run_dir(state.run_id) / "control.json"
            if control_path.exists():
                try:
                    request_kind = json.loads(control_path.read_text(encoding="utf-8"))["request"]
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    raise ContractError(f"Invalid planner control request: {exc}") from exc
                if request_kind not in {"pause", "abort"}:
                    raise ContractError(f"Unsupported planner control request: {request_kind}")
                control_path.unlink(missing_ok=True)
                interrupted = request_kind
                stop_owned_process(process, identity)
                break
            time.sleep(0.1)
        if interrupted is None:
            # Catch a request that arrived as the process exited.
            control_path = store.run_dir(state.run_id) / "control.json"
            if control_path.exists():
                request_kind = json.loads(control_path.read_text(encoding="utf-8"))["request"]
                if request_kind in {"pause", "abort"}:
                    control_path.unlink(missing_ok=True)
                    interrupted = request_kind
    except KeyboardInterrupt:
        interrupted = "pause"
        stop_owned_process(process, identity)

    if interrupted:
        state.previous_phase = state.phase
        state.phase = "ABORTED" if interrupted == "abort" else "PAUSED"
        state.workers["planner"].update(status="interrupted", process=identity)
        state = store.save(state)
        store.event(state.run_id, "process_completed", agent="planner", attempt=attempt_id,
                    exit_code=process.returncode, reason=interrupted, **identity)
        store.event(state.run_id, "planning_interrupted", agent="planner", attempt=attempt_id,
                    request=interrupted,
                    exit_code=process.returncode, **identity)
        return state

    store.event(state.run_id, "process_completed", agent="planner", attempt=attempt_id,
                exit_code=process.returncode, **identity)
    state.workers["planner"].update(status="done" if process.returncode == 0 else "failed",
                                    exit_code=process.returncode)
    state = store.save(state)
    store.event(state.run_id, "planning_exited", agent="planner", attempt=attempt_id,
                exit_code=process.returncode)
    if process.returncode:
        raise ContractError("Planning session exited unsuccessfully; discussion files retained")
    try:
        validate_plan(plan)
    except (ContractError, OSError):
        print("Discussion saved; required plan artifacts/questions are not yet complete.")
        return state
    state.phase = "PLAN_READY"
    state = store.save(state)
    print("Plan ready. Review files, then run orch approve.")
    return state


def approve_feature(store, entry, feature, state):
    from orch.git_ops import GitWorkspace, WorkspaceRecord, head
    if state.phase not in {"DRAFT", "PLAN_READY", "DISCUSSING", "APPROVED", "ESCALATED", "PAUSED"}:
        raise ContractError(f"Cannot approve from {state.phase}")
    plan = Path(entry["plan"])
    manifest = validate_plan(plan)
    record = WorkspaceRecord.from_dict(state.workspace)
    if manifest.slug != feature.slug or manifest.branch != record.feature_branch or manifest.base_branch != feature.base_branch:
        raise ContractError("Manifest feature/branch/base does not match canonical checkout")
    # Explicitly bind per-feature limits to the approved manifest contract.
    feature.limits = manifest.limits
    state.approved_hashes = approval_hashes(plan, manifest, feature)
    if feature.commit_plan:
        GitWorkspace(feature.target_project, store.run_dir(state.run_id)).commit_plan(plan)
    state.workspace["feature_head"] = head(record.feature_path)
    state.error = None
    state.phase = "APPROVED"
    state = store.save(state)
    store.event(state.run_id, "plan_approved", hashes=state.approved_hashes)
    print(f"Approved {feature.slug}; next stage: {state.stage}")
    return state


def engine(store, entry, feature, state, resolution: ConfigResolution | None = None):
    manifest, _ = read_markdown(Path(entry["plan"]) / "manifest.md", Manifest)
    feature.limits = manifest.limits
    from orch.processes import ProcessRunner
    repo = Path(entry["repo"])
    source = Path(entry["plan"]) / "feature.md"
    if resolution is None:
        from orch.models import consent_resolution
        resolution = consent_resolution(repo, feature_path=source)
    config = resolution.config
    consented = (tuple(resolution.findings),
                 json.dumps(resolution.config.models.model_dump(mode="json"), sort_keys=True))

    def settings_loader():
        fresh = resolve_config(repo, global_models=resolution.global_models)
        if fresh.findings:
            current = (tuple(fresh.findings),
                       json.dumps(fresh.config.models.model_dump(mode="json"), sort_keys=True))
            if current != consented:
                from orch.workflow import ApprovalRequired
                raise ApprovalRequired(
                    "Configuration now requires a fresh fallback decision; run orch again")
        refreshed, _ = read_markdown(source, FeatureSpec)
        return effective_feature(refreshed, fresh.config, source), fresh.config

    runner = ProcessRunner([os.environ.get(name, "") for name in config.redaction_env])
    return Engine(store, state, feature, manifest, Path(entry["plan"]), runner=runner,
                  config=config, settings_loader=settings_loader)


def control(store, state, request):
    atomic_write(store.run_dir(state.run_id) / "control.json", json.dumps({"request": request}))
    store.event(state.run_id, "control_requested", request=request)
    try:
        with store.lock(f"feature-{state.slug}"):
            # No live runner holds this feature lock. Apply the request now, including
            # recovery from a process that died while state still says RUNNING.
            state = store.load(state.run_id)
            state.previous_phase = state.phase
            state.phase = "ABORTED" if request == "abort" else "PAUSED"
            state = store.save(state)
            (store.run_dir(state.run_id) / "control.json").unlink(missing_ok=True)
    except portalocker.exceptions.LockException:
        pass  # The live runner observes the durably queued request.
    return state


# Only commands that resolve effective model preferences accept the root flag.
# `done` and `clean` are lifecycle bookkeeping: they neither resolve nor use
# model selection, so accepting the flag would misrepresent the invocation.
# `recover-review` reuses the same context resolution as the lifecycle commands.
PREFERENCE_COMMANDS = frozenset(
    {"next", "plan", "approve", "run", "resume", "reopen", "recover-review"})


def console_width(default: int = 100) -> int:
    """Select the terminal width once in the CLI, not inside the renderer."""
    try:
        columns = shutil.get_terminal_size((default, 24)).columns
    except (OSError, ValueError):
        return default
    return max(20, columns)


def emit_next_status(store, entry) -> None:
    """Print exactly one current persisted status after orch next handled work."""
    try:
        state = store.load(entry["run_id"])
        text = render_status(
            state, plan_path=Path(entry["plan"]), run_path=store.run_dir(entry["run_id"]),
            width=console_width(), detail=True)
    except Exception:  # noqa: BLE001 - any reload/render failure must not hide the original outcome
        print("Status unavailable: the persisted run status could not be reloaded "
              "or rendered; the command outcome and exit code are unchanged.",
              file=sys.stderr)
        return
    print(text)


def _gateway_ref(path: Path) -> dict:
    import hashlib as _hashlib
    result = {"path": str(Path(path).resolve())}
    result["sha256"] = (_hashlib.sha256(Path(path).read_bytes()).hexdigest()
                        if Path(path).is_file() else "0" * 64)
    return result


class GatewayFault(Exception):
    def __init__(self, category: str, code: str, message: str,
                 details: dict | None = None, *, retryable: bool = False):
        super().__init__(message)
        self.category = category
        self.code = code
        self.message = message
        self.details = details or {}
        self.retryable = retryable


def _fault_from_error(exc: BaseException) -> GatewayFault:
    from orch.contracts import error_category

    category = error_category(exc)
    mapping = {
        "validation": "invalid_request",
        "conflict": "idempotency_conflict",
        "approval_required": "approval_required",
        "infrastructure": "capability_unavailable",
        "check": "preflight_required",
        "interrupted": "operation_interrupted",
    }
    code = mapping.get(category, "capability_unavailable")
    detail = str(exc).strip() or exc.__class__.__name__
    return GatewayFault(category, code, detail, {"type": exc.__class__.__name__})


def _entry_by_run(store: StateStore, run_id: str) -> dict:
    path = store.data_dir / "features"
    for item in sorted(path.glob("*.json")):
        try:
            entry = json.loads(item.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if entry.get("run_id") == run_id:
            return entry
    raise GatewayFault("validation", "invalid_request", f"Unknown run: {run_id}")


def _load_runtime(store: StateStore, run_id: str):
    entry = _entry_by_run(store, run_id)
    source = Path(entry["plan"]) / "feature.md"
    feature, _ = read_markdown(source, FeatureSpec)
    resolution = resolve_config(Path(entry["repo"]))
    feature = effective_feature(feature, resolution.config, source)
    state = store.load(run_id)
    return entry, feature, state, resolution


def _closure(store: StateStore, run_id: str) -> dict:
    path = store.run_dir(run_id) / "closure.json"
    if not path.exists():
        return {"delivery_accepted": False, "finally_finished": False}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GatewayFault("infrastructure", "capability_unavailable",
                           f"corrupt closure record: {exc}")
    return value if isinstance(value, dict) else {}


def _write_closure(store: StateStore, run_id: str, **updates) -> dict:
    value = _closure(store, run_id)
    value.update(updates)
    atomic_write(store.run_dir(run_id) / "closure.json",
                 json.dumps(value, indent=2, sort_keys=True))
    return value


def _config_revision(config) -> str:
    import hashlib as _hashlib
    payload = json.dumps(config.model_dump(mode="json"), sort_keys=True,
                         default=str, ensure_ascii=False)
    return "config:" + _hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _registry_revision(store: StateStore) -> str:
    import hashlib as _hashlib
    directory = store.data_dir / "features"
    entries = []
    for path in sorted(directory.glob("*.json")):
        entries.append([path.name, path.read_bytes().hex()])
    digest = _hashlib.sha256(json.dumps(entries).encode("utf-8")).hexdigest()
    return f"registry:{int(digest[:12], 16)}"


def _run_revision_text(state) -> str:
    return f"run:{state.run_id}:{state.revision}"


def _gateway_receipts_path(store: StateStore, run_id: str | None) -> Path:
    if run_id:
        return store.run_dir(run_id) / "receipts.json"
    return store.data_dir / "gateway-receipts.json"


def _load_gateway_receipts(store: StateStore, run_id: str | None) -> dict:
    path = _gateway_receipts_path(store, run_id)
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _save_gateway_receipts(store: StateStore, run_id: str | None, value: dict) -> None:
    path = _gateway_receipts_path(store, run_id)
    atomic_write(path, json.dumps(value, indent=2, sort_keys=True))


def _gateway_request_hash(request) -> str:
    import hashlib as _hashlib
    payload = json.dumps(request.model_dump(mode="json"), sort_keys=True,
                         separators=(",", ":"), ensure_ascii=False)
    return _hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _current_authority_revision(store: StateStore, request, entry, state, resolution) -> str:
    if request.operation == "development.create":
        return _registry_revision(store)
    if request.operation.startswith("settings."):
        return _config_revision(resolution.config)
    return _run_revision_text(state)


def _require_revision(request, current: str) -> None:
    if request.operation in {"operation.receipt", "development.list", "models.catalog",
                             "files.pick"}:
        if request.expected_revision is not None:
            raise GatewayFault("validation", "invalid_request",
                               f"{request.operation} requires expected_revision null")
        return
    if request.operation in {"events.subscribe"}:
        return
    expected = request.expected_revision
    if request.operation in {"status.get", "conversation.attach", "conversation.history",
                             "files.read", "node.output.read", "audit.get",
                             "cleanup.preview", "settings.get", "feedback.get"}:
        if expected is not None:
            raise GatewayFault("validation", "invalid_request",
                               f"{request.operation} is a read and requires expected_revision null")
        return
    if expected != current:
        raise GatewayFault("conflict", "stale_revision",
                           f"Stale revision {expected!r}; current is {current}")


# Every request-mode operation the gateway accepts. Event subscription is
# served only by the events entrypoint and never by the request command.
GATEWAY_REQUEST_OPERATIONS: tuple[str, ...] = tuple(
    operation for operation in GATEWAY_OPERATIONS if operation != "events.subscribe")


def _mutating(operation: str) -> bool:
    from orch.contracts import MUTATING_OPERATIONS
    return operation in MUTATING_OPERATIONS


def _dispatch_operation(store: StateStore, request, entry, feature, state, resolution):
    """Execute one gateway operation against the single workflow authority."""

    operation = request.operation
    params = request.parsed_params()
    if operation not in GATEWAY_REQUEST_OPERATIONS:
        raise GatewayFault("validation", "invalid_request",
                           f"Unsupported request operation: {operation}")
    if operation == "operation.receipt":
        receipts = _load_gateway_receipts(store, request.run_id)
        entry_value = receipts.get(params.id)
        if not entry_value:
            raise GatewayFault("validation", "invalid_request", f"Unknown request: {params.id}")
        receipt = {"id": params.id, "state": entry_value.get("state", "pending"),
                   "original_response": entry_value.get("response")}
        return {"receipt": receipt}, None
    if operation == "development.list":
        from orch.reporting import gateway_status
        developments = []
        for item in registry(store):
            if item.get("status") == "creating":
                continue
            try:
                run_state = store.load(item["run_id"])
                run_feature, _ = read_markdown(Path(item["plan"]) / "feature.md", FeatureSpec)
            except (ContractError, OSError):
                continue
            closure = _closure(store, item["run_id"])
            developments.append(_status_with_watch(store, gateway_status(
                run_state, events=store.events(item["run_id"]), feature=run_feature,
                closure=closure, plan=Path(item["plan"]),
                run_dir=store.run_dir(item["run_id"]))).run.model_dump(mode="json"))
        # The listing carries the observed registry authority so the browser can
        # issue a revision-checked creation without inventing a token.
        return {"developments": developments}, _registry_revision(store)
    if operation == "development.create":
        return _gateway_development_create(store, params)
    if operation == "status.get":
        return _gateway_status_of(store, state, feature, entry), None
    if operation == "workflow.action":
        return _gateway_workflow_action(store, request, entry, feature, state, resolution)
    if operation == "conversation.start":
        return _gateway_conversation_start(store, feature, state, params, resolution), None
    if operation in {"conversation.attach", "conversation.history",
                     "conversation.finish_planning", "conversation.exit"}:
        return _gateway_conversation(store, request, feature, state, params, resolution), None
    if operation == "chat.send":
        return _gateway_chat_send(store, entry, feature, state, params, resolution), None
    if operation == "answers.save":
        return _gateway_answers_save(store, entry, params, resolution), None
    if operation == "answers.notify":
        return _gateway_answers_notify(store, entry, params, resolution), None
    if operation == "feedback.get":
        return _gateway_feedback_get(store, state, params), None
    if operation == "feedback.save":
        return _gateway_feedback_save(store, state, params, resolution), _run_revision_text(
            store.load(state.run_id))
    if operation == "feedback.submit":
        return _gateway_feedback_submit(store, state, params, resolution), _run_revision_text(
            store.load(state.run_id))
    if operation == "models.catalog":
        from orch.conversations import BrokerClient
        models = BrokerClient(
            store.data_dir, secret_values=_configured_secrets(resolution)).list_models(
                params.adapter)
        return {"adapter": params.adapter, "available": True,
                "models": [model.as_dict() if hasattr(model, "as_dict") else vars(model)
                           for model in models]}, None
    if operation == "settings.get":
        return _gateway_settings(store, entry, feature, state, resolution, params), None
    if operation == "settings.models.set":
        settings = _gateway_settings_set(store, entry, feature, state, resolution, params)
        return settings, settings["config_revision"]
    if operation == "settings.archive.set":
        settings = _gateway_archive_set(store, entry, feature, state, resolution, params)
        return settings, settings["config_revision"]
    if operation == "files.pick":
        from orch.platform_support import LaunchError, pick_path
        try:
            result = pick_path(params.kind, params.initial_path)
        except LaunchError as exc:
            raise GatewayFault("infrastructure", "capability_unavailable", str(exc))
        return {"cancelled": result.cancelled, "path": result.path}, None
    if operation == "files.read":
        return _gateway_files_read(entry, params), None
    if operation == "node.output.read":
        return _gateway_node_output_read(store, entry, state, params), None
    if operation == "files.save":
        return _gateway_files_save(store, entry, feature, state, params), None
    if operation == "audit.get":
        from orch.accounting_audit import load_audit, load_decision, load_investigation
        audit = load_audit(store, state.run_id)
        if audit is None:
            return {"audit_id": None, "result": None, "report": None,
                    "investigation": None, "decision": None}, None
        report = store.run_dir(state.run_id) / "audit.md"
        investigation = load_investigation(store, state.run_id)
        decision = load_decision(store, state.run_id)
        return {
            "audit_id": audit.audit_id, "result": audit.result,
            "report": _gateway_ref(report) if report.is_file() else None,
            "investigation": (_gateway_ref(Path(investigation.output_ref))
                              if investigation and investigation.output_ref else None),
            "decision": (_gateway_ref(store.run_dir(state.run_id) / "audit-decision.json")
                         if decision else None),
        }, None
    if operation == "audit.decide":
        from orch.accounting_audit import load_audit, record_human_decision
        audit = load_audit(store, state.run_id)
        if audit is None:
            raise GatewayFault("validation", "invalid_request", "No accounting audit exists")
        if params.audit_id != audit.audit_id:
            raise GatewayFault("conflict", "stale_revision", "The audit identity is stale")
        record_human_decision(store, state, audit, action=params.action,
                              reason=params.reason, operator=params.operator)
        store.event(state.run_id, "audit_decided", audit=audit.audit_id,
                    action=params.action, operator=params.operator)
        status = _gateway_status_of(store, state, feature, entry)
        return {"decision": _gateway_ref(store.run_dir(state.run_id) / "audit-decision.json"),
                "status": status}, None
    if operation == "integration.verify":
        return _gateway_integration_verify(store, entry, feature, state, params), None
    if operation == "integration.review":
        return _gateway_integration_review(store, entry, feature, state, params), None
    if operation == "integration.decide":
        return _gateway_integration_decide(store, entry, state, params), None
    if operation == "archive.create":
        return _gateway_archive_create(store, entry, state, params), None
    if operation == "cleanup.preview":
        return _gateway_cleanup_preview(store, entry, state, params), None
    if operation == "cleanup.confirm":
        return _gateway_cleanup_confirm(store, entry, feature, state, params), None
    raise GatewayFault("validation", "invalid_request", f"Unsupported operation: {operation}")


def _watch_text(store: StateStore, run_id: str) -> str:
    """The exact read-only observation the operator sees from ``orch watch``."""
    from io import StringIO

    from rich.console import Console

    from orch.watch import status_table

    output = StringIO()
    Console(file=output, width=160, force_terminal=False, color_system=None).print(
        status_table(store, run_id))
    return output.getvalue().strip()


def _status_with_watch(store: StateStore, status):
    """Attach the exact watch observation and its structured row snapshot.

    Both come from the same read-only builder as the ``orch watch`` command, so
    the console and the browser cannot derive different attempts or statuses.
    """
    from orch.contracts import GatewayWatchRow, GatewayWatchSnapshot
    from orch.watch import WATCH_COLUMNS, watch_rows

    rows = watch_rows(store, status.run.id)
    snapshot = GatewayWatchSnapshot(rows=[
        GatewayWatchRow(logical_id=row["logical_id"], attempt_id=row["attempt_id"],
                        cells=row["cells"])
        for row in rows
    ])
    assert tuple(snapshot.columns) == tuple(WATCH_COLUMNS)
    return status.model_copy(update={
        "watch_text": _watch_text(store, status.run.id),
        "watch_snapshot": snapshot,
    })


def _gateway_status_of(store, state, feature, entry=None):
    from orch.accounting_audit import load_audit
    from orch.reporting import gateway_status
    try:
        audit = load_audit(store, state.run_id)
    except ContractError:
        audit = None
    status = gateway_status(state, events=store.events(state.run_id), feature=feature,
                            closure=_closure(store, state.run_id), audit=audit,
                            plan=Path(entry["plan"]) if entry else None,
                            run_dir=store.run_dir(state.run_id))
    return _status_with_watch(store, status).model_dump(mode="json")


def _gateway_development_create(store: StateStore, params) -> tuple[dict, str]:
    from orch.git_ops import capture_original_target

    class Args:
        pass

    args = Args()
    args.slug = params.slug
    args.target = Path(params.project_root)
    args.requirement = Path(params.requirement_path)
    args.base = params.target_ref
    existing = registry_path(store, params.slug)
    if existing.exists():
        raise GatewayFault("conflict", "idempotency_conflict",
                           f"Feature already exists: {params.slug}")
    repo = Path(params.project_root).resolve()
    target = capture_original_target(repo, params.target_ref or "HEAD")
    if params.target_ref is None:
        if target.checkout_branch is None:
            raise GatewayFault("validation", "invalid_request",
                               "A detached project root requires an explicit target_ref")
        args.base = target.checkout_branch
    with store.lock(f"feature-{params.slug}"):
        state = new_feature(store, args, announce=False)
    closure = _write_closure(store, state.run_id, target_ref=args.base,
                             target_commit=target.commit)
    from orch.reporting import gateway_status
    new_entry = json.loads(registry_path(store, params.slug).read_text(encoding="utf-8"))
    feature, _ = read_markdown(Path(new_entry["plan"]) / "feature.md", FeatureSpec)
    status = _status_with_watch(store, gateway_status(
        state, events=store.events(state.run_id), feature=feature, closure=closure,
        plan=Path(new_entry["plan"]), run_dir=store.run_dir(state.run_id)))
    return {"run": status.run.model_dump(mode="json")}, _registry_revision(store)


def _gateway_workflow_action(store, request, entry, feature, state, resolution):
    from orch.contracts import OperationReceipt

    params = request.parsed_params()
    action = params.action
    if action == "pause":
        control(store, state, "pause")
    elif action == "abort":
        control(store, state, "abort")
    elif action == "resume":
        if state.phase not in {"PAUSED", "ESCALATED"}:
            raise GatewayFault("conflict", "stale_revision", f"Cannot resume from {state.phase}")
        state.phase = "RUNNING" if state.approved_hashes else (state.previous_phase or "DISCUSSING")
        state.error = None
        store.save(state)
        store.event(state.run_id, "resumed")
    elif action == "approve_execution":
        state = approve_feature(store, entry, feature, state)
    elif action == "start_auto":
        if state.phase not in {"APPROVED", "RUNNING"}:
            raise GatewayFault("approval_required", "approval_required",
                               "Starting requires recorded execution approval")
        asyncio.run(engine(store, entry, feature, state, resolution).run(one_stage=False))
    elif action == "next":
        state = _gateway_next(store, entry, feature, state, resolution)
    elif action == "accept_delivery":
        state = _gateway_accept_delivery(store, entry, feature, state)
    elif action == "reopen":
        state = _gateway_reopen(store, entry, feature, state, params)
    else:  # pragma: no cover - the request model rejects unknown actions
        raise GatewayFault("validation", "invalid_request", f"Unsupported action: {action}")
    state = store.load(state.run_id)
    status = _gateway_status_of(store, state, feature)
    receipt = OperationReceipt(id=request.request_id, state="complete",
                               original_response={"ok": True})
    return {"status": status, "receipt": receipt.model_dump(mode="json")}, _run_revision_text(state)


def _gateway_next(store, entry, feature, state, resolution):
    if state.phase in {"DRAFT", "DISCUSSING"}:
        raise GatewayFault("approval_required", "preflight_required",
                           "Planning runs through an interactive conversation")
    if state.phase == "PLAN_READY":
        raise GatewayFault("approval_required", "preflight_required",
                           "Run approve_execution before advancing")
    if state.phase not in {"APPROVED", "RUNNING"}:
        raise GatewayFault("conflict", "stale_revision", f"Cannot advance from {state.phase}")
    asyncio.run(engine(store, entry, feature, state, resolution).run(one_stage=True))
    return store.load(state.run_id)


def accept_delivery(store, entry, feature, state):
    """Freeze the reviewed candidate; shared by the human and gateway commands."""
    from orch.git_ops import WorkspaceRecord, capture_acceptance, capture_original_target

    if state.phase != "AWAITING_TEST":
        raise ContractError("Delivery acceptance requires AWAITING_TEST")
    if not state.candidate or not state.candidate.get("sha"):
        raise ContractError("No reviewed candidate is recorded")
    closure = _closure(store, state.run_id)
    target_ref = closure.get("target_ref") or feature.base_branch
    repo = Path(entry["repo"])
    target = capture_original_target(repo, target_ref)
    acceptance = capture_acceptance(
        f"acceptance-{state.run_id}-{state.round}", "operator", repo,
        baseline_commit=WorkspaceRecord.from_dict(state.workspace).base_sha,
        candidate_commit=state.candidate["sha"], original_target=target,
        review_bindings={key: result.candidate_sha
                         for key, result in state.review_results.items()},
    )
    path = store.save_record(state.run_id, "delivery-acceptance", acceptance)
    state.phase = "DONE"
    store.save(state)
    store.event(state.run_id, "delivery_accepted", acceptance=acceptance.acceptance_id,
                candidate=acceptance.candidate_commit)
    _write_closure(store, state.run_id, delivery_accepted=True,
                   finally_finished=False, acceptance_id=acceptance.acceptance_id,
                   acceptance_path=str(path), target_ref=target_ref,
                   target_commit=target.commit, candidate_commit=acceptance.candidate_commit,
                   baseline_commit=acceptance.baseline_commit)
    return store.load(state.run_id)


def reopen_feature(store, entry, state, notes_text):
    """Apply one reopen identically for the human and gateway commands."""
    if state.phase not in {"DONE", "AWAITING_TEST"}:
        raise ContractError("reopen requires DONE or AWAITING_TEST")
    if not notes_text.strip():
        raise ContractError("reopen requires review notes")
    plan = Path(entry["plan"])
    destination = plan / f"reopen-{state.round + 1}.md"
    atomic_write(destination, notes_text)
    discussion, body = read_markdown(plan / "discussion.md", Discussion)
    discussion.ready = False
    discussion.blocking_questions = [f"Incorporate reopen notes: {destination}"]
    write_markdown(plan / "discussion.md", discussion, body)
    state.phase = "DISCUSSING"
    state.round += 1
    state.stage = "WORK"
    state.approved_hashes = {}
    try:
        manifest, _ = read_markdown(plan / "manifest.md", Manifest)
        retained = {spec.id for spec in manifest.workers
                    if spec.continuation == "retain_complete"}
    except (ContractError, OSError):
        retained = set()
    from orch.git_ops import head
    state.workspace["feature_head"] = head(Path(state.workspace["feature_path"]))
    for worker_id, data in state.workers.items():
        if worker_id in retained and data.get("status") == "done" and data.get("checked"):
            continue
        data["checked"] = False
    store.save(state)
    store.event(state.run_id, "feature_reopened", notes=str(destination),
                retained=sorted(retained))
    return store.load(state.run_id)


def _gateway_accept_delivery(store, entry, feature, state):
    if state.phase != "AWAITING_TEST":
        raise GatewayFault("conflict", "stale_revision", "Delivery acceptance requires AWAITING_TEST")
    try:
        return accept_delivery(store, entry, feature, state)
    except ContractError as exc:
        raise GatewayFault("validation", "invalid_request", str(exc)) from exc


def _gateway_reopen(store, entry, feature, state, params):
    if state.phase not in {"DONE", "AWAITING_TEST"}:
        raise GatewayFault("conflict", "stale_revision", "reopen requires DONE or AWAITING_TEST")
    if params.notes_document is None:
        raise GatewayFault("validation", "invalid_request", "reopen requires notes_document")
    notes_path = Path(params.notes_document.path)
    if not notes_path.is_file():
        raise GatewayFault("validation", "invalid_request", f"Missing notes document: {notes_path}")
    try:
        return reopen_feature(store, entry, state, notes_path.read_text(encoding="utf-8"))
    except ContractError as exc:
        raise GatewayFault("validation", "invalid_request", str(exc)) from exc


def _configured_secrets(resolution: ConfigResolution | None) -> list[str]:
    """Resolve configured redaction values from the environment for one request.

    The names come from configuration; only the resolved values are handed to
    the persistence boundaries, and they are never written to run state.
    """
    names = resolution.config.redaction_env if resolution is not None else ()
    return [os.environ.get(name, "") for name in names]


def _redact_configured(text: str, secrets: list[str]) -> str:
    """Replace configured secret values before a broker receives any text."""
    redacted = text
    for secret in sorted({value for value in secrets if value}, key=len, reverse=True):
        redacted = redacted.replace(secret, "[REDACTED]")
    return redacted


def _broker_client(store: StateStore, resolution: ConfigResolution | None):
    from orch.conversations import BrokerClient

    return BrokerClient(store.data_dir, secret_values=_configured_secrets(resolution))


def _feedback_gate(store: StateStore, state, context) -> dict:
    """Resolve the exact current gate and refuse any stale context before effects."""
    from orch.reporting import human_test_gate

    gate = human_test_gate(state, store.events(state.run_id))
    if gate is None:
        raise GatewayFault("validation", "invalid_request",
                           "no evidenced current human-test gate for this run")
    requested = context.model_dump(mode="json")
    if any(requested.get(key) != gate[key]
           for key in ("node_id", "visit_id", "candidate_sha", "cycle")):
        raise GatewayFault(
            "conflict", "stale_revision",
            "feedback context does not match the current human-test gate",
            retryable=True)
    return gate


def _feedback_data(store: StateStore, run_id: str) -> dict:
    from orch.reporting import load_feedback_record

    return load_feedback_record(store.run_dir(run_id))


def _write_feedback_data(store: StateStore, run_id: str, data: dict) -> None:
    from orch.reporting import feedback_record_path

    atomic_write(feedback_record_path(store.run_dir(run_id)),
                 json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))


def _feedback_entry(data: dict, gate: dict) -> dict:
    from orch.reporting import feedback_context_key

    contexts = data.setdefault("contexts", {})
    entry = contexts.get(feedback_context_key(gate))
    if not isinstance(entry, dict):
        entry = {"context": dict(gate), "versions": [], "deliveries": {}}
        contexts[feedback_context_key(gate)] = entry
    entry.setdefault("context", dict(gate))
    entry.setdefault("versions", [])
    entry.setdefault("deliveries", {})
    return entry


def _feedback_version_dir(run_dir: Path) -> Path:
    """Durable immutable copies of each explicitly saved version."""
    return Path(run_dir) / "testing-feedback-versions"


def _feedback_version_snapshot(run_dir: Path, gate: dict, version: int,
                               text: str, digest: str) -> dict:
    """Write the exact saved redacted bytes as an immutable version document."""
    from orch.reporting import feedback_context_key

    path = _feedback_version_dir(run_dir) / (
        f"{feedback_context_key(gate)}-v{version}.md")
    atomic_write(path, text)
    return {"path": str(path.resolve()), "sha256": digest}


def _feedback_version_reference(store: StateStore, run_id: str, gate: dict,
                                answer: dict) -> dict:
    """Return the immutable version document for one saved version.

    Older records predate the version snapshot; their saved redacted text is
    still the immutable payload, so the reference is created once from that
    stored answer rather than from the mutable canonical file.
    """
    import hashlib as _hashlib

    from orch.reporting import feedback_context_key

    version = int(answer["answer_version"])
    with store.lock(f"feedback-{run_id}"):
        data = _feedback_data(store, run_id)
        entry = _feedback_entry(data, gate)
        documents = entry.setdefault("version_documents", {})
        stored = documents.get(str(version))
        if isinstance(stored, dict) and Path(stored.get("path", "")).is_file():
            return stored
        text = str(answer.get("raw_response", ""))
        digest = _hashlib.sha256(text.encode("utf-8")).hexdigest()
        stored = _feedback_version_snapshot(store.run_dir(run_id), gate, version,
                                            text, digest)
        documents[str(version)] = stored
        data["revision"] = int(data.get("revision", 0)) + 1
        _write_feedback_data(store, run_id, data)
        store.event(run_id, "feedback_version_document", version=version,
                    context=feedback_context_key(gate), document=stored["path"])
        return stored


def _persist_feedback_version(store: StateStore, state, gate: dict, text: str, *,
                              expected_document_sha256: str,
                              prior_answer_version: int | None,
                              secrets: list[str]) -> dict:
    """Write one versioned feedback document and return its saved answer.

    The canonical document is replaced atomically with the complete editor
    text. Earlier versions and immutable version documents stay in the durable
    store; a changed observed hash or a non-latest prior version is refused
    before any file write. When the observed bytes came from an external writer,
    that base content and hash are preserved as provenance before replacement.
    """
    import hashlib as _hashlib

    from orch.contracts import redact_secrets
    from orch.reporting import feedback_context_key, feedback_document_path

    run_dir = store.run_dir(state.run_id)
    document = feedback_document_path(run_dir)
    with store.lock(f"feedback-{state.run_id}"):
        data = _feedback_data(store, state.run_id)
        entry = _feedback_entry(data, gate)
        versions = entry["versions"]
        latest = versions[-1]["answer_version"] if versions else None
        latest_document = (versions[-1].get("document") or {}) if versions else {}
        raw_external = document.read_bytes() if document.is_file() else None
        current_hash = (_hashlib.sha256(raw_external).hexdigest()
                        if raw_external is not None else None)
        if current_hash is None:
            if expected_document_sha256 != "0" * 64:
                raise GatewayFault("conflict", "stale_document",
                                   "The feedback document does not exist")
        elif expected_document_sha256 != current_hash:
            raise GatewayFault("conflict", "stale_document",
                               "feedback document changed since it was loaded",
                               retryable=True)
        if latest is None:
            if prior_answer_version is not None:
                raise GatewayFault("conflict", "stale_revision",
                                   "no saved feedback version for this context",
                                   retryable=True)
        elif prior_answer_version != latest:
            raise GatewayFault("conflict", "stale_revision",
                               "feedback version is not the latest saved version",
                               retryable=True)
        version = (latest or 0) + 1
        scrubbed, reasons = redact_secrets(text, secrets)
        digest = _hashlib.sha256(scrubbed.encode("utf-8")).hexdigest()
        external = current_hash != latest_document.get("sha256")
        provenance = entry.setdefault("provenance", {})
        provenance[str(version)] = {
            "base_version": latest,
            "base_sha256": latest_document.get("sha256"),
            "observed_sha256": current_hash,
            "observed_missing": current_hash is None,
            "external": bool(external),
        }
        if external:
            base_text, base_reasons = redact_secrets(
                raw_external.decode("utf-8") if raw_external is not None else "",
                secrets)
            entry.setdefault("external_bases", {})[str(version)] = {
                "sha256": current_hash,
                "missing": current_hash is None,
                "text": base_text,
                "redacted": bool(base_reasons),
            }
            # Preserve the external base durably before it is replaced.
            data["revision"] = int(data.get("revision", 0)) + 1
            _write_feedback_data(store, state.run_id, data)
        new_state = store.load(state.run_id)
        new_state = store.save(new_state)
        snapshot = _feedback_version_snapshot(run_dir, gate, version, scrubbed, digest)
        atomic_write(document, scrubbed)
        answer = {
            "question_id": "testing_feedback",
            "answer_version": version,
            "document": _gateway_ref(document),
            "raw_response": scrubbed,
            "redacted": bool(reasons),
            "saved_revision": _run_revision_text(new_state),
            "delivery": {"id": f"feedback-{feedback_context_key(gate)}-{version}",
                         "state": "saved", "conversation_id": None},
        }
        versions.append(answer)
        entry.setdefault("version_documents", {})[str(version)] = snapshot
        entry["context"] = dict(gate)
        data["revision"] = int(data.get("revision", 0)) + 1
        _write_feedback_data(store, state.run_id, data)
        store.event(state.run_id, "feedback_saved", context=feedback_context_key(gate),
                    version=version, document=str(document),
                    version_document=snapshot["path"], redacted=bool(reasons))
    return answer


def _gateway_feedback_get(store: StateStore, state, params) -> dict:
    from orch.reporting import feedback_document_path

    gate = _feedback_gate(store, state, params.context)
    data = _feedback_data(store, state.run_id)
    entry = _feedback_entry(data, gate)
    versions = entry.get("versions") or []
    latest_version = (versions[-1].get("answer_version") if versions else None)
    document = feedback_document_path(store.run_dir(state.run_id))
    text = ""
    document_ref = None
    digest = None
    if document.is_file():
        import hashlib as _hashlib

        raw = document.read_bytes()
        text = raw.decode("utf-8")
        digest = _hashlib.sha256(raw).hexdigest()
        document_ref = {"path": str(document.resolve()), "sha256": digest}
    answer = None
    if document_ref is not None and versions:
        latest = dict(versions[-1])
        if (latest.get("document") or {}).get("sha256") == digest:
            latest["document"] = dict(document_ref)
            answer = latest
    return {"context": gate, "document": document_ref, "text": text,
            "answer": answer, "latest_answer_version": latest_version}


def _gateway_feedback_save(store: StateStore, state, params, resolution=None) -> dict:
    gate = _feedback_gate(store, state, params.context)
    answer = _persist_feedback_version(
        store, state, gate, params.text,
        expected_document_sha256=params.expected_document_sha256,
        prior_answer_version=params.prior_answer_version,
        secrets=_configured_secrets(resolution))
    return {"context": gate, "answer": answer}


def _feedback_conversation_record(store: StateStore, state, gate: dict,
                                  conversation_id: str) -> dict:
    from orch.conversations import ConversationBroker

    try:
        record = ConversationBroker(store.data_dir / "broker").load(conversation_id)
    except (OSError, KeyError, ValueError, ContractError) as exc:
        raise GatewayFault("validation", "invalid_request",
                           f"Unknown conversation: {conversation_id}") from exc
    if record.get("run_id") != state.run_id:
        raise GatewayFault("validation", "invalid_request",
                           "The conversation belongs to a different run")
    if record.get("purpose") != "testing_feedback":
        raise GatewayFault("validation", "invalid_request",
                           "Send requires a testing-feedback conversation")
    if record.get("role") != "planner":
        raise GatewayFault("validation", "invalid_request",
                           "Testing feedback requires a planner-capable conversation")
    if record.get("feedback_context") != gate:
        raise GatewayFault(
            "conflict", "stale_revision",
            "The conversation is bound to a different human-test gate",
            retryable=True)
    return record


def _set_feedback_delivery(store: StateStore, run_id: str, gate: dict, version: int,
                           *, state_name: str, conversation_id: str | None = None,
                           conversation: dict | None = None) -> dict:

    with store.lock(f"feedback-{run_id}"):
        data = _feedback_data(store, run_id)
        entry = _feedback_entry(data, gate)
        answer = next((item for item in entry["versions"]
                       if item.get("answer_version") == version), None)
        if answer is None:
            raise GatewayFault("validation", "invalid_request",
                               f"No saved feedback version {version}")
        answer["delivery"] = {
            "id": answer["delivery"]["id"], "state": state_name,
            "conversation_id": conversation_id,
        }
        entry["deliveries"][str(version)] = {
            "state": state_name, "conversation_id": conversation_id,
            "conversation": conversation,
        }
        data["revision"] = int(data.get("revision", 0)) + 1
        _write_feedback_data(store, run_id, data)
        return {"answer": dict(answer), "receipt": dict(entry["deliveries"][str(version)])}


def _feedback_reread_notice(store: StateStore, run_id: str, answer: dict,
                            reference: dict) -> Path:
    """Point the planner at the immutable saved version, never mutable bytes."""
    from orch.reporting import feedback_document_path

    document = feedback_document_path(store.run_dir(run_id))
    notice = store.run_dir(run_id) / "testing-feedback-notification.md"
    atomic_write(notice, (
        "# Testing feedback submitted\n\n"
        f"Version: {answer['answer_version']}\n\n"
        f"Version document: {reference['path']}\n\n"
        f"SHA-256: {reference['sha256']}\n\n"
        f"Canonical document for context: {document}\n\n"
        "Reread the immutable version document named above. It is the exact "
        "saved version submitted, even if the canonical document changed "
        "afterwards. Submission is not delivery acceptance, execution approval "
        "or a lifecycle transition.\n"))
    return notice


def _gateway_feedback_submit(store: StateStore, state, params, resolution=None) -> dict:
    from orch.reporting import feedback_context_key, feedback_document_path

    gate = _feedback_gate(store, state, params.context)
    data = _feedback_data(store, state.run_id)
    entry = _feedback_entry(data, gate)
    match = next((item for item in entry["versions"]
                  if item.get("answer_version") == params.answer_version), None)
    if match is None:
        raise GatewayFault("validation", "invalid_request",
                           f"No saved feedback version {params.answer_version}")
    receipt = entry["deliveries"].get(str(params.answer_version)) or {}
    if match["delivery"].get("state") == "submitted":
        return {"context": gate, "answer": dict(match),
                "conversation": receipt.get("conversation")}
    if receipt.get("state") in {"pending", "unknown"}:
        raise GatewayFault(
            "interrupted", "operation_interrupted",
            "feedback delivery is uncertain; reconcile before resending",
            retryable=True)
    if params.conversation_id is None:
        return {"context": gate, "answer": dict(match), "conversation": None}
    record = _feedback_conversation_record(store, state, gate, params.conversation_id)
    if record.get("state") in {"busy", "exiting"}:
        raise GatewayFault("conflict", "input_busy",
                           "conversation is busy; saved feedback is unchanged",
                           retryable=True)
    if record.get("state") in {"exited", "failed", "interrupted"}:
        raise GatewayFault("infrastructure", "capability_unavailable",
                           "the testing-feedback conversation is no longer available")
    reference = _feedback_version_reference(store, state.run_id, gate, match)
    canonical = feedback_document_path(store.run_dir(state.run_id))
    _set_feedback_delivery(store, state.run_id, gate, params.answer_version,
                           state_name="pending",
                           conversation_id=params.conversation_id)
    message = (f"Testing feedback version {params.answer_version} was explicitly saved. "
               f"The immutable submitted version document is {reference['path']} with "
               f"SHA-256 {reference['sha256']}. The canonical document "
               f"({canonical}) is context only; if it differs, the version document "
               "is the exact submitted bytes. Reread the version document, not a later "
               "external edit, before replying. A reread notice will be written to "
               f"{store.run_dir(state.run_id) / 'testing-feedback-notification.md'}. "
               "Submission is not acceptance or approval.")
    try:
        sent = _broker_client(store, resolution).send(
            params.conversation_id,
            f"feedback-{feedback_context_key(gate)}-{params.answer_version}",
            _redact_configured(message, _configured_secrets(resolution)))
    except Exception as exc:
        _set_feedback_delivery(store, state.run_id, gate, params.answer_version,
                               state_name="unknown",
                               conversation_id=params.conversation_id)
        store.event(state.run_id, "feedback_delivery_uncertain",
                    version=params.answer_version, reason=str(exc))
        raise GatewayFault("interrupted", "operation_interrupted",
                           "feedback delivery is uncertain; reconcile before resending",
                           retryable=True) from exc
    if sent.state != "accepted":
        _set_feedback_delivery(store, state.run_id, gate, params.answer_version,
                               state_name="unknown",
                               conversation_id=params.conversation_id)
        store.event(state.run_id, "feedback_delivery_uncertain",
                    version=params.answer_version, reason=str(sent.state))
        raise GatewayFault("interrupted", "operation_interrupted",
                           "feedback delivery is uncertain; reconcile before resending",
                           retryable=True)
    view = _broker_client(store, resolution).attach(params.conversation_id)
    conversation = _conversation_dict(view)
    updated = _set_feedback_delivery(
        store, state.run_id, gate, params.answer_version, state_name="submitted",
        conversation_id=params.conversation_id, conversation=conversation)
    receipt_entry = dict(updated["receipt"])
    receipt_entry["version_document"] = reference
    with store.lock(f"feedback-{state.run_id}"):
        stored = _feedback_data(store, state.run_id)
        stored_entry = _feedback_entry(stored, gate)
        stored_entry["deliveries"][str(params.answer_version)] = receipt_entry
        stored["revision"] = int(stored.get("revision", 0)) + 1
        _write_feedback_data(store, state.run_id, stored)
    _feedback_reread_notice(store, state.run_id, updated["answer"], reference)
    store.event(state.run_id, "feedback_submitted", version=params.answer_version,
                conversation=params.conversation_id,
                version_document=reference["path"],
                version_sha256=reference["sha256"])
    return {"context": gate, "answer": updated["answer"], "conversation": conversation}


def _feedback_attempt_id(state, gate: dict) -> str:
    raw = f"feedback-{state.run_id}-{gate['cycle']}-{gate['visit_id']}"
    return re.sub(r"[^A-Za-z0-9_-]", "-", raw)


def _feedback_resume_binding(store: StateStore, state, gate: dict,
                             resume_id: str | None) -> None:
    """Resume only a session already bound to this exact feedback gate."""
    if not resume_id:
        return

    root = store.data_dir / "broker" / "conversations"
    if not root.is_dir():
        return
    for path in sorted(root.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if record.get("adapter_session_id") != resume_id:
            continue
        if (record.get("run_id") != state.run_id
                or record.get("purpose") != "testing_feedback"
                or record.get("feedback_context") != gate):
            raise GatewayFault(
                "infrastructure", "capability_unavailable",
                "the session is bound to another run, purpose or feedback gate")


def _bind_conversation(store: StateStore, state, view, params, gate: dict | None,
                       role: str) -> None:
    """Persist the run/context/purpose binding on the broker conversation."""
    from orch.conversations import ConversationBroker

    broker = ConversationBroker(store.data_dir / "broker")
    record = broker.load(view.id)
    record["run_id"] = state.run_id
    record["purpose"] = params.purpose
    record["role"] = role
    record["feedback_context"] = dict(gate) if gate else None
    record["phase"] = state.phase
    record["candidate_sha"] = (state.candidate or {}).get("sha")
    record["cycle"] = state.round
    broker.save(record)


def _gateway_conversation_start(store, feature, state, params, resolution=None):
    if params.purpose == "testing_feedback":
        if params.feedback_context is None:
            raise GatewayFault("validation", "invalid_request",
                               "testing_feedback requires feedback_context")
        gate = _feedback_gate(store, state, params.feedback_context)
        _feedback_resume_binding(store, state, gate, params.resume_id)
        role = "planner"
        model = feature.models.resolve(role)
        feedback_document = store.run_dir(state.run_id) / "testing-feedback.md"
        plan_folder = (Path(state.workspace.get("feature_path", "")) / ".plans"
                       / state.slug)
        context = [str(path) for path in (
            feedback_document, plan_folder / "requirement.md", plan_folder / "plan.md")
            if path.is_file()]
        attempt_id = _feedback_attempt_id(state, gate)
    else:
        gate = None
        role = "planner"
        model = feature.models.resolve(role)
        plan = Path(state.workspace["feature_path"]) / ".plans" / state.slug
        context = [str(path) for path in
                   (plan / "requirement.md", plan / "qa.md", plan / "discussion.md")
                   if path.is_file()]
        attempt_id = f"conversation-{state.run_id}-{state.round}"
    view = _broker_client(store, resolution).start(
        attempt_id=attempt_id, adapter=params.adapter, purpose=params.purpose,
        cwd=Path(feature.target_project), model=model.model, reasoning=model.reasoning,
        session_id=params.resume_id, retained_context=context)
    state.artifacts[f"conversation:{view.id}".replace(":", "_")] = view.id
    store.save(state)
    _bind_conversation(store, store.load(state.run_id), view, params, gate, role)
    return {"conversation": _conversation_dict(view)}


def _conversation_dict(view) -> dict:
    return {"id": view.id, "attempt_id": view.attempt_id, "adapter": view.adapter,
            "adapter_session_id": view.adapter_session_id, "state": view.state,
            "resumed": view.resumed}


def _gateway_conversation(store, request, feature, state, params, resolution=None):
    client = _broker_client(store, resolution)
    if request.operation == "conversation.attach":
        return {"conversation": _conversation_dict(client.attach(params.conversation_id))}
    if request.operation == "conversation.history":
        view = client.attach(params.conversation_id)
        exchanges = [{"user_message_id": item.get("message_id"),
                      "user_text": item.get("user_text", ""),
                      "assistant_text": item.get("assistant_text"),
                      "complete": bool(item.get("complete"))}
                     for item in client.history(params.conversation_id)]
        return {"conversation": _conversation_dict(view), "exchanges": exchanges,
                "transient_history_available": False}
    if request.operation == "conversation.finish_planning":
        plan = Path(state.workspace["feature_path"]) / ".plans" / state.slug
        from orch.contracts import validate_plan_package
        ready = False
        try:
            validate_plan_package(plan, require_ready=True)
            ready = True
        except ContractError:
            ready = False
        view = client.attach(params.conversation_id)
        if ready and state.phase in {"DRAFT", "DISCUSSING"}:
            state.phase = "PLAN_READY"
            state.error = None
            store.save(state)
            store.event(state.run_id, "planning_finalized",
                        conversation=params.conversation_id)
        return {"conversation": _conversation_dict(view), "planning_ready": ready,
                "execution_approved": False}
    if request.operation == "conversation.exit":
        from orch.contracts import OperationReceipt
        receipt = client.request_exit(params.conversation_id)
        store.event(state.run_id, "conversation_exit_requested",
                    conversation=params.conversation_id)
        view = client.attach(params.conversation_id)
        return {"conversation": _conversation_dict(view),
                "receipt": OperationReceipt(
                    id=request.request_id, state="complete",
                    original_response={"status": receipt.state,
                                       "detail": receipt.detail}).model_dump(mode="json")}
    raise GatewayFault("validation", "invalid_request", request.operation)


def _qa_path(entry) -> Path:
    plan = Path(entry["plan"])
    try:
        manifest, _ = read_markdown(plan / "manifest.md", Manifest)
        if manifest.qa_record:
            return plan / manifest.qa_record
    except (ContractError, OSError):
        pass
    return plan / "qa.md"


def _gateway_answer(store, entry, answer) -> dict:
    return {"question_id": answer.question_id, "answer_version": answer.answer_version,
            "document": _gateway_ref(_qa_path(entry)), "raw_response": answer.raw_response,
            "redacted": answer.redacted, "saved_revision": answer.saved_revision,
            "delivery": {"id": answer.delivery_id, "state": answer.delivery_state,
                         "conversation_id": None}}


def _save_answer_to_qa(store, entry, answer) -> None:
    from orch.contracts import QaDocument, read_qa_document, write_qa_document

    path = _qa_path(entry)
    document = read_qa_document(path) if path.is_file() else QaDocument()
    existing = [item for item in document.entries
                if item.question_id == answer.question_id
                and item.answer_version == answer.answer_version]
    if existing:
        return
    document.entries.append(answer)
    write_qa_document(path, document)


def _gateway_answers_save(store, entry, params, resolution=None):
    secrets = _configured_secrets(resolution)
    path = _qa_path(entry)
    try:
        current_hash = __import__("hashlib").sha256(path.read_bytes()).hexdigest()
    except OSError:
        current_hash = None
    if current_hash is None and params.expected_document_sha256 != "0" * 64:
        raise GatewayFault("conflict", "stale_document", "The Q&A document does not exist")
    if current_hash is not None and params.expected_document_sha256 != current_hash:
        raise GatewayFault("conflict", "stale_document", "The Q&A document changed")
    state = store.load(entry["run_id"])
    answer = store.save_answer(
        state.run_id, params.question_id, params.raw_response,
        expected_revision=store.answer_revision(state.run_id),
        delivery_id=f"answer-{state.run_id}-{params.question_id}-"
                    f"{params.prior_answer_version or 0}",
        source="editor", prior_answer_version=params.prior_answer_version,
        secret_values=secrets)
    _save_answer_to_qa(store, entry, answer)
    state = store.load(entry["run_id"])
    answer = answer.model_copy(update={"saved_revision": _run_revision_text(state)})
    return {"answer": _gateway_answer(store, entry, answer)}


def _gateway_answers_notify(store, entry, params, resolution=None):
    state = store.load(entry["run_id"])
    answer, notice = store.notify_answer(
        state.run_id, params.question_id, params.answer_version,
        delivery_id=f"answer-{state.run_id}-{params.question_id}-{params.answer_version - 1}")
    state = store.load(entry["run_id"])
    answer = answer.model_copy(update={"saved_revision": _run_revision_text(state)})
    conversation = None
    if params.conversation_id:
        try:
            view = _broker_client(store, resolution).attach(params.conversation_id)
            conversation = _conversation_dict(view)
        except Exception:  # noqa: BLE001 - a missing bridge must not drop a saved answer
            conversation = None
    store.event(state.run_id, "answer_submitted", question=params.question_id,
                version=params.answer_version, notice=str(notice))
    return {"answer": _gateway_answer(store, entry, answer), "conversation": conversation}


def _gateway_chat_send(store, entry, feature, state, params, resolution=None):
    secrets = _configured_secrets(resolution)

    if params.purpose == "testing_feedback":
        # Legacy chat entry shares the same versioned feedback service; it may
        # not append unversioned text or escape the bound conversation context.
        from orch.contracts import FeedbackContext
        from orch.reporting import feedback_document_path

        data = _feedback_data(store, state.run_id)
        record = None
        try:
            from orch.conversations import ConversationBroker

            record = ConversationBroker(store.data_dir / "broker").load(
                params.conversation_id)
        except (OSError, KeyError, ValueError, ContractError) as exc:
            raise GatewayFault("validation", "invalid_request",
                               f"Unknown conversation: {params.conversation_id}") from exc
        bound = record.get("feedback_context")
        if record.get("purpose") != "testing_feedback" or not isinstance(bound, dict):
            raise GatewayFault("validation", "invalid_request",
                               "chat.send testing_feedback requires a bound feedback conversation")
        gate = _feedback_gate(store, state, FeedbackContext.model_validate(bound))
        entry_value = _feedback_entry(data, gate)
        latest = entry_value["versions"][-1]["answer_version"] if entry_value["versions"] else None
        document = feedback_document_path(store.run_dir(state.run_id))
        import hashlib as _hashlib
        expected = (_hashlib.sha256(document.read_bytes()).hexdigest()
                    if document.is_file() else "0" * 64)
        answer = _persist_feedback_version(
            store, state, gate, params.text,
            expected_document_sha256=expected, prior_answer_version=latest,
            secrets=secrets)
        return {"answer": answer}
    answer = store.save_answer(
        state.run_id, params.question_id, params.text,
        expected_revision=store.answer_revision(state.run_id),
        delivery_id=f"chat-{state.run_id}-{params.question_id}-{params.prior_answer_version or 0}",
        source="chat", prior_answer_version=params.prior_answer_version,
        secret_values=secrets)
    _save_answer_to_qa(store, entry, answer)
    state = store.load(state.run_id)
    answer = answer.model_copy(update={"saved_revision": _run_revision_text(state)})
    try:
        _broker_client(store, resolution).send(
            params.conversation_id, f"msg-{state.run_id}-{answer.answer_version}",
            _redact_configured(params.text, secrets))
        state = store.load(state.run_id)
        answer = answer.model_copy(update={"delivery_state": "submitted"})
    except Exception:  # noqa: BLE001 - busy/unavailable retains the saved answer
        answer = answer.model_copy(update={"delivery_state": "saved"})
    store.event(state.run_id, "answer_saved", question=params.question_id,
                version=answer.answer_version, delivery=answer.delivery_state)
    return {"answer": _gateway_answer(store, entry, answer)}


def _settings_roles(feature_models, resolution) -> list[dict]:
    roles = []
    for role in ("planner", "worker", "code_reviewer", "docs_reviewer",
                 "conflict_resolver", "investigator", "final_impact"):
        try:
            spec = feature_models.resolve(role)
        except ContractError:
            continue
        provenance = resolution.provenance.get(role)
        roles.append({
            "role": role,
            "adapter": feature_models.adapter_for(role),
            "model": spec.model,
            "reasoning": spec.reasoning,
            "model_source": (provenance.model_source if provenance else "default"),
            "reasoning_source": (provenance.reasoning_source if provenance else "default"),
        })
    return roles


def _gateway_settings(store, entry, feature, state, resolution, params):
    if params.scope == "feature":
        models = feature.models
    else:
        models = resolution.config.models
    return {"scope": params.scope,
            "target_project": params.target_project,
            "config_revision": _config_revision(resolution.config),
            "roles": _settings_roles(models, resolution),
            "archive_destination": (str(resolution.config.archive_destination)
                                    if resolution.config.archive_destination else None),
            "approval_required": bool(state and state.approved_hashes)}


def _settings_repo(entry, params) -> Path:
    """Repository layer for a settings write, including run-less global edits.

    Global settings are a supported zero-run entry point: there is no feature
    registry entry and no target project, so the current working directory is
    the only honest repository context. Repository-scoped edits still require
    their explicit target project.
    """
    if getattr(params, "target_project", None):
        return Path(params.target_project)
    if entry:
        return Path(entry["repo"])
    return Path.cwd()


def _validate_archive_destination(value: str) -> None:
    path = Path(value)
    if path.exists():
        if not path.is_dir():
            raise GatewayFault("validation", "invalid_request",
                               f"Archive destination is not a directory: {path}")
        if not os.access(path, os.W_OK):
            raise GatewayFault("validation", "invalid_request",
                               f"Archive destination is not writable: {path}")
        return
    parent = path.parent
    if not parent.is_dir():
        raise GatewayFault("validation", "invalid_request",
                           f"Archive destination parent is not a directory: {parent}")
    if not os.access(parent, os.W_OK):
        raise GatewayFault("validation", "invalid_request",
                           f"Archive destination parent is not writable: {parent}")


def _write_setting_file(path: Path, scope: str, role: str, adapter, model, reasoning) -> None:
    import tomlkit

    from orch.config import Config, validate_repository_layer

    if path.exists():
        doc = tomlkit.parse(path.read_text(encoding="utf-8"))
    else:
        doc = tomlkit.document()
    models = doc.setdefault("models", tomlkit.table())
    table = models.setdefault(role, tomlkit.table())
    if model is not None:
        table["model"] = model
    if adapter is not None:
        table["adapter"] = adapter
    if reasoning is None:
        if "reasoning" in table:
            del table["reasoning"]
    else:
        table["reasoning"] = reasoning
    text = tomlkit.dumps(doc)
    import tomllib
    parsed = tomllib.loads(text)
    if scope == "repo":
        validate_repository_layer(parsed, path)
    else:
        Config.model_validate(parsed)
    atomic_write(path, text)


def _gateway_settings_set(store, entry, feature, state, resolution, params):
    if params.scope == "feature":
        source = Path(entry["plan"]) / "feature.md"
        current, body = read_markdown(source, FeatureSpec)
        models = current.models.model_copy(deep=True)
        spec = models.resolve(params.role)
        updated = spec.model_copy(update={
            "model": params.model or spec.model,
            "adapter": params.adapter if params.adapter is not None else spec.adapter,
            "reasoning": params.reasoning if params.reasoning is not None else spec.reasoning,
        })
        if params.role == "replacement":
            models.replacement = models.replacement.model_copy(
                update={"reasoning": params.reasoning, "adapter": params.adapter})
        else:
            setattr(models, params.role, updated)
        current.models = models
        write_markdown(source, current, body)
        state.approved_hashes = {}
        store.save(state)
        store.event(state.run_id, "settings_changed", scope="feature", role=params.role)
        new_resolution = resolve_config(Path(entry["repo"]))
        feature = effective_feature(current, new_resolution.config, source)
        return _gateway_settings(store, entry, feature, store.load(state.run_id),
                                 new_resolution, params)
    from orch.config import global_config_path
    repo = _settings_repo(entry, params)
    path = global_config_path() if params.scope == "global" else repo / ".orch.toml"
    _write_setting_file(path, params.scope, params.role, params.adapter,
                        params.model, params.reasoning)
    new_resolution = resolve_config(repo)
    if state is not None:
        store.event(state.run_id, "settings_changed", scope=params.scope, role=params.role)
    return _gateway_settings(store, entry, feature, state, new_resolution, params)


def _gateway_archive_set(store, entry, feature, state, resolution, params):
    from orch.config import Config, global_config_path

    repo = _settings_repo(entry, params)
    _validate_archive_destination(params.archive_destination)
    path = (global_config_path() if params.scope == "global"
            else repo / ".orch.toml")
    import tomlkit
    doc = tomlkit.parse(path.read_text(encoding="utf-8")) if path.exists() else tomlkit.document()
    doc["archive_destination"] = params.archive_destination
    import tomllib
    Config.model_validate(tomllib.loads(tomlkit.dumps(doc)))
    atomic_write(path, tomlkit.dumps(doc))
    new_resolution = resolve_config(repo)
    if state is not None:
        store.event(state.run_id, "settings_changed", scope=params.scope,
                    archive_destination=params.archive_destination)
    return _gateway_settings(store, entry, feature, state, new_resolution, params)


# One bounded document observation. Durable evidence is never streamed without
# a limit, and the hash always comes from the exact bytes that were read.
_MAX_DOCUMENT_BYTES = 5 * 1024 * 1024


def _document_bytes(path: Path) -> bytes:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise GatewayFault("validation", "invalid_request",
                           f"Missing document: {path}") from exc
    if size > _MAX_DOCUMENT_BYTES:
        raise GatewayFault("validation", "invalid_request",
                           f"Document exceeds the {_MAX_DOCUMENT_BYTES} byte read limit")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise GatewayFault("validation", "invalid_request",
                           f"Cannot read document: {path}") from exc


def _decoded_document(raw: bytes, path: Path) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GatewayFault("validation", "invalid_request",
                           f"Document is not valid UTF-8: {path}") from exc


def _canonical_plan(entry) -> Path:
    """The registered canonical plan file, never a caller-chosen location.

    Plan kind is an authority-bearing input: the registry entry names the run's
    own plan folder, and only ``plan.md`` inside it is resolvable. Symlinks are
    resolved so a later save cannot leave the registered file.
    """
    try:
        root = Path(entry["plan"]).resolve()
        path = (root / "plan.md").resolve()
    except (OSError, RuntimeError) as exc:
        raise GatewayFault("validation", "invalid_request",
                           "The registered plan folder is unavailable") from exc
    if not path.is_relative_to(root):
        raise GatewayFault("validation", "invalid_request",
                           "The canonical plan reference escapes its registered folder")
    return path


def _typed_file(entry, params) -> Path:
    if params.kind == "plan":
        return _canonical_plan(entry)
    path = Path(params.path).resolve()
    plan = Path(entry["plan"]).resolve()
    project = Path(entry["repo"]).resolve()
    if not path.is_relative_to(plan) and not path.is_relative_to(project):
        raise GatewayFault("validation", "invalid_request",
                           "Typed Markdown targets must live in the project or plan folder")
    if path.suffix.lower() != ".md":
        raise GatewayFault("validation", "invalid_request", "Only Markdown documents are supported")
    if params.kind == "qa" and not path.name.endswith("qa.md"):
        raise GatewayFault("validation", "invalid_request", "QA kind requires a qa Markdown record")
    return path


def _gateway_files_read(entry, params):
    import hashlib as _hashlib

    path = _typed_file(entry, params)
    raw = _document_bytes(path)
    text = _decoded_document(raw, path)
    document = {"path": str(path), "sha256": _hashlib.sha256(raw).hexdigest()}
    return {"document": document, "text": text, "editable": True}


def _gateway_node_output_read(store, entry, state, params):
    """Read one recorded node output; never a caller-chosen run file.

    The node is resolved from this run's authoritative evidence graph and the
    requested reference must be the exact recorded output of that node's own
    attempt. The resolved target must stay inside an authorised evidence root,
    so a recorded symlink cannot escape into arbitrary files.
    """
    import hashlib as _hashlib

    from orch.reporting import attempt_output_paths, gateway_nodes

    events = store.events(state.run_id)
    node = next((item for item in gateway_nodes(state, events)
                 if item.id == params.node_id), None)
    if node is None:
        raise GatewayFault("validation", "invalid_request",
                           f"Unknown node: {params.node_id}")
    attempt_id = node.attempt_id
    if not isinstance(attempt_id, str) or not attempt_id:
        raise GatewayFault("validation", "invalid_request",
                           "This node has no recorded attempt output")
    try:
        requested = Path(params.document.path).resolve()
    except (OSError, RuntimeError) as exc:
        raise GatewayFault("validation", "invalid_request",
                           "The document reference is not resolvable") from exc
    recorded = attempt_output_paths(state, events, attempt_id)
    if not any(requested == path for path in recorded):
        raise GatewayFault(
            "validation", "invalid_request",
            "The reference is not a recorded output of this run and node")
    roots = [store.run_dir(state.run_id), Path(entry["plan"])]
    allowed = False
    for root in roots:
        try:
            resolved_root = root.resolve()
        except (OSError, RuntimeError):
            continue
        if requested.is_relative_to(resolved_root):
            allowed = True
            break
    if not allowed:
        raise GatewayFault(
            "validation", "invalid_request",
            "The reference escapes the run's authorised evidence roots")
    if requested.suffix.lower() != ".md":
        raise GatewayFault("validation", "invalid_request",
                           "Only recorded Markdown output is supported")
    raw = _document_bytes(requested)
    digest = _hashlib.sha256(raw).hexdigest()
    if digest != params.document.sha256:
        raise GatewayFault("conflict", "stale_document",
                           "The recorded output changed after this reference was observed")
    text = _decoded_document(raw, requested)
    return {"document": {"path": str(requested), "sha256": digest},
            "text": text, "editable": False}


def _gateway_files_save(store, entry, feature, state, params):
    import hashlib as _hashlib

    from orch.contracts import parse_qa_document, read_qa_document, write_qa_document

    if params.kind == "testing_feedback":
        raise GatewayFault(
            "validation", "invalid_request",
            "testing feedback is saved through feedback.save; typed files.save cannot bypass versioning")
    path = _typed_file(entry, params)
    if not path.is_file():
        raise GatewayFault("validation", "invalid_request", f"Missing document: {path}")
    current = _hashlib.sha256(path.read_bytes()).hexdigest()
    if current != params.expected_document_sha256:
        raise GatewayFault("conflict", "stale_document", "The document changed")
    answer_updates = []
    if params.kind == "qa":
        parsed = parse_qa_document(params.text)
        existing = read_qa_document(path)
        known = {(item.question_id, item.answer_version) for item in existing.entries}
        if params.text != path.read_text(encoding="utf-8"):
            write_qa_document(path, parsed)
        for item in parsed.entries:
            if (item.question_id, item.answer_version) in known:
                continue
            saved = store.save_answer(
                state.run_id, item.question_id, item.raw_response,
                expected_revision=store.answer_revision(state.run_id),
                delivery_id=item.delivery_id, source=item.source,
                question_text=item.question_text, question_order=item.question_order,
                prior_answer_version=item.prior_version)
            _save_answer_to_qa(store, entry, saved)
            answer_updates.append(_gateway_answer(store, entry, saved))
    else:
        atomic_write(path, params.text)
    state = store.load(state.run_id)
    approval_required = False
    if params.kind in {"plan", "requirement"}:
        from orch.workflow import approval_hashes
        manifest, _ = read_markdown(Path(entry["plan"]) / "manifest.md", Manifest)
        try:
            approval_required = approval_hashes(Path(entry["plan"]), manifest, feature) != state.approved_hashes
        except (ContractError, OSError):
            approval_required = True
        if state.approved_hashes and approval_required:
            state.error = "Approved inputs changed; run orch approve before continuing"
            store.save(state)
            store.event(state.run_id, "approval_invalidated")
    planning_ready = False
    try:
        from orch.contracts import validate_plan_package
        validate_plan_package(Path(entry["plan"]), require_ready=False)
        discussion, _ = read_markdown(Path(entry["plan"]) / "discussion.md", Discussion)
        planning_ready = bool(discussion.ready and not discussion.blocking_questions)
    except (ContractError, OSError):
        planning_ready = False
    store.event(state.run_id, "document_saved", document_kind=params.kind, path=str(path))
    return {"document": _gateway_ref(path), "planning_ready": planning_ready,
            "approval_required": approval_required, "answer_updates": answer_updates}


def _load_record(store, run_id, name):
    path = store.run_dir(run_id) / f"{name}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _gateway_integration_verify(store, entry, feature, state, params):
    from orch.contracts import DeliveryAcceptance
    from orch.git_ops import verify_delivery

    raw = _load_record(store, state.run_id, "delivery-acceptance")
    if raw is None:
        raise GatewayFault("validation", "invalid_request", "Delivery has not been accepted")
    acceptance = DeliveryAcceptance.model_validate(raw)
    if params.acceptance_id != acceptance.acceptance_id:
        raise GatewayFault("conflict", "stale_revision", "The acceptance identity is stale")
    evidence = verify_delivery(Path(entry["repo"]), acceptance, params.target_ref)
    path = store.save_record(state.run_id, "integration-evidence", evidence)
    store.event(state.run_id, "integration_verified", evidence=evidence.evidence_id,
                proof=evidence.proof_kind)
    _write_closure(store, state.run_id, verification_id=evidence.evidence_id,
                   verification_path=str(path), target_commit=evidence.target_commit,
                   proof_kind=evidence.proof_kind)
    return {"id": evidence.evidence_id, "acceptance_id": evidence.acceptance_id,
            "candidate_commit": evidence.candidate_commit,
            "target_ref": evidence.target_ref, "target_commit": evidence.target_commit,
            "proof": evidence.proof_kind, "reasons": evidence.reasons,
            "evidence": _gateway_ref(path)}


def _parse_review(report: Path) -> tuple[list[str], list[str], list[str]]:
    achieved, missing, deviations = [], [], []
    section = None
    for line in report.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            title = line[3:].strip().lower()
            section = ("achieved" if "achieved" in title else
                       "missing" if "missing" in title else
                       "deviations" if "deviation" in title else None)
        elif section and line.strip().startswith(("-", "*")):
            value = line.strip().lstrip("-* ").strip()
            if value:
                {"achieved": achieved, "missing": missing,
                 "deviations": deviations}[section].append(value)
    return achieved, missing, deviations


def _gateway_integration_review(store, entry, feature, state, params):
    from orch.contracts import ImpactReview, OperationReceipt

    evidence_raw = _load_record(store, state.run_id, "integration-evidence")
    if evidence_raw is None:
        raise GatewayFault("validation", "invalid_request", "No integration evidence exists")
    if params.verification_id != evidence_raw.get("evidence_id"):
        raise GatewayFault("conflict", "stale_revision", "The verification identity is stale")
    review_id = f"review-{params.verification_id}"
    output = store.run_dir(state.run_id) / "impact-review.md"
    instruction = store.run_dir(state.run_id) / "impact-review-instruction.md"
    acceptance_raw = _load_record(store, state.run_id, "delivery-acceptance") or {}
    atomic_write(instruction, (
        "# Final impact review\n\n"
        "Evidence-only review: compare the frozen accepted delivery and the verified "
        "target against the approved requirement. Do not repair, revert, commit or "
        "change workflow state. Report achieved outcomes, missing outcomes and "
        "deviations with file evidence.\n\n"
        f"Accepted candidate: {acceptance_raw.get('candidate_commit')}\n"
        f"Verified target: {evidence_raw.get('target_ref')} "
        f"at {evidence_raw.get('target_commit')}\n"
        f"Integration proof: {evidence_raw.get('proof_kind')}\n"
        f"Evidence: {json.dumps(evidence_raw.get('reasons'), ensure_ascii=False)}\n"))
    plan = Path(state.workspace["feature_path"]) / ".plans" / state.slug
    review_engine = engine(store, entry, feature, state)
    try:
        asyncio.run(review_engine.dispatch(
            "final_impact", "final-impact", instruction, output,
            Path(entry["repo"]),
            inputs=[plan / "requirement.md", plan / "plan.md"]))
    except Exception as exc:
        review = ImpactReview(review_id=review_id, evidence_id=params.verification_id,
                              attempt_id="final-impact", status="failed")
        store.save_record(state.run_id, "impact-review", review)
        raise GatewayFault("infrastructure", "capability_unavailable",
                           f"Impact review dispatch failed: {exc}") from exc
    achieved, missing, deviations = _parse_review(output)
    review = ImpactReview(review_id=review_id, evidence_id=params.verification_id,
                          attempt_id="final-impact", status="complete",
                          report_ref=str(output), achieved=achieved, missing=missing,
                          deviations=deviations)
    store.save_record(state.run_id, "impact-review", review)
    store.event(state.run_id, "impact_review_completed", review=review_id)
    _write_closure(store, state.run_id, review_id=review_id, review_path=str(output))
    receipt = OperationReceipt(id=f"impact-{params.verification_id}",
                               state="complete", original_response={"ok": True})
    return {"review": {"id": review.review_id, "verification_id": review.evidence_id,
                       "state": review.status, "report": _gateway_ref(output),
                       "achieved": achieved, "missing": missing,
                       "deviations": deviations},
            "receipt": receipt.model_dump(mode="json")}


def _gateway_integration_decide(store, entry, state, params):
    from orch.contracts import DeliveryAcceptance, IntegrationEvidence
    from orch.git_ops import build_final_decision

    acceptance = DeliveryAcceptance.model_validate(
        _load_record(store, state.run_id, "delivery-acceptance"))
    evidence = IntegrationEvidence.model_validate(
        _load_record(store, state.run_id, "integration-evidence"))
    if params.verification_id != evidence.evidence_id:
        raise GatewayFault("conflict", "stale_revision", "The verification identity is stale")
    review = _load_record(store, state.run_id, "impact-review") or {}
    if params.review_id != review.get("review_id"):
        raise GatewayFault("conflict", "stale_revision", "The review identity is stale")
    decision = build_final_decision(
        f"decision-{evidence.evidence_id}", params.operator, acceptance, evidence,
        params.review_id, action=params.action, rationale=params.reason,
        overrides_integration_proof=params.overrides_integration_proof,
        deviations=review.get("deviations") or [])
    path = store.save_record(state.run_id, "final-decision", decision)
    store.event(state.run_id, "final_decision", action=decision.action,
                decision=decision.decision_id)
    _write_closure(store, state.run_id, decision_id=decision.decision_id,
                   decision_path=str(path), decision_action=decision.action)
    return {"decision": _gateway_ref(path), "target_commit": decision.target_commit,
            "status": _gateway_status_of(store, store.load(state.run_id),
                                         _feature_of(entry))}


def _feature_of(entry):
    source = Path(entry["plan"]) / "feature.md"
    feature, _ = read_markdown(source, FeatureSpec)
    resolution = resolve_config(Path(entry["repo"]))
    return effective_feature(feature, resolution.config, source)


def _gateway_archive_create(store, entry, state, params):
    from orch.archival import ArchiveError, create_archive
    from orch.contracts import DeliveryAcceptance, FinalDecision, IntegrationEvidence
    from orch.git_ops import decision_is_bound

    acceptance = DeliveryAcceptance.model_validate(
        _load_record(store, state.run_id, "delivery-acceptance"))
    evidence = IntegrationEvidence.model_validate(
        _load_record(store, state.run_id, "integration-evidence"))
    decision = FinalDecision.model_validate(
        _load_record(store, state.run_id, "final-decision"))
    if params.acceptance_id != acceptance.acceptance_id:
        raise GatewayFault("conflict", "stale_revision", "The acceptance identity is stale")
    if params.final_decision_id != decision.decision_id:
        raise GatewayFault("conflict", "stale_revision", "The final decision identity is stale")
    if decision.action == "revert_requested":
        raise GatewayFault("conflict", "stale_revision",
                           "A revert decision cannot authorize archival closure")
    repo = Path(entry["repo"])
    from orch.git_ops import git
    current_target = git(repo, "rev-parse", "--verify",
                         f"{evidence.target_ref}^{{commit}}").strip()
    if not decision_is_bound(acceptance, evidence, decision, current_target):
        raise GatewayFault("conflict", "stale_revision",
                           "The target moved or the decision no longer binds the evidence")
    plan = Path(entry["plan"])
    run_dir = store.run_dir(state.run_id)
    inputs = [("plan", plan), ("run", run_dir),
              ("acceptance", run_dir / "delivery-acceptance.json"),
              ("verification", run_dir / "integration-evidence.json"),
              ("decision", run_dir / "final-decision.json")]
    destination = Path(params.destination)
    if not destination.is_absolute():
        raise GatewayFault("validation", "invalid_request", "Archive destination must be absolute")
    try:
        receipt = create_archive(
            state.run_id, destination, inputs, run_dir=run_dir,
            accepted_commit=acceptance.candidate_commit,
            target_commit=evidence.target_commit,
            retained_commits=[acceptance.candidate_commit],
            forbidden_roots=[Path(entry["repo"]), plan],
            repo=repo)
    except ArchiveError as exc:
        raise GatewayFault("infrastructure", "capability_unavailable", str(exc)) from exc
    path = store.save_record(state.run_id, "archive-receipt", receipt)
    store.event(state.run_id, "archive_verified", archive=receipt.archive_id,
                state=receipt.state)
    if receipt.state != "verified":
        _write_closure(store, state.run_id, archive_id=receipt.archive_id,
                       archive_state=receipt.state, archive_path=receipt.path)
        raise GatewayFault("infrastructure", "capability_unavailable",
                           "Archive verification did not complete")
    _write_closure(store, state.run_id, archive_id=receipt.archive_id,
                   archive_state=receipt.state, archive_path=receipt.path,
                   archive_receipt_path=str(path), retained_resources=receipt.retained_resources)
    inventory = run_dir / "archive-inventory.json"
    return {"id": receipt.archive_id, "state": receipt.state, "path": receipt.path,
            "inventory": _gateway_ref(inventory) if inventory.is_file() else None,
            "receipt": _gateway_ref(path),
            "retained_resources": receipt.retained_resources}


def _gateway_cleanup_preview(store, entry, state, params):
    from orch.contracts import ArchiveReceipt, FinalDecision, IntegrationEvidence
    from orch.git_ops import GitWorkspace

    evidence = IntegrationEvidence.model_validate(
        _load_record(store, state.run_id, "integration-evidence"))
    decision = FinalDecision.model_validate(
        _load_record(store, state.run_id, "final-decision"))
    archive = ArchiveReceipt.model_validate(
        _load_record(store, state.run_id, "archive-receipt"))
    if params.verification_id != evidence.evidence_id:
        raise GatewayFault("conflict", "stale_revision", "The verification identity is stale")
    if params.final_decision_id != decision.decision_id:
        raise GatewayFault("conflict", "stale_revision", "The final decision identity is stale")
    if params.archive_id != archive.archive_id:
        raise GatewayFault("conflict", "stale_revision", "The archive identity is stale")
    workspace = GitWorkspace(Path(entry["repo"]), store.run_dir(state.run_id))
    preview = workspace.preview_cleanup(
        evidence, decision, archive.state, archive.verification_complete,
        archive_id=archive.archive_id)
    store.save_record(state.run_id, "cleanup-preview", {
        "token": preview.token, "verification_id": preview.verification_id,
        "final_decision_id": preview.final_decision_id, "archive_id": preview.archive_id,
        "resources": [item.model_dump(mode="json") for item in preview.resources],
        "blocked_reasons": preview.blocked_reasons,
        "include_feature": preview.include_feature,
    })
    return {"token": preview.token, "verification_id": preview.verification_id,
            "final_decision_id": preview.final_decision_id, "archive_id": preview.archive_id,
            "resources": [item.model_dump(mode="json") for item in preview.resources],
            "blocked_reasons": preview.blocked_reasons, "expires_on_change": True}


def _gateway_cleanup_confirm(store, entry, feature, state, params):
    from orch.contracts import ArchiveReceipt, FinalDecision, IntegrationEvidence
    from orch.git_ops import CleanupPreview, CleanupResource, GitWorkspace

    saved = _load_record(store, state.run_id, "cleanup-preview")
    if not saved:
        raise GatewayFault("validation", "invalid_request", "No cleanup preview exists")
    if params.preview_token != saved.get("token"):
        raise GatewayFault("conflict", "stale_revision", "The preview token is stale")
    evidence = IntegrationEvidence.model_validate(
        _load_record(store, state.run_id, "integration-evidence"))
    decision = FinalDecision.model_validate(
        _load_record(store, state.run_id, "final-decision"))
    archive = ArchiveReceipt.model_validate(
        _load_record(store, state.run_id, "archive-receipt"))
    preview = CleanupPreview(
        token=saved["token"], acceptance_id=evidence.acceptance_id,
        verification_id=saved["verification_id"],
        final_decision_id=saved["final_decision_id"], archive_id=saved["archive_id"],
        resources=[CleanupResource.model_validate(item) for item in saved["resources"]],
        ref_hashes={item.ref: item.head for item in
                    (CleanupResource.model_validate(value) for value in saved["resources"])
                    if item.ref},
        blocked_reasons=list(saved.get("blocked_reasons") or []),
        include_feature=bool(saved.get("include_feature")))
    workspace = GitWorkspace(Path(entry["repo"]), store.run_dir(state.run_id))
    authorization = workspace.authorize_cleanup(
        preview, params.operator, archive_id=archive.archive_id)
    store.save_record(state.run_id, "cleanup-authorization", authorization)
    store.event(state.run_id, "cleanup_authorized", authorization=authorization.authorization_id,
                operator=params.operator)
    try:
        result = workspace.execute_cleanup(authorization, evidence, decision, archive)
    except Exception as exc:
        _write_closure(store, state.run_id, finally_finished=False,
                       cleanup_error=str(exc))
        raise GatewayFault("infrastructure", "capability_unavailable",
                           f"Cleanup failed: {exc}") from exc
    finished = workspace.cleanup_is_finished(authorization)
    receipt_path = store.run_dir(state.run_id) / "cleanup-receipt.md"
    atomic_write(receipt_path, (
        "# Cleanup receipt\n\n"
        f"Authorization: {authorization.authorization_id}\n\n"
        f"Operator: {params.operator}\n\nReason: {params.reason}\n\n"
        f"Removed: {', '.join(result.get('removed', [])) or 'none'}\n\n"
        f"Retained: {', '.join(result.get('retained', [])) or 'none'}\n"))
    _write_closure(store, state.run_id, finally_finished=finished,
                   cleanup_authorization=authorization.authorization_id,
                   cleanup_receipt=str(receipt_path),
                   removed_resources=result.get("removed", []),
                   retained_resources=result.get("retained", []))
    state = store.load(state.run_id)
    return {"status": _gateway_status_of(store, state, feature),
            "removed_resources": result.get("removed", []),
            "retained_resources": result.get("retained", []),
            "receipt": _gateway_ref(receipt_path)}


def _authority_for_success(store: StateStore, request, observed_state, reported):
    """Return the run authority a successful run-scoped response must carry.

    Mutations report the revision persisted after their effect, so a dependent
    action can use it instead of the pre-effect token. Reads report the revision
    of the same coherent observation that built their result; they never reload a
    newer revision and pair it with an older document, gate or version snapshot.
    """

    from orch.contracts import RUN_AUTHORITY_OPERATIONS

    if request.operation not in RUN_AUTHORITY_OPERATIONS:
        return reported
    if request.operation in {"status.get", "feedback.get"}:
        if observed_state is None:
            return None
        return _run_revision_text(observed_state)
    return _run_revision_text(store.load(request.run_id))


def _gateway_request(store: StateStore, request) -> dict:
    from orch.contracts import GatewayResponse

    receipts = _load_gateway_receipts(store, request.run_id)
    request_hash = _gateway_request_hash(request)
    retained = receipts.get(request.request_id)
    if retained:
        if retained.get("request_hash") != request_hash:
            fault = GatewayFault("conflict", "idempotency_conflict",
                                 "This request identity was used for different content")
            return _gateway_error_response(request, fault)
        if retained.get("response"):
            response = dict(retained["response"])
            response["replayed"] = True
            return response
        fault = GatewayFault("interrupted", "operation_interrupted",
                             "This request has an unresolved in-flight receipt")
        return _gateway_error_response(request, fault)
    if _mutating(request.operation):
        receipts[request.request_id] = {"request_hash": request_hash, "state": "pending"}
        _save_gateway_receipts(store, request.run_id, receipts)
    try:
        entry = feature = state = resolution = None
        if request.run_id:
            entry, feature, state, resolution = _load_runtime(store, request.run_id)
        if request.operation == "development.list" or request.operation == "development.create":
            current = _registry_revision(store)
        elif request.operation == "models.catalog" or request.operation == "files.pick":
            current = None
        elif request.operation.startswith("settings."):
            if resolution is None:
                repo = Path(request.params.get("target_project")) if request.params.get("target_project") else Path.cwd()
                resolution = resolve_config(repo)
            current = _config_revision(resolution.config)
        else:
            current = _run_revision_text(state)
        if current is not None:
            _require_revision(request, current)
        result, new_revision = _dispatch_operation(
            store, request, entry, feature, state, resolution)
        new_revision = _authority_for_success(store, request, state, new_revision)
        response = GatewayResponse(
            request_id=request.request_id, operation=request.operation,
            run_id=request.run_id, revision=new_revision, replayed=False,
            result=result, error=None).model_dump(mode="json")
    except GatewayFault as fault:
        response = _gateway_error_response(request, fault)
    except BaseException as exc:  # noqa: BLE001 - typed error for every failure
        response = _gateway_error_response(request, _fault_from_error(exc))
    if _mutating(request.operation):
        receipts = _load_gateway_receipts(store, request.run_id)
        receipts[request.request_id] = {
            "request_hash": request_hash, "state": "complete", "response": response}
        _save_gateway_receipts(store, request.run_id, receipts)
    return response


def _gateway_error_response(request, fault: GatewayFault) -> dict:
    from orch.contracts import GatewayResponse

    return GatewayResponse(
        request_id=request.request_id, operation=request.operation,
        run_id=request.run_id, revision=None, replayed=False, result=None,
        error={"category": fault.category, "code": fault.code, "message": fault.message,
               "retryable": fault.retryable, "details": fault.details}).model_dump(
                   mode="json")


def _gateway_exit_code(response: dict) -> int:
    from orch.contracts import GATEWAY_EXIT_STATUS

    error = response.get("error")
    return 0 if error is None else GATEWAY_EXIT_STATUS.get(error["category"], 5)


def gateway_main(store: StateStore, mode: str, input_name: str) -> int:
    from orch.contracts import ContractError, parse_gateway_request

    try:
        text = sys.stdin.read() if input_name == "-" else Path(input_name).read_text(
            encoding="utf-8")
    except OSError as exc:
        print(f"orch gateway: {exc}", file=sys.stderr)
        return 5
    if len(text.encode("utf-8")) > 1024 * 1024:
        print("orch gateway: request exceeds 1 MiB", file=sys.stderr)
        return 2
    try:
        request = parse_gateway_request(text)
    except ContractError as exc:
        message = str(exc)
        code = "unsupported_version" if "version" in message.lower() else "invalid_request"
        print(json.dumps({
            "version": 1, "request_id": "00000000-0000-0000-0000-000000000000",
            "operation": "invalid", "run_id": None, "revision": None,
            "replayed": False, "result": None,
            "error": {"category": "validation", "code": code, "message": message,
                      "retryable": False, "details": {}}}, ensure_ascii=False))
        return 2
    if mode == "events":
        return _gateway_events(store, request)
    response = _gateway_request(store, request)
    print(json.dumps(response, ensure_ascii=False))
    return _gateway_exit_code(response)


def _gateway_events(store: StateStore, request) -> int:
    from orch.contracts import EventsSubscribeParams, GatewayEvent

    params = EventsSubscribeParams.model_validate(request.params)
    stream_id = uuid.uuid4().hex

    def emit(kind, *, cursor=None, revision=None, payload=None):
        frame = GatewayEvent(
            request_id=request.request_id, stream_id=stream_id, kind=kind,
            cursor=cursor, revision=revision, at=timestamp(),
            payload=payload or {}).model_dump(mode="json")
        print(json.dumps(frame, ensure_ascii=False), flush=True)
        return frame

    if params.source == "journal":
        emit("open", payload={"source": "journal"})
        events = store.events(request.run_id)
        after = None
        if params.after and params.after.startswith("journal:"):
            try:
                after = int(params.after.split(":", 1)[1])
            except ValueError:
                after = None
        if after is not None and events and after > events[-1]["id"]:
            emit("gap", payload={"code": "cursor_gap",
                                 "reason": "cursor is ahead of retained history",
                                 "history_available": True})
        selected = [event for event in events
                    if after is None or event["id"] > after]
        for event in selected:
            emit("event", cursor=f"journal:{event['id']}", payload={
                "type": event.get("kind"), "attempt_id": event.get("attempt"), "data": event})
        emit("end", payload={"reason": "completed"})
        return 0
    conversation_id = params.conversation_id
    from orch.conversations import BrokerClient
    client = BrokerClient(store.data_dir)
    emit("open", payload={"source": "conversation"})
    after_sequence = 0
    if params.after and params.after.startswith("conversation:"):
        parts = params.after.split(":")
        if len(parts) >= 4:
            try:
                after_sequence = int(parts[-1])
            except ValueError:
                after_sequence = 0
    try:
        events = client.events_since(conversation_id, after_sequence)
    except Exception:  # noqa: BLE001 - a lost broker is reported, never invented
        emit("gap", payload={"code": "cursor_gap", "reason": "broker unavailable",
                             "history_available": False})
        emit("end", payload={"reason": "completed"})
        return 0
    for item in events:
        value = item.as_dict() if hasattr(item, "as_dict") else vars(item)
        sequence = value.get("sequence", 0)
        emit("event", cursor=f"conversation:{conversation_id}:0:{sequence}",
             payload={"type": "assistant_text" if value.get("kind") == "assistant_text"
                      else value.get("kind", "activity"),
                      "attempt_id": None, "data": value})
    emit("end", payload={"reason": "completed"})
    return 0


def _run_audit_command(store, entry, args):
    from orch.accounting_audit import (
        compute_audit,
        investigation_inputs,
        load_audit,
        record_human_decision,
        record_investigation,
    )

    entry, feature, state, resolution = context(store, entry["slug"], global_models=False)
    candidate = (state.candidate or {}).get("sha") or "0" * 40
    if args.audit_command == "show":
        audit = load_audit(store, state.run_id)
        if audit is None:
            audit, report = compute_audit(store, state, candidate_commit=candidate)
        else:
            report = store.run_dir(state.run_id) / "audit.md"
        print(report.read_text(encoding="utf-8"))
        return 0
    if args.audit_command == "decide":
        audit = load_audit(store, state.run_id)
        if audit is None:
            audit, _ = compute_audit(store, state, candidate_commit=candidate)
        record_human_decision(store, state, audit, action=args.action,
                              reason=args.reason, operator=args.operator)
        store.event(state.run_id, "audit_decided", audit=audit.audit_id,
                    action=args.action, operator=args.operator)
        print(f"Recorded audit decision: {args.action}")
        return 0
    if args.audit_command == "investigate":
        from orch.accounting_audit import investigation_state

        audit = load_audit(store, state.run_id)
        if audit is None:
            audit, _ = compute_audit(store, state, candidate_commit=candidate)
        status, current = investigation_state(store, store.load(state.run_id), audit)
        if status == "complete":
            print(f"Investigation replayed: {current.output_ref}")
            return 0
        if status == "pending":
            raise ContractError(
                "An investigation is already recorded for this evidence binding and "
                "has no terminal completion; evidence must change before another is requested")
        packet = investigation_inputs(store, state, audit)
        output = store.run_dir(state.run_id) / "investigation.md"
        instruction = store.run_dir(state.run_id) / "investigation-instruction.md"
        atomic_write(instruction, (
            "# Bounded accounting investigation\n\n"
            "Read the supplied evidence packet and write an investigation report. "
            "Never edit implementation, plans, counters, state or journal; never "
            "dispatch workers, waive checks or grant approval.\n\n"
            f"Evidence packet: {packet}\n\n"
            f"Write the report to: {output}\n"))
        store.event(state.run_id, "audit_investigation_intent", audit=audit.audit_id,
                    evidence_digest=audit.evidence_digest)
        review_engine = engine(store, entry, feature, state, resolution)
        try:
            asyncio.run(review_engine.dispatch(
                "investigator", "investigator", instruction, output,
                Path(entry["repo"]), inputs=[packet]))
        except Exception as exc:
            attempt_id = (store.load(state.run_id).workers.get("investigator", {})
                          .get("attempt_id") or "investigator")
            record_investigation(
                store, store.load(state.run_id), audit, attempt_id=attempt_id,
                output=output, status="failed")
            store.event(state.run_id, "audit_investigation_failed", audit=audit.audit_id,
                        reason=str(exc))
            raise ContractError(f"Investigation dispatch failed: {exc}") from exc
        attempt_id = (store.load(state.run_id).workers.get("investigator", {})
                      .get("attempt_id") or "investigator")
        record = record_investigation(
            store, store.load(state.run_id), audit, attempt_id=attempt_id, output=output)
        store.event(state.run_id, "audit_investigated", audit=audit.audit_id,
                    status=record.status, output=record.output_ref)
        print(f"Investigation {record.status}: {record.output_ref}")
        return 0
    raise ContractError(f"Unsupported audit command: {args.audit_command}")


def run_command(args):
    global_models = bool(getattr(args, "global_models", False))
    if args.command == "models":
        from orch.models import run_models
        if global_models and getattr(args, "models_command", None) == "set":
            raise ContractError("--global-models cannot be combined with models set")
        return run_models(args)
    if args.command == "gateway":
        config = resolve_config(Path.cwd(), global_models=global_models).config
        store = StateStore(args.data_dir or config.data_dir)
        return gateway_main(store, args.gateway_command, args.input)
    if global_models and args.command not in PREFERENCE_COMMANDS:
        raise ContractError(
            f"--global-models does not apply to the {args.command} command")
    if args.command == "validate":
        if args.kind == "package":
            from orch.contracts import validate_plan_package
            validate_plan_package(args.file, require_ready=not args.draft)
            print(f"Valid package{'' if args.draft else ' (ready)'}: {args.file}")
            return 0
        schema = {"feature": FeatureSpec, "manifest": Manifest, "discussion": Discussion,
                  "handover": Handover, "verdict": Verdict}[args.kind]
        read_markdown(args.file, schema)
        print(f"Valid {args.kind}: {args.file}")
        return 0
    config = resolve_config(Path.cwd(), global_models=global_models).config
    store = StateStore(args.data_dir or config.data_dir)
    if args.command == "new":
        with store.lock(f"feature-{args.slug}"):
            new_feature(store, args)
        return 0
    if args.command == "status":
        entries = [locate(store, args.slug)] if args.slug else registry(store)
        if args.json:
            from orch.accounting_audit import load_audit
            from orch.reporting import gateway_status
            blocks = []
            for entry in entries:
                if entry.get("status") == "creating":
                    continue
                state = store.load(entry["run_id"])
                feature, _ = read_markdown(Path(entry["plan"]) / "feature.md", FeatureSpec)
                try:
                    audit = load_audit(store, entry["run_id"])
                except ContractError:
                    audit = None
                blocks.append(gateway_status(
                    state, events=store.events(entry["run_id"]), feature=feature,
                    closure=_closure(store, entry["run_id"]), audit=audit,
                    plan=Path(entry["plan"]),
                    run_dir=store.run_dir(entry["run_id"])).model_dump(mode="json"))
            print(json.dumps(blocks[0] if args.slug and blocks else blocks,
                             ensure_ascii=False, indent=2))
            return 0
        width = console_width()
        blocks = []
        for entry in entries:
            if entry.get("status") == "creating":
                blocks.append(
                    f"{entry['slug']}: creation interrupted; repeat orch new with the "
                    "original options")
                continue
            state = store.load(entry["run_id"])
            blocks.append(render_status(
                state, plan_path=Path(entry["plan"]),
                run_path=store.run_dir(entry["run_id"]), width=width,
                detail=bool(args.slug)))
        if blocks:
            print("\n\n".join(blocks))
        return 0
    if args.command == "ui":
        from orch.ui import serve_ui
        serve_ui(data_dir=store.data_dir, host=args.host, port=args.port)
        return 0
    entry = locate(store, args.slug) if hasattr(args, "slug") else None
    if args.command == "watch":
        if args.json:
            from orch.accounting_audit import load_audit
            from orch.reporting import gateway_status
            state = store.load(entry["run_id"])
            feature, _ = read_markdown(Path(entry["plan"]) / "feature.md", FeatureSpec)
            try:
                audit = load_audit(store, entry["run_id"])
            except ContractError:
                audit = None
            print(json.dumps(gateway_status(
                state, events=store.events(entry["run_id"]), feature=feature,
                closure=_closure(store, entry["run_id"]), audit=audit,
                plan=Path(entry["plan"]),
                run_dir=store.run_dir(entry["run_id"])).model_dump(
                    mode="json"), ensure_ascii=False, indent=2))
            return 0
        from orch.watch import watch
        watch(store, entry["run_id"], once=args.once)
        return 0
    if args.command == "audit":
        return _run_audit_command(store, entry, args)
    if args.command in {"pause", "abort"}:
        # Control commands stay free of model resolution and never prompt.
        control(store, store.load(entry["run_id"]), args.command)
        return 0
    entry, feature, state, resolution = context(store, args.slug, global_models=global_models)
    if args.command == "recover-review":
        with store.lock(f"feature-{state.slug}"):
            manifest, _ = read_markdown(Path(entry["plan"]) / "manifest.md", Manifest)
            feature.limits = manifest.limits
            summary = recover_review_batch(
                store, feature, manifest, Path(entry["plan"]), state.run_id,
                operator=args.operator, reason=args.reason, dry_run=args.dry_run,
            )
        for name in sorted(summary):
            value = summary[name]
            if isinstance(value, list):
                value = ", ".join(str(item) for item in value) or "none"
            print(f"{name}: {value}")
        return 0
    def execute():
        nonlocal state
        command = args.command
        if command == "next":
            command = {"PLAN": "plan", "RESUME": "resume"}.get(next_action(state), "run")
            if next_action(state) in {"APPROVE", "HUMAN_TEST", "NONE", "RESUME"}:
                action = next_action(state)
                if action == "RESUME":
                    print(f"Human gate: run orch resume {state.slug}")
                else:
                    print(f"Human gate: {action}")
                return
        if command == "plan":
            if state.phase not in {"DRAFT", "DISCUSSING", "PLAN_READY"}:
                raise ContractError(f"Cannot plan from {state.phase}")
            plan_feature(store, entry, feature, state)
        elif command == "approve":
            approve_feature(store, entry, feature, state)
        elif command in {"run", "resume"}:
            if command == "resume" and state.phase in {"PAUSED", "ESCALATED"}:
                state.phase = "RUNNING" if state.approved_hashes else (state.previous_phase or "DISCUSSING")
                state.error = None
                state = store.save(state)
                store.event(state.run_id, "resumed")
            if state.phase == "DISCUSSING":
                plan_feature(store, entry, feature, state)
            else:
                target_config = resolution.config
                if target_config.viewer and command == "run":
                    from orch.platform_support import launch_viewer
                    result = launch_viewer(state.slug, data_dir=store.data_dir)
                    print(result.message)
                asyncio.run(engine(store, entry, feature, state, resolution).run(
                    one_stage=args.command == "next"))
        elif command == "done":
            accept_delivery(store, entry, feature, state)
        elif command == "reopen":
            reopen_feature(store, entry, state,
                           args.notes_file.read_text(encoding="utf-8"))
        elif command == "clean":
            if state.phase not in {"DONE", "ABORTED"}:
                raise ContractError("clean requires DONE or ABORTED; unfinished work is retained")
            from orch.git_ops import GitWorkspace, WorkspaceRecord
            GitWorkspace(feature.target_project, store.run_dir(state.run_id)).clean(
                WorkspaceRecord.from_dict(state.workspace))
            store.event(state.run_id, "cleaned")
        else:
            raise ContractError(f"Unsupported command: {command}")

    print_summary = args.command == "next"
    try:
        with store.lock(f"feature-{state.slug}"):
            execute()
    except BaseException:
        if print_summary:
            # Reload after handling so the summary reflects persisted state, and
            # never hide the primary error or change its exit behaviour.
            emit_next_status(store, entry)
        raise
    if print_summary:
        emit_next_status(store, entry)
    return 0


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return run_command(args)
    except KeyboardInterrupt:
        print("Interrupted; persisted worktrees and run files are retained.", file=sys.stderr)
        return 130
    except (OSError, ValueError, RuntimeError, portalocker.exceptions.LockException) as exc:
        print(f"orch: {exc}", file=sys.stderr)
        return 1
