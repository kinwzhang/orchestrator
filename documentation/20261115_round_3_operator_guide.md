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

## Reviewer completion, watch snapshot and startup

A completed reviewer is reported from the recorded completion of its exact
attempt, whatever order the two independent reviewers finish in. The terminal
duration is frozen at that completion; a stale persisted running value in an
older snapshot, including a snapshot written before this repair, is shown as
the completed attempt without rewriting the stored history. An event for an
older attempt never terminates a newer one, and a missing terminal record stays
unavailable rather than being guessed from the current clock.

Status, the watch table and the console preview now describe the same
observation. The gateway status carries a structured watch snapshot with the
same nine columns and rows as the watch command, including the complete
permitted output text before the console applies its five-line preview. Cell
text is literal and stripped of terminal control sequences. The ordinary watch
text remains available in full. Reading status or watch never saves state or
advances the workflow.

Starting the console with `orch ui` prints its actual reachable loopback origin
with the real bound port before it begins serving, so a supervising process or
operator can see the address immediately; requesting port zero still shows the
allocated port. The announcement contains no access token. If binding fails, no
success address is printed and the command exits unsuccessfully.

## Checks, retention and the accounting audit

System-check repair results are retained against the exact run, issue,
assignment, repair ordinal and attempt. An initial check failure opens an issue
but is not itself a failed repair; an infrastructure retry and an unchanged
approval revalidation do not consume a repair. A repair that later fails charges
its ordinal once, and a successful check, a repeated check or a replay cannot
charge it again. A later failure cannot charge the ordinal of an already
finished issue; an unrelated failure needs its own lineage.

The audit reconstructs historical repairs from retained dispatch and check
evidence instead of assuming zero from an empty outcome list. A successful
reconstruction, a proven incorrect or duplicate charge, and missing or
conflicting evidence are reported separately, with journal references. The
audit never edits counters or outcomes, and changing the relevant evidence or
candidate invalidates a previous clean conclusion. An earlier reopen interval is
audited too, so a redispatch of a retained worker remains visible after a later
reopen rather than being hidden by the newest notes.

A worker approved for retained completion is never invoked, even when an older
launcher cleared its checked marker. Before any work wave, dependency import or
dispatch, the engine verifies the reviewed pin, the retained handover and the
approved owned content hashes against the current candidate; valid content is
marked complete through audited retention, while drift, a missing handover or
ambiguous lineage stops before any agent call. A retained worker's approved
guide is included directly from the approved manifest and candidate in the
documentation review, even when its latest no-edit handover lists no documents.
Imported dependency commits stay distinct from reviewed owned content.

An empty pass verdict still has accepted-result and completion evidence; it
simply has no findings to apply, so no review-application row is expected and
none is invented.

## Authoritative plan and recorded-document reading

Each development keeps one canonical plan document inside its own registered
plan folder. The console reports that document with the hash actually observed
and, separately, the approval hash recorded when the plan was approved. A match
means the shown revision is the approved one; a difference means the current
content is an unapproved draft; an absent approval identity is shown honestly
as unavailable. The project root, the directory the command was launched from
and another development's plan are never used as fallbacks. A project whose
root contains a stray plan file therefore no longer produces a missing-document
error, and two developments open their own plans independently.

Reading or saving the plan kind resolves only that registered canonical file,
including after symbolic-link resolution; a link that points outside the
registered folder is refused. Saving still uses the hash returned by the read
and still requires renewed approval when approved content changes.

A selected historical node may offer its recorded Markdown output when that
output was actually written for that node's own attempt. Opening it is
read-only and never falls back to the latest attempt, a guessed filename or a
different run. Missing, changed, unrecorded and out-of-root references are
reported as distinct errors; a changed file is a stale-document conflict, and a
symbolic link cannot be used to read arbitrary files. The general plan and Q&A
file reading was not widened into a general run-file browser.

## Failure ancestry and the shared timeline

