# Round-three operator guide: lifecycle, audit and the local console

This guide accompanies the round-three delivery. It explains the operator-facing
behaviour of the integrated workflow authority, the deterministic accounting
audit and the local loopback console. It deliberately contains no source code,
signatures or schemas.

## What changed for the operator

The command line remains the primary control surface. Every lifecycle action is
still explicit: planning readiness is distinct from recorded execution approval,
and delivery acceptance remains a separate human decision. The normal commands
for creating, planning, approving, running, watching, accepting and reopening a
development continue to work.

A versioned structured gateway now sits beside the human commands. It is the
only transport used by the local console, and it maps each request onto the same
workflow authority rather than a parallel reducer. Requests are one JSON object
on standard input and responses are one JSON object on standard output. Reads
never advance a run. Mutations are idempotent by request identity: retrying the
same request returns the recorded response, while reusing an identity for
different content is refused. A stale authority revision is also refused before
any effect. Failed requests still print one response object, and diagnostics go
to standard error, so an automation caller can parse output safely.

The console is served only on loopback through the `ui` command. It presents the
project groups, development tabs, timeline of actual stage visits and attempts,
stoppable one-second status refresh, a single Next action, retained conversation
history, answer save and send controls, plan viewing and editing, and settings
including archive destination. Closing the browser or the console server does
not terminate planning sessions; those sessions are owned by a separate broker
and remain reachable from the command line. The console never invents a model
catalog: if the installed tooling cannot list models, the page reports the
capability failure and blocks dependent settings changes.

## Accounting audit before human acceptance

Before a run moves to human acceptance testing, the workflow reconciles the
recorded repair, failed-repair, review-round, reassignment and dispatch counters
against retained repair outcomes and attempt-correlated journal evidence. The
result is written to the run directory as a Markdown report and as a typed
record. Each report states the expected and recorded counts, the evidence
references and one of three results: clean, discrepant or inconclusive.

The audit never edits counters, resets allowances or rewrites history. Missing
legacy evidence is reported as inconclusive rather than guessed. A subsequent
change to relevant evidence invalidates the audit binding and a fresh audit is
required before the next acceptance step. The audit is visible through the
status projection and through the dedicated audit command.

When the result is discrepant, one bounded investigation is dispatched
automatically for that evidence set. The investigator receives only a curated
evidence packet and writes its own Markdown report. It cannot edit
implementation, plans, counters, state or the journal, dispatch workers, waive
a failed mandatory check or grant approval. One investigation is retained for
each evidence binding: a completed report is reused and an unresolved attempt
is not dispatched again until the evidence changes. An inconclusive audit is
reported and may be investigated at the operator's request. After the
investigation, the operator records an explicit decision with a reason. That
decision is contextual; it never overrides a failed mandatory check, an
exhausted budget or an existing escalation guard.

## Retention across reopening

Reopening a development no longer redispatches every completed worker. Workers
explicitly declared as retained in the approved manifest stay complete, keep
their reviewed commit and are not dispatched again. Only workers that are meant
to continue are made eligible. Retained documentation declared by a handover is
verified against the immutable candidate content and included in documentation
review without pretending it is a fresh edit. Unsupported legacy evidence is
audited and left as it was rather than silently repaired.

## Delivery acceptance, integration proof and final closure

Accepting a delivery freezes the reviewed candidate, the original baseline and
the originally captured target branch. Acceptance is not the same as final
completion.

After the operator integrates the delivery into the intended target, orch can
verify that integration mechanically. Ordinary ancestry and exact rewritten-tree
equivalence are both supported; a partial match is a failed proof. A changed
candidate, a moved target, an incomplete integration or a target that cannot be
resolved is reported honestly. Verification is always executed rather than
inferred from an operator statement or a branch name.

A final impact review is a separate, evidence-only review of the frozen accepted
and target snapshots against the approved requirement. It reports achieved,
missing and deviating outcomes and never repairs or reverts automatically. The
operator then records a final decision. An explicit accept-as-is decision may
override a failed proof while preserving the original failure and its reasons;
it is never relabelled as a successful proof. A revert request waits for the
operator and is not executed automatically.

Archives are written only to an absolute destination outside the project and
outside every worktree. They inventory the frozen planning and run evidence,
include a recoverable Git bundle of the accepted and retained commits, and are
verified before cleanup is considered. A corrupt, incomplete or failed archive
leaves all resources in place.

