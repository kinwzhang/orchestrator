"""Git workspaces owned by one run; no operation promotes changes beyond its feature."""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import socket
import subprocess
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import portalocker

from orch.contracts import (
    ArchiveReceipt,
    CleanupAuthorization,
    CleanupResource,
    DeliveryAcceptance,
    FeatureSpec,
    FinalDecision,
    IntegrationEvidence,
    Manifest,
    ProductPath,
    RepositoryOperation,
    matches,
    safe_relative,
    within,
)
from orch.store import atomic_write


class GitError(RuntimeError):
    """Git infrastructure or workspace validation failed."""


@dataclass
class ConflictRecord:
    path: str
    operation: str
    target_head: str
    source_commits: list[str]
    paths: list[str]


class GitConflict(GitError):
    def __init__(self, record: ConflictRecord):
        self.record = record
        super().__init__(f"{record.operation} conflict in {record.path}: {', '.join(record.paths)}")


@dataclass
class WorkerWorkspace:
    id: str
    path: Path
    branch: str
    baseline_sha: str

    def to_dict(self) -> dict:
        return {**asdict(self), "path": str(self.path)}

    @classmethod
    def from_dict(cls, value: dict):
        return cls(**{**value, "path": Path(value["path"])})


@dataclass
class WorkspaceRecord:
    repo: Path
    feature_path: Path
    feature_branch: str
    base_sha: str
    workers: dict[str, WorkerWorkspace] = field(default_factory=dict)

    @property
    def plan_path(self) -> Path:
        return self.feature_path / ".plans" / self.feature_branch.removeprefix("feature/")

    def to_dict(self) -> dict:
        return {
            "repo": str(self.repo),
            "feature_path": str(self.feature_path),
            "feature_branch": self.feature_branch,
            "base_sha": self.base_sha,
            "workers": {k: v.to_dict() for k, v in self.workers.items()},
        }

    @classmethod
    def from_dict(cls, value: dict):
        return cls(
            repo=Path(value["repo"]),
            feature_path=Path(value["feature_path"]),
            feature_branch=value["feature_branch"],
            base_sha=value["base_sha"],
            workers={k: WorkerWorkspace.from_dict(v) for k, v in value.get("workers", {}).items()},
        )


@dataclass
class ChangeSet:
    paths: list[str]
    violations: list[str] = field(default_factory=list)
    fingerprint: str | None = None
    allowed_paths: list[str] | None = None

    @property
    def valid(self) -> bool:
        return not self.violations


@dataclass
class Candidate:
    sha: str
    path: Path
    source_shas: list[str]
    branch: str

    def to_dict(self) -> dict:
        return {**asdict(self), "path": str(self.path)}

    @classmethod
    def from_dict(cls, value: dict):
        return cls(**{**value, "path": Path(value["path"])})


def git(path: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["git", "-C", str(path), *map(str, args)],
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
    )
    if check and result.returncode:
        raise GitError(f"git {' '.join(args[:2])}: {result.stderr.strip()}")
    return result.stdout


def head(path: Path) -> str:
    return git(path, "rev-parse", "HEAD").strip()


def _now() -> str:
    return datetime.now(UTC).isoformat()


def process_identity() -> str:
    """Stable identity for the requesting process, not a lease ownership proof."""
    return f"{socket.gethostname()}:{os.getpid()}"


class LeaseBusy(GitError):
    """Another operation holds, or is first in line for, the repository lease."""


@dataclass
class RepositoryTicket:
    ticket_id: str
    request_order: int
    run_id: str
    operation_id: str
    git_common_dir: str
    process_identity: str
    requested_at: str
    acquired_at: str | None = None
    released_at: str | None = None
    outcome: str = "waiting"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict) -> RepositoryTicket:
        return cls(**value)

    def as_record(self) -> RepositoryOperation:
        return RepositoryOperation(
            ticket_id=self.ticket_id,
            request_order=self.request_order,
            run_id=self.run_id,
            operation_id=self.operation_id,
            git_common_dir=self.git_common_dir,
            process_identity=self.process_identity,
            lease_outcome=self.outcome,
            acquired_at=self.acquired_at,
            released_at=self.released_at,
        )


class RepositoryLease:
    """Durable first-come-first-served lease for shared Git mutations.

    Tickets are append-only intents ordered by request order and persisted under
    the Git common directory so every checkout of one repository shares them.
    A holder is never replaced because its process looks dead; recovery requires
    durable evidence supplied by the caller.
    """

    VERSION = 1

    def __init__(self, common_dir: Path):
        self.common_dir = Path(common_dir).resolve()
        self.dir = self.common_dir / "orch-lease"
        self.state_path = self.dir / "state.json"
        self.guard_path = self.dir / "guard"
        self._held: RepositoryTicket | None = None
        self._depth = 0

    def _default_state(self) -> dict:
        return {
            "version": self.VERSION,
            "next_order": 1,
            "holder": None,
            "queue": [],
            "history": [],
        }

    def _read(self) -> dict:
        if not self.state_path.exists():
            return self._default_state()
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise GitError(f"Corrupt repository lease state: {exc}") from exc
        if state.get("version") != self.VERSION:
            raise GitError("Unsupported repository lease state version")
        return state

    def _write(self, state: dict) -> None:
        atomic_write(self.state_path, json.dumps(state, indent=2, sort_keys=True))

    @contextmanager
    def _guard(self) -> Iterator[None]:
        self.dir.mkdir(parents=True, exist_ok=True)
        with portalocker.Lock(str(self.guard_path), timeout=30):
            yield

    def request(
        self,
        run_id: str,
        operation_id: str,
        *,
        identity: str | None = None,
    ) -> RepositoryTicket:
        """Persist a durable ticket before waiting or performing any mutation."""
        with self._guard():
            state = self._read()
            order = state["next_order"]
            ticket = RepositoryTicket(
                ticket_id=f"{order:08d}-{hashlib.sha256(f'{run_id}:{operation_id}:{order}'.encode()).hexdigest()[:12]}",
                request_order=order,
                run_id=run_id,
                operation_id=operation_id,
                git_common_dir=str(self.common_dir),
                process_identity=identity or process_identity(),
                requested_at=_now(),
            )
            state["next_order"] = order + 1
            state["queue"].append(ticket.to_dict())
            self._write(state)
            return ticket

    def try_acquire(self, ticket: RepositoryTicket) -> bool:
        with self._guard():
            state = self._read()
            queue = state["queue"]
            position = next(
                (index for index, entry in enumerate(queue) if entry["ticket_id"] == ticket.ticket_id),
                None,
            )
            if position is None:
                raise LeaseBusy("Repository lease ticket is no longer registered")
            if state["holder"] == ticket.ticket_id:
                return True
            if state["holder"] is not None:
                return False
            if queue[0]["ticket_id"] != ticket.ticket_id:
                return False
            state["holder"] = ticket.ticket_id
            queue[position]["acquired_at"] = _now()
            queue[position]["outcome"] = "acquired"
            self._record_history(state, queue[position])
            self._write(state)
            ticket.acquired_at = queue[position]["acquired_at"]
            ticket.outcome = "acquired"
            return True

    def wait(self, ticket: RepositoryTicket, timeout: float = 0.0) -> RepositoryTicket:
        deadline = time.monotonic() + max(timeout, 0.0)
        while not self.try_acquire(ticket):
            if time.monotonic() >= deadline:
                raise LeaseBusy(
                    f"Repository operation {ticket.operation_id} is waiting behind an earlier ticket"
                )
            time.sleep(0.05)
        return ticket

    def cancel(self, ticket: RepositoryTicket) -> None:
        """Withdraw a waiting ticket; a holder must be released instead."""
        with self._guard():
            state = self._read()
            if state["holder"] == ticket.ticket_id:
                raise GitError("A held lease ticket cannot be cancelled")
            state["queue"] = [
                entry for entry in state["queue"] if entry["ticket_id"] != ticket.ticket_id
            ]
            if ticket.ticket_id not in {entry["ticket_id"] for entry in state["history"]}:
                entry = ticket.to_dict()
                entry.update({"outcome": "expired", "released_at": _now()})
                self._record_history(state, entry)
            self._write(state)

    def release(self, ticket: RepositoryTicket) -> None:
        with self._guard():
            state = self._read()
            if state["holder"] != ticket.ticket_id:
                return
            state["holder"] = None
            state["queue"] = [
                entry for entry in state["queue"] if entry["ticket_id"] != ticket.ticket_id
            ]
            entry = ticket.to_dict()
            entry.update({"outcome": "released", "released_at": _now()})
            self._record_history(state, entry)
            self._write(state)
            ticket.outcome = "released"
            ticket.released_at = entry["released_at"]

    @staticmethod
    def _record_history(state: dict, entry: dict) -> None:
        history = state.setdefault("history", [])
        history.append(entry)
        del history[:-100]

    def recover_abandoned(self, ticket_id: str, evidence: str) -> RepositoryTicket:
        """Recover a dead owner only from durable evidence, never from a bare PID."""
        if not evidence.strip():
            raise GitError("Lease recovery requires durable evidence")
        with self._guard():
            state = self._read()
            entry = next(
                (item for item in state["queue"] if item["ticket_id"] == ticket_id),
                None,
            )
            if entry is None:
                raise GitError("Lease ticket is not active")
            if state["holder"] != ticket_id:
                raise GitError("Lease ticket is not the current holder")
            state["holder"] = None
            state["queue"] = [
                item for item in state["queue"] if item["ticket_id"] != ticket_id
            ]
            finished = dict(entry)
            finished.update(
                {
                    "outcome": "expired",
                    "released_at": _now(),
                    "recovery_evidence": evidence,
                }
            )
            self._record_history(state, finished)
            self._write(state)
            recovered = RepositoryTicket.from_dict(entry)
            recovered.outcome = "expired"
            recovered.released_at = finished["released_at"]
            return recovered

    def status(self) -> dict:
        with self._guard():
            return self._read()

    @contextmanager
    def acquire(
        self,
        run_id: str,
        operation_id: str,
        *,
        timeout: float = 0.0,
        identity: str | None = None,
    ) -> Iterator[RepositoryTicket]:
        if self._held is not None:
            self._depth += 1
            try:
                yield self._held
            finally:
                self._depth -= 1
            return
        ticket = self.request(run_id, operation_id, identity=identity)
        try:
            if not self.try_acquire(ticket):
                if timeout <= 0:
                    self.cancel(ticket)
                    raise LeaseBusy(
                        f"Repository operation {operation_id} is behind another ticket"
                    )
                self.wait(ticket, timeout)
            self._held = ticket
            self._depth = 1
            yield ticket
        finally:
            self._depth -= 1
            if self._depth == 0 and self._held is not None:
                self.release(self._held)
                self._held = None