Failure and escalation markers are attached to evidence that already exists.
A check failure binds to the worker attempt that was actually dispatched, and an
escalation binds to the attempt it explicitly names or, when it names none, to
the stage visit whose recorded transition was in effect. When no such binding
was recorded, the relationship is left visibly unknown rather than inferred
from list order or timestamps. New check-failure records also name their attempt
and check identity so later projections do not need to guess. Viewing the
timeline or opening a document is read-only and never changes the journal,
counters or workflow position.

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

This repair adds barrier-controlled concurrent-reviewer journeys in both result
orders, replay of already accepted results without duplicate calls or charges,
terminal-evidence projection for status, watch and gateway, a structured watch
snapshot on the real gateway, historical system-check sequences with empty
outcomes but real repair and check evidence, once-only failed-repair charging,
retained-worker no-invocation with content-drift and missing-handover refusal,
every-reopen retention auditing, retained-guide projection from the approved
manifest, and a real subprocess check that the console announces its reachable
loopback address before blocking and prints no success address when binding
fails.

The cycle-four repair adds real command-line and loopback HTTP journeys for the
canonical plan reference and recorded node output. They cover a project root
with no plan, decoy plan files in the project root and launch directory, two
developments with different plans, approved-versus-draft revisions, observed-hash
saves, stale saves, changed and removed outputs, a wrong run or node, an
unrecorded path and a symbolic-link escape. Failure-ancestry tests cover a check
failure bound to its attempt, an escalation bound to an explicit attempt, one
bound to the active stage visit and a legacy case that stays unknown.

Packaging verification also builds a wheel from the real project offline and
checks that the delivered console files are present with their source content,
not merely that the include policy is configured. The full repository suite and
lint check were also run before this handover; exact commands and outcomes are
recorded there.

For this run's bounded process restart, operator retesting uses a fresh process
from the completed worker checkout and, after promotion, a fresh feature
checkout; no already running server or agent process is hot-patched. Run the
documented status, watch and UI commands from that fresh checkout and confirm the
printed address, terminal reviewer state and status table there. Automated and
prior-review evidence is not a substitute for the operator's human retest.

All evidence in this handover is from native Fedora Linux. Windows and
PowerShell 7 behaviour, the native Windows picker and a Windows UI were not
exercised and are not claimed. The Fedora native picker and real desktop
appearance still require an operator smoke check. Headless browser tests prove
DOM interactions, not native dialog appearance.

## Current human-test feedback gate (round six)

When a run is awaiting human testing at its NOTIFY stage, the status observation
now names exactly one authoritative current gate: the latest recorded NOTIFY
visit, the candidate under test and the lifecycle cycle of that visit. That gate
node is shown as awaiting human input and is selectable. Earlier NOTIFY visits,
including visits with the same label, stay complete and read-only and never gain
active feedback controls. If the current identity cannot be proven from recorded
evidence, the gate is reported as unavailable rather than guessed from the
selected card, array order, Git state or a timestamp. Reading status or feedback
never writes a document, changes a version or alters the journal.

The node detail for the current gate offers a multiline feedback editor with
Save, Send and Reload. The editor loads the run's canonical testing-feedback
document. Saving writes the complete editor text, keeps earlier saved versions as
durable evidence, requires the document hash and version that were actually
observed, and works without any model capability. Saving is labelled as saved,
never as submitted or accepted, and it does not approve execution, accept
delivery, advance a stage, reopen work or dispatch repairs. A correction is a new
version; a changed document or outdated version is refused with reload guidance
while the unsaved draft is retained.

Send submits one exact saved version to a testing-feedback conversation created
with the planner role and bound to the same run, gate and purpose. A planning
session is never reused merely because the run or cycle matches. Submission is
recorded only after the conversation accepts the turn; missing, busy or failed
capability keeps the saved version and the editor text. A submission is labelled
submitted but not accepted, and acceptance remains a separate operator action.
Configured secret values are redacted before feedback text reaches the canonical
document, version store or broker. Repeating the same request returns the
original result, and an interrupted or uncertain delivery remains pending until
it is reconciled instead of silently sending a duplicate turn.

