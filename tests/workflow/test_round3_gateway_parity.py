"""Real command-line equivalence with the shared gateway goldens.

W03 runs the fixtures through the fake transport. These tests use the same
immutable goldens against the actual command-line gateway and an isolated
store, so a disagreement between the shared contract and the authority is
visible without changing either side.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from orch.accounting_audit import (
    compute_audit,
    load_investigation,
    record_investigation,
)
from orch.cli import GATEWAY_REQUEST_OPERATIONS, main
from orch.contracts import (
    GATEWAY_EXIT_STATUS,
    GATEWAY_OPERATIONS,
    Discussion,
    FeatureSpec,
    GatewayResponse,
    Manifest,
    ModelSpec,
    RoleModels,
    RunState,
    WorkerSpec,
    read_markdown,
    write_markdown,
)
from orch.store import StateStore, atomic_write


def _gateway_run(tmp_path: Path, repo: Path | None = None) -> tuple[StateStore, Path]:
    project = repo or tmp_path
    store = StateStore(tmp_path / "state")
    plan = tmp_path / "plan"
    plan.mkdir()
    write_markdown(plan / "feature.md", FeatureSpec(
        slug="demo", target_project=project, requirement=project / "requirement.md"))
    write_markdown(plan / "discussion.md", Discussion(ready=True))
    write_markdown(plan / "manifest.md", Manifest(
        slug="demo", branch="feature/demo", workers=[
            WorkerSpec(id="w1", title="w1", instruction="workers/w1.md",
                       allowed_paths=["src/**"])]))
    atomic_write(plan / "workers" / "w1.md", "# w1\n")
    atomic_write(plan / "requirement.md", "# Requirement\n")
    atomic_write(project / "requirement.md", "# Requirement\n")
    (store.data_dir / "features").mkdir(parents=True)
    (store.data_dir / "features" / "demo.json").write_text(json.dumps({
        "slug": "demo", "run_id": "demo-1", "repo": str(project),
        "plan": str(plan), "status": "ready"}), encoding="utf-8")
    state = RunState(run_id="demo-1", slug="demo", phase="RUNNING", stage="WORK")
    atomic_write(store.run_dir("demo-1") / "state.json", state.model_dump_json())
    store.save(state)
    return store, plan


def _invoke(store: StateStore, request: dict, tmp_path: Path, capsys) -> tuple[int, dict]:
    path = tmp_path / "request.json"
    atomic_write(path, json.dumps(request))
    code = main(["--data-dir", str(store.data_dir), "gateway", "request", "--input",
                 str(path)])
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1, (captured.out, captured.err)
    return code, json.loads(lines[0])


def _plain(value):
    from collections.abc import Mapping

    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _parsed_cases(cases) -> dict:
    return {case_id: _plain(case["request"]) for case_id, case in cases.items()}


def test_golden_inventory_matches_the_request_dispatch_surface(gateway_v1_cases):
    covered = {case["request"]["operation"] for case in gateway_v1_cases.values()}
    assert covered == set(GATEWAY_REQUEST_OPERATIONS)
    assert set(GATEWAY_REQUEST_OPERATIONS) | {"events.subscribe"} == set(GATEWAY_OPERATIONS)
    assert "events.subscribe" not in GATEWAY_REQUEST_OPERATIONS


def test_every_golden_request_produces_one_valid_real_response(
        gateway_v1_cases, tmp_path, monkeypatch, capsys):
    # No adapter, broker or native picker process may start from these calls.
    from orch import conversations

    monkeypatch.setattr(conversations.BrokerClient, "list_models",
                        lambda self, adapter: [])
    from orch import platform_support

    monkeypatch.setattr(platform_support, "pick_path",
                        lambda kind, initial_path=None: SimpleNamespace(
                            cancelled=True, path=None))

    store = StateStore(tmp_path / "state")
    for case_id, request in _parsed_cases(gateway_v1_cases).items():
        code, payload = _invoke(store, request, tmp_path, capsys)
        response = GatewayResponse.model_validate(payload)
        assert response.operation == request["operation"], case_id
        assert response.request_id == request["request_id"], case_id
        assert response.version == 1
        assert (response.result is None) != (response.error is None), case_id
        if response.error is None:
            assert code == 0, case_id
        else:
            assert code == GATEWAY_EXIT_STATUS[response.error.category], case_id
            assert response.revision is None, case_id


def test_read_operations_return_the_named_shapes_against_a_real_run(tmp_path, capsys):
    store, plan = _gateway_run(tmp_path)
    status_request = {
        "version": 1, "request_id": "11111111-1111-4111-8111-111111111111",
        "operation": "status.get", "run_id": "demo-1",
        "expected_revision": None, "params": {}}
    code, payload = _invoke(store, status_request, tmp_path, capsys)
    assert code == 0, (payload, capsys.readouterr())
    status = GatewayResponse.model_validate(payload).result
    assert status["run"]["id"] == "demo-1"
    assert status["run"]["revision"] == "run:demo-1:1"
    assert status["watch_text"]
    # The status preview is the same read-only observation as `orch watch`.
    from io import StringIO

    from rich.console import Console

    from orch.watch import status_table

    rendered = StringIO()
    Console(file=rendered, width=160, force_terminal=False, color_system=None).print(
        status_table(store, "demo-1"))
    assert status["watch_text"] == rendered.getvalue().strip()
    for action in status["actions"]:
        assert isinstance(action["enabled"], bool)

    audit_request = dict(status_request, request_id="22222222-2222-4222-8222-222222222222",
                         operation="audit.get")
    code, payload = _invoke(store, audit_request, tmp_path, capsys)
    assert code == 0
    audit = GatewayResponse.model_validate(payload).result
    assert set(audit) == {"audit_id", "result", "report", "investigation", "decision"}
    # A read-only audit observation never invents a binding it has not computed.
    assert audit["audit_id"] is None

    files_request = dict(status_request, request_id="33333333-3333-4333-8333-333333333333",
                         operation="files.read",
                         params={"kind": "requirement",
                                 "path": str(plan / "requirement.md")})
    code, payload = _invoke(store, files_request, tmp_path, capsys)
    assert code == 0
    document = GatewayResponse.model_validate(payload).result
    assert document["editable"] is True
    assert document["text"].startswith("# Requirement")


def test_investigator_is_dispatched_then_replayed_for_one_binding(
        tmp_path, monkeypatch, capsys):
    store, _plan = _gateway_run(tmp_path)
    state = store.load("demo-1")
    audit, _report = compute_audit(store, state, candidate_commit="a" * 40)
    calls = []

    class FakeEngine:
        async def dispatch(self, role, logical_id, instruction, output, cwd, inputs=()):
            calls.append((role, logical_id))
            Path(output).write_text("# Investigation\n\nNo unsupported charge.\n",
                                    encoding="utf-8")

    monkeypatch.setattr("orch.cli.engine", lambda *args, **kwargs: FakeEngine())
    assert main(["--data-dir", str(store.data_dir), "audit", "investigate", "demo"]) == 0
    first = capsys.readouterr().out
    assert "Investigation complete" in first
    assert calls == [("investigator", "investigator")]
    record = load_investigation(store, "demo-1")
    assert record is not None
    assert record.evidence_digest == audit.evidence_digest
    assert record.status == "complete"
    assert record.investigation_id.startswith("investigation-")

    # The same evidence binding is not dispatched twice, even after the audit
    # record is regenerated by the next command.
    def refuse(*args, **kwargs):
        raise AssertionError("a completed investigation must not be redispatched")

    monkeypatch.setattr("orch.cli.engine", refuse)
    assert main(["--data-dir", str(store.data_dir), "audit", "investigate", "demo"]) == 0
    assert "Investigation replayed" in capsys.readouterr().out
    assert calls == [("investigator", "investigator")]


def test_failed_investigation_dispatch_is_recorded_without_dispatch_retry(
        tmp_path, monkeypatch, capsys):
    store, _plan = _gateway_run(tmp_path)
    state = store.load("demo-1")
    compute_audit(store, state, candidate_commit="a" * 40)

    class FailingEngine:
        async def dispatch(self, *args, **kwargs):
            raise RuntimeError("adapter unavailable")

    monkeypatch.setattr("orch.cli.engine", lambda *args, **kwargs: FailingEngine())
    assert main(["--data-dir", str(store.data_dir), "audit", "investigate", "demo"]) == 1
    record = load_investigation(store, "demo-1")
    assert record is not None
    assert record.status == "failed"
    # A failed attempt leaves an honest record rather than a second dispatch.
    assert record.output_ref is None


def test_integration_review_is_evidence_bound_and_parsed(tmp_path, monkeypatch, capsys):
    store, _plan = _gateway_run(tmp_path)
    run_dir = store.run_dir("demo-1")
    state = store.load("demo-1")
    state.workspace = {"feature_path": str(tmp_path / "feature")}
    store.save(state)
    acceptance = {
        "acceptance_id": "acc-1", "actor": "operator", "candidate_commit": "b" * 40,
        "baseline_commit": "a" * 40, "original_target_ref": "main"}
    evidence = {
        "evidence_id": "ver-1", "acceptance_id": "acc-1", "candidate_commit": "b" * 40,
        "target_ref": "main", "target_commit": "c" * 40, "proof_kind": "ancestry",
        "reasons": [], "evidence_digest": "d" * 64}
    atomic_write(run_dir / "delivery-acceptance.json", json.dumps(acceptance))
    atomic_write(run_dir / "integration-evidence.json", json.dumps(evidence))

    class FakeEngine:
        async def dispatch(self, role, logical_id, instruction, output, cwd, inputs=()):
            assert role == "final_impact"
            Path(output).write_text(
                "# Final impact review\n\n## Achieved\n\n- AC01\n\n"
                "## Missing\n\n- AC02\n\n## Deviations\n\n- summary omitted\n",
                encoding="utf-8")

    monkeypatch.setattr("orch.cli.engine", lambda *args, **kwargs: FakeEngine())
    request = {
        "version": 1, "request_id": "44444444-4444-4444-8444-444444444444",
        "operation": "integration.review", "run_id": "demo-1",
        "expected_revision": "run:demo-1:2", "params": {"verification_id": "ver-1"}}
    code, payload = _invoke(store, request, tmp_path, capsys)
    assert code == 0, payload
    result = GatewayResponse.model_validate(payload).result
    assert result["review"]["id"] == "review-ver-1"
    assert result["review"]["verification_id"] == "ver-1"
    assert result["review"]["state"] == "complete"
    assert result["review"]["achieved"] == ["AC01"]
    assert result["review"]["missing"] == ["AC02"]
    assert result["review"]["deviations"] == ["summary omitted"]
    assert result["receipt"]["state"] == "complete"
    saved = json.loads((run_dir / "impact-review.json").read_text(encoding="utf-8"))
    assert saved["evidence_id"] == "ver-1"
    assert saved["status"] == "complete"


def test_repo_settings_writes_are_isolated_and_revision_checked(tmp_path, capsys):
    store, _plan = _gateway_run(tmp_path)
    get_request = {
        "version": 1, "request_id": "55555555-5555-4555-8555-555555555555",
        "operation": "settings.get", "run_id": None, "expected_revision": None,
        "params": {"scope": "repo", "target_project": str(tmp_path)}}
    code, payload = _invoke(store, get_request, tmp_path, capsys)
    assert code == 0, payload
    before = GatewayResponse.model_validate(payload).result
    token = before["config_revision"]
    assert token.startswith("config:")

    set_request = dict(get_request, request_id="66666666-6666-4666-8666-666666666666",
                       operation="settings.models.set", expected_revision=token,
                       params={"scope": "repo", "target_project": str(tmp_path),
                               "role": "code_reviewer", "adapter": "opencode",
                               "model": "vendor/reviewer", "reasoning": "high"})
    code, payload = _invoke(store, set_request, tmp_path, capsys)
    assert code == 0, json.dumps(payload)
    result = GatewayResponse.model_validate(payload).result
    reviewer = next(role for role in result["roles"] if role["role"] == "code_reviewer")
    assert reviewer["model"] == "vendor/reviewer"
    assert reviewer["reasoning"] == "high"
    written = (tmp_path / ".orch.toml").read_text(encoding="utf-8")
    assert "vendor/reviewer" in written
    assert "code_reviewer" in written
    assert payload["revision"] == result["config_revision"]
    next_token = payload["revision"]

    stale = dict(set_request, request_id="77777777-7777-4777-8777-777777777777",
                 expected_revision="config:" + "0" * 64)
    code, payload = _invoke(store, stale, tmp_path, capsys)
    assert code == 3
    assert GatewayResponse.model_validate(payload).error.code == "stale_revision"

    archive_request = dict(get_request, request_id="88888888-8888-4888-8888-888888888888",
                           operation="settings.archive.set",
                           expected_revision=next_token,
                           params={"scope": "repo", "target_project": str(tmp_path),
                                   "archive_destination": str(tmp_path / "archives")})
    code, payload = _invoke(store, archive_request, tmp_path, capsys)
    assert code == 0, payload
    assert GatewayResponse.model_validate(payload).result["archive_destination"] == str(
        tmp_path / "archives")


def test_feature_settings_write_invalidates_approval_without_dispatch(tmp_path, capsys):
    store, plan = _gateway_run(tmp_path)
    feature_path = plan / "feature.md"
    write_markdown(feature_path, FeatureSpec(
        slug="demo", target_project=tmp_path, requirement=tmp_path / "requirement.md",
        models=RoleModels(**{role: ModelSpec(model="old/model") for role in (
            "planner", "worker", "code_reviewer", "docs_reviewer", "conflict_resolver")})))
    state = store.load("demo-1")
    state.approved_hashes = {"plan.md": "a" * 64}
    store.save(state)

    get_request = {
        "version": 1, "request_id": "99999999-9999-4999-8999-999999999999",
        "operation": "settings.get", "run_id": "demo-1", "expected_revision": None,
        "params": {"scope": "feature", "target_project": None}}
    code, payload = _invoke(store, get_request, tmp_path, capsys)
    assert code == 0, payload
    view = GatewayResponse.model_validate(payload).result
    assert view["approval_required"] is True
    set_request = dict(get_request, request_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
                       operation="settings.models.set",
                       expected_revision=view["config_revision"],
                       params={"scope": "feature", "target_project": None,
                               "role": "planner", "adapter": "codex",
                               "model": "new/planner", "reasoning": None})
    code, payload = _invoke(store, set_request, tmp_path, capsys)
    assert code == 0, payload
    result = GatewayResponse.model_validate(payload).result
    planner = next(role for role in result["roles"] if role["role"] == "planner")
    assert planner["model"] == "new/planner"
    updated, _body = read_markdown(feature_path, FeatureSpec)
    assert updated.models.planner.model == "new/planner"
    assert store.load("demo-1").approved_hashes == {}


def test_integration_verify_and_decide_bind_real_repository_commits(tmp_path, capsys):
    from orch.git_ops import capture_acceptance, capture_original_target, git, head

    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "Test")
    (repo / "base.txt").write_text("base\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "base")
    base = head(repo)
    git(repo, "checkout", "-b", "feature/work")
    (repo / "app.py").write_text("answer = 42\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "work")
    candidate = head(repo)
    git(repo, "checkout", "main")
    git(repo, "merge", "--ff-only", "feature/work")
    target_commit = head(repo)

    store, _plan = _gateway_run(tmp_path, repo)
    run_dir = store.run_dir("demo-1")
    acceptance = capture_acceptance(
        "acc-1", "operator", repo, baseline_commit=base, candidate_commit=candidate,
        original_target=capture_original_target(repo, "main"))
    atomic_write(run_dir / "delivery-acceptance.json", acceptance.model_dump_json())

    verify = {
        "version": 1, "request_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        "operation": "integration.verify", "run_id": "demo-1",
        "expected_revision": "run:demo-1:1",
        "params": {"acceptance_id": "acc-1", "target_ref": "main"}}
    code, payload = _invoke(store, verify, tmp_path, capsys)
    assert code == 0, json.dumps(payload)
    evidence = GatewayResponse.model_validate(payload).result
    assert evidence["proof"] == "ancestry"
    assert evidence["target_commit"] == target_commit
    assert evidence["candidate_commit"] == candidate

    review = {"review_id": "review-acc-1", "evidence_id": evidence["id"],
              "attempt_id": "final-impact", "status": "complete",
              "achieved": ["AC01"], "missing": [], "deviations": []}
    atomic_write(run_dir / "impact-review.json", json.dumps(review))
    decide = dict(verify, request_id="cccccccc-cccc-4ccc-8ccc-cccccccccccc",
                  operation="integration.decide",
                  params={"verification_id": evidence["id"], "review_id": "review-acc-1",
                          "action": "accept_as_is", "overrides_integration_proof": False,
                          "reason": "integration accepted", "operator": "operator"})
    code, payload = _invoke(store, decide, tmp_path, capsys)
    assert code == 0, payload
    decision = json.loads((run_dir / "final-decision.json").read_text(encoding="utf-8"))
    assert decision["target_commit"] == target_commit
    assert decision["overrides_integration_proof"] is False

    archive_request = dict(verify, request_id="f0f0f0f0-f0f0-4f0f-8f0f-f0f0f0f0f0f0",
                           operation="archive.create",
                           params={"acceptance_id": "acc-1",
                                   "final_decision_id": decision["decision_id"],
                                   "destination": str(tmp_path / "archives")})
    code, payload = _invoke(store, archive_request, tmp_path, capsys)
    assert code == 0, json.dumps(payload)
    archive = GatewayResponse.model_validate(payload).result
    assert archive["state"] == "verified"
    assert Path(archive["path"]).is_file()
    assert archive["receipt"] is not None

    preview_request = dict(verify, request_id="f1f1f1f1-f1f1-4f1f-8f1f-f1f1f1f1f1f1",
                           operation="cleanup.preview", expected_revision=None,
                           params={"verification_id": evidence["id"],
                                   "final_decision_id": decision["decision_id"],
                                   "archive_id": archive["id"]})
    code, payload = _invoke(store, preview_request, tmp_path, capsys)
    assert code == 0, json.dumps(payload)
    preview = GatewayResponse.model_validate(payload).result
    assert preview["blocked_reasons"] == []
    assert preview["expires_on_change"] is True

    confirm_request = dict(verify, request_id="f2f2f2f2-f2f2-4f2f-8f2f-f2f2f2f2f2f2",
                           operation="cleanup.confirm",
                           params={"preview_token": preview["token"],
                                   "operator": "operator", "reason": "accepted"})
    code, payload = _invoke(store, confirm_request, tmp_path, capsys)
    assert code == 0, json.dumps(payload)
    closure = GatewayResponse.model_validate(payload).result
    assert closure["status"]["run"]["finally_finished"] is True
    assert Path(closure["receipt"]["path"]).is_file()

    # A failed proof stays failed; an explicit override preserves the original
    # failure instead of relabelling it as success.
    git(repo, "checkout", "-b", "feature/late")
    (repo / "late.py").write_text("late = True\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "late")
    late = head(repo)
    git(repo, "checkout", "main")
    acceptance2 = capture_acceptance(
        "acc-2", "operator", repo, baseline_commit=target_commit, candidate_commit=late,
        original_target=capture_original_target(repo, "main"))
    atomic_write(run_dir / "delivery-acceptance.json", acceptance2.model_dump_json())
    verify2 = dict(verify, request_id="dddddddd-dddd-4ddd-8ddd-dddddddddddd",
                   params={"acceptance_id": "acc-2", "target_ref": "main"})
    code, payload = _invoke(store, verify2, tmp_path, capsys)
    assert code == 0, payload
    failed = GatewayResponse.model_validate(payload).result
    assert failed["proof"] == "failed"
    review2 = dict(review, review_id="review-acc-2", evidence_id=failed["id"])
    atomic_write(run_dir / "impact-review.json", json.dumps(review2))
    decide2 = dict(verify2, request_id="eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
                   operation="integration.decide",
                   params={"verification_id": failed["id"], "review_id": "review-acc-2",
                           "action": "accept_as_is", "overrides_integration_proof": True,
                           "reason": "operator accepts the known deviation",
                           "operator": "operator"})
    code, payload = _invoke(store, decide2, tmp_path, capsys)
    assert code == 0, payload
    overridden = json.loads((run_dir / "final-decision.json").read_text(encoding="utf-8"))
    assert overridden["overrides_integration_proof"] is True
    assert overridden["action"] == "accept_as_is"
    retained = json.loads((run_dir / "integration-evidence.json").read_text(encoding="utf-8"))
    assert retained["proof_kind"] == "failed"


def test_reopen_retains_declared_workers_only(tmp_path, capsys):
    import hashlib

    from orch.git_ops import git, head

    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "Test")
    (repo / "base.txt").write_text("base\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "base")
    base = head(repo)
    store, plan = _gateway_run(tmp_path, repo)
    write_markdown(plan / "manifest.md", Manifest(
        slug="demo", branch="feature/demo", workers=[
            WorkerSpec(id="w1", title="one", instruction="workers/w1.md",
                       allowed_paths=["src/one/**"], continuation="retain_complete",
                       retained_handover="handovers/w1.md", reviewed_commit=base,
                       retained_content_hashes={"src/one/a.py": "a" * 64}),
            WorkerSpec(id="w2", title="two", instruction="workers/w2.md",
                       allowed_paths=["src/two/**"])]))
    atomic_write(plan / "workers" / "w2.md", "# w2\n")
    notes = tmp_path / "notes.md"
    atomic_write(notes, "# Reopen notes\n\nContinue with the follow-up.\n")
    state = store.load("demo-1")
    state.phase = "AWAITING_TEST"
    state.round = 1
    state.workspace = {"repo": str(repo), "feature_path": str(repo),
                       "feature_branch": "feature/demo", "base_sha": base, "workers": {}}
    state.workers = {
        "w1": {"status": "done", "checked": True, "sha": base},
        "w2": {"status": "done", "checked": True, "sha": base}}
    state.approved_hashes = {"plan.md": "b" * 64}
    state = store.save(state)
    digest = hashlib.sha256(notes.read_bytes()).hexdigest()
    request = {
        "version": 1, "request_id": "12121212-1212-4212-8212-121212121212",
        "operation": "workflow.action", "run_id": "demo-1",
        "expected_revision": f"run:demo-1:{state.revision}",
        "params": {"action": "reopen",
                   "notes_document": {"path": str(notes), "sha256": digest}}}
    code, payload = _invoke(store, request, tmp_path, capsys)
    assert code == 0, json.dumps(payload)
    reopened = store.load("demo-1")
    assert reopened.phase == "DISCUSSING"
    assert reopened.round == 2
    assert reopened.workers["w1"]["checked"] is True
    assert reopened.workers["w2"]["checked"] is False
    assert reopened.approved_hashes == {}
    retained = [event for event in store.events("demo-1")
                if event.get("kind") == "feature_reopened"][-1]
    assert retained["retained"] == ["w1"]
    discussion, _body = read_markdown(plan / "discussion.md", Discussion)
    assert discussion.ready is False
    assert (plan / "reopen-2.md").is_file()


def test_investigation_binding_stays_single_across_replay(tmp_path):
    from orch.accounting_audit import (
        evidence_digest,
        investigation_state,
        record_investigation,
    )

    store, _plan = _gateway_run(tmp_path)
    state = store.load("demo-1")
    audit, _ = compute_audit(store, state, candidate_commit="a" * 40)
    assert investigation_state(store, state, audit) == ("absent", None)

    store.event("demo-1", "audit_investigation_intent", audit=audit.audit_id,
                evidence_digest=audit.evidence_digest)
    status, _record = investigation_state(store, store.load("demo-1"), audit)
    assert status == "pending"

    output = store.run_dir("demo-1") / "investigation.md"
    atomic_write(output, "# Investigation\n\nNo unexplained charge.\n")
    store.event("demo-1", "agent_completed", agent="investigator",
                attempt="investigator-1-1")
    status, record = investigation_state(store, store.load("demo-1"), audit)
    assert status == "complete"
    assert record.output_ref == str(output)
    # The investigator's own dispatch evidence never changes the audit binding
    # it was asked to examine.
    assert evidence_digest(store.load("demo-1"), store.events("demo-1")) == audit.evidence_digest

    # A second completion for the same binding is replayed, not re-recorded.
    persisted = json.loads((store.run_dir("demo-1") / "audit-investigation.json")
                           .read_text(encoding="utf-8"))
    assert persisted["evidence_digest"] == audit.evidence_digest
    assert record_investigation(store, store.load("demo-1"), audit,
                                attempt_id="investigator-1-1",
                                output=output).investigation_id == record.investigation_id


def test_record_investigation_identity_is_bound_to_evidence_digest(tmp_path):
    store = StateStore(tmp_path / "state")
    state = RunState(run_id="demo-1", slug="demo", phase="RUNNING", stage="WORK")
    store.save(state)
    audit, _ = compute_audit(store, state, candidate_commit="a" * 40)
    output = store.run_dir("demo-1") / "investigation.md"
    atomic_write(output, "# Investigation\n")
    record = record_investigation(store, state, audit, attempt_id="investigator-1",
                                  output=output)
    assert record.investigation_id == f"investigation-{audit.evidence_digest[:16]}"
    assert record.output_hash


def test_shared_graph_snapshots_keep_their_contract_semantics(gateway_v1_graph_cases):
    from orch.contracts import GatewayStatus

    snapshots = {role: GatewayStatus.model_validate(case["response"]["result"])
                 for role, case in gateway_v1_graph_cases.items()}
    for role, status in snapshots.items():
        ids = {node.id for node in status.nodes}
        for node in status.nodes:
            assert set(node.predecessor_ids) <= ids, role
            assert node.id not in node.predecessor_ids, role

    fork = snapshots["fork_join"]
    parallel = [node for node in fork.nodes
                if node.kind == "attempt" and node.stage == "REVIEW"]
    assert len(parallel) == 2
    assert {tuple(node.predecessor_ids) for node in parallel} == {("stage-plan",)}
    join = next(node for node in fork.nodes if node.id == "stage-review-1")
    assert join.predecessor_ids == [node.id for node in parallel]

    retry = snapshots["retry"]
    chain = [node for node in retry.nodes if node.kind in {"attempt", "retry"}]
    assert [node.predecessor_ids for node in chain] == [
        ["stage-plan"], ["attempt-code-a1"], ["attempt-code-a2"]]
    assert next(node for node in retry.nodes if node.id == "stage-review-2"
                ).predecessor_ids == ["attempt-code-a3"]

    legacy = snapshots["legacy"]
    assert all(node.predecessor_ids == [] for node in legacy.nodes)