Cleanup is previewed and resource-bound. The preview lists the exact owned
temporary worktrees and branches, their heads and every blocking reason, such as
an unverified archive, a failed proof without an override, a moved target,
unfinished or dirty work, or a protected branch. Cleanup requires explicit
operator authority, rechecks every binding after acquiring the shared repository
lease, and deletes only owned temporary resources. Finished is reported only
after the archive verifies and authorized cleanup succeeds. A pending or failed
cleanup is reported as such.

Shared Git mutations still use one durable first-come-first-served coordination
record, so two developments cannot silently interleave destructive operations.
Ordinary worker and reviewer activity continues in parallel outside that lease.

## Time and activity presentation

Planner session start and completion times are stored in UTC and shown in the
system-local timezone with a numeric offset by the command-line views. The
browser receives UTC values and renders them in the browser's local timezone.
There is no elapsed planning counter. Legacy sessions with no recorded
timestamp show as unavailable rather than receiving an invented value.

Timeline nodes distinguish ordinary stage visits, attempts, retries, failures
and interruptions. A refresh observes status only; it never advances the
workflow. Reviewer activity is reconciled against terminal attempt evidence, so
a completed review is not shown as still running merely because a later verdict
application or stage transition is pending.

## Reopened human-testing repairs

The reopened testing round asked for a causal timeline, usable Settings without
a selected development and a working New Development start. The integrated
authority now supplies the console with explicit causal predecessor
relationships derived from durable stage transitions, dispatch evidence and
attempt-correlated completions. Containment remains a separate relationship.
Parallel attempts fork from their actual prerequisite, a joined stage references
every evidenced completion, a retry follows its own failed or interrupted
attempt, and a reopened stage receives a distinct visit identity. Legacy
snapshots without edge evidence stay honestly unknown; card position is never
used to invent an edge. Selecting a historical node shows the output references
recorded for that exact attempt, not output from a later attempt or another run.
The console renders these edges and the surrounding selection, refresh, Next and
elapsed-time behaviour; refresh never advances the workflow by itself.

An archive destination can now be saved globally with no development selected.
The gateway no longer dereferences a missing run entry for a global save, the
chosen destination survives a reload, and cancellation changes nothing. An
invalid destination, such as a file where a directory is required or an
unwritable parent, is refused as a typed validation error before any
configuration is written. Repository-scoped and active-development Settings
continue to use their own explicit scope.

New Development now accepts the reported numeric, underscore-separated
requirement filename together with absolute project and requirement paths. The
console derives a valid lowercase hyphenated slug, sends the original paths
unchanged, and creates exactly one development and one planning conversation;
a retry after a typed failure reuses its request identity and cannot create a
second run. The development listing now carries the registry authority token so
the following revision-checked creation is valid, and the creation path keeps
standard output reserved for the single response object.

## Planning records

The canonical planning question-and-answer record remains a human-editable
Markdown document. Saving an answer persists a new version and requests a
visible reread notice; submitting it to an active session is a separate state,
and consumption by the agent is a third state. Saving never grants approval.
When a session is busy, the saved answer is retained and reported as saved rather
than silently treated as a simultaneous turn. Credential-looking content is
redacted with an explicit label; the system does not claim to recognize every
possible secret. Values named by the configured redaction environment setting
are also scrubbed from answers, saved questions and conversation text before the
broker, the answer store or the Q&A document records them, and the values
themselves are never written into run state.

## Verification and platform evidence

Automated verification for this delivery uses stub agents only. The focused
workflow and gateway tests cover the audit outcomes and invalidation, retention
reporting, structured status, stdout purity, revision and idempotency behavior,
event replay, one investigation per evidence binding, repository-backed
integration proof and override, verified archival, resource-bound cleanup
preview and authorized cleanup closure. The reopened testing repairs add
event-backed causal timeline checks for parallel attempts, retries, joins,
reopened visits and legacy gaps; exact-attempt output binding; a real loopback
HTTP round trip through the command-line gateway for New Development with the
reported filename shape; and global archive Settings with no run entry, an
isolated global configuration, a reload and a refused invalid destination.

Packaging verification also builds a wheel from the real project offline and
checks that the delivered console files are present with their source content,
not merely that the include policy is configured. The full repository suite and
lint check were also run before this handover; exact commands and outcomes are
recorded there.

All evidence in this handover is from native Fedora Linux. Windows and
PowerShell 7 behaviour, the native Windows picker and a Windows UI were not
exercised and are not claimed. The Fedora native picker and real desktop
appearance still require an operator smoke check. Headless browser tests prove
DOM interactions, not native dialog appearance.