The typed file-save path deliberately refuses to write testing feedback so it
cannot bypass this versioning; feedback is written only through the dedicated
save action. Planning questions and their answer records keep their existing
behavior.

Operator checks for this gate use the documented commands from a fresh process
in the completed worker checkout:

```bash
uv run orch status <slug> --json
uv run orch watch <slug> --json
uv run orch ui
```

The browser shows the gate, the saved versions and the honest saved, submitted
or unavailable states. Automated evidence uses temporary stores, isolated
configuration and stub agents, and includes real browser requests through the
loopback server to the production command-line gateway for the current gate,
historical read-only visits, first save, reload and staleness. It does not prove
real broker model replies, native desktop appearance or human acceptance.

## External-edit recovery for feedback (round seven)

The feedback read and the status projection now report the latest durable saved
version for the exact current gate independently of whether its saved answer still
matches the bytes on disk. If the canonical feedback document changed outside the
editor, the observation still names the latest saved version but suppresses the
matching answer so the interface cannot present external bytes as a saved answer.
Reads remain read-only: reloading never creates a version, never imports external
text and never changes lifecycle evidence. A legacy observation that carries no
version metadata is reported as unknown rather than as version zero.

When saving after an external edit, the gateway requires the refreshed document
hash and the context-local latest version, then records the new text as the next
monotonic version. The external base content and hash are preserved as provenance
before the canonical document is replaced, secrets are redacted first, and earlier
versions and their immutable copies remain durable. A missing document with saved
history is reported honestly; recreating it starts another version instead of
resetting or losing that history. Version history is kept per exact gate, so a
later cycle starts its own history without erasing the earlier one.

Send submits exactly one explicitly saved version, and the planner-consumed input
points at that version's immutable copy and recorded hash rather than the mutable
canonical file. A later external edit, including one that lands while the message
is being delivered, cannot substitute different bytes under the old version. The
reread notice names the same immutable copy, hash and version, and retains the
canonical document only as context. Replaying an already submitted version returns
its original result without a second turn; pending or uncertain deliveries stay
interrupted until reconciled. A new save or submit request has a new identity,
while retries of the same request return the original response. None of these
actions approves execution, accepts delivery, advances a stage, reopens work or
dispatches a repair.

The node detail offers an explicit keep-draft or replace-with-canonical choice
after external divergence; reload keeps a dirty draft and its base, refresh
updates the observed hash and latest version, and a page restart or reconnect
restores the durable history and text. Producing or replacing a draft never saves
automatically.

Operator checks remain the documented fresh-process commands:

```bash
uv run orch status <slug> --json
uv run orch watch <slug> --json
uv run orch ui
```

Round-seven automated evidence uses temporary stores, isolated configuration and
stub broker or stand-in live broker records. It includes real loopback HTTP to the
production command-line gateway and real headless Chrome performing a first save,
an external edit of the canonical file, reload with a retained dirty draft, an
explicit keep choice, a second save with the refreshed hash and prior version, a
page reconnect, and independent read-back of canonical bytes, version copies,
provenance, receipts and the lifecycle. It also covers the delivery race where the
canonical file changes between submission validation and broker consumption. It
does not prove real model replies, native desktop appearance, Windows behaviour or
human acceptance. Automated and prior evidence is not human acceptance.

## Run authority after Save and conversation startup (round eight)

The production command-line gateway now reports the current run authority on every
successful action that belongs to a run. Most importantly, starting the first
testing-feedback conversation reports the authority that exists *after* the
conversation record is durable. Before this change, startup advanced the run but
returned no authority, so an immediately following Send used the older token and
was refused as stale; the later Save inherited the same obsolete token. The first
Send after startup now proceeds with the returned authority, and a later Save uses
the authority reported by the completed actions rather than the token observed
before them.

