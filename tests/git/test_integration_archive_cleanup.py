"""Integration proof, external archive and owned cleanup evidence."""

import json
import os
import subprocess
import tarfile
from pathlib import Path

import pytest

from orch.archival import ArchiveError, ArchiveManager
from orch.contracts import (
    FeatureSpec,
    IntegrationEvidence,
    Manifest,
    WorkerSpec,
)
from orch.git_ops import (
    GitError,
    GitWorkspace,
    LeaseBusy,
    RepositoryLease,
    build_final_decision,
    capture_acceptance,
    capture_original_target,
    git,
    head,
    product_paths,
    verify_delivery,
)


def command(path, *args):
    return git(path, *args).strip()


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "project with spaces"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    command(repo, "config", "user.name", "Orch Test")
    command(repo, "config", "user.email", "orch@example.invalid")
    (repo / "old.txt").write_text("initial\n")
    (repo / "README.md").write_text("initial\n")
    command(repo, "add", ".")
    command(repo, "commit", "-m", "initial")
    return repo


def setup(repo, tmp_path):
    manager = GitWorkspace(repo, tmp_path / "runs" / "test-run")
    feature = FeatureSpec(slug="demo", target_project=repo, requirement=repo / "requirement.md")
    manifest = Manifest(
        slug="demo",
        branch="feature/demo",
        workers=[
            WorkerSpec(
                id="w01",
                title="one",
                instruction="workers/w01.md",
                allowed_paths=["one/**", "README.md", "old.txt", "script.sh", "link"],
            )
        ],
    )
    record = manager.prepare(feature, manifest)
    return manager, record


def accepted_candidate(
    manager,
    record,
    writer,
    message="orch: w01 implementation",
    allowed=None,
):
    worker = record.workers["w01"]
    writer(worker.path)
    allowed = allowed or ["README.md", "old.txt"]
    sha = manager.commit_worker(worker, manager.inspect_changes(worker, allowed_paths=allowed))
    candidate = manager.build_candidate({"w01": sha}, head(record.feature_path))
    return candidate


def acceptance_for(repo, record, candidate):
    return capture_acceptance(
        "accept-1",
        "operator",
        repo,
        baseline_commit=record.base_sha,
        candidate_commit=candidate.sha,
        original_target=capture_original_target(repo, "main"),
    )


# ---------------------------------------------------------------------------
# FIFO repository lease
# ---------------------------------------------------------------------------

