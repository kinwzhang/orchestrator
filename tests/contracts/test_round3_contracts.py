"""Round-three contract, store and package-validation tests (W01-owned)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from orch.contracts import (
    AccountingAudit,
    CleanupAuthorization,
    ContractError,
    DeliveryAcceptance,
    EvidenceConflictError,
    Handover,
    PackageReadiness,
    PlanningAnswer,
    QaDocument,
    RetainedDoc,
    WorkerSpec,
    approval_hashes,
    detect_approval_changes,
    package_readiness,
    parse_qa_document,
    plan_package_diagnostics,
    redact_secrets,
    render_qa_document,
    validate_plan_package,
    validate_retained_docs,
    write_markdown,
)
from orch.store import StateStore

GATEWAY_FIXTURES = (Path(__file__).resolve().parent / "fixtures" / "gateway_v1")


def make_package(tmp_path: Path, *, ready: bool = True, sections: list[str] | None = None):
    plan = tmp_path / "package"
    (plan / "workers").mkdir(parents=True)
    from orch.contracts import Discussion, FeatureSpec, Manifest, WorkerSpec
    worker = WorkerSpec(id="w1", title="One", instruction="workers/w1.md",
                        allowed_paths=["src/one/**"])
    manifest = Manifest(slug="demo", branch="feature/demo", base_branch="main",
                        workers=[worker])
    write_markdown(plan / "feature.md", FeatureSpec(
        slug="demo", target_project=tmp_path, requirement=plan / "requirement.md"))
    write_markdown(plan / "discussion.md", Discussion(ready=ready))
    write_markdown(plan / "manifest.md", manifest)
    (plan / "requirement.md").write_text("# Requirement\n", encoding="utf-8")
    (plan / "reviewer.md").write_text("# Code reviewer\n", encoding="utf-8")
    (plan / "doc-reviewer.md").write_text("# Docs reviewer\n", encoding="utf-8")
    (plan / "workers" / "w1.md").write_text("# Worker\n", encoding="utf-8")
    template = (Path(__file__).parents[2] / "src/orch/templates/plan.md").read_text(
        encoding="utf-8")
    if sections is not None:
        lines = template.splitlines()
        kept = []
        for line in lines:
            if line.startswith("## ") and line[3:].strip() not in sections:
                continue
            kept.append(line)
        template = "\n".join(kept) + "\n"
    (plan / "plan.md").write_text(template, encoding="utf-8")
    return plan


def test_canonical_template_passes_same_validator(tmp_path):
    plan = make_package(tmp_path)
    manifest = validate_plan_package(plan)
    assert manifest.slug == "demo"
    assert plan_package_diagnostics(plan) == []


def test_missing_plan_section_names_the_file(tmp_path):
    plan = make_package(tmp_path)
    text = (plan / "plan.md").read_text(encoding="utf-8")
    text = text.replace("## Acceptance criteria", "## Something else")
    (plan / "plan.md").write_text(text, encoding="utf-8")
    with pytest.raises(ContractError, match="plan.md.*Acceptance criteria"):
        validate_plan_package(plan)


def test_empty_plan_section_is_an_error(tmp_path):
    plan = make_package(tmp_path)
    text = (plan / "plan.md").read_text(encoding="utf-8")
    text = text.replace("## Risks and continuation\n", "## Risks and continuation\n\n")
    start = text.index("## Risks and continuation")
    text = text[:start] + "## Risks and continuation\n\n"
    (plan / "plan.md").write_text(text, encoding="utf-8")
    with pytest.raises(ContractError, match="Risks and continuation.*empty"):
        validate_plan_package(plan)


def test_draft_mode_reports_unready_without_granting_readiness(tmp_path):
    plan = make_package(tmp_path, ready=False)
    manifest = validate_plan_package(plan, require_ready=False)
    assert manifest.slug == "demo"
    readiness = package_readiness(plan)
    assert isinstance(readiness, PackageReadiness)
    assert readiness.ready is False
    with pytest.raises(ContractError, match="not ready"):
        validate_plan_package(plan)


def test_blocking_questions_fail_readiness(tmp_path):
    plan = make_package(tmp_path)
    from orch.contracts import Discussion
    write_markdown(plan / "discussion.md", Discussion(
        ready=True, blocking_questions=["open scope"]))
    with pytest.raises(ContractError, match="blocking questions"):
        validate_plan_package(plan)


def test_missing_package_file_lists_its_path(tmp_path):
    plan = make_package(tmp_path)
    (plan / "workers" / "w1.md").unlink()
    with pytest.raises(ContractError, match="workers/w1.md"):
        validate_plan_package(plan)


def test_retained_worker_requires_provenance():
    with pytest.raises(ValueError, match="retained_handover"):
        WorkerSpec(id="w1", title="One", instruction="workers/w1.md",
                   allowed_paths=["src/one/**"], continuation="retain_complete")
    worker = WorkerSpec(
        id="w1", title="One", instruction="workers/w1.md",
        allowed_paths=["src/one/**"], continuation="retain_complete",
        retained_handover="/run/handovers/w01.md", reviewed_commit="a" * 40,
        retained_content_hashes={"src/one/x.py": "b" * 64})
    assert worker.continuation == "retain_complete"


def test_retained_worker_rejects_provenance_while_working():
    with pytest.raises(ValueError, match="only valid"):
        WorkerSpec(id="w1", title="One", instruction="workers/w1.md",
                   allowed_paths=["src/one/**"], retained_handover="handover.md")


def test_handover_retained_docs_are_not_new_changes():
    doc = RetainedDoc(path="documentation/guide.md", source_handover="w02.md",
                      source_commit="a" * 40, content_hash="b" * 64)
    with pytest.raises(ValueError, match="not a newly changed file"):
        Handover(agent="w01", round=1, status="done",
                 files_changed=["documentation/guide.md"], docs_changed=[],
                 checks_run=[], retained_docs=[doc])


def test_retained_docs_bind_to_immutable_candidate_content(tmp_path):
    guide = tmp_path / "documentation" / "guide.md"
    guide.parent.mkdir()
    guide.write_text("# Guide\n", encoding="utf-8")
    import hashlib
    digest = hashlib.sha256(guide.read_bytes()).hexdigest()
    doc = RetainedDoc(path="documentation/guide.md", source_handover="w02.md",
                      source_commit="a" * 40, content_hash=digest)
    handover = Handover(agent="w01", round=1, status="done", files_changed=[],
                        docs_changed=[], checks_run=[], retained_docs=[doc])
    assert validate_retained_docs(handover, tmp_path) == [doc]
    guide.write_text("# Changed\n", encoding="utf-8")
    with pytest.raises(ContractError, match="content changed"):
        validate_retained_docs(handover, tmp_path)


def answer(version: int = 1, raw: str = "verbatim\n") -> PlanningAnswer:
    return PlanningAnswer(
        session_id="session-1", question_id="Q004", question_order=4,
        question_text="Question?", answer_version=version, raw_response=raw,
        source="editor", prior_version=(version - 1) or None,
        recorded_at="2026-11-16T00:00:00+00:00", saved_revision="run:r1:1",
        delivery_id=f"d{version}", delivery_state="saved")


def test_qa_roundtrip_preserves_exact_multiline_text():
    raw = "line one\n\nline two\n  indented\n```fenced```\n\nlast\n\n"
    document = QaDocument(entries=[answer(2, raw)],
                          interpretations=["Planner interpretation, separate."])
    parsed = parse_qa_document(render_qa_document(document))
    assert parsed.entries[0].raw_response == raw
    assert parsed.interpretations == ["Planner interpretation, separate."]


def test_qa_length_metadata_detects_tampering():
    text = render_qa_document(QaDocument(entries=[answer()]))
    text = text.replace("- answer_chars: 9", "- answer_chars: 99")
    with pytest.raises(ContractError, match="answer_chars"):
        parse_qa_document(text)


def test_credential_detection_redacts_and_labels():
    text, reasons = redact_secrets(
        "api_key=sk-abcdefghijklmnop\npassword: hunter2\n", ("hunter2",))
    assert "sk-abcdefghijklmnop" not in text
    assert "hunter2" not in text
    assert "[REDACTED" in text
    assert reasons


def test_approval_hash_includes_direct_qa_document(tmp_path):
    plan = make_package(tmp_path)
    (plan / "qa.md").write_text("# Q&A\n", encoding="utf-8")
    from orch.contracts import FeatureSpec, Manifest, read_markdown
    manifest, _ = read_markdown(plan / "manifest.md", Manifest)
    feature, _ = read_markdown(plan / "feature.md", FeatureSpec)
    # The package requirement/Q&A are product inputs named by the plan package.
    manifest.qa_record = "qa.md"
    approved = approval_hashes(plan, manifest, feature)
    assert str((plan / "qa.md").resolve()) in approved
    (plan / "qa.md").write_text("# Q&A changed\n", encoding="utf-8")
    assert any("content changed" in item for item in
               detect_approval_changes(approved, plan, manifest, feature))


def test_store_answer_revision_idempotency_and_conflicts(tmp_path):
    store = StateStore(tmp_path / "state")
    revision = store.answer_revision("r1")
    first = store.save_answer(
        "r1", "Q004", "answer\n", expected_revision=revision, delivery_id="d1",
        source="editor", question_text="Question?")
    assert first.answer_version == 1
    replay = store.save_answer(
        "r1", "Q004", "answer\n", expected_revision=revision, delivery_id="d1",
        source="editor")
    assert replay == first
    with pytest.raises(EvidenceConflictError, match="different content"):
        store.save_answer("r1", "Q004", "other\n", expected_revision=revision,
                          delivery_id="d1", source="editor")
    with pytest.raises(EvidenceConflictError, match="stale answer revision"):
        store.save_answer("r1", "Q004", "v2\n", expected_revision=revision,
                          delivery_id="d2", source="editor")
    current = store.answer_revision("r1")
    second = store.save_answer(
        "r1", "Q004", "v2\n", expected_revision=current, delivery_id="d2",
        source="editor", prior_answer_version=1)
    assert second.answer_version == 2
    assert second.prior_version == 1
    submitted, notice = store.notify_answer("r1", "Q004", 2)
    assert submitted.delivery_state == "submitted"
    assert notice.is_file()
    consumed = store.consume_answer("r1", "Q004", 2)
    assert consumed.delivery_state == "consumed"


def test_store_redacts_configured_secret_before_persistence(tmp_path):
    store = StateStore(tmp_path / "state")
    saved = store.save_answer(
        "r1", "Q005", "my secret is swordfish\n",
        expected_revision=store.answer_revision("r1"), delivery_id="d1",
        source="chat", secret_values=("swordfish",))
    assert saved.redacted is True
    assert "swordfish" not in saved.raw_response
    assert not any("swordfish" in path.read_text(encoding="utf-8")
                   for path in (tmp_path / "state").rglob("*") if path.is_file())


def test_closure_records_reject_unsafe_shapes():
    with pytest.raises(ValueError, match="path"):
        DeliveryAcceptance(
            acceptance_id="a", actor="o", candidate_commit="b" * 40,
            baseline_commit="c" * 40, original_target_ref="main",
            product_paths=[{"path": "relative.md", "content_hash": "d" * 64}])
    with pytest.raises(ValueError, match="verified archive"):
        from orch.contracts import ArchiveReceipt
        ArchiveReceipt(archive_id="a", state="verified", accepted_commit="b" * 40,
                       target_commit="c" * 40)
    with pytest.raises(ValueError, match="rationale"):
        from orch.contracts import FinalDecision
        FinalDecision(decision_id="d", actor="o", acceptance_id="a",
                      target_commit="b" * 40, evidence_id="e", review_id="r",
                      action="accept_as_is", rationale="",
                      overrides_integration_proof=True)


def test_accounting_and_cleanup_records_are_typed():
    audit = AccountingAudit(
        audit_id="audit-1", candidate_commit="a" * 40, state_revision=3,
        evidence_digest="b" * 64, result="clean")
    assert audit.discrepancies == []
    authorization = CleanupAuthorization(
        authorization_id="auth-1", actor="operator", verification_id="v1",
        final_decision_id="f1", archive_id="a1", preview_token="token")
    assert authorization.expires_on_change is True


def test_gateway_fixtures_cover_every_operation(gateway_v1_cases, gateway_v1_streams):
    from orch.contracts import GATEWAY_OPERATIONS
    covered = {value["request"]["operation"] for value in gateway_v1_cases.values()}
    covered |= {value["request"]["operation"] for value in gateway_v1_streams.values()}
    assert set(GATEWAY_OPERATIONS) <= covered


def test_gateway_fixture_files_exist():
    assert (GATEWAY_FIXTURES / "cases.json").is_file()
    assert (GATEWAY_FIXTURES / "streams.json").is_file()
    assert (GATEWAY_FIXTURES / "fake_cli.py").is_file()
    for name in ("request.schema.json", "response.schema.json", "event.schema.json",
                 "graph.schema.json"):
        schema = json.loads((GATEWAY_FIXTURES / name).read_text(encoding="utf-8"))
        assert schema["type"] == "object"
        assert "properties" in schema


def test_archive_destination_uses_config_precedence_and_relative_resolution(tmp_path):
    from orch.config import resolve_config
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".orch.toml").write_text(
        'archive_destination = "archives"\n'
        '[models.worker]\nmodel = "repo/coder"\nreasoning = "low"\n', encoding="utf-8")
    resolution = resolve_config(repo, global_path=tmp_path / "none.toml")
    assert resolution.config.archive_destination == (repo / "archives").resolve()
    assert resolution.config.models.resolve("worker").model == "repo/coder"


def test_role_adapter_defaults_and_inheritance():
    from orch.contracts import ModelSpec, RoleModels
    models = RoleModels(planner=ModelSpec(model="p"), worker=ModelSpec(model="w"),
                        code_reviewer=ModelSpec(model="r"))
    assert models.adapter_for("planner") == "codex"
    assert models.adapter_for("worker") == "opencode"
    assert models.adapter_for("replacement") == "opencode"
    assert models.adapter_for("investigator") == "opencode"
    assert models.adapter_for("final_impact") == "opencode"
    explicit = RoleModels(planner=ModelSpec(model="p", adapter="opencode"),
                          worker=ModelSpec(model="w", adapter="codex"))
    assert explicit.adapter_for("planner") == "opencode"
    assert explicit.adapter_for("replacement") == "codex"
    # The six-role preference surface is unchanged while the new roles are configurable.
    from orch.config import ROLE_NAMES
    assert "investigator" not in ROLE_NAMES
    assert "final_impact" not in ROLE_NAMES


def test_investigator_and_impact_inherit_reviewer_defaults():
    from orch.contracts import ModelSpec, RoleModels
    models = RoleModels(code_reviewer=ModelSpec(model="reviewer", reasoning="high"))
    assert models.resolve("investigator") == models.resolve("code_reviewer")
    assert models.resolve("final_impact") == models.resolve("code_reviewer")


def test_store_closure_record_roundtrip(tmp_path):
    store = StateStore(tmp_path / "state")
    from orch.contracts import FinalDecision
    decision = FinalDecision(decision_id="d1", actor="operator", acceptance_id="a1",
                             target_commit="b" * 40, evidence_id="e1", review_id="r1",
                             action="accept_as_is", rationale="explicit",
                             overrides_integration_proof=True)
    path = store.save_record("r1", "final_decision", decision)
    assert path.is_file()
    loaded = store.load_record("r1", "final_decision")
    assert loaded["decision_id"] == "d1"
    assert loaded["overrides_integration_proof"] is True