The same rule covers the other conversation actions, chat, planning answer save
and notify, feedback save and submit, workflow actions, audit decisions,
integration verification and decisions, archive creation and cleanup confirmation.
A successful action reports the authority persisted after its effect, even when
that action did not advance the run. Settings keep their configuration authority
and development creation keeps its registry authority; those are separate domains
and are not replaced by run authority.

Reads are coherent observations, not mutation authority. Status and feedback reads
still require no expected authority, but they now report the authority of the same
observation used to build their result. A read never reloads a newer authority and
pairs it with an older document, gate or version snapshot. A replay returns its
original recorded response and original authority; it is history, not a fresh
observation, and it cannot roll the interface backwards. A failed action reports
no authority at all, so the next step must refresh rather than guess.

Run authority, feedback document hash, context-local saved version, and request,
conversation or delivery identity remain separate facts. Advancing one never
substitutes for another. None of these actions approves execution, accepts
delivery, advances a stage, reopens work or dispatches a repair.

Operator checks remain the documented fresh-process commands:

```bash
uv run orch status <slug> --json
uv run orch watch <slug> --json
uv run orch ui
```

Round-eight automated evidence uses a temporary store, isolated configuration, a
stub adapter executable and a stub broker that records queued commands without
starting a model. It drives real headless Chrome through the real loopback server
and the production command-line gateway through the complete first-conversation
sequence: save version one, start the feedback conversation, Send exactly version
one once, edit, and save version two without a manual reload. An independent trace
shows the authority on each request and response, and an independent read-back of
durable history, immutable version copies, receipts, the queued message and the
unchanged lifecycle confirms the outcome. Separate real-HTTP journeys cover a
competing writer, an explicit recovery save without a stale loop, replay of an
original request, and the other conversation and answer actions. These checks do
not prove real model replies, native desktop appearance, Windows behaviour or
human acceptance. The reported timeline routing failure described here was a
separate failed human retest and is not established by this gateway evidence; the
round-nine section below records the later bounded adoption of that repair.

## Round nine: adopted timeline repair and evidence limits

The reviewed manual timeline repair is adopted into normal delivery as a bounded
change of the workflow projection and its retained-history regression together with
the interface workstream's five browser paths. The combined result preserves the
recorded history rather than redrawing it: a same-stage-visit retry still follows the
preceding turn, a cross-visit continuation follows its own current stage visit even
when an older attempt was interrupted, and earlier attempt and interruption evidence
stays present. Route layout uses ordinary gaps before reserving gutters, forks turn in
order, and shared arrival gaps are ordered so join members keep separate tracks and
arrows. Text on timeline cards stays selectable through pointer release and background
refresh, and ordinary activation still opens node details.

Operator checks for this adopted change remain the documented fresh-process commands:

```bash
uv run pytest -q tests/workflow/test_timeline_retained_history.py tests/ui/test_ui_browser.py
```

Automated evidence runs the retained production-history scenario at ordinary and narrow
widths in headless Chrome against the real loopback server. It checks the shared
retained history, interruption history, straight aligned connections, short local
routes, one narrow traceable gutter for a genuinely long worker input, separate fork
and join ports, obstacle clearance and visible bridge crossings. The regression also
keeps the negative evidence that reverting the shared-gap arrival ordering fails the
join checks even though the ports remain distinct. The earlier Save, conversation
startup, exact-version Send, later Save and conflict recovery journeys remain
regression checks with their own dispositions.

The recorded operator judgement that the manual patch looked good is retained as
scoped historical evidence for that manual patch. It is not final acceptance of this
normal-delivery candidate. Automated results come from native Fedora Linux with
headless Chrome and stub agents; Windows, PowerShell and native desktop appearance are
not verified, and no live or paid model call is made. The operator still reviews the
immutable candidate after the integrated checks, independent review and audit, and may
still need to confirm the single narrow gutter and text selection on a freshly served
candidate.