def test_lease_is_first_come_first_served(repo):
    lease = RepositoryLease(Path(command(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve())
    first = lease.request("run-1", "build-candidate")
    second = lease.request("run-2", "promote-candidate")
    third = lease.request("run-1", "cleanup")
    assert lease.try_acquire(second) is False
    assert lease.try_acquire(first) is True
    assert lease.try_acquire(second) is False
    lease.release(first)
    assert lease.try_acquire(second) is True
    assert lease.try_acquire(third) is False
    lease.release(second)
    assert lease.try_acquire(third) is True
    lease.release(third)
    history = lease.status()["history"]
    outcomes = [entry["outcome"] for entry in history]
    assert outcomes.count("acquired") == 3
    assert outcomes.count("released") == 3


def test_lease_refuses_busy_and_requires_evidence_to_recover(repo):
    lease = RepositoryLease(Path(command(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve())
    other = RepositoryLease(lease.common_dir)
    ticket = lease.request("run-1", "merge")
    assert lease.try_acquire(ticket) is True
    blocked = other.request("run-2", "cleanup")
    assert other.try_acquire(blocked) is False
    with pytest.raises(LeaseBusy), other.acquire("run-2", "cleanup"):
        pass
    with pytest.raises(GitError, match="evidence"):
        lease.recover_abandoned(ticket.ticket_id, "  ")
    recovered = lease.recover_abandoned(
        ticket.ticket_id, "journal shows the owner operation was interrupted"
    )
    assert recovered.outcome == "expired"
    assert other.try_acquire(blocked) is True
    other.release(blocked)


def test_shared_git_mutations_record_lease_tickets(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    history = manager.lease.status()["history"]
    assert any(entry["operation_id"] == "prepare" for entry in history)
    candidate = manager.build_candidate({}, head(record.feature_path))
    manager.promote_candidate(candidate, head(record.feature_path))
    history = manager.lease.status()["history"]
    assert any(entry["operation_id"] == "build-candidate" for entry in history)
    assert any(entry["operation_id"] == "promote-candidate" for entry in history)


# ---------------------------------------------------------------------------
# Acceptance and integration proof
# ---------------------------------------------------------------------------

def test_product_paths_exclude_orchestration_evidence(repo, tmp_path):
    _manager, record = setup(repo, tmp_path)
    worker = record.workers["w01"]

    def writer(path):
        (path / "README.md").write_text("delivered\n")
        (path / ".plans").mkdir()
        (path / ".plans" / "handover.md").write_text("not product work\n")
        command(path, "add", "-A")
        command(path, "commit", "-m", "manual")

    writer(worker.path)
    sha = command(worker.path, "rev-parse", "HEAD")
    paths = product_paths(repo, record.base_sha, sha)
    assert [Path(entry.path).name for entry in paths] == ["README.md"]
    assert all(Path(entry.path).is_absolute() for entry in paths)
    assert paths[0].content_hash
    assert sha


def test_fast_forward_and_merge_integration_prove_ancestry(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    candidate = accepted_candidate(
        manager, record, lambda path: (path / "README.md").write_text("delivered\n")
    )
    acceptance = acceptance_for(repo, record, candidate)
    command(repo, "merge", "--ff-only", candidate.sha)
    evidence = verify_delivery(repo, acceptance, "main")
    assert evidence.proof_kind == "ancestry"
    assert evidence.reasons == []
    assert evidence.target_commit == head(repo)


def test_squash_and_cherry_pick_prove_tree_equivalence(repo, tmp_path):
    manager, record = setup(repo, tmp_path)

    def writer(path):
        (path / "README.md").write_text("rewritten content\n")
        (path / "old.txt").unlink()
        os.symlink("README.md", path / "link")

    candidate = accepted_candidate(
        manager, record, writer, allowed=["README.md", "old.txt", "link"]
    )
    acceptance = acceptance_for(repo, record, candidate)
    command(repo, "merge", "--squash", candidate.sha)
    command(repo, "commit", "-m", "operator squash")
    evidence = verify_delivery(repo, acceptance, "main")
    assert evidence.proof_kind == "tree_equivalence", evidence.reasons
    assert evidence.reasons == []
    modes = {Path(entry.path).name: entry for entry in evidence.delivered_paths}
    assert modes["link"].mode == "120000"
    assert modes["old.txt"].deleted is True


def test_missing_or_changed_delivery_fails_without_relabelling(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    candidate = accepted_candidate(
        manager, record, lambda path: (path / "README.md").write_text("delivered\n")
    )
    acceptance = acceptance_for(repo, record, candidate)
    missing = verify_delivery(repo, acceptance, "main")
    assert missing.proof_kind == "failed"
    assert any("content differs" in reason for reason in missing.reasons)

    command(repo, "merge", "--ff-only", candidate.sha)
    (repo / "README.md").write_text("changed after integration\n")
    command(repo, "add", "README.md")
    command(repo, "commit", "-m", "later edit")
    changed = verify_delivery(repo, acceptance, "main")
    assert changed.proof_kind == "ancestry", changed.reasons
    moved = verify_delivery(
        repo, acceptance, "main", previous=missing.model_copy(update={"target_commit": "1" * 40})
    )
    assert moved.proof_kind == "failed"
    assert any("Target commit changed" in reason for reason in moved.reasons)


def test_mode_deletion_and_symlink_differences_fail_tree_equivalence(repo, tmp_path):
    manager, record = setup(repo, tmp_path)

    def writer(path):
        (path / "script.sh").write_text("#!/bin/sh\necho ok\n")
        os.chmod(path / "script.sh", 0o755)
        (path / "old.txt").unlink()
        os.symlink("script.sh", path / "link")

    worker = record.workers["w01"]
    writer(worker.path)
    sha = manager.commit_worker(
        worker,
        manager.inspect_changes(worker, allowed_paths=["script.sh", "old.txt", "link"]),
    )
    candidate = manager.build_candidate({"w01": sha}, head(record.feature_path))
    acceptance = acceptance_for(repo, record, candidate)
    command(repo, "merge", "--squash", candidate.sha)
    command(repo, "commit", "-m", "operator squash")
    os.chmod(repo / "script.sh", 0o644)
    command(repo, "add", "script.sh")
    command(repo, "commit", "-m", "mode drift")
    evidence = verify_delivery(repo, acceptance, "main")
    assert evidence.proof_kind == "failed"
    assert any("mode differs" in reason for reason in evidence.reasons)


def test_retarget_and_unresolvable_target_are_explicit(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    candidate = accepted_candidate(
        manager, record, lambda path: (path / "README.md").write_text("delivered\n")
    )
    acceptance = acceptance_for(repo, record, candidate)
    command(repo, "branch", "other", "main")
    retarget = verify_delivery(repo, acceptance, "other")
    assert retarget.proof_kind == "failed"
    assert any("explicit target choice" in reason for reason in retarget.reasons)
    assert verify_delivery(repo, acceptance, "other", allow_retarget=True)
    missing = verify_delivery(repo, acceptance, "absent-branch")
    assert missing.proof_kind == "failed"


def test_accept_as_is_override_is_terminal_and_keeps_failure(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    candidate = accepted_candidate(
        manager, record, lambda path: (path / "README.md").write_text("delivered\n")
    )
    acceptance = acceptance_for(repo, record, candidate)
    evidence = verify_delivery(repo, acceptance, "main")
    with pytest.raises(GitError, match="rationale"):
        build_final_decision(
            "decision-1", "operator", acceptance, evidence, "review-1",
            action="accept_as_is", rationale="", overrides_integration_proof=True,
        )
    decision = build_final_decision(
        "decision-1", "operator", acceptance, evidence, "review-1",
        action="accept_as_is",
        rationale="Operator accepts the retained failed proof after review",
        overrides_integration_proof=True,
    )
    assert decision.overrides_integration_proof is True
    assert evidence.proof_kind == "failed"


# ---------------------------------------------------------------------------
# External archives
# ---------------------------------------------------------------------------

def archive_inputs(tmp_path, record):
    record.feature_path.joinpath(".plans").mkdir(exist_ok=True)
    evidence = tmp_path / "runs" / "test-run" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "handover.md").write_text("# handover\n")
    os.symlink("handover.md", evidence / "latest.md")
    (evidence / "script.sh").write_text("#!/bin/sh\n")
    os.chmod(evidence / "script.sh", 0o755)
    return {
        "plan": record.feature_path / ".plans",
        "run": evidence,
    }


def test_archive_is_external_verified_and_recoverable(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    candidate = accepted_candidate(
        manager, record, lambda path: (path / "README.md").write_text("delivered\n")
    )
    record.feature_path.joinpath(".plans").mkdir(exist_ok=True)
    record.feature_path.joinpath(".plans", "plan.md").write_text("# plan\n")
    inputs = archive_inputs(tmp_path, record)
    destination = tmp_path / "archives"
    archive = ArchiveManager(manager.run_dir, repo)
    receipt = archive.create(
        "run-1",
        destination,
        inputs,
        accepted_commit=candidate.sha,
        target_commit=record.base_sha,
        retained_commits=[candidate.sha],
    )
    assert receipt.state == "verified"
    assert receipt.verification_complete is True
    assert Path(receipt.path).parent == destination
    assert {entry.path for entry in receipt.entries} >= {
        "evidence/run/handover.md",
        "evidence/run/latest.md",
        "evidence/run/script.sh",
        "evidence/plan/plan.md",
        "git/accepted.bundle",
    }
    assert archive.verify(receipt).state == "verified"
    # A resumed transaction reuses the verified publication.
    assert archive.resume(receipt.archive_id).inventory_hash == receipt.inventory_hash
    with tarfile.open(receipt.path, "r:gz") as bundle:
        link = bundle.getmember("evidence/run/latest.md")
        assert link.issym() and link.linkname == "handover.md"
        script = bundle.getmember("evidence/run/script.sh")
        assert script.mode & 0o111
    manifest = archive.write_closure_manifest(
        receipt, decisions={"final_decision": "decision-1"}, run_id="run-1"
    )
    assert json.loads(manifest.read_text())["inventory_hash"] == receipt.inventory_hash
    with pytest.raises(ArchiveError, match="immutable"):
        archive.write_closure_manifest(
            receipt, decisions={"final_decision": "different"}, run_id="run-1"
        )
    append = archive.append_completion_receipt(receipt, {"cleanup": "complete"})
    assert "cleanup" in append.read_text()


def test_archive_rejects_destination_inside_source_and_detects_corruption(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    candidate = accepted_candidate(
        manager, record, lambda path: (path / "README.md").write_text("delivered\n")
    )
    inputs = archive_inputs(tmp_path, record)
    archive = ArchiveManager(manager.run_dir, repo)
    with pytest.raises(ArchiveError, match="inside a cleaned location"):
        archive.create(
            "run-1",
            repo / "archives",
            inputs,
            accepted_commit=candidate.sha,
            target_commit=record.base_sha,
        )
    receipt = archive.create(
        "run-1",
        tmp_path / "archives",
        inputs,
        accepted_commit=candidate.sha,
        target_commit=record.base_sha,
    )
    data = Path(receipt.path).read_bytes()
    Path(receipt.path).write_bytes(data[:-20])
    with pytest.raises(ArchiveError):
        archive.verify(receipt)
    assert Path(receipt.path).exists()


def test_archive_resume_after_failed_publication(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    candidate = accepted_candidate(
        manager, record, lambda path: (path / "README.md").write_text("delivered\n")
    )
    inputs = archive_inputs(tmp_path, record)
    destination = tmp_path / "archives"
    destination.mkdir()
    archive = ArchiveManager(manager.run_dir, repo)
    receipt = archive.create(
        "run-1",
        destination,
        inputs,
        accepted_commit=candidate.sha,
        target_commit=record.base_sha,
        archive_id="fixed",
    )
    Path(receipt.path).unlink()
    resumed = archive.resume("fixed")
    assert resumed.state == "verified"
    assert Path(resumed.path).exists()


# ---------------------------------------------------------------------------
# Cleanup authorization and owned-only deletion
# ---------------------------------------------------------------------------

def cleanup_fixture(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    candidate = accepted_candidate(
        manager, record, lambda path: (path / "README.md").write_text("delivered\n")
    )
    acceptance = acceptance_for(repo, record, candidate)
    command(repo, "merge", "--ff-only", candidate.sha)
    evidence = verify_delivery(repo, acceptance, "main")
    decision = build_final_decision(
        "decision-1", "operator", acceptance, evidence, "review-1",
        action="accept_as_is", rationale="Verified ancestry and operator review",
    )
    record.feature_path.joinpath(".plans").mkdir(exist_ok=True)
    record.feature_path.joinpath(".plans", "plan.md").write_text("# approved plan\n")
    inputs = archive_inputs(tmp_path, record)
    receipt = ArchiveManager(manager.run_dir, repo).create(
        "run-1",
        tmp_path / "archives",
        inputs,
        accepted_commit=candidate.sha,
        target_commit=evidence.target_commit,
    )
    return manager, record, acceptance, evidence, decision, receipt


def test_cleanup_preview_blocks_dirty_and_unverified_resources(repo, tmp_path):
    manager, record, _acceptance, evidence, decision, receipt = cleanup_fixture(repo, tmp_path)
    (record.workers["w01"].path / "unfinished.txt").write_text("partial")
    preview = manager.preview_cleanup(
        evidence, decision, receipt.state, receipt.verification_complete,
        archive_id=receipt.archive_id,
    )
    assert any("unfinished or dirty" in reason for reason in preview.blocked_reasons)
    with pytest.raises(GitError, match="blocked"):
        manager.authorize_cleanup(preview, "operator", archive_id=receipt.archive_id)
    (record.workers["w01"].path / "unfinished.txt").unlink()
    unverified = manager.preview_cleanup(
        evidence, decision, "failed", False, archive_id=receipt.archive_id
    )
    assert any("verified archive" in reason for reason in unverified.blocked_reasons)


def test_cleanup_executes_owned_resources_and_retains_feature_and_main(repo, tmp_path):
    manager, record, _acceptance, evidence, decision, receipt = cleanup_fixture(repo, tmp_path)
    preview = manager.preview_cleanup(
        evidence, decision, receipt.state, receipt.verification_complete,
        archive_id=receipt.archive_id,
    )
    assert preview.blocked_reasons == []
    authorization = manager.authorize_cleanup(
        preview, "operator", archive_id=receipt.archive_id
    )
    result = manager.execute_cleanup(
        authorization,
        evidence,
        decision,
        receipt,
    )
    assert result["status"] == "complete"
    assert not record.workers["w01"].path.exists()
    assert record.feature_path.exists()
    assert command(repo, "branch", "--show-current") == "main"
    assert command(repo, "show-ref", "--verify", "refs/heads/main")
    assert manager.cleanup_is_finished(authorization)
    # Replay is safe and never claims a fresh deletion.
    again = manager.execute_cleanup(
        authorization,
        evidence,
        decision,
        receipt,
    )
    assert again["status"] == "complete"
    assert json.loads((manager.run_dir / "cleanup-intents.json").read_text())
    assert json.loads((manager.run_dir / "cleanup-results.json").read_text())


def test_cleanup_authorization_expires_when_refs_or_target_move(repo, tmp_path):
    manager, record, _acceptance, evidence, decision, receipt = cleanup_fixture(repo, tmp_path)
    preview = manager.preview_cleanup(
        evidence, decision, receipt.state, receipt.verification_complete,
        archive_id=receipt.archive_id,
    )
    authorization = manager.authorize_cleanup(
        preview, "operator", archive_id=receipt.archive_id
    )
    (repo / "later.txt").write_text("target moved\n")
    command(repo, "add", "later.txt")
    command(repo, "commit", "-m", "operator follow-up")
    with pytest.raises(GitError, match="stale|expired|moved"):
        manager.execute_cleanup(
            authorization,
            evidence,
            decision,
            receipt,
        )
    assert record.workers["w01"].path.exists()


def test_failed_proof_requires_explicit_override_before_cleanup(repo, tmp_path):
    manager, _record, acceptance, evidence, _decision, receipt = cleanup_fixture(repo, tmp_path)
    failed = IntegrationEvidence.model_validate(
        evidence.model_copy(
            update={"proof_kind": "failed", "reasons": ["integration missing"]}
        ).model_dump()
    )
    strict = build_final_decision(
        "decision-2", "operator", acceptance, failed, "review-2",
        action="accept_as_is", rationale="Rejected without override",
    )
    preview = manager.preview_cleanup(
        failed, strict, receipt.state, receipt.verification_complete,
        archive_id=receipt.archive_id,
    )
    assert any("explicit accept-as-is override" in reason for reason in preview.blocked_reasons)


def test_cleanup_rejects_unowned_resources_and_original_root(repo, tmp_path):
    manager, record, _acceptance, evidence, decision, receipt = cleanup_fixture(repo, tmp_path)
    preview = manager.preview_cleanup(
        evidence, decision, receipt.state, receipt.verification_complete,
        archive_id=receipt.archive_id,
    )
    authorization = manager.authorize_cleanup(
        preview, "operator", archive_id=receipt.archive_id
    )
    forged = authorization.model_copy(
        update={
            "resources": [
                *authorization.resources,
                type(authorization.resources[0])(
                    id="worktree:unowned",
                    kind="worktree",
                    path=str(tmp_path / "foreign"),
                    ref="feature/foreign",
                    head="0" * 40,
                ),
            ]
        }
    )
    with pytest.raises(GitError, match="expired"):
        manager.execute_cleanup(
            forged,
            evidence,
            decision,
            receipt,
        )
    assert record.workers["w01"].path.exists()


def test_cleanup_retains_resources_when_archive_is_not_verified(repo, tmp_path):
    manager, record, _acceptance, evidence, decision, receipt = cleanup_fixture(repo, tmp_path)
    with pytest.raises(GitError, match="verified archive"):
        manager.execute_cleanup(
            manager.authorize_cleanup(
                manager.preview_cleanup(
                    evidence, decision, receipt.state, receipt.verification_complete,
                    archive_id=receipt.archive_id,
                ),
                "operator",
                archive_id=receipt.archive_id,
            ),
            evidence,
            decision,
            receipt.model_copy(update={"state": "failed", "verification_complete": False}),
        )
    assert record.workers["w01"].path.exists()


def test_archive_adopts_published_file_and_records_removal_evidence(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    candidate = accepted_candidate(
        manager, record, lambda path: (path / "README.md").write_text("delivered\n")
    )
    inputs = archive_inputs(tmp_path, record)
    archive = ArchiveManager(manager.run_dir, repo)
    receipt = archive.create(
        "run-1",
        tmp_path / "archives",
        inputs,
        accepted_commit=candidate.sha,
        target_commit=record.base_sha,
        archive_id="adopted",
    )
    sidecar = Path(receipt.path).with_name(Path(receipt.path).name + ".inventory.json")
    sidecar.unlink()
    resumed = archive.resume("adopted")
    assert resumed.state == "verified"
    assert sidecar.exists()
    archive.record_removal_intent(
        "adopted", "cleanup-1", [{"id": "worktree:worker-w01"}]
    )
    archive.record_removal_result(
        "adopted", "cleanup-1", [{"id": "worktree:worker-w01", "outcome": "removed"}]
    )
    state = json.loads((manager.run_dir / "archive-adopted.removals.json").read_text())
    assert state["intents"][0]["authorization_id"] == "cleanup-1"
    assert state["results"][0]["outcomes"][0]["outcome"] == "removed"


# ---------------------------------------------------------------------------
# Additional acceptance coverage
# ---------------------------------------------------------------------------

def prepare_named(repo, tmp_path, slug, run_name):
    manager = GitWorkspace(repo, tmp_path / "runs" / run_name)
    feature = FeatureSpec(slug=slug, target_project=repo, requirement=repo / "requirement.md")
    manifest = Manifest(
        slug=slug,
        branch=f"feature/{slug}",
        workers=[
            WorkerSpec(
                id="w01",
                title="one",
                instruction="workers/w01.md",
                allowed_paths=["one/**", "README.md", "old.txt", "script.sh", "link"],
            )
        ],
    )
    return manager, manager.prepare(feature, manifest)


def test_merge_commit_proves_ancestry(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    candidate = accepted_candidate(
        manager, record, lambda path: (path / "README.md").write_text("delivered\n")
    )
    acceptance = acceptance_for(repo, record, candidate)
    command(repo, "merge", "--no-ff", "-m", "operator merge", candidate.sha)
    evidence = verify_delivery(repo, acceptance, "main")
    assert evidence.proof_kind == "ancestry", evidence.reasons
    assert evidence.reasons == []


def test_cherry_pick_proves_tree_equivalence(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    candidate = accepted_candidate(
        manager, record, lambda path: (path / "README.md").write_text("cherry content\n")
    )
    acceptance = acceptance_for(repo, record, candidate)
    (repo / "operator.txt").write_text("divergent target\n")
    command(repo, "add", "operator.txt")
    command(repo, "commit", "-m", "divergent target edit")
    command(repo, "cherry-pick", candidate.sha)
    evidence = verify_delivery(repo, acceptance, "main")
    assert evidence.proof_kind == "tree_equivalence", evidence.reasons
    assert evidence.reasons == []


def test_overlapping_target_edit_fails_tree_equivalence(repo, tmp_path):
    manager, record = setup(repo, tmp_path)
    candidate = accepted_candidate(
        manager, record, lambda path: (path / "README.md").write_text("delivered\n")
    )
    acceptance = acceptance_for(repo, record, candidate)
    command(repo, "merge", "--squash", candidate.sha)
    command(repo, "commit", "-m", "operator squash")
    (repo / "README.md").write_text("operator follow-up\n")
    command(repo, "add", "README.md")
    command(repo, "commit", "-m", "overlapping edit")
    evidence = verify_delivery(repo, acceptance, "main")
    assert evidence.proof_kind == "failed"
    assert any("content differs" in reason for reason in evidence.reasons)


def test_cleanup_refuses_branch_not_recoverable_from_archive(repo, tmp_path):
    manager, record, _acceptance, evidence, decision, receipt = cleanup_fixture(repo, tmp_path)
    worker = record.workers["w01"]
    (worker.path / "unintegrated.txt").write_text("not archived\n")
    command(worker.path, "add", "unintegrated.txt")
    command(worker.path, "commit", "-m", "unintegrated work")
    preview = manager.preview_cleanup(
        evidence, decision, receipt.state, receipt.verification_complete,
        archive_id=receipt.archive_id,
    )
    authorization = manager.authorize_cleanup(
        preview, "operator", archive_id=receipt.archive_id
    )
    with pytest.raises(GitError, match="not recoverable"):
        manager.execute_cleanup(authorization, evidence, decision, receipt)
    assert worker.path.exists()
    assert command(worker.path, "rev-parse", "HEAD") in {
        entry.head for entry in authorization.resources if entry.kind == "branch"
    }


def test_cleanup_removes_feature_resource_only_when_explicitly_included(repo, tmp_path):
    manager, record, _acceptance, evidence, decision, receipt = cleanup_fixture(repo, tmp_path)
    plans = record.feature_path / ".plans"
    (plans / "plan.md").unlink()
    plans.rmdir()
    preview = manager.preview_cleanup(
        evidence, decision, receipt.state, receipt.verification_complete,
        archive_id=receipt.archive_id, include_feature=True,
    )
    assert preview.blocked_reasons == []
    assert any(item.ref == record.feature_branch for item in preview.resources)
    authorization = manager.authorize_cleanup(
        preview, "operator", archive_id=receipt.archive_id
    )
    result = manager.execute_cleanup(authorization, evidence, decision, receipt)
    assert result["status"] == "complete"
    assert not record.feature_path.exists()
    assert subprocess.run(
        ["git", "-C", str(repo), "show-ref", "--verify", f"refs/heads/{record.feature_branch}"],
        check=False,
        capture_output=True,
    ).returncode != 0
    assert command(repo, "show-ref", "--verify", "refs/heads/main")


def test_two_developments_own_separate_resources_and_share_one_lease(repo, tmp_path):
    manager_a, record_a = prepare_named(repo, tmp_path, "alpha", "run-a")
    manager_b, record_b = prepare_named(repo, tmp_path, "beta", "run-b")
    assert record_a.feature_path != record_b.feature_path
    assert record_a.workers["w01"].path != record_b.workers["w01"].path
    a_paths = {entry["path"] for entry in manager_a.owned["resources"].values()}
    b_paths = {entry["path"] for entry in manager_b.owned["resources"].values()}
    a_branches = {entry["branch"] for entry in manager_a.owned["resources"].values()}
    b_branches = {entry["branch"] for entry in manager_b.owned["resources"].values()}
    assert not a_paths & b_paths
    assert not a_branches & b_branches
    history = manager_b.lease.status()["history"]
    assert {entry["run_id"] for entry in history} >= {"run-a", "run-b"}

