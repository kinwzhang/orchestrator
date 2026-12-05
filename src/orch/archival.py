"""External compressed archives built before any owned resource is removed.

The archive is a self-contained snapshot: every frozen input keeps its bytes,
modes and symlinks, accepted and retained Git commits travel as a verified
bundle, and the inventory binds the resulting bytes to a stable hash. Nothing
is ever written inside the project or a worktree being cleaned.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tarfile
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from orch.contracts import ArchiveEntry, ArchiveReceipt, InfrastructureError
from orch.git_ops import RepositoryLease
from orch.store import atomic_write

ARCHIVE_SUFFIX = ".tar.gz"


class ArchiveError(InfrastructureError):
    """Archive creation or verification failed; resources must be retained."""


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


def archive_name(run_id: str, archive_id: str) -> str:
    safe_run = "".join(c if c.isalnum() or c in "-_" else "-" for c in run_id)
    safe_id = "".join(c if c.isalnum() or c in "-_" else "-" for c in archive_id)
    return f"{safe_run}-{safe_id}{ARCHIVE_SUFFIX}"


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hash_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def inventory_hash(entries: Sequence[ArchiveEntry], metadata: Mapping[str, object]) -> str:
    payload = {
        "entries": [entry.model_dump(mode="json") for entry in entries],
        "metadata": dict(metadata),
    }
    return _hash_bytes(_canonical(payload))


@dataclass
class ArchivePlan:
    archive_id: str
    run_id: str
    destination: str
    inputs: list[dict] = field(default_factory=list)
    accepted_commit: str = ""
    target_commit: str = ""
    retained_commits: list[str] = field(default_factory=list)
    forbidden_roots: list[str] = field(default_factory=list)
    repo: str | None = None

    def to_dict(self) -> dict:
        return {
            "archive_id": self.archive_id,
            "run_id": self.run_id,
            "destination": self.destination,
            "inputs": self.inputs,
            "accepted_commit": self.accepted_commit,
            "target_commit": self.target_commit,
            "retained_commits": self.retained_commits,
            "forbidden_roots": self.forbidden_roots,
            "repo": self.repo,
        }

    @classmethod
    def from_dict(cls, value: Mapping) -> ArchivePlan:
        return cls(**dict(value))


class ArchiveManager:
    """Crash-reconcilable archive transaction for one run directory."""

    def __init__(self, run_dir: Path, repo: Path | None = None):
        self.run_dir = Path(run_dir).resolve()
        self.repo = Path(repo).resolve() if repo else None

    # -- durable receipts -------------------------------------------------

    def _state_path(self, archive_id: str) -> Path:
        return self.run_dir / f"archive-{archive_id}.json"

    def _load_state(self, archive_id: str) -> dict:
        path = self._state_path(archive_id)
        if not path.exists():
            raise ArchiveError(f"No archive transaction is recorded at {path}")
        return json.loads(path.read_text(encoding="utf-8"))

    def _save_state(self, archive_id: str, value: dict) -> None:
        atomic_write(self._state_path(archive_id), json.dumps(value, indent=2, sort_keys=True))

    def load_receipt(self, archive_id: str) -> ArchiveReceipt:
        state = self._load_state(archive_id)
        if not state.get("receipt"):
            raise ArchiveError(f"Archive {archive_id} has no receipt yet")
        return ArchiveReceipt.model_validate(state["receipt"])

    def record_removal_intent(
        self, archive_id: str, authorization_id: str, resources: list[dict]
    ) -> Path:
        """Append a durable intent before any resource is removed."""
        path = self.run_dir / f"archive-{archive_id}.removals.json"
        data = json.loads(path.read_text()) if path.exists() else {"intents": [], "results": []}
        data.setdefault("intents", []).append(
            {
                "authorization_id": authorization_id,
                "resources": resources,
                "recorded_at": _now(),
            }
        )
        atomic_write(path, json.dumps(data, indent=2))
        return path

    def record_removal_result(
        self, archive_id: str, authorization_id: str, outcomes: list[dict]
    ) -> Path:
        path = self.run_dir / f"archive-{archive_id}.removals.json"
        data = json.loads(path.read_text()) if path.exists() else {"intents": [], "results": []}
        data.setdefault("results", []).append(
            {
                "authorization_id": authorization_id,
                "outcomes": outcomes,
                "recorded_at": _now(),
            }
        )
        atomic_write(path, json.dumps(data, indent=2))
        return path

    # -- public transaction ----------------------------------------------

    def create(
        self,
        run_id: str,
        destination: Path,
        frozen_inputs: Mapping[str, Path] | Sequence[tuple[str, Path]],
        *,
        accepted_commit: str,
        target_commit: str,
        retained_commits: Sequence[str] = (),
        forbidden_roots: Sequence[Path] = (),
        archive_id: str | None = None,
    ) -> ArchiveReceipt:
        archive_id = archive_id or uuid.uuid4().hex[:16]
        plan = self._plan(
            archive_id,
            run_id,
            destination,
            frozen_inputs,
            accepted_commit,
            target_commit,
            retained_commits,
            forbidden_roots,
        )
        # Persist the plan and a pending receipt before touching the destination.
        self._save_state(
            archive_id,
            {"plan": plan.to_dict(), "receipt": None, "error": None, "status": "planned"},
        )
        return self._build(plan)

    def resume(self, archive_id: str) -> ArchiveReceipt:
        """Re-run a planned, interrupted or unverified archive safely."""
        state = self._load_state(archive_id)
        plan = ArchivePlan.from_dict(state["plan"])
        return self._build(plan)

    def _plan(
        self,
        archive_id: str,
        run_id: str,
        destination: Path,
        frozen_inputs: Mapping[str, Path] | Sequence[tuple[str, Path]],
        accepted_commit: str,
        target_commit: str,
        retained_commits: Sequence[str],
        forbidden_roots: Sequence[Path],
    ) -> ArchivePlan:
        if not destination.is_absolute():
            raise ArchiveError("Archive destination must be an absolute path")
        destination = destination.resolve()
        roots = [Path(root).resolve() for root in forbidden_roots]
        if self.repo:
            roots.append(self.repo)
            roots.extend(self._worktree_roots())
        roots.extend([self.run_dir])
        for root in roots:
            if destination == root or destination.is_relative_to(root):
                raise ArchiveError(f"Archive destination is inside a cleaned location: {root}")
        items = (
            [(label, path) for label, path in frozen_inputs.items()]
            if isinstance(frozen_inputs, Mapping)
            else list(frozen_inputs)
        )
        if not items:
            raise ArchiveError("An archive needs at least one frozen input")
        recorded_inputs = []
        seen_labels: set[str] = set()
        for label, path in items:
            if not label or not all(c.isalnum() or c in "-_." for c in label):
                raise ArchiveError(f"Unsafe archive input label: {label!r}")
            if label in seen_labels:
                raise ArchiveError(f"Duplicate archive input label: {label}")
            seen_labels.add(label)
            resolved = Path(path).resolve()
            if not resolved.exists():
                raise ArchiveError(f"Frozen input does not exist: {resolved}")
            recorded_inputs.append({"label": label, "path": str(resolved)})
        if not accepted_commit or not target_commit:
            raise ArchiveError("An archive must bind accepted and target commits")
        if not self.repo:
            raise ArchiveError("A repository is required to bundle recoverable commits")
        return ArchivePlan(
            archive_id=archive_id,
            run_id=run_id,
            destination=str(destination),
            inputs=recorded_inputs,
            accepted_commit=accepted_commit,
            target_commit=target_commit,
            retained_commits=list(dict.fromkeys(retained_commits)),
            forbidden_roots=[str(root) for root in roots],
            repo=str(self.repo),
        )

    def _worktree_roots(self) -> list[Path]:
        if not self.repo:
            return []
        result = subprocess.run(
            ["git", "-C", str(self.repo), "worktree", "list", "--porcelain"],
            check=False,
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
        )
        if result.returncode:
            return [self.repo]
        return [
            Path(line.removeprefix("worktree ")).resolve()
            for line in result.stdout.splitlines()
            if line.startswith("worktree ")
        ]

    # -- build and verify ------------------------------------------------

    def _build(self, plan: ArchivePlan) -> ArchiveReceipt:
        destination = Path(plan.destination)
        destination.mkdir(parents=True, exist_ok=True)
        name = archive_name(plan.run_id, plan.archive_id)
        final = destination / name
        sidecar = destination / f"{name}.inventory.json"
        staging = destination / f".staging-{plan.archive_id}"
        partial = destination / f".partial-{name}"
        metadata = {
            "archive_id": plan.archive_id,
            "run_id": plan.run_id,
            "accepted_commit": plan.accepted_commit,
            "target_commit": plan.target_commit,
            "retained_commits": plan.retained_commits,
        }

        if final.exists():
            # A previously published archive is reused only when its content
            # matches this plan exactly; otherwise it is a different artifact.
            try:
                existing = self._verify_published(final, sidecar)
            except ArchiveError as exc:
                raise ArchiveError(
                    f"Destination already holds a different or corrupt archive: {final}: {exc}"
                ) from exc
            if existing.inventory_hash != inventory_hash(existing.entries, metadata):
                raise ArchiveError("Destination archive belongs to a different archive plan")
            if not sidecar.exists():
                self._write_inventory_sidecar(
                    sidecar, metadata, existing.inventory_hash, existing.entries, final, plan
                )
            receipt = existing.model_copy(
                update={"state": "verified", "verification_complete": True}
            )
            self._save_verified(plan, receipt)
            return receipt

        try:
            if staging.exists():
                shutil.rmtree(staging)
            staging.mkdir(parents=True)
            self._snapshot_inputs(plan, staging)
            self._write_bundle(plan, staging / "git" / "accepted.bundle")
            # The inventory describes the archived content only; it never tries
            # to contain its own hash.
            entries = self._inventory_entries(staging)
            inv_hash = inventory_hash(entries, metadata)
            inventory_document = {
                "metadata": metadata,
                "inventory_hash": inv_hash,
                "entries": [entry.model_dump(mode="json") for entry in entries],
            }
            atomic_write(
                staging / "inventory.json",
                json.dumps(inventory_document, indent=2, sort_keys=True),
            )
            self._write_archive(staging, partial)
            os.replace(partial, final)
            self._write_inventory_sidecar(
                sidecar, metadata, inv_hash, entries, final, plan
            )
            receipt = ArchiveReceipt(
                archive_id=plan.archive_id,
                state="pending",
                path=str(final),
                inventory_hash=inv_hash,
                entries=entries,
                accepted_commit=plan.accepted_commit,
                target_commit=plan.target_commit,
                retained_resources=list(
                    dict.fromkeys([plan.accepted_commit, *plan.retained_commits])
                ),
            )
            self._save_state(
                plan.archive_id,
                {
                    "plan": plan.to_dict(),
                    "receipt": receipt.model_dump(mode="json"),
                    "error": None,
                    "status": "published",
                },
            )
            verified = self.verify(receipt)
            self._save_verified(plan, verified)
            return verified
        except (ArchiveError, OSError, tarfile.TarError, subprocess.SubprocessError) as exc:
            partial.unlink(missing_ok=True)
            self._save_state(
                plan.archive_id,
                {
                    "plan": plan.to_dict(),
                    "receipt": None,
                    "error": str(exc),
                    "status": "failed",
                },
            )
            if isinstance(exc, ArchiveError):
                raise
            raise ArchiveError(f"Archive creation failed: {exc}") from exc
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    def _save_verified(self, plan: ArchivePlan, receipt: ArchiveReceipt) -> None:
        self._save_state(
            plan.archive_id,
            {
                "plan": plan.to_dict(),
                "receipt": receipt.model_dump(mode="json"),
                "error": None,
                "status": "verified",
            },
        )

    def _snapshot_inputs(self, plan: ArchivePlan, staging: Path) -> None:
        evidence_root = staging / "evidence"
        evidence_root.mkdir(parents=True)
        for item in plan.inputs:
            source = Path(item["path"])
            target = evidence_root / item["label"]
            if source.is_dir():
                target.mkdir(parents=True)
                self._copy_tree(source, target, source)
            else:
                self._copy_node(source, target, source)

    def _copy_tree(self, source: Path, target: Path, root: Path) -> None:
        with os.scandir(source) as iterator:
            children = sorted(iterator, key=lambda entry: entry.name)
        for child in children:
            if child.name == ".git":
                # Repository internals are captured as a verified bundle, not as
                # a second mutable checkout with unrelated refs.
                continue
            source_path = Path(child.path)
            target_path = target / child.name
            self._copy_node(source_path, target_path, root)

    def _copy_node(self, source: Path, target: Path, root: Path) -> None:
        relative = source.relative_to(root).as_posix()
        if ".." in Path(relative).parts:
            raise ArchiveError(f"Unsafe archive entry name: {relative}")
        info = source.lstat()
        if stat.S_ISLNK(info.st_mode):
            link = os.readlink(source)
            if not link:
                raise ArchiveError(f"Empty symlink target: {source}")
            os.symlink(link, target)
            return
        if stat.S_ISDIR(info.st_mode):
            target.mkdir(parents=True, exist_ok=True)
            os.chmod(target, stat.S_IMODE(info.st_mode))
            self._copy_tree(source, target, root)
            return
        if not stat.S_ISREG(info.st_mode):
            raise ArchiveError(f"Unsupported special file in archive input: {source}")
        before = (info.st_size, info.st_mtime_ns, info.st_ino)
        shutil.copyfile(source, target)
        os.chmod(target, stat.S_IMODE(info.st_mode))
        after_info = source.stat()
        after = (after_info.st_size, after_info.st_mtime_ns, after_info.st_ino)
        if before != after:
            raise ArchiveError(f"Frozen input changed while being snapshotted: {source}")

    def _write_bundle(self, plan: ArchivePlan, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        commits = list(dict.fromkeys([plan.accepted_commit, *plan.retained_commits]))
        common = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "--path-format=absolute",
             "--git-common-dir"],
            check=True,
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
        ).stdout.strip()
        lease = RepositoryLease(Path(common))
        refs: list[str] = []
        with lease.acquire(self.run_dir.name, f"archive-bundle-{plan.archive_id}"):
            try:
                for index, commit in enumerate(commits):
                    ref = f"refs/orch-archive/{plan.archive_id}/{index}"
                    subprocess.run(
                        ["git", "-C", str(self.repo), "update-ref", ref, commit],
                        check=True,
                        capture_output=True,
                    )
                    refs.append(ref)
                result = subprocess.run(
                    ["git", "-C", str(self.repo), "bundle", "create", str(path), *refs],
                    check=False,
                    capture_output=True,
                    encoding="utf-8",
                    errors="surrogateescape",
                )
            finally:
                for ref in refs:
                    subprocess.run(
                        ["git", "-C", str(self.repo), "update-ref", "-d", ref],
                        check=False,
                        capture_output=True,
                    )
        if result.returncode:
            raise ArchiveError(f"Could not create Git bundle: {result.stderr.strip()}")

    def _inventory_entries(self, root: Path) -> list[ArchiveEntry]:
        entries: list[ArchiveEntry] = []
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root).as_posix()
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                data = os.readlink(path).encode("utf-8", errors="surrogateescape")
                entries.append(
                    ArchiveEntry(path=relative, size=len(data), content_hash=_hash_bytes(data))
                )
            elif stat.S_ISDIR(info.st_mode):
                continue
            elif stat.S_ISREG(info.st_mode):
                size, digest = _hash_file(path)
                entries.append(
                    ArchiveEntry(path=relative, size=size, content_hash=digest)
                )
            else:
                raise ArchiveError(f"Unsupported staged archive node: {path}")
        return entries

    def _write_archive(self, staging: Path, partial: Path) -> None:
        partial.parent.mkdir(parents=True, exist_ok=True)
        with (
            partial.open("wb") as raw,
            gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed,
            tarfile.open(fileobj=compressed, mode="w") as archive,
        ):
            for path in sorted(staging.rglob("*")):
                relative = path.relative_to(staging).as_posix()
                info = path.lstat()
                tarinfo = tarfile.TarInfo(relative)
                tarinfo.mtime = 0
                tarinfo.uid = tarinfo.gid = 0
                tarinfo.uname = tarinfo.gname = ""
                tarinfo.mode = stat.S_IMODE(info.st_mode)
                if stat.S_ISLNK(info.st_mode):
                    tarinfo.type = tarfile.SYMTYPE
                    tarinfo.linkname = os.readlink(path)
                    tarinfo.size = 0
                    archive.addfile(tarinfo)
                elif stat.S_ISDIR(info.st_mode):
                    tarinfo.type = tarfile.DIRTYPE
                    archive.addfile(tarinfo)
                elif stat.S_ISREG(info.st_mode):
                    tarinfo.type = tarfile.REGTYPE
                    tarinfo.size = info.st_size
                    with path.open("rb") as stream:
                        archive.addfile(tarinfo, stream)
                else:
                    raise ArchiveError(f"Unsupported archive node: {path}")
        with partial.open("rb+") as stream:
            os.fsync(stream.fileno())

    def _write_inventory_sidecar(
        self,
        sidecar: Path,
        metadata: dict,
        inv_hash: str,
        entries: list[ArchiveEntry],
        final: Path,
        plan: ArchivePlan,
    ) -> None:
        atomic_write(
            sidecar,
            json.dumps(
                {
                    "metadata": metadata,
                    "inventory_hash": inv_hash,
                    "entries": [entry.model_dump(mode="json") for entry in entries],
                    "archive": str(final),
                    "plan": plan.to_dict(),
                    "recorded_at": _now(),
                },
                indent=2,
                sort_keys=True,
            ),
        )

    def _verify_published(self, final: Path, sidecar: Path) -> ArchiveReceipt:
        if sidecar.exists():
            document = json.loads(sidecar.read_text(encoding="utf-8"))
        else:
            # A crash after publication but before the sidecar is written is
            # recoverable from the inventory carried inside the archive itself.
            try:
                with tarfile.open(final, mode="r:gz") as archive:
                    handle = archive.extractfile("inventory.json")
                    document = json.loads(
                        (handle.read() if handle else b"{}").decode("utf-8")
                    )
            except (tarfile.TarError, OSError, EOFError, json.JSONDecodeError) as exc:
                raise ArchiveError(f"Published archive has no readable inventory: {exc}") from exc
            document.setdefault("archive", str(final))
        metadata = document["metadata"]
        receipt = ArchiveReceipt(
            archive_id=metadata["archive_id"],
            state="pending",
            path=str(final),
            inventory_hash=document["inventory_hash"],
            entries=[ArchiveEntry.model_validate(item) for item in document["entries"]],
            accepted_commit=metadata["accepted_commit"],
            target_commit=metadata["target_commit"],
            retained_resources=list(
                dict.fromkeys(
                    [metadata["accepted_commit"], *metadata.get("retained_commits", [])]
                )
            ),
        )
        return self._verify_archive(receipt)

    def verify(self, receipt: ArchiveReceipt) -> ArchiveReceipt:
        return self._verify_archive(receipt)

    def _verify_archive(self, receipt: ArchiveReceipt) -> ArchiveReceipt:
        if not receipt.path:
            raise ArchiveError("Archive receipt has no path")
        final = Path(receipt.path)
        if not final.exists():
            raise ArchiveError(f"Archive file is missing: {final}")
        recorded = {entry.path: entry for entry in receipt.entries}
        observed: dict[str, ArchiveEntry] = {}
        try:
            with tarfile.open(final, mode="r:gz") as archive:
                for member in archive.getmembers():
                    if member.name in observed:
                        raise ArchiveError(f"Duplicate archive entry: {member.name}")
                    data = b""
                    if member.issym():
                        data = member.linkname.encode("utf-8", errors="surrogateescape")
                    elif member.isfile():
                        handle = archive.extractfile(member)
                        if handle is None:
                            raise ArchiveError(f"Unreadable archive entry: {member.name}")
                        data = handle.read()
                    elif not member.isdir():
                        raise ArchiveError(f"Unsupported archive member: {member.name}")
                    if member.isdir():
                        continue
                    observed[member.name] = ArchiveEntry(
                        path=member.name, size=len(data), content_hash=_hash_bytes(data)
                    )
        except (tarfile.TarError, OSError, EOFError, json.JSONDecodeError) as exc:
            raise ArchiveError(f"Archive cannot be read: {exc}") from exc
        inventory_member = observed.pop("inventory.json", None)
        if inventory_member is None:
            raise ArchiveError("Archive has no inventory entry")
        if set(recorded) != set(observed):
            missing = sorted(set(recorded) - set(observed))
            extra = sorted(set(observed) - set(recorded))
            raise ArchiveError(f"Archive inventory mismatch: missing={missing} extra={extra}")
        for path, entry in recorded.items():
            actual = observed[path]
            if entry.size != actual.size or entry.content_hash != actual.content_hash:
                raise ArchiveError(f"Archive entry is corrupt: {path}")
        # Recompute the stable inventory hash from the recorded metadata.
        with tarfile.open(final, mode="r:gz") as archive:
            handle = archive.extractfile("inventory.json")
            document = json.loads((handle.read() if handle else b"{}").decode("utf-8"))
        recomputed = inventory_hash(
            [ArchiveEntry.model_validate(item) for item in document["entries"]],
            document["metadata"],
        )
        if recomputed != document["inventory_hash"] or recomputed != receipt.inventory_hash:
            raise ArchiveError("Archive inventory hash does not match its contents")
        if "git/accepted.bundle" not in observed:
            raise ArchiveError("Archive is missing recoverable Git data")
        self._verify_bundle(final, "git/accepted.bundle")
        return receipt.model_copy(
            update={"state": "verified", "verification_complete": True}
        )

    def _verify_bundle(self, final: Path, member: str) -> None:
        import tempfile

        with tarfile.open(final, mode="r:gz") as archive:
            handle = archive.extractfile(member)
            if handle is None:
                raise ArchiveError("Git bundle entry is unreadable")
            data = handle.read()
        fd, name = tempfile.mkstemp(prefix="orch-bundle-", suffix=".bundle")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
            result = subprocess.run(
                ["git", "bundle", "verify", name],
                check=False,
                capture_output=True,
                cwd=str(self.repo),
                encoding="utf-8",
                errors="surrogateescape",
            )
            if result.returncode:
                raise ArchiveError(
                    f"Archived Git bundle failed verification: {result.stderr.strip()}"
                )
        finally:
            Path(name).unlink(missing_ok=True)

    # -- immutable closure evidence --------------------------------------

    def write_closure_manifest(
        self,
        receipt: ArchiveReceipt,
        *,
        decisions: Mapping[str, str],
        run_id: str,
    ) -> Path:
        """Write one immutable closure manifest beside the archive."""
        if not receipt.path:
            raise ArchiveError("A verified archive path is required")
        manifest = Path(receipt.path).with_name(Path(receipt.path).name + ".closure.json")
        document = {
            "run_id": run_id,
            "archive_id": receipt.archive_id,
            "archive": receipt.path,
            "inventory_hash": receipt.inventory_hash,
            "accepted_commit": receipt.accepted_commit,
            "target_commit": receipt.target_commit,
            "decisions": dict(decisions),
            "recorded_at": _now(),
        }
        payload = json.dumps(document, indent=2, sort_keys=True)
        if manifest.exists():
            existing = json.loads(manifest.read_text(encoding="utf-8"))
            if existing != json.loads(payload):
                raise ArchiveError("Closure manifest is immutable and already differs")
            return manifest
        atomic_write(manifest, payload)
        return manifest

    def append_completion_receipt(self, receipt: ArchiveReceipt, entry: Mapping) -> Path:
        """Append after closure; never rewrite events the archive never contained."""
        if not receipt.path:
            raise ArchiveError("A verified archive path is required")
        path = Path(receipt.path).with_name(Path(receipt.path).name + ".completions.jsonl")
        with path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(dict(entry), sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return path


def create_archive(
    run_id: str,
    destination: Path,
    frozen_inputs: Mapping[str, Path] | Sequence[tuple[str, Path]],
    *,
    run_dir: Path,
    accepted_commit: str,
    target_commit: str,
    retained_commits: Sequence[str] = (),
    forbidden_roots: Sequence[Path] = (),
    repo: Path | None = None,
    archive_id: str | None = None,
) -> ArchiveReceipt:
    """Create and verify one external archive before cleanup may start."""
    manager = ArchiveManager(run_dir, repo)
    return manager.create(
        run_id,
        destination,
        frozen_inputs,
        accepted_commit=accepted_commit,
        target_commit=target_commit,
        retained_commits=retained_commits,
        forbidden_roots=forbidden_roots,
        archive_id=archive_id,
    )
