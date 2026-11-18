"""Shared fixtures frozen at the interface milestone (owned by W01).

Other workers may reuse these fixtures; renaming or changing their semantics
requires coordinator approval because tests across the repository depend on
this contract. Fixtures are additive only: locally defined fixtures with the
same name take precedence in their own module.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

import pytest

from orch.contracts import (
    Discussion,
    FeatureSpec,
    Manifest,
    WorkerSpec,
    write_markdown,
)
from orch.store import StateStore, atomic_write


@pytest.fixture
def orch_store(tmp_path) -> StateStore:
    """A private state store rooted in the test's temporary directory."""
    return StateStore(tmp_path / "state")


@pytest.fixture
def worker_factory():
    """Build a WorkerSpec with portable, disjoint default scopes."""

    def make(worker_id: str = "w1", paths=None, depends_on=(), title: str | None = None) -> WorkerSpec:
        return WorkerSpec(
            id=worker_id,
            title=title or worker_id,
            instruction=f"workers/{worker_id}.md",
            allowed_paths=list(paths or [f"src/{worker_id}/**"]),
            depends_on=list(depends_on),
        )

    return make


@pytest.fixture
def plan_factory(tmp_path, worker_factory):
    """Create a canonical plan folder whose artifacts all validate together.

    Returns ``(plan_path, manifest)``. Repeated calls with the same slug
    overwrite the same folder; use distinct slugs for distinct plans.
    """

    def make(slug: str = "demo", workers=None, checks=None,
             base_branch: str = "main", branch: str | None = None):
        plan = tmp_path / "plans" / slug
        plan.mkdir(parents=True, exist_ok=True)
        specs = list(workers) if workers is not None else [worker_factory("w1")]
        manifest = Manifest(
            slug=slug,
            branch=branch or f"feature/{slug}",
            base_branch=base_branch,
            workers=specs,
            checks=list(checks or []),
        )
        write_markdown(plan / "feature.md", FeatureSpec(
            slug=slug,
            target_project=tmp_path,
            requirement=plan / "requirement.md",
            base_branch=base_branch,
        ))
        write_markdown(plan / "discussion.md", Discussion(ready=True))
        write_markdown(plan / "manifest.md", manifest)
        for name, text in {
            "requirement.md": "# Requirement\n\nAcceptance: the feature works.\n",
            "plan.md": "# Plan\n\n## Interfaces\n\nShared contracts freeze first.\n",
            "reviewer.md": "# Code reviewer\n\nCheck acceptance criteria.\n",
            "doc-reviewer.md": "# Docs reviewer\n\nCheck documentation relevance only.\n",
        }.items():
            atomic_write(plan / name, text)
        for spec in specs:
            atomic_write(plan / spec.instruction, f"# {spec.title}\n\nComplete the assigned task.\n")
        return plan, manifest

    return make


GATEWAY_FIXTURES = Path(__file__).resolve().parent / "contracts" / "fixtures" / "gateway_v1"