def _leased(operation: str):
    """Hold the per-repository FIFO lease for one shared Git mutation."""

    def decorate(func):
        @functools.wraps(func)
        def wrapper(self, *args, **kwargs):
            with self._mutation(operation):
                return func(self, *args, **kwargs)

        return wrapper

    return decorate


# ---------------------------------------------------------------------------
# I6 — delivery acceptance, integration proof and explicit decisions
# ---------------------------------------------------------------------------

ORCHESTRATION_PATH_PREFIXES = (
    ".plans",
    ".orch",
    "handovers",
    "verdicts",
    "instructions",
    "investigations",
)


def runtime_evidence_path(path: str) -> bool:
    """Orchestration evidence is archived outside the product integration."""
    folded = path.replace("\\", "/").casefold()
    if any(folded == prefix or folded.startswith(prefix + "/") for prefix in ORCHESTRATION_PATH_PREFIXES):
        return True
    name = folded.rsplit("/", 1)[-1]
    return (
        name in {"state.json", "activity_log.md", "checklist.md", "issues.md"}
        or name.startswith(("journal.", "journal-"))
        or name.endswith(".journal")
    )


def _blob_hash(path: Path, sha: str) -> str:
    if set(sha) == {"0"}:
        return hashlib.sha256(b"").hexdigest()
    return hashlib.sha256(
        subprocess.run(
            ["git", "-C", str(path), "cat-file", "blob", sha],
            check=True,
            capture_output=True,
        ).stdout
    ).hexdigest()


def product_paths(repo: Path, baseline: str, candidate: str) -> list[ProductPath]:
    """Capture content, mode and deletion identity for every delivered product path."""
    raw = git(repo, "diff", "--raw", "--no-renames", "-z", baseline, candidate, "--")
    tokens = raw.split("\0")
    entries: list[ProductPath] = []
    index = 0
    while index < len(tokens):
        meta = tokens[index]
        if not meta:
            index += 1
            continue
        if not meta.startswith(":"):
            raise GitError("Unexpected git diff output while capturing product paths")
        fields = meta[1:].split(" ")
        if len(fields) < 5:
            raise GitError("Incomplete git diff record while capturing product paths")
        old_mode, new_mode, old_sha, new_sha, _status = fields[:5]
        path = tokens[index + 1]
        index += 2
        if runtime_evidence_path(path):
            continue
        deleted = set(new_sha) == {"0"} or new_mode == "000000"
        mode = old_mode if deleted else new_mode
        content = _blob_hash(repo, old_sha if deleted else new_sha)
        absolute = str(Path(repo).resolve() / path)
        entries.append(
            ProductPath(path=absolute, content_hash=content, mode=mode, deleted=deleted)
        )
    return sorted(entries, key=lambda entry: entry.path)


@dataclass(frozen=True)
class OriginalTarget:
    """The target captured when a development started, not a later checkout."""

    ref: str
    commit: str
    checkout_branch: str | None


def capture_original_target(repo: Path, target_ref: str) -> OriginalTarget:
    if not target_ref or target_ref.startswith("-") or any(c in target_ref for c in "\n\r\0"):
        raise GitError("Invalid target ref")
    commit = git(repo, "rev-parse", "--verify", f"{target_ref}^{{commit}}").strip()
    branch = git(repo, "symbolic-ref", "--quiet", "--short", "HEAD", check=False).strip()
    return OriginalTarget(ref=target_ref, commit=commit, checkout_branch=branch or None)


def capture_acceptance(
    acceptance_id: str,
    actor: str,
    repo: Path,
    *,
    baseline_commit: str,
    candidate_commit: str,
    original_target: OriginalTarget,
    review_bindings: Mapping[str, str] | None = None,
    check_bindings: Mapping[str, str] | None = None,
) -> DeliveryAcceptance:
    """Freeze the accepted candidate content without exporting run evidence."""
    baseline = git(repo, "rev-parse", "--verify", f"{baseline_commit}^{{commit}}").strip()
    candidate = git(repo, "rev-parse", "--verify", f"{candidate_commit}^{{commit}}").strip()
    paths = product_paths(repo, baseline, candidate)
    return DeliveryAcceptance(
        acceptance_id=acceptance_id,
        actor=actor,
        candidate_commit=candidate,
        baseline_commit=baseline,
        original_target_ref=original_target.ref,
        product_paths=paths,
        review_bindings=dict(review_bindings or {}),
        check_bindings=dict(check_bindings or {}),
    )


def _relative_product(repo: Path, stored: str) -> str:
    """Recover the repository-relative path without following a product symlink."""
    try:
        return Path(stored).relative_to(Path(repo).resolve()).as_posix()
    except ValueError:
        return Path(stored).as_posix()


