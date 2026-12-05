"""Barrier-controlled concurrent reviewers must not lose a terminal attempt."""
from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from orch.contracts import (
    Discussion,
    FeatureSpec,
    Handover,
    Manifest,
    ModelSpec,
    RoleModels,
    RunState,
    Verdict,
    write_markdown,
)
from orch.git_ops import Candidate, GitWorkspace, git, head
from orch.store import StateStore, atomic_write
from orch.workflow import Engine, approval_hashes


class BarrierReviewStub:
    """Reviewer stub that makes one role wait for the other's persisted result."""

    def __init__(self, store, run_id, first):
        self.store = store
        self.run_id = run_id
        self.first = first
        self.calls = []

    @staticmethod
    def candidate_sha(request):
        text = request.instruction_file.read_text(encoding="utf-8")
        match = re.search(r"candidate_sha: ([0-9a-f]{40})", text)
        assert match
        return match.group(1)

    async def _await_persisted(self, role, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            results = self.store.load(self.run_id).review_results.values()
            if any(result.role == role for result in results):
                return
            await asyncio.sleep(0.01)
        raise AssertionError(f"timed out waiting for {role} result")

    async def run(self, request, on_event=None):
        self.calls.append(request)
        if request.role in {"worker", "replacement"}:
            (request.cwd / "app.py").write_text("answer = 42\n")
            write_markdown(request.output_file, Handover(
                agent=request.logical_id, round=1, status="done",
                files_changed=["app.py"], docs_changed=[], checks_run=[]),
                "## Interfaces and contracts\n\nProvides an answer.\n")
        else:
            role = "code" if request.role == "code_reviewer" else "docs"
            if role != self.first:
                await self._await_persisted(self.first)
            write_markdown(request.output_file, Verdict(
                reviewer=role, result="pass",
                candidate_sha=self.candidate_sha(request)), "## Summary\n\nStub pass.\n")
        return SimpleNamespace(exit_code=0, duration_seconds=0.25, reason=None,
                               usage=None, adapter_version="stub")


@pytest.fixture
def review_world(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "Test")
    (repo / "base.txt").write_text("base\n")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "base")
    store = StateStore(tmp_path / "state")
    feature = FeatureSpec(
        slug="sample", target_project=repo, requirement=repo / "requirement.md",
        models=RoleModels(**{role: ModelSpec(model="fake/model") for role in (
            "planner", "worker", "code_reviewer", "docs_reviewer", "conflict_resolver")}),
        commit_plan=False,
    )
    workspace = GitWorkspace(repo, store.run_dir("sample-run"))
    record = workspace.prepare(feature)
    plan = record.plan_path
    plan.mkdir(parents=True)
    write_markdown(plan / "feature.md", feature)
    write_markdown(plan / "discussion.md", Discussion(ready=True))
    manifest = Manifest(slug="sample", branch=record.feature_branch, workers=[
        {"id": "w1", "title": "answer", "instruction": "workers/w1.md",
         "allowed_paths": ["app.py"]}])
    write_markdown(plan / "manifest.md", manifest)
    for name, text in {
        "requirement.md": "# Requirement\nReturn an answer.\n",
        "plan.md": "# Plan\n\n## Interfaces\nAnswer.\n",
        "reviewer.md": "# Code review\nCheck acceptance.\n",
        "doc-reviewer.md": "# Docs review\nCheck relevance only.\n",
        "workers/w1.md": "# Worker\nImplement answer.\n",
    }.items():
        atomic_write(plan / name, text)
    workspace.commit_plan(plan)
    state = RunState(
        run_id="sample-run", slug="sample", phase="APPROVED",
        workspace={**record.to_dict(), "feature_head": head(record.feature_path)},
        approved_hashes=approval_hashes(plan, manifest, feature),
    )
    store.save(state)
    return store, feature, manifest, plan


@pytest.mark.parametrize("first", ["code", "docs"])
def test_both_review_result_orders_keep_terminal_attempts(review_world, first):
    store, feature, manifest, plan = review_world
    stub = BarrierReviewStub(store, "sample-run", first)
    engine = Engine(store, store.load("sample-run"), feature, manifest, plan,
                    adapters={"opencode": stub})
    asyncio.run(engine.run())

    state = store.load("sample-run")
    assert {result.role for result in state.review_results.values()} == {"code", "docs"}
    for logical in ("review-code", "review-docs"):
        info = state.workers[logical]
        assert info["status"] == "done", info
        assert info["attempt_id"] == f"{logical}-1-1"
        completed = [event for event in store.events("sample-run")
                     if event.get("agent") == logical
                     and event.get("attempt") == info["attempt_id"]
                     and event.get("kind") == "agent_completed"]
        assert len(completed) == 1

    # Replaying the accepted result reuses evidence and never re-invokes a role.
    calls = len(stub.calls)
    candidate = Candidate(**{**state.candidate, "path": Path(state.candidate["path"])})
    for role in ("code", "docs"):
        outcome = asyncio.run(engine.review_role(role, candidate))
        assert outcome.reused is True
    assert len(stub.calls) == calls
    assert len(store.load("sample-run").review_results) == 2


@pytest.mark.parametrize("first", ["code", "docs"])
def test_interruption_between_completion_and_transition_is_idempotent(review_world, first):
    store, feature, manifest, plan = review_world
    stub = BarrierReviewStub(store, "sample-run", first)
    engine = Engine(store, store.load("sample-run"), feature, manifest, plan,
                    adapters={"opencode": stub})
    asyncio.run(engine.run())

    # Re-enter the reducer at the accepted REVIEW stage. Durable results are
    # reused; no review call, result, charge or transition is duplicated.
    state = store.load("sample-run")
    state.stage = "REVIEW"
    state.phase = "APPROVED"
    state = store.save(state)
    calls = len(stub.calls)
    before = {
        "results": len(state.review_results),
        "accepted": len([event for event in store.events("sample-run")
                         if event.get("kind") == "review_result_accepted"]),
    }
    engine = Engine(store, state, feature, manifest, plan,
                    adapters={"opencode": stub})
    asyncio.run(engine.run(one_stage=True))
    after = store.load("sample-run")
    assert len(stub.calls) == calls
    assert len(after.review_results) == before["results"]
    assert len([event for event in store.events("sample-run")
                if event.get("kind") == "review_result_accepted"]) == before["accepted"]
