"""A retained worker is validated and used without ever calling its adapter."""
from __future__ import annotations

import asyncio
import hashlib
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
    write_markdown,
)
from orch.git_ops import GitWorkspace, git, head
from orch.store import StateStore, atomic_write
from orch.workflow import Engine, Escalation, approval_hashes


class RetentionStub:
    def __init__(self):
        self.calls = []

    async def run(self, request, on_event=None):
        self.calls.append(request)
        assert request.logical_id != "w2", "retained worker must never be invoked"
        (request.cwd / "app1.py").write_text("answer = 42\n")
        cycle = int(next(p.name.removeprefix("round-")
                         for p in request.output_file.parents
                         if p.name.startswith("round-")))
        write_markdown(request.output_file, Handover(
            agent=request.logical_id, round=cycle, status="done",
            files_changed=["app1.py"], docs_changed=[], checks_run=[]),
            "## Interfaces and contracts\n\nProvides an answer.\n")
        return SimpleNamespace(exit_code=0, duration_seconds=0.01, reason=None,
                               usage=None, adapter_version="stub")


@pytest.fixture
def retained_world(tmp_path):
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
    initial = Manifest(slug="sample", branch=record.feature_branch, workers=[
        {"id": "w1", "title": "answer", "instruction": "workers/w1.md",
         "allowed_paths": ["app1.py"], "depends_on": ["w2"]},
        {"id": "w2", "title": "archive", "instruction": "workers/w2.md",
         "allowed_paths": ["app2.py", "documentation/guide.md"]},
    ])
    write_markdown(plan / "manifest.md", initial)
    for name, text in {
        "requirement.md": "# Requirement\nReturn an answer.\n",
        "plan.md": "# Plan\n\n## Interfaces\nAnswer.\n",
        "reviewer.md": "# Code review\nCheck acceptance.\n",
        "doc-reviewer.md": "# Docs review\nCheck relevance only.\n",
        "workers/w1.md": "# Worker\nImplement answer.\n",
        "workers/w2.md": "# Retained archive worker\nNo edit required.\n",
    }.items():
        atomic_write(plan / name, text)
    workspace.prepare_workers(record, initial)

    retained = record.workers["w2"].path
    (retained / "app2.py").write_text("archive = True\n")
    atomic_write(retained / "documentation" / "guide.md",
                 "# Archive guide\n\nOperator-facing retained documentation.\n")
    git(retained, "add", ".")
    git(retained, "commit", "-m", "retained archive work")
    retained_sha = head(retained)
    retained_handover = tmp_path / "w02-2.md"
    write_markdown(retained_handover, Handover(
        agent="w2", round=2, status="done",
        files_changed=["app2.py", "documentation/guide.md"],
        docs_changed=["documentation/guide.md"], checks_run=[]),
        "## Interfaces and contracts\n\nArchive integration is complete.\n")
    manifest = Manifest(slug="sample", branch=record.feature_branch, workers=[
        {"id": "w1", "title": "answer", "instruction": "workers/w1.md",
         "allowed_paths": ["app1.py"], "depends_on": ["w2"]},
        {"id": "w2", "title": "archive", "instruction": "workers/w2.md",
         "allowed_paths": ["app2.py", "documentation/guide.md"],
         "continuation": "retain_complete",
         "retained_handover": str(retained_handover),
         "reviewed_commit": retained_sha,
         "retained_content_hashes": {
             "app2.py": hashlib.sha256((retained / "app2.py").read_bytes()).hexdigest(),
             "documentation/guide.md": hashlib.sha256(
                 (retained / "documentation" / "guide.md").read_bytes()).hexdigest(),
         }},
    ])
    write_markdown(plan / "manifest.md", manifest)
    state = RunState(
        run_id="sample-run", slug="sample", phase="APPROVED", stage="WORK",
        workspace={**record.to_dict(), "feature_head": head(record.feature_path)},
        approved_hashes=approval_hashes(plan, manifest, feature),
        workers={"w2": {"status": "running", "checked": False, "attempt": 3,
                        "attempt_id": "w2-3-3", "sha": retained_sha}},
    )
    store.save(state)
    return store, plan, manifest, feature, retained_sha, retained


def test_retained_worker_is_never_called_even_when_unchecked(retained_world):
    store, plan, manifest, feature, retained_sha, _retained = retained_world
    stub = RetentionStub()
    engine = Engine(store, store.load("sample-run"), feature, manifest, plan,
                    adapters={"opencode": stub})
    asyncio.run(engine.work())

    state = store.load("sample-run")
    assert [call.logical_id for call in stub.calls] == ["w1"]
    assert state.workers["w2"]["attempt"] == 3
    assert state.workers["w2"]["attempt_id"] == "w2-3-3"
    assert state.workers["w2"]["sha"] == retained_sha
    assert state.workers["w2"]["checked"] is True
    assert state.workers["w2"]["status"] == "done"
    events = store.events("sample-run")
    assert not any(event.get("kind") == "dispatch_intent" and event.get("agent") == "w2"
                   for event in events)
    assert any(event.get("kind") == "retention_validated" and event.get("agent") == "w2"
               for event in events)
    assert state.workers["w1"]["checked"] is True


def test_retained_guide_is_projected_from_manifest_with_empty_latest_docs(retained_world):
    store, plan, manifest, feature, _sha, retained = retained_world
    stub = RetentionStub()
    engine = Engine(store, store.load("sample-run"), feature, manifest, plan,
                    adapters={"opencode": stub})
    asyncio.run(engine.work())
    state = store.load("sample-run")
    state.candidate = {"sha": head(retained), "path": str(retained),
                       "source_shas": [head(retained)], "branch": "candidate"}
    store.save(state)
    engine = Engine(store, store.load("sample-run"), feature, manifest, plan,
                    adapters={"opencode": stub})
    destination = engine.docs_inputs()
    contents = {path.name: path.read_text(encoding="utf-8")
                for path in destination.glob("*.md")}
    assert any("Operator-facing retained documentation" in text
               for text in contents.values())


def test_retention_drift_stops_the_work_wave_before_any_adapter_call(retained_world):
    store, plan, manifest, feature, _sha, retained = retained_world
    (retained / "app2.py").write_text("drifted = True\n")
    stub = RetentionStub()
    engine = Engine(store, store.load("sample-run"), feature, manifest, plan,
                    adapters={"opencode": stub})
    with pytest.raises(Escalation, match="retained content drifted"):
        asyncio.run(engine.work())
    assert stub.calls == []