def _tree_entry(repo: Path, commit: str, path: str) -> tuple[str, str] | None:
    raw = git(repo, "ls-tree", "-z", commit, "--", path)
    if not raw:
        return None
    record = raw.split("\0", 1)[0]
    metadata, _tab, declared = record.partition("\t")
    if declared != path:
        raise GitError(f"Unexpected tree record for {path}")
    fields = metadata.split()
    if len(fields) != 3 or fields[0] == "160000":
        raise GitError(f"Unsupported tree entry for {path}")
    return fields[0], fields[2]


def _evidence_digest(acceptance: DeliveryAcceptance, target_ref: str, target_commit: str,
                     proof_kind: str, reasons: list[str],
                     delivered: list[ProductPath]) -> str:
    payload = {
        "acceptance_id": acceptance.acceptance_id,
        "candidate_commit": acceptance.candidate_commit,
        "baseline_commit": acceptance.baseline_commit,
        "target_ref": target_ref,
        "target_commit": target_commit,
        "proof_kind": proof_kind,
        "reasons": sorted(reasons),
        "delivered_paths": [entry.model_dump(mode="json") for entry in delivered],
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _compare_target(
    repo: Path, acceptance: DeliveryAcceptance, target_commit: str
) -> tuple[list[ProductPath], list[str]]:
    delivered: list[ProductPath] = []
    reasons: list[str] = []
    for accepted in acceptance.product_paths:
        relative = _relative_product(repo, accepted.path)
        entry = _tree_entry(repo, target_commit, relative)
        if accepted.deleted:
            if entry is not None:
                reasons.append(f"{relative}: deletion was not carried into the target")
            delivered.append(accepted.model_copy(update={"deleted": True}))
            continue
        if entry is None:
            reasons.append(f"{relative}: missing from the target")
            delivered.append(accepted.model_copy(update={"deleted": True}))
            continue
        mode, blob = entry
        content = _blob_hash(repo, blob)
        delivered.append(
            ProductPath(
                path=accepted.path,
                content_hash=content,
                mode=mode,
                deleted=False,
            )
        )
        if mode != accepted.mode:
            reasons.append(
                f"{relative}: file mode differs from the accepted delivery "
                f"({mode} != {accepted.mode})"
            )
        elif content != accepted.content_hash:
            reasons.append(f"{relative}: content differs from the accepted delivery")
    return delivered, reasons


def verify_delivery(
    repo: Path,
    acceptance: DeliveryAcceptance,
    target_ref: str,
    *,
    evidence_id: str | None = None,
    previous: IntegrationEvidence | None = None,
    allow_retarget: bool = False,
) -> IntegrationEvidence:
    """Prove ordinary ancestry or exact rewritten-tree delivery; never infer success.

    A failed proof is recorded as such. An explicit human override is a separate
    terminal decision and never relabels this evidence.
    """
    reasons: list[str] = []
    evidence_id = evidence_id or f"verify-{acceptance.acceptance_id}"
    target_commit = ""
    candidate_exists = (
        subprocess.run(
            ["git", "-C", str(repo), "cat-file", "-e", f"{acceptance.candidate_commit}^{{commit}}"],
            check=False,
            capture_output=True,
        ).returncode
        == 0
    )
    if not candidate_exists:
        reasons.append("Accepted candidate commit is missing from the repository")
    try:
        target_commit = git(
            repo, "rev-parse", "--verify", f"{target_ref}^{{commit}}"
        ).strip()
    except GitError:
        reasons.append(f"Target ref {target_ref} cannot be resolved")

    if target_ref != acceptance.original_target_ref and not allow_retarget:
        reasons.append(
            f"Target ref {target_ref} differs from the original {acceptance.original_target_ref}; "
            "an explicit target choice is required"
        )
    if previous is not None and target_commit and previous.target_commit != target_commit:
        reasons.append("Target commit changed since the bound verification")

    delivered: list[ProductPath] = []
    proof_kind = "failed"
    if candidate_exists:
        current = product_paths(repo, acceptance.baseline_commit, acceptance.candidate_commit)
        if current != acceptance.product_paths:
            reasons.append("Accepted candidate content or modes changed after acceptance")
        if target_commit and not reasons:
            ancestor = subprocess.run(
                ["git", "-C", str(repo), "merge-base", "--is-ancestor",
                 acceptance.candidate_commit, target_commit],
                check=False,
                capture_output=True,
            )
            if ancestor.returncode == 0:
                proof_kind = "ancestry"
                delivered = [
                    entry.model_copy() for entry in acceptance.product_paths
                ]
            elif ancestor.returncode == 1:
                delivered, differences = _compare_target(repo, acceptance, target_commit)
                reasons.extend(differences)
                if not differences:
                    # Every accepted path has exact content/mode/deletion identity in
                    # the target tree, which is the rewrite-equivalence proof.
                    proof_kind = "tree_equivalence"
            else:
                raise GitError(ancestor.stderr.decode(errors="replace").strip())

    if reasons:
        proof_kind = "failed"
    return IntegrationEvidence(
        evidence_id=evidence_id,
        acceptance_id=acceptance.acceptance_id,
        candidate_commit=acceptance.candidate_commit,
        target_ref=target_ref,
        target_commit=target_commit or "0" * 40,
        proof_kind=proof_kind,
        reasons=reasons,
        delivered_paths=delivered,
        evidence_digest=_evidence_digest(
            acceptance, target_ref, target_commit or "0" * 40, proof_kind, reasons, delivered
        ),
    )


def build_final_decision(
    decision_id: str,
    actor: str,
    acceptance: DeliveryAcceptance,
    evidence: IntegrationEvidence,
    review_id: str,
    *,
    action: str,
    rationale: str,
    overrides_integration_proof: bool = False,
    deviations: list[str] | None = None,
) -> FinalDecision:
    """Record a terminal decision; only Q031 accept-as-is may override failure."""
    if evidence.acceptance_id != acceptance.acceptance_id:
        raise GitError("Evidence does not belong to this acceptance")
    if action == "accept_as_is" and not rationale.strip():
        raise GitError("An accept-as-is decision requires a rationale")
    if action == "accept_as_is" and overrides_integration_proof:
        if evidence.proof_kind != "failed":
            raise GitError("A proof override is only meaningful for a failed proof")
        if not rationale.strip():
            raise GitError("A proof override requires its original failure to be retained")
    return FinalDecision(
        decision_id=decision_id,
        actor=actor,
        acceptance_id=acceptance.acceptance_id,
        target_commit=evidence.target_commit,
        evidence_id=evidence.evidence_id,
        review_id=review_id,
        action=action,
        rationale=rationale,
        overrides_integration_proof=overrides_integration_proof,
        deviations=list(deviations or []),
    )


def decision_is_bound(
    acceptance: DeliveryAcceptance,
    evidence: IntegrationEvidence,
    decision: FinalDecision,
    current_target_commit: str,
) -> bool:
    return (
        decision.acceptance_id == acceptance.acceptance_id
        and decision.evidence_id == evidence.evidence_id
        and decision.target_commit == evidence.target_commit
        and evidence.target_commit == current_target_commit
    )


def changed_paths(path: Path, baseline_sha: str) -> list[str]:
    # --no-renames exposes both ends of a rename, including its deleted source.
    tracked = git(path, "diff", "--name-only", "--no-renames", "-z", baseline_sha, "--")
    untracked = git(path, "ls-files", "--others", "--exclude-standard", "-z")
    return sorted({x for x in (tracked + untracked).split("\0") if x})


class GitWorkspace:
    """A run's ownership journal is written before creating branches or worktrees."""

    def __init__(self, repo: Path, run_dir: Path):
        self.repo = Path(git(Path(repo), "rev-parse", "--show-toplevel").strip()).resolve()
        self.common_dir = Path(
            git(self.repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
        ).resolve()
        self.lease = RepositoryLease(self.common_dir)
        self.run_dir = Path(run_dir).resolve()
        worktree_roots = [
            Path(line.removeprefix("worktree ")).resolve()
            for line in git(self.repo, "worktree", "list", "--porcelain").splitlines()
            if line.startswith("worktree ")
        ]
        if any(self.run_dir.is_relative_to(root) for root in worktree_roots):
            raise GitError("Run directory must be outside every target worktree")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.ownership_path = self.run_dir / "git_ownership.json"
        self.record_path = self.run_dir / "workspace.json"
        if self.ownership_path.exists():
            self.owned = json.loads(self.ownership_path.read_text())
            if self.owned["common_dir"] != str(self.common_dir):
                raise GitError("Run belongs to a different git repository")
        else:
            self.owned = {"common_dir": str(self.common_dir), "resources": {}}
        self.record = (
            WorkspaceRecord.from_dict(json.loads(self.record_path.read_text()))
            if self.record_path.exists()
            else None
        )

    def _save(self) -> None:
        atomic_write(self.ownership_path, json.dumps(self.owned, indent=2))
        if self.record:
            atomic_write(self.record_path, json.dumps(self.record.to_dict(), indent=2))

    @contextmanager
    def _mutation(self, operation: str) -> Iterator[RepositoryTicket]:
        with self.lease.acquire(self.run_dir.name, operation) as ticket:
            yield ticket

    def _sha(self, ref: str) -> str:
        if ref.startswith("-") or any(c in ref for c in "\n\r\0"):
            raise GitError("Invalid git ref")
        return git(self.repo, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()

    def _registered_worktrees(self) -> dict[Path, str]:
        result = {}
        for block in git(self.repo, "worktree", "list", "--porcelain").split("\n\n"):
            lines = dict(line.split(" ", 1) for line in block.splitlines() if " " in line)
            if "worktree" in lines:
                result[Path(lines["worktree"]).resolve()] = lines.get("branch", "")
        return result

    @_leased("create-worktree")
    def _owned_worktree(self, name: str, branch: str, start: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise GitError("Invalid workspace name")
        if not branch.startswith(("feature/", "orch/")):
            raise GitError("Only feature/ and orch/ branches may be created")
        git(self.repo, "check-ref-format", "--branch", branch)
        path = self.run_dir / "worktrees" / name
        resources = self.owned["resources"]
        entry = resources.get(name)
        registered = self._registered_worktrees()
        if not entry:
            if path.exists() or git(
                self.repo, "show-ref", "--verify", f"refs/heads/{branch}", check=False
            ):
                raise GitError(f"Refusing to adopt existing branch/worktree: {branch}")
            # Intent persists before side effects, allowing crash reconciliation.
            entry = {"path": str(path), "branch": branch, "start": start, "status": "creating"}
            resources[name] = entry
            self._save()
        if entry["path"] != str(path) or entry["branch"] != branch:
            raise GitError("Owned worktree identity changed")
        if path in registered:
            if registered[path] != f"refs/heads/{branch}":
                raise GitError("Owned worktree branch was changed")
            entry["status"] = "ready"
            self._save()
            return path
        if path.exists():
            raise GitError("Owned path exists but is not a registered worktree")
        exists = bool(git(self.repo, "show-ref", "--verify", f"refs/heads/{branch}", check=False))
        if exists:
            # A crash after branch creation but before worktree registration is recoverable
            # only if the ref still has the recorded creation value.
            if self._sha(branch) != entry["start"] or entry["status"] != "creating":
                raise GitError("Cannot reconcile existing owned branch")
            git(self.repo, "worktree", "add", str(path), branch)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            git(self.repo, "worktree", "add", "-b", branch, str(path), entry["start"])
        entry["status"] = "ready"
        self._save()
        return path

    @_leased("prepare")
    def prepare(self, feature: FeatureSpec, manifest: Manifest | None = None) -> WorkspaceRecord:
        branch = f"feature/{feature.slug}"
        if manifest and manifest.branch != branch:
            raise GitError(f"Feature branch must be {branch}")
        if self.record:
            if self.record.feature_branch != branch:
                raise GitError("Run belongs to a different feature")
            self._validate_record(self.record)
        else:
            base_sha = self._sha(feature.base_branch)
            path = self._owned_worktree("feature", branch, base_sha)
            # The ownership intent is written before `worktree add`. If the process
            # stops after creating the checkout but before saving workspace.json,
            # reuse the original start point rather than a possibly advanced base ref.
            start_sha = self._sha(self.owned["resources"]["feature"]["start"])
            self.record = WorkspaceRecord(self.repo, path, branch, start_sha)
            self._save()
        if manifest:
            self.prepare_workers(self.record, manifest)
        return self.record

    def _validate_record(self, record: WorkspaceRecord) -> None:
        if record.repo.resolve() != self.repo:
            raise GitError("Workspace repository changed")
        if not record.feature_branch.startswith("feature/"):
            raise GitError("Feature branch is not a permitted destination")
        registered = self._registered_worktrees()
        if registered.get(record.feature_path.resolve()) != f"refs/heads/{record.feature_branch}":
            raise GitError("Feature checkout is missing or switched")
        if record.feature_path.resolve() != self.run_dir / "worktrees" / "feature":
            raise GitError("Feature checkout is outside owned paths")

    @_leased("prepare-workers")
    def prepare_workers(self, record: WorkspaceRecord, manifest: Manifest) -> WorkspaceRecord:
        self._validate_record(record)
        if manifest.branch != record.feature_branch:
            raise GitError("Manifest cannot change the feature merge destination")
        for spec in manifest.workers:
            branch = f"orch/{manifest.slug}/{self.run_dir.name}/{spec.id}"
            if spec.id not in record.workers:
                baseline = head(record.feature_path)
                path = self._owned_worktree(f"worker-{spec.id}", branch, baseline)
                start_sha = self._sha(self.owned["resources"][f"worker-{spec.id}"]["start"])
                record.workers[spec.id] = WorkerWorkspace(spec.id, path, branch, start_sha)
                self.record = record
                self._save()
            else:
                self._validate_worker(record.workers[spec.id])
        return record

    def _validate_worker(self, worker: WorkerWorkspace) -> None:
        entry = self.owned["resources"].get(f"worker-{worker.id}")
        if (
            not entry
            or Path(entry["path"]).resolve() != worker.path.resolve()
            or entry["branch"] != worker.branch
        ):
            raise GitError("Worker is not owned by this run")
        registered = self._registered_worktrees()
        if registered.get(worker.path.resolve()) != f"refs/heads/{worker.branch}":
            raise GitError("Worker branch changed or worktree is missing")

    def inspect_changes(
        self,
        worker: WorkerWorkspace,
        baseline_sha: str | None = None,
        allowed_paths: list[str] | None = None,
    ) -> ChangeSet:
        self._validate_worker(worker)
        baseline = baseline_sha or worker.baseline_sha
        paths = changed_paths(worker.path, self._sha(baseline))
        violations = []
        folded = {}
        tracked = git(worker.path, "ls-files", "-z").split("\0")
        for path in set(tracked + paths) - {""}:
            key = path.casefold()
            if key in folded and folded[key] != path:
                violations.extend([path, folded[key]])
            folded[key] = path
        for path in paths:
            try:
                safe_relative(path)
                within(worker.path, path)
            except ValueError:
                violations.append(path)
                continue
            if (
                path.casefold() == ".plans"
                or path.casefold().startswith(".plans/")
                or allowed_paths is not None
                and not any(matches(path, pat) for pat in allowed_paths)
            ):
                violations.append(path)
        digest = hashlib.sha256()
        digest.update(
            git(worker.path, "diff", "--binary", "--no-ext-diff", baseline, "--").encode(
                "utf-8", errors="surrogateescape"
            )
        )
        for path in paths:
            full = worker.path / path
            digest.update(path.encode("utf-8", errors="surrogateescape"))
            if full.is_symlink():
                digest.update(str(full.readlink()).encode("utf-8", errors="surrogateescape"))
            elif full.is_file():
                digest.update(full.read_bytes())
            else:
                digest.update(b"<missing>")
        return ChangeSet(paths, sorted(set(violations)), digest.hexdigest(), allowed_paths)

    @_leased("commit-worker")
    def commit_worker(
        self, worker: WorkerWorkspace, validated_changes: ChangeSet
    ) -> str:
        self._validate_worker(worker)
        if validated_changes.allowed_paths is None:
            raise GitError("Worker commit requires a scope-validated change set")
        if head(worker.path) != worker.baseline_sha:
            raise GitError("Worker unexpectedly changed HEAD; reconcile before committing")
        actual = self.inspect_changes(worker, allowed_paths=validated_changes.allowed_paths)
        if (
            validated_changes.violations
            or actual.paths != validated_changes.paths
            or (
                validated_changes.fingerprint is not None
                and actual.fingerprint != validated_changes.fingerprint
            )
        ):
            raise GitError("Worker changes differ from the validated scope")
        if actual.violations:
            raise GitError("Forbidden worker changes")
        if actual.paths:
            git(worker.path, "add", "--", *actual.paths)
            git(worker.path, "commit", "-m", f"orch: {worker.id} implementation")
        sha = head(worker.path)
        return sha

    @_leased("commit-plan")
    def commit_plan(self, plan_path: Path, message: str = "orch: approved plan") -> str:
        if not self.record:
            raise GitError("Prepare a feature checkout first")
        self._validate_record(self.record)
        relative = plan_path.resolve().relative_to(self.record.feature_path.resolve()).as_posix()
        if not relative.startswith(".plans/"):
            raise GitError("Plan commit is restricted to .plans")
        # Never accidentally include someone else's pre-staged changes.
        staged = git(self.record.feature_path, "diff", "--cached", "--name-only", "-z")
        if any(
            p and not (p == relative or p.startswith(relative + "/")) for p in staged.split("\0")
        ):
            raise GitError("Unrelated staged changes block plan commit")
        git(self.record.feature_path, "add", "--", relative)
        if git(self.record.feature_path, "diff", "--cached", "--name-only").strip():
            git(self.record.feature_path, "commit", "-m", message)
        return head(self.record.feature_path)

    @_leased("import-dependencies")
    def import_dependencies(self, worker: WorkerWorkspace, dependency_shas: list[str]) -> str:
        self._validate_worker(worker)
        if git(worker.path, "status", "--porcelain").strip():
            raise GitError("Cannot import dependencies into dirty worker worktree")
        for source in dependency_shas:
            source = self._sha(source)
            before = head(worker.path)
            completed = subprocess.run(
                ["git", "-C", str(worker.path), "merge", "--no-edit", source],
                check=False,
                capture_output=True,
            )
            if completed.returncode:
                paths = git(worker.path, "diff", "--name-only", "--diff-filter=U", "-z").split("\0")
                if not any(paths):
                    raise GitError(completed.stderr.decode(errors="replace"))
                raise GitConflict(
                    ConflictRecord(
                        str(worker.path), "merge", before, [source], [p for p in paths if p]
                    )
                )
        worker.baseline_sha = head(worker.path)
        if self.record:
            self.record.workers[worker.id] = worker
            self._save()
        return worker.baseline_sha

    @_leased("build-candidate")
    def build_candidate(
        self, worker_shas: Mapping[str, str] | list[str], base_sha: str, cycle: int = 1
    ) -> Candidate:
        if not self.record:
            raise GitError("Prepare first")
        self._validate_record(self.record)
        keyed_sources = (
            [(str(key), worker_shas[key]) for key in sorted(worker_shas)]
            if isinstance(worker_shas, Mapping)
            else [(f"{index:08d}", sha) for index, sha in enumerate(worker_shas)]
        )
        # Preserve dependency ancestry even when worker IDs sort in the opposite
        # order. Independent commits use worker ID (or input position) as a stable
        # tie-breaker.
        normalized = [(key, self._sha(sha)) for key, sha in keyed_sources]
        unique = {}
        for key, sha in normalized:
            unique.setdefault(sha, key)
        nodes = [(key, sha) for sha, key in unique.items()]
        edges = {sha: set() for _, sha in nodes}
        indegree = dict.fromkeys(edges, 0)
        for _, earlier in nodes:
            for _, later in nodes:
                if earlier == later:
                    continue
                relation = subprocess.run(
                    ["git", "-C", str(self.repo), "merge-base", "--is-ancestor", earlier, later],
                    check=False,
                    capture_output=True,
                )
                if relation.returncode == 0:
                    edges[earlier].add(later)
                    indegree[later] += 1
                elif relation.returncode != 1:
                    raise GitError(relation.stderr.decode(errors="replace").strip())
        labels = {sha: key for key, sha in nodes}
        ready = sorted((sha for sha, degree in indegree.items() if degree == 0), key=lambda s: (labels[s], s))
        sources = []
        while ready:
            source = ready.pop(0)
            sources.append(source)
            for later in sorted(edges[source], key=lambda s: (labels[s], s)):
                indegree[later] -= 1
                if indegree[later] == 0:
                    ready.append(later)
                    ready.sort(key=lambda s: (labels[s], s))
        if len(sources) != len(nodes):
            raise GitError("Could not determine a deterministic source commit order")
        name = f"integration-{cycle}"
        branch = (
            f"orch/{self.record.feature_branch.removeprefix('feature/')}/{self.run_dir.name}/{name}"
        )
        path = self._owned_worktree(name, branch, self._sha(base_sha))
        journal_path = self.run_dir / f"{name}.json"
        progress = (
            json.loads(journal_path.read_text())
            if journal_path.exists()
            else {"base": self._sha(base_sha), "sources": sources, "merged": [], "head": head(path)}
        )
        if progress["sources"] != sources or progress["base"] != self._sha(base_sha):
            raise GitError("Candidate inputs changed; use a new cycle")
        if git(path, "status", "--porcelain").strip():
            raise GitError("Candidate has unfinished changes; resolver/recovery is required")
        current = head(path)
        if current != progress["head"]:
            # Reconcile only a completed, journaled merge whose result was not checkpointed.
            parents = git(path, "rev-list", "--parents", "-n", "1", current).split()[1:]
            pending = [sha for sha in sources if sha not in progress["merged"]]
            completed = [
                sha
                for sha in pending
                if current == sha
                or (len(parents) == 2 and parents[0] == progress["head"] and parents[1] == sha)
            ]
            if not completed:
                raise GitError("Candidate HEAD changed outside recorded integration operations")
            progress["merged"].extend(completed)
            progress["head"] = current
            atomic_write(journal_path, json.dumps(progress, indent=2))
        for source in sources:
            if source in progress["merged"]:
                continue
            before = head(path)
            atomic_write(journal_path, json.dumps(progress, indent=2))
            result = subprocess.run(
                ["git", "-C", str(path), "merge", "--no-edit", source],
                check=False,
                capture_output=True,
            )
            if result.returncode:
                paths = [
                    p
                    for p in git(path, "diff", "--name-only", "--diff-filter=U", "-z").split("\0")
                    if p
                ]
                if not paths:
                    raise GitError(result.stderr.decode(errors="replace"))
                conflict = ConflictRecord(str(path), "merge", before, [source], paths)
                atomic_write(self.run_dir / "conflict.json", json.dumps(asdict(conflict), indent=2))
                raise GitConflict(conflict)
            progress["merged"].append(source)
            progress["head"] = head(path)
            atomic_write(journal_path, json.dumps(progress, indent=2))
        return Candidate(head(path), path, sources, branch)

    @_leased("accept-resolution")
    def accept_resolution(
        self,
        conflict: ConflictRecord,
        covered_source_shas: list[str],
        allowed_paths: list[str] | None = None,
    ) -> str:
        """Record reviewed resolver coverage without requiring cherry-pick ancestry.

        The caller validates the resolver handover and its explicit source coverage first.
        Code and docs review still gate the resulting candidate's eventual promotion.
        """
        path = Path(conflict.path).resolve()
        resources = self.owned["resources"]
        names = [name for name, entry in resources.items() if Path(entry["path"]).resolve() == path]
        if len(names) != 1:
            raise GitError("Conflict worktree is not owned by this run")
        name = names[0]
        entry = resources[name]
        if self._registered_worktrees().get(path) != f"refs/heads/{entry['branch']}":
            raise GitError("Conflict resolver changed the target branch")
        coverage = [self._sha(sha) for sha in covered_source_shas]
        expected = [self._sha(sha) for sha in conflict.source_commits]
        if set(coverage) != set(expected):
            raise GitError("Resolver must explicitly cover every conflicting source commit")
        if git(path, "status", "--porcelain").strip():
            raise GitError("Resolver left uncommitted or unmerged changes")
        if git(path, "diff", "--name-only", "--diff-filter=U").strip():
            raise GitError("Resolver left unresolved entries")
        for operation in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD"):
            metadata = Path(git(path, "rev-parse", "--git-path", operation).strip())
            if not metadata.is_absolute():
                metadata = path / metadata
            if metadata.exists():
                raise GitError("Resolver left an unfinished git operation")
        target = self._sha(conflict.target_head)
        resolved = head(path)
        ancestor = subprocess.run(
            ["git", "-C", str(path), "merge-base", "--is-ancestor", target, resolved],
            check=False,
            capture_output=True,
        )
        if ancestor.returncode:
            raise GitError("Resolver rewrote the pre-conflict target history")
        if resolved == target:
            raise GitError("Resolver supplied no resolution commit")
        # The resolver may edit source-touched files, not arbitrary surrounding code.
        expected_paths = set(conflict.paths)
        for source in expected:
            base = git(path, "merge-base", target, source).strip()
            expected_paths.update(
                p
                for p in git(
                    path, "diff", "--name-only", "--no-renames", "-z", base, source, "--"
                ).split("\0")
                if p
            )
        changed = changed_paths(path, target)
        for relative in changed:
            safe_relative(relative)
            within(path, relative)
            if (
                relative.casefold() == ".plans"
                or relative.casefold().startswith(".plans/")
                or relative not in expected_paths
            ):
                raise GitError(f"Resolver edited an unrelated or protected path: {relative}")
            if allowed_paths is not None and not any(matches(relative, p) for p in allowed_paths):
                raise GitError(f"Resolver edited outside approved scopes: {relative}")
        evidence = {
            "worktree": str(path),
            "target_head": target,
            "result_head": resolved,
            "covered_sources": coverage,
            "changed_paths": changed,
        }
        evidence_path = self.run_dir / f"{name}-resolutions.json"
        history = json.loads(evidence_path.read_text()) if evidence_path.exists() else []
        if not any(e["result_head"] == resolved for e in history):
            history.append(evidence)
            atomic_write(evidence_path, json.dumps(history, indent=2))
        if name.startswith("integration-"):
            journal_path = self.run_dir / f"{name}.json"
            if not journal_path.exists():
                raise GitError("Missing candidate progress journal")
            progress = json.loads(journal_path.read_text())
            if not set(coverage) <= set(progress["sources"]):
                raise GitError("Resolved source is outside candidate inputs")
            progress["merged"] = list(dict.fromkeys([*progress["merged"], *coverage]))
            progress["head"] = resolved
            atomic_write(journal_path, json.dumps(progress, indent=2))
        elif name.startswith("worker-") and self.record:
            worker_id = name.removeprefix("worker-")
            self.record.workers[worker_id].baseline_sha = resolved
            self._save()
        else:
            raise GitError("Conflict resolution is restricted to worker/integration worktrees")
        return resolved

    @_leased("promote-candidate")
    def promote_candidate(self, candidate: Candidate, expected_feature_head: str) -> str:
        if not self.record:
            raise GitError("Prepare first")
        self._validate_record(self.record)
        name = candidate.path.name
        entry = self.owned["resources"].get(name)
        if (
            not entry
            or entry["branch"] != candidate.branch
            or Path(entry["path"]).resolve() != candidate.path.resolve()
        ):
            raise GitError("Candidate is not owned by this run")
        if (
            head(candidate.path) != candidate.sha
            or git(candidate.path, "status", "--porcelain").strip()
        ):
            raise GitError("Reviewed candidate changed")
        feature = self.record.feature_path
        feature_head = head(feature)
        if git(feature, "status", "--porcelain").strip():
            raise GitError("Feature checkout must be clean before promotion")
        if feature_head == candidate.sha:
            # The fast-forward succeeded but the caller may have stopped before
            # persisting its stage transition. The exact reviewed candidate at the
            # feature tip is a safe, idempotent completion.
            return candidate.sha
        if feature_head != expected_feature_head:
            raise GitError("Feature HEAD changed since candidate review")
        journal_path = self.run_dir / f"{name}.json"
        if not journal_path.exists():
            raise GitError("Candidate has no recorded source coverage")
        progress = json.loads(journal_path.read_text())
        if (
            progress.get("head") != candidate.sha
            or progress.get("sources") != candidate.source_shas
            or not set(progress.get("sources", [])) <= set(progress.get("merged", []))
        ):
            raise GitError("Candidate source coverage is incomplete or changed")
        # Git's ff-only refuses integration if the candidate was built from a stale base.
        git(feature, "merge", "--ff-only", candidate.sha)
        return head(feature)

    @_leased("legacy-clean")
    def clean(
        self, ownership_record: WorkspaceRecord | None = None, *, active: bool = False
    ) -> None:
        if active:
            raise GitError("Cannot clean an active run")
        if ownership_record:
            self._validate_record(ownership_record)
        resources = self.owned["resources"]
        registered = self._registered_worktrees()
        # Validate all before removing any; dirty or externally changed resources stay intact.
        for entry in resources.values():
            path = Path(entry["path"]).resolve()
            if not path.is_relative_to(self.run_dir / "worktrees"):
                raise GitError("Cleanup path escaped owned directory")
            if path in registered:
                if registered[path] != f"refs/heads/{entry['branch']}":
                    raise GitError("Cleanup worktree branch changed")
                if git(path, "status", "--porcelain").strip():
                    raise GitError(f"Preserving unfinished/dirty worktree: {path}")
            elif path.exists():
                raise GitError("Unregistered cleanup path exists")
            if not entry["branch"].startswith(("feature/", "orch/")):
                raise GitError("Refusing protected branch cleanup")
            if entry["branch"].startswith("orch/") and git(
                self.repo, "show-ref", "--verify", f"refs/heads/{entry['branch']}", check=False
            ):
                result = subprocess.run(
                    [
                        "git",
                        "-C",
                        str(self.repo),
                        "merge-base",
                        "--is-ancestor",
                        entry["branch"],
                        self.record.feature_branch if self.record else "HEAD",
                    ],
                    check=False,
                )
                if result.returncode:
                    raise GitError(f"Preserving unmerged branch/worktree: {entry['branch']}")
        # Keep feature branches: they are the user's delivery output, not temporary resources.
        for name, entry in list(resources.items()):
            if name == "feature":
                continue
            path = Path(entry["path"]).resolve()
            if path in registered:
                git(self.repo, "worktree", "remove", str(path))
            if git(self.repo, "show-ref", "--verify", f"refs/heads/{entry['branch']}", check=False):
                # Only delete branches whose content is reachable from the feature branch.
                result = subprocess.run(
                    [
                        "git",
                        "-C",
                        str(self.repo),
                        "merge-base",
                        "--is-ancestor",
                        entry["branch"],
                        self.record.feature_branch if self.record else "HEAD",
                    ],
                    check=False,
                )
                if result.returncode:
                    raise GitError(f"Preserving unmerged branch: {entry['branch']}")
                git(self.repo, "branch", "-d", entry["branch"])
            del resources[name]
            self._save()

    # ------------------------------------------------------------------
    # I8 — preview, resource-bound authorization and owned-only cleanup
    # ------------------------------------------------------------------

    def _cleanup_resources(self, *, include_feature: bool = False) -> list[CleanupResource]:
        registered = self._registered_worktrees()
        resources: list[CleanupResource] = []
        for name, entry in sorted(self.owned["resources"].items()):
            if name == "feature" and not include_feature:
                continue
            path = Path(entry["path"]).resolve()
            branch = entry["branch"]
            exists = bool(
                git(self.repo, "show-ref", "--verify", f"refs/heads/{branch}", check=False)
            )
            if path in registered:
                resources.append(
                    CleanupResource(
                        id=f"worktree:{name}",
                        kind="worktree",
                        path=str(path),
                        ref=branch,
                        head=git(path, "rev-parse", "HEAD").strip(),
                    )
                )
            if exists:
                resources.append(
                    CleanupResource(
                        id=f"branch:{name}",
                        kind="branch",
                        ref=branch,
                        head=git(self.repo, "rev-parse", branch).strip(),
                    )
                )
        return resources

    def _cleanup_blockers(
        self,
        evidence: IntegrationEvidence,
        decision: FinalDecision,
        archive_state: str,
        verification_complete: bool,
        resources: list[CleanupResource],
        *,
        include_feature: bool,
    ) -> list[str]:
        reasons: list[str] = []
        if archive_state != "verified" or not verification_complete:
            reasons.append("A verified archive is required before cleanup")
        if decision.action == "revert_requested":
            reasons.append("The terminal decision requests a revert, not cleanup")
        if evidence.proof_kind == "failed" and not (
            decision.action == "accept_as_is"
            and decision.overrides_integration_proof
            and decision.rationale.strip()
        ):
            reasons.append("Failed integration proof requires an explicit accept-as-is override")
        if decision.evidence_id != evidence.evidence_id:
            reasons.append("The final decision is not bound to this evidence")
        if decision.target_commit != evidence.target_commit:
            reasons.append("The final decision is bound to a different target commit")
        try:
            current_target = git(
                self.repo, "rev-parse", "--verify", f"{evidence.target_ref}^{{commit}}"
            ).strip()
        except GitError:
            current_target = ""
            reasons.append("The verified target ref no longer resolves")
        if current_target and current_target != evidence.target_commit:
            reasons.append("The target moved after verification; a fresh assessment is required")
        registered = self._registered_worktrees()
        for resource in resources:
            if resource.kind == "worktree" and resource.path:
                path = Path(resource.path).resolve()
                if path == self.repo or path == self.common_dir:
                    reasons.append(f"Refusing to remove the repository root: {path}")
                    continue
                if not path.is_relative_to(self.run_dir / "worktrees"):
                    reasons.append(f"Worktree is outside the owned directory: {path}")
                elif path in registered and git(path, "status", "--porcelain").strip():
                    reasons.append(f"Worktree has unfinished or dirty work: {path}")
                elif path.exists() and path not in registered:
                    reasons.append(f"Owned path exists but is not a registered worktree: {path}")
            if resource.kind == "branch" and resource.ref:
                if resource.ref in {"main", "master", "HEAD"}:
                    reasons.append(f"Refusing to remove protected branch: {resource.ref}")
                elif not resource.ref.startswith(("feature/", "orch/")):
                    reasons.append(f"Refusing to remove non-owned branch: {resource.ref}")
                elif not include_feature and resource.ref == (
                    self.record.feature_branch if self.record else None
                ):
                    reasons.append(f"Feature delivery branch is retained: {resource.ref}")
        return sorted(set(reasons))

    def preview_cleanup(
        self,
        evidence: IntegrationEvidence,
        decision: FinalDecision,
        archive_state: str,
        verification_complete: bool,
        *,
        archive_id: str = "",
        include_feature: bool = False,
    ) -> CleanupPreview:
        """List exact owned resources and why cleanup is blocked or allowed."""
        resources = self._cleanup_resources(include_feature=include_feature)
        ref_hashes = {item.ref: item.head for item in resources if item.ref}
        reasons = self._cleanup_blockers(
            evidence,
            decision,
            archive_state,
            verification_complete,
            resources,
            include_feature=include_feature,
        )
        token = _cleanup_token(
            evidence,
            decision,
            resources,
            ref_hashes,
            archive_verified=archive_state == "verified" and verification_complete,
            include_feature=include_feature,
        )
        return CleanupPreview(
            token=token,
            acceptance_id=evidence.acceptance_id,
            verification_id=evidence.evidence_id,
            final_decision_id=decision.decision_id,
            archive_id=archive_id,
            resources=resources,
            ref_hashes=ref_hashes,
            blocked_reasons=reasons,
            include_feature=include_feature,
        )

    def authorize_cleanup(
        self,
        preview: CleanupPreview,
        actor: str,
        *,
        archive_id: str,
        authorization_id: str | None = None,
    ) -> CleanupAuthorization:
        if preview.blocked_reasons:
            raise GitError(
                "Cleanup is blocked: " + "; ".join(preview.blocked_reasons)
            )
        return CleanupAuthorization(
            authorization_id=authorization_id or f"cleanup-{preview.token[:16]}",
            actor=actor,
            verification_id=preview.verification_id,
            final_decision_id=preview.final_decision_id,
            archive_id=archive_id,
            resources=preview.resources,
            ref_hashes=preview.ref_hashes,
            preview_token=preview.token,
        )

    def _record_cleanup(self, name: str, value: dict) -> None:
        path = self.run_dir / name
        history = json.loads(path.read_text()) if path.exists() else []
        history.append(value)
        atomic_write(path, json.dumps(history, indent=2))

    @_leased("cleanup")
    def execute_cleanup(
        self,
        authorization: CleanupAuthorization,
        evidence: IntegrationEvidence,
        decision: FinalDecision,
        archive: ArchiveReceipt,
        *,
        include_feature: bool | None = None,
    ) -> dict:
        """Delete only the authorized owned resources after fresh post-lock checks.

        The caller verifies the archive receipt with the archive module first;
        this method re-binds its identity, state and path before any deletion.
        Every side effect is preceded by a durable intent and followed by its
        result, so an interrupted cleanup can be resumed without guessing.
        """
        if archive.archive_id != authorization.archive_id:
            raise GitError("Cleanup authorization is bound to a different archive")
        if not archive.path or not Path(archive.path).exists():
            raise GitError("The verified archive file is missing; cleanup is blocked")
        if archive.accepted_commit != evidence.candidate_commit:
            raise GitError("The archive does not contain the accepted candidate commit")
        if archive.target_commit != evidence.target_commit:
            raise GitError("The archive is bound to a different target commit")
        archive_state = archive.state
        verification_complete = archive.verification_complete
        include_feature = (
            any(
                item.ref == (self.record.feature_branch if self.record else None)
                for item in authorization.resources
            )
            if include_feature is None
            else include_feature
        )
        if authorization.verification_id != evidence.evidence_id:
            raise GitError("Cleanup authorization is bound to different integration evidence")
        if authorization.final_decision_id != decision.decision_id:
            raise GitError("Cleanup authorization is bound to a different final decision")
        try:
            current_target = git(
                self.repo, "rev-parse", "--verify", f"{evidence.target_ref}^{{commit}}"
            ).strip()
        except GitError:
            current_target = ""
        if not decision_is_bound(
            _AcceptanceStub(evidence.acceptance_id, evidence),
            evidence,
            decision,
            current_target,
        ):
            raise GitError("The final decision is stale for the current target commit")

        fresh = self._cleanup_resources(include_feature=include_feature)
        fresh_by_id = {item.id: item for item in fresh}
        authorized = {item.id: item for item in authorization.resources}
        extra = set(fresh_by_id) - set(authorized)
        if extra:
            raise GitError("Cleanup authorization expired: new owned resources appeared")
        for resource_id in set(authorized) - set(fresh_by_id):
            resource = authorized[resource_id]
            if self._resource_present(resource):
                raise GitError(
                    "Cleanup authorization expired: a recorded resource is still present"
                )
        for resource_id, resource in authorized.items():
            current = fresh_by_id.get(resource_id)
            if current is None:
                continue
            if (
                current.path != resource.path
                or current.ref != resource.ref
                or current.head != resource.head
            ):
                raise GitError("Cleanup authorization expired: a resource head or path changed")
        current_hashes = {item.ref: item.head for item in fresh if item.ref}
        for ref, head in current_hashes.items():
            if authorization.ref_hashes.get(ref) != head:
                raise GitError("Cleanup authorization expired: ref hashes changed")

        reasons = self._cleanup_blockers(
            evidence,
            decision,
            archive_state,
            verification_complete,
            fresh,
            include_feature=include_feature,
        )
        if reasons:
            raise GitError("Cleanup is blocked: " + "; ".join(reasons))

        expected_token = _cleanup_token(
            evidence,
            decision,
            authorization.resources,
            authorization.ref_hashes,
            archive_verified=archive_state == "verified" and verification_complete,
            include_feature=include_feature,
        )
        if expected_token != authorization.preview_token:
            raise GitError("Cleanup authorization expired: the preview token does not match")

        unrecoverable = [
            resource.ref
            for resource in authorization.resources
            if resource.kind == "branch"
            and resource.ref
            and not self._commit_recoverable(resource.head, archive)
        ]
        if unrecoverable:
            raise GitError(
                "Cleanup would remove branches that are not recoverable from the archive: "
                + ", ".join(unrecoverable)
            )

        atomic_write(
            self.run_dir / "cleanup-authorization.json",
            json.dumps(authorization.model_dump(mode="json"), indent=2),
        )
        resources = self.owned["resources"]
        retained: list[str] = []
        ordered = sorted(
            authorization.resources, key=lambda item: (item.kind != "worktree", item.id)
        )
        for resource in ordered:
            self._record_cleanup(
                "cleanup-intents.json",
                {
                    "authorization_id": authorization.authorization_id,
                    "resource": resource.model_dump(mode="json"),
                    "recorded_at": _now(),
                },
            )
            try:
                if resource.kind == "worktree" and resource.path:
                    path = Path(resource.path)
                    registered = self._registered_worktrees()
                    if path.resolve() not in registered:
                        outcome = "already-removed"
                    else:
                        git(self.repo, "worktree", "remove", str(path))
                        outcome = "removed"
                elif resource.kind == "branch" and resource.ref:
                    exists = bool(
                        git(
                            self.repo,
                            "show-ref",
                            "--verify",
                            f"refs/heads/{resource.ref}",
                            check=False,
                        )
                    )
                    if not exists:
                        outcome = "already-removed"
                    else:
                        git(self.repo, "branch", "-D", resource.ref)
                        outcome = "removed"
                else:
                    raise GitError(f"Unsupported cleanup resource: {resource.id}")
            except GitError as exc:
                self._record_cleanup(
                    "cleanup-results.json",
                    {
                        "authorization_id": authorization.authorization_id,
                        "resource": resource.model_dump(mode="json"),
                        "outcome": "failed",
                        "detail": str(exc),
                        "recorded_at": _now(),
                    },
                )
                retained.append(resource.id)
                continue
            self._record_cleanup(
                "cleanup-results.json",
                {
                    "authorization_id": authorization.authorization_id,
                    "resource": resource.model_dump(mode="json"),
                    "outcome": outcome,
                    "recorded_at": _now(),
                },
            )

        archive_registry = self.owned.setdefault("archived", {})
        for name, entry in sorted(resources.items()):
            ref = entry["branch"]
            if any(item.ref == ref for item in authorization.resources):
                archive_registry[name] = {
                    **entry,
                    "status": "removed",
                    "authorization_id": authorization.authorization_id,
                    "recorded_at": _now(),
                }
                del resources[name]
        self._save()
        if retained:
            raise GitError(
                "Cleanup retained resources that could not be removed: " + ", ".join(retained)
            )
        return {
            "authorization_id": authorization.authorization_id,
            "status": "complete",
            "removed": [item.id for item in authorization.resources],
        }

    def _commit_recoverable(self, sha: str, archive: ArchiveReceipt) -> bool:
        """A branch may be deleted only if its head survives in the archive."""
        bases = {
            archive.accepted_commit,
            archive.target_commit,
            *archive.retained_resources,
        }
        for base in bases:
            if not base or any(c not in "0123456789abcdef" for c in base):
                continue
            if sha == base:
                return True
            result = subprocess.run(
                ["git", "-C", str(self.repo), "merge-base", "--is-ancestor", sha, base],
                check=False,
                capture_output=True,
            )
            if result.returncode == 0:
                return True
        return False

    def _resource_present(self, resource: CleanupResource) -> bool:
        if resource.kind == "worktree" and resource.path:
            path = Path(resource.path).resolve()
            return path in self._registered_worktrees() or path.exists()
        if resource.kind == "branch" and resource.ref:
            return bool(
                git(
                    self.repo,
                    "show-ref",
                    "--verify",
                    f"refs/heads/{resource.ref}",
                    check=False,
                )
            )
        return False

    def cleanup_is_finished(self, authorization: CleanupAuthorization) -> bool:
        """True only when every authorized resource is actually gone."""
        return not any(self._resource_present(item) for item in authorization.resources)


def _cleanup_token(
    evidence: IntegrationEvidence,
    decision: FinalDecision,
    resources: list[CleanupResource],
    ref_hashes: dict[str, str],
    *,
    archive_verified: bool,
    include_feature: bool,
) -> str:
    payload = {
        "verification_id": evidence.evidence_id,
        "final_decision_id": decision.decision_id,
        "archive_verified": archive_verified,
        "acceptance_id": evidence.acceptance_id,
        "target_commit": evidence.target_commit,
        "resources": [item.model_dump(mode="json") for item in resources],
        "ref_hashes": ref_hashes,
        "include_feature": include_feature,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


@dataclass
class CleanupPreview:
    token: str
    acceptance_id: str
    verification_id: str
    final_decision_id: str
    archive_id: str
    resources: list[CleanupResource]
    ref_hashes: dict[str, str]
    blocked_reasons: list[str]
    include_feature: bool = False


class _AcceptanceStub:
    """Minimal binding identity for decision checks that do not need path data."""

    def __init__(self, acceptance_id: str, evidence: IntegrationEvidence):
        self.acceptance_id = acceptance_id
        self._evidence = evidence