def _frozen(value):
    if isinstance(value, dict):
        return MappingProxyType({key: _frozen(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_frozen(item) for item in value)
    return value


def _load_gateway(name: str):
    try:
        data = json.loads((GATEWAY_FIXTURES / name).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:  # pragma: no cover - fixture corruption
        raise AssertionError(
            f"Missing gateway golden fixtures at {GATEWAY_FIXTURES / name}") from exc
    return _frozen(data)


@pytest.fixture(scope="session")
def gateway_v1_cases():
    """Immutable mapping {case_id: {request, response, exit_status}}."""
    return _load_gateway("cases.json")


@pytest.fixture(scope="session")
def gateway_v1_streams():
    """Immutable mapping {case_id: {request, frames, exit_status}}."""
    return _load_gateway("streams.json")


GATEWAY_GRAPH_CASES = {
    "baseline": "status_get_success",
    "fork_join": "status_get_fork_join",
    "retry": "status_get_retry",
    "legacy": "status_get_legacy",
}


@pytest.fixture(scope="session")
def gateway_v1_graph_cases(gateway_v1_cases):
    """Immutable {role: status.get golden case} causal timeline snapshots.

    Roles are ``baseline``, ``fork_join``, ``retry`` and ``legacy``. Consumers
    read the shared nodes instead of inventing their own timeline examples.
    """
    missing = [case_id for case_id in GATEWAY_GRAPH_CASES.values()
               if case_id not in gateway_v1_cases]
    if missing:  # pragma: no cover - fixture corruption
        raise AssertionError(f"Missing gateway graph cases: {missing}")
    return {role: gateway_v1_cases[case_id]
            for role, case_id in GATEWAY_GRAPH_CASES.items()}


GATEWAY_WATCH_CASES = {
    "legacy": "status_get_legacy",
    "empty_output": "status_get_watch_empty",
    "five_lines": "status_get_watch_five_lines",
    "over_five_lines": "status_get_watch_over_five_lines",
}


@pytest.fixture(scope="session")
def gateway_v1_watch_cases(gateway_v1_cases):
    """Immutable {role: status.get golden case} structured watch snapshots.

    Roles are ``legacy`` (no snapshot, labelled unavailable), ``empty_output``
    (zero preview lines), ``five_lines`` (exactly the preview limit) and
    ``over_five_lines`` (complete output retained before interface truncation).
    Consumers read these shared rows instead of inventing watch examples.
    """
    missing = [case_id for case_id in GATEWAY_WATCH_CASES.values()
               if case_id not in gateway_v1_cases]
    if missing:  # pragma: no cover - fixture corruption
        raise AssertionError(f"Missing gateway watch cases: {missing}")
    return {role: gateway_v1_cases[case_id]
            for role, case_id in GATEWAY_WATCH_CASES.items()}



GATEWAY_NODE_OUTPUT_CASES = {
    "success": "node_output_read_success",
    "historical_attempt": "node_output_read_historical_attempt",
    "stale_document": "node_output_read_stale_document",
    "unrecorded_reference": "node_output_read_unrecorded_reference",
    "missing_file": "node_output_read_missing_file",
}


@pytest.fixture(scope="session")
def gateway_v1_node_output_cases(gateway_v1_cases):
    """Immutable {role: node.output.read golden case} recorded-output reads.

    Roles are ``success`` (one coherent document and hash),
    ``historical_attempt`` (an earlier attempt's own document, not the latest),
    ``stale_document`` (hash no longer matches), ``unrecorded_reference`` (not an
    authorized output of the node) and ``missing_file`` (recorded output removed).
    All reads are run-bound and carry a null authority revision.
    """
    missing = [case_id for case_id in GATEWAY_NODE_OUTPUT_CASES.values()
               if case_id not in gateway_v1_cases]
    if missing:  # pragma: no cover - fixture corruption
        raise AssertionError(f"Missing gateway node output cases: {missing}")
    return {role: gateway_v1_cases[case_id]
            for role, case_id in GATEWAY_NODE_OUTPUT_CASES.items()}


GATEWAY_PLAN_CASES = {
    "approved": "status_get_plan_approved",
    "unapproved_draft": "status_get_plan_unapproved_draft",
    "approval_unavailable": "status_get_plan_approval_unavailable",
    "missing": "status_get_plan_missing",
    "legacy": "status_get_legacy",
}


@pytest.fixture(scope="session")
def gateway_v1_plan_cases(gateway_v1_cases):
    """Immutable {role: status.get golden case} canonical plan observations.

    Roles are ``approved`` (observed hash equals the recorded approval hash),
    ``unapproved_draft`` (recorded approval exists for different content),
    ``approval_unavailable`` (no usable approval identity), ``missing``
    (metadata explicitly unavailable) and ``legacy`` (field absent entirely).
    Consumers must never substitute the current hash for approval.
    """
    missing = [case_id for case_id in GATEWAY_PLAN_CASES.values()
               if case_id not in gateway_v1_cases]
    if missing:  # pragma: no cover - fixture corruption
        raise AssertionError(f"Missing gateway plan cases: {missing}")
    return {role: gateway_v1_cases[case_id]
            for role, case_id in GATEWAY_PLAN_CASES.items()}


GATEWAY_FEEDBACK_CASES = {
    "current": "status_get_feedback_current",
    "absent_answer": "status_get_feedback_absent_answer",
    "unavailable": "status_get_feedback_unavailable",
    "legacy": "status_get_legacy",
    "status_external_change": "status_get_feedback_external_change",
    "status_legacy": "status_get_feedback_legacy",
    "get_success": "feedback_get_success",
    "get_empty": "feedback_get_empty",
    "external_change": "feedback_get_external_change",
    "missing_file": "feedback_get_missing_file",
    "no_history": "feedback_get_no_history",
    "legacy_get": "feedback_get_legacy",
    "save_first": "feedback_save_first_version",
    "save_correction": "feedback_save_correction",
    "save_after_external_change": "feedback_save_after_external_change",
    "submit_accepted": "feedback_submit_success",
    "submit_unavailable": "feedback_submit_conversation_unavailable",
    "stale_context": "feedback_stale_context",
    "invalid_context": "feedback_context_unavailable",
    "stale_document": "feedback_save_stale_document",
    "input_busy": "feedback_submit_input_busy",
}


@pytest.fixture(scope="session")
def gateway_v1_feedback_cases(gateway_v1_cases):
    """Immutable {role: golden case} current human-test feedback examples.

    Status roles are ``current`` (document, matching saved answer and version one),
    ``absent_answer`` (document present, no durable version), ``unavailable``
    (explicitly no current gate), ``legacy`` (projection absent entirely),
    ``status_external_change`` (external bytes changed, answer suppressed, version
    one retained) and ``status_legacy`` (a saved answer with no version metadata
    field, which is unknown rather than version zero). Operation roles cover a
    matching read, an empty read, an externally changed read, a removed file with
    retained history, no history yet, a legacy read, first save, a correction, a
    save after external change, an accepted submit, a submit without a usable
    conversation, a stale context, an unavailable context, a stale document and a
    busy conversation. Consumers must never invent a gate context or treat a
    historical NOTIFY visit as current.
    """
    missing = [case_id for case_id in GATEWAY_FEEDBACK_CASES.values()
               if case_id not in gateway_v1_cases]
    if missing:  # pragma: no cover - fixture corruption
        raise AssertionError(f"Missing gateway feedback cases: {missing}")
    return {role: gateway_v1_cases[case_id]
            for role, case_id in GATEWAY_FEEDBACK_CASES.items()}


GATEWAY_AUTHORITY_CASES = {
    "post_start": "conversation_start_success",
    "feedback_reload": "feedback_get_success",
    "status": "status_get_success",
    "legacy_null_revision": "status_get_legacy_null_revision",
    "replay": "feedback_save_replay",
}


@pytest.fixture(scope="session")
def gateway_v1_authority_cases(gateway_v1_cases):
    """Immutable {role: golden case} authoritative run-revision examples.

    Roles are ``post_start`` (a successful conversation start reports the
    post-effect revision, not the pre-start token it was given), ``feedback_reload``
    (a coherent feedback read reports the authority of the same run observation),
    ``status`` (a read-only status observation carrying authority),
    ``legacy_null_revision`` (an older successful read with no revision, readable
    but unable to supply mutation authority) and ``replay`` (a persisted replay
    that keeps its original revision and marks itself as replayed). Consumers must
    not treat a legacy null observation or a replay as refreshed authority.
    """
    missing = [case_id for case_id in GATEWAY_AUTHORITY_CASES.values()
               if case_id not in gateway_v1_cases]
    if missing:  # pragma: no cover - fixture corruption
        raise AssertionError(f"Missing gateway authority cases: {missing}")
    return {role: gateway_v1_cases[case_id]
            for role, case_id in GATEWAY_AUTHORITY_CASES.items()}


@dataclass(frozen=True)
class FakeCliHandle:
    """A protocol-exact fake gateway child invocation and its durable files."""

    scenario_id: str
    argv_prefix: tuple[str, ...]
    request_log: Path
    state_path: Path


@pytest.fixture
def gateway_fake_cli(tmp_path, gateway_v1_cases, gateway_v1_streams):
    """Build a fake CLI handle for a golden case or stream scenario ID."""

    known = set(gateway_v1_cases) | set(gateway_v1_streams)

    def make(scenario_id: str) -> FakeCliHandle:
        if scenario_id not in known:
            raise ValueError(
                f"Unknown gateway scenario {scenario_id!r}; use a golden case or stream ID")
        root = tmp_path / "gateway" / scenario_id
        root.mkdir(parents=True, exist_ok=True)
        return FakeCliHandle(
            scenario_id=scenario_id,
            argv_prefix=(sys.executable, str(GATEWAY_FIXTURES / "fake_cli.py"),
                         "--data-dir", str(root), "--scenario", scenario_id),
            request_log=root / "requests.ndjson",
            state_path=root / "fake_state.json",
        )

    return make
