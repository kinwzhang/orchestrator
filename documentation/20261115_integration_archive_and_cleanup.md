# Integration proof, external archives and owned cleanup

This guide explains what happens after a development is accepted but before its
temporary worktrees and branches may be removed. It describes the guarantees the
orchestrator provides, the evidence it keeps, and the recovery options when a step
fails. It does not repeat command syntax or internal record shapes.

## Why acceptance is not closure

Acceptance freezes what the operator approved: the candidate commit, the original
target branch and commit captured when the development started, and the content,
file mode and deletion state of every delivered product file. Orchestration evidence
such as plans, instructions, handovers, verdicts, investigations, journals and run
state is deliberately excluded from that frozen product set, because it must be
archived separately and never integrated into the project.

Acceptance alone does not prove that the approved content reached the intended
project branch, and it never removes anything. Three further gates must pass, in
order: deterministic integration proof, an evidence-only impact review, and a
terminal human decision followed by verified archival and an explicit cleanup
command.

## Deterministic proof is not review

Integration proof is a mechanical comparison. The orchestrator resolves the named
target branch at the time of verification and records the exact commit it saw. It
then looks for one of two ordinary conditions:

- the accepted candidate commit is an ancestor of the target commit, which covers a
  fast-forward and an ordinary merge; or
- every delivered product file is present in the target with the same bytes, the
  same file mode and the same symlink target, and every delivered deletion is also
  deleted in the target, which covers a squash, a rebase rewrite or a cherry-pick.

If neither condition holds, the proof is recorded as failed with specific reasons,
such as a missing file, different content, a changed mode or a deletion that did not
reach the target. The orchestrator also fails the proof when the accepted candidate
content changed after acceptance, when the target ref cannot be resolved, when the
target commit moved after a previous bound verification, or when the operator names a
target other than the captured original without making that choice explicit. A proof
never claims remote publication, and a local target check is not evidence that a
remote copy exists.

The impact review is separate and is not a substitute for proof. It is a bounded,
tracked review of the frozen accepted and target snapshots that reports achieved,
missing and deviating outcomes with file evidence. It may explain a failure, but it
cannot turn a failed proof into a successful one, and it never repairs or reverts
work automatically.

## Explicit override versus fabricated success

When proof fails, the human may issue a terminal accept-as-is decision that explicitly
overrides the integration proof and records a rationale. That decision preserves the
failed proof exactly as recorded; it does not rewrite the proof kind or hide the
original reasons, and it is not a new acceptance cycle. A revert request is the other
terminal action. It records the operator's intent but waits for the operator to
correct the target and bind a fresh assessment; nothing is reverted automatically.

A changed target invalidates the bound decision. Cleanup rechecks the target and the
decision bindings after acquiring the repository lease, so a decision that went stale
cannot silently authorize deletion.

## Archives are external and self-contained

An archive is written only to an absolute external destination chosen by the
operator. A destination inside the project repository, inside any registered
worktree, or inside the run directory is rejected, because those are exactly the
locations cleanup may remove.

The archive contains a consistent snapshot of the explicitly supplied frozen inputs,
which normally include the canonical plan and the run evidence directory. File bytes,
executable modes and symlinks are preserved without following a link into an
unrelated directory. Repository internals are not copied as a second mutable
checkout; instead, the accepted commit and any owned commits that are not integrated
are packed into a Git bundle, so the delivered history remains recoverable even after
a rewrite or branch deletion. Secrets are not written into inventories, and the
archive never sweeps in unrelated projects.

Two integrity layers are kept. The inventory lists every archived entry with its size
and content hash, and an inventory hash binds that list to the accepted and target
commits. After publication the archive is reopened, every member is rehashed, the
inventory hash is recomputed, and the Git bundle is verified. Only then is the receipt
marked verified. A corrupt, truncated or mismatched archive stays failed, and no
cleanup can proceed from it.

Publication is atomic: the archive is built in a staging area beside the destination
and moved into place only when complete. The transaction intent is recorded before
side effects, so a crash before publication can be resumed, and a crash after
publication is recognized by re-verifying the published file rather than rebuilding
it blindly. Re-running the same archive returns the existing verified publication
when its content matches the plan; a different artifact at the same path is a
detected conflict, not an overwrite.

A closure manifest is written beside the archive once and is immutable. Later
completion receipts are appended separately, so the archive never pretends to contain
cleanup events that had not happened when it was created.

## Cleanup is previewed, bound and owned-only

Cleanup begins with a preview. The preview lists the exact temporary worktrees and
temporary branches owned by the run, their current heads, and every reason cleanup is
currently blocked. Blocking reasons include an unverified archive, a failed proof
without an explicit override, a revert decision, a moved target, an authorization
bound to different evidence or a different decision, a worktree with uncommitted or
unfinished work, a path outside the run's owned directory, and any protected or
non-owned branch.

The preview produces a resource-bound authorization tied to the integration evidence,
the terminal decision, the archive, each resource head and a preview token. Execution
acquires the repository's durable first-come-first-served lease, revalidates every
binding, rechecks dirty state, and compares the current resources with the authorized
set. It also rechecks that the archive contains the accepted candidate commit and is
bound to the same target commit, and it refuses to delete a temporary branch whose
tip cannot be recovered from the archived commits. A changed head, a new resource, a
reappearing resource or a mismatched preview token expires the authorization instead
of being tolerated.

Only owned temporary resources are removed. The feature delivery checkout and its
branch, the original target branch, the repository root checkout and unrelated
worktrees or refs are retained. Deletion is permitted for temporary branches only
because their commits were placed in the verified archive first. Every removal writes
an intent before the side effect and a result afterwards, so an interrupted cleanup
can be resumed without guessing what already happened. A replay treats an already
absent resource as already removed and never reports a fresh deletion. Resources that
cannot be removed safely are retained and reported honestly; a retained or failed
cleanup is never described as finished.

## Repository operation fairness

All shared Git mutations, including candidate construction, conflict resolution,
promotion, worker commits, archival bundles and cleanup, wait on one durable
first-come-first-served lease stored with the repository. A ticket is persisted before
any mutation, so order survives a crash and every checkout of the repository sees the
same queue. The lease records the requesting run, operation, process identity and
outcome. A holder is never replaced merely because its process identifier looks dead;
recovery requires durable evidence that the owning operation was interrupted. The
lease is not held while waiting for a model or a human answer.

## Retention and recovery

If proof, archive verification or cleanup authorization fails, nothing is removed.
The accepted commit, owned branches and worktrees, run evidence and the failed record
remain available for inspection, repair or a new bound assessment. After a verified
archive exists, an owned development registry entry still records what was removed,
which authorization performed it and when. Historical runs are never cleaned by a
later run, and no merge into the target, push, deployment or remote publication is
performed as part of archival or cleanup.

The practical recovery sequence is: inspect the recorded reasons, correct the target
or the evidence, rerun integration verification to produce a fresh bound assessment,
obtain the terminal decision again if required, resume the archive transaction,
re-preview cleanup and confirm it with a new authorization.
