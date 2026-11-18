# Round three contracts and durable records

This guide explains the planning and record-keeping behavior delivered in the first
round-three workstream. It describes meaning, guarantees and limitations for an
operator or reviewer who does not read source files. Detailed schemas, field lists
and command grammars are technical interfaces and are intentionally not reproduced
here.

## Why this work exists

Round two exposed three related weaknesses. Reopening an approved plan could forget
that a completed worker had already been reviewed, so that worker was dispatched
again. Retained documentation was tied to a fresh file change, so unchanged but
still-relevant documentation could disappear from review. A revalidation of
unchanged work could be charged against a historical repair allowance. Round three
separates completion, retention, review inputs and accounting so those failures can
be prevented or detected rather than hidden.

The same workstream prepares the shared language for the later interactive browser
experience. The browser must not invent its own workflow or its own answers to
questions; it uses the same strict records and the same authority as the command
line.

## Canonical plan package

A planning package is more than a manifest that parses. The complete package is
validated together, and the validation used before planner exit and before approval
is the same validation used by a draft diagnostic check.

The plan document has a fixed set of required sections: the requirement-gap
assessment, scope and decisions, repository assessment and retained work, delivery
order and ownership, interfaces, acceptance criteria, verification and operator
acceptance, and risks and continuation. A missing section is reported by file and
heading. An empty section is reported the same way. The error names the file so a
planner can correct it without guessing which artifact failed.

Draft diagnostic mode still checks every package file and every required section.
It deliberately does not declare the plan ready and it never approves execution. A
plan package that is structurally sound but whose discussion is not ready is shown
as unready with its blocking questions listed.

The supplied plan template passes the same check. That means the instructions and
the validator cannot drift into the round-two situation where the template looked
acceptable but planner exit rejected a differently named heading. Reviewer and
worker instruction files are still plain Markdown; they do not gain invented
front-matter schemas.

## Planning questions and answers

The canonical question-and-answer record is human-editable Markdown. Each question
keeps a stable identity, its order, its session context, its current version and
its link to earlier versions. Raw operator responses are preserved exactly,
including blank lines, indentation, trailing newlines and fenced-looking text. The
record stores a length check so a hand edit that accidentally truncates or pads a
raw answer is reported instead of silently accepted.

Planner interpretations, assumptions and decisions are kept in separate sections.
They are never presented as if they were the operator's words.

A saved answer and an answer delivered to the planner are different states. Saving
writes the persisted record atomically and writes a visible reread notice for the
planner. It does not claim that a planner has read the answer, and it does not grant
approval. A separate acknowledgement marks an answer as consumed. A failed or
interrupted delivery remains visible as failed or saved rather than being reported
as consumed.

Corrections append a new version and retain the earlier versions. A stale editor
cannot overwrite a newer answer; the conflict is reported with the current
revision. Repeating the same delivery identity with identical content returns the
original record without creating a duplicate. Reusing that identity with different
content is refused. An interrupted save resumes from the persisted revision.

Credentials that are recognized in an answer are removed before persistence, and
the affected record is explicitly labelled as redacted with a reason. The record is
then not described as a verbatim original. This is a warning and removal aid for
recognizable credential shapes and configured secret values; it is not a claim that
every possible secret in arbitrary prose will be detected.

## Retained work and documentation

A worker can be declared as either working or retained as complete. Retention is
never inferred from a default or from the presence of files in a checkout. It
requires an explicit handover reference, the reviewed commit and content bindings
for the retained material. A retained declaration without that provenance is
refused, and retention metadata on an ordinary working assignment is also refused.

Retained documentation is validated against the immutable content that was
reviewed. It is listed separately from newly changed files, so a worker does not
have to create an artificial edit merely to make old documentation visible. A
declaration that pretends a retained file is newly changed is rejected, and a
retained file whose content no longer matches its recorded hash is rejected.

The documentation reviewer receives changed documentation, validated retained
documentation and code-free narrative context. This guide is itself an example of
that narrative boundary.

## Accounting, audit and time records

The durable records distinguish attempt identity, repair ordinal, assignment,
issue, review and investigator or impact work. A revalidation is not a repair.
Review application is not a repair. Only an actual unsuccessful repair outcome is
charged, and only once. Historical counters and lineage are preserved; the records
do not invent missing historical outcomes.

An accounting audit is a typed, revision-bound statement of what was expected and
what was actually recorded, with discrepancies and references to the evidence.
Time records keep attempt-specific UTC start and completion instants and an explicit
outcome. An unavailable legacy timestamp stays unavailable rather than being guessed
from a preference or a process name.

These are storage and contract foundations for the later reducer work. They do not
by themselves change an existing run's lifecycle.

## Delivery, archive and cleanup records

Delivery acceptance is a frozen record of the accepted candidate, the baseline, the
original target reference and the delivered product paths with content and mode
evidence. Runtime plan material, instructions, handovers and journals are excluded
from that product inventory. Findings and contextual user decisions are also not
exported automatically; they need an explicit product-documentation designation.

Integration verification records the resolved target commit, the candidate binding,
the proof kind and honest reasons. Rewritten-history equivalence and ordinary
ancestry are evidence, not a claim that a remote was published. A failed proof stays
recorded as failed.

The final decision is a separate record with an explicit action, rationale and
override flag. Accepting a failed proof as-is is possible only as an explicit,
labelled decision; it never becomes a claim that the proof passed. A decision bound
to an older target does not survive a target change.

Archive receipts bind an external archive destination, an inventory hash,
per-entry content hashes, accepted and target commits and completed verification.
An archive is not reported as verified until its contents have been checked. A
cleanup authorization binds the exact resources and the archive, verification and
decision records that justify removing them. Dirty or unfinished resources remain
blocking.

## Shared gateway language

The browser experience planned for the rest of round three needs one versioned
request and response language. This workstream freezes that language and its golden
examples before any browser implementation starts.

Every request names a protocol version, a stable request identity, an operation, an
optional run identity, an authority revision when the operation mutates something,
and an exact parameter object. Unknown fields are rejected. Read operations do not
pretend to carry a mutation revision. Mutation identity is checked before staleness,
so retrying the same request returns the original outcome instead of acting twice.
The same identity with different content is a conflict.

Responses contain exactly one of a result or a typed error. Errors use the existing
error categories and stable codes, with operator-safe messages and no secrets, raw
logs or source excerpts. The command exit status maps deterministically from the
error category, and success is the only zero.

Streaming is line-delimited, not a browser event-source or socket protocol. A stream
opens explicitly, then carries events, heartbeats, gaps and a final end record. A
missed history cursor is reported as a visible gap and retained direct replies may
be replayed; transient tool activity is never reconstructed. A disconnect cancels
only the subscription, not the run or the underlying agent conversation.

Golden request, response, error and stream examples cover every operation. A fake
command implements the same wire protocol without calling a model, so later browser
work can be tested deterministically and the real command can later be checked
against the same examples. The fake does not replace an end-to-end test of the real
combined system.

## Authoritative run revision

A successful run-scoped response now reports the run authority that exists after the
operation, using the revision field that was already part of the shared envelope.
There is no second authority token and no change to any operation result shape. The
run revision stays distinct from the feedback document hash, the context-local saved
answer version and the request, conversation or delivery identity; agreement in one
of those values never stands in for agreement in another.

Conversation startup is the clear example. Starting a conversation changes durable
run state, so its successful response carries the post-start revision, not the
pre-start revision the caller sent. The next dependent save or send must use the
returned authority. An operation that succeeds without advancing state still reports
the current observed run authority rather than an empty value. Checklist, answer and
notification mutations follow the same rule, and settings keep their configuration
revision while development creation keeps its registry revision.

Reads remain read-only and still send no expected revision, but a status observation
and a feedback read report the authority of the same coherent observation that
produced their result. A response must not combine a freshly read revision with an
older gate, hash or saved version as though those had been observed together.
Older successful observations that carry no revision stay readable; they mean
unknown authority, not authority zero, and they cannot authorize the next mutation.
A caller in that position must explicitly read current status or feedback before
enabling the next dependent action, or show that recovery is unavailable. It must
never guess or reuse an older token.

Persisted replays also stay historical. A replayed response describes the original
operation and keeps its original revision and delivery result; it is not a fresh
authority read and must not move the interface backwards. Errors never grant
authority either. The generated golden examples cover post-start authority, a
coherent feedback read, a status observation, a legacy null-revision success and a
replayed save, and the fake command adopts the authority a successful mutation
reports without ever rolling back to an older token.

These are shared language and fixture guarantees only. Writing the durable revision
in the production handlers, adopting it in the browser before Send, ordering
asynchronous observations and recovering from a genuine conflict remain the
workflow and interface workstreams' work and are not claimed here.

## Timeline graph language

The status snapshot describes the workflow timeline as a graph, not as a flat
sequence. Each node keeps its existing identity, containment parent, visit identity,
attempt identity, stage, kind, state, UTC timestamps and output references. It also
carries the immediate incoming causal edges: the nodes that must be evidenced before
this node. Those edges are ordered by stable event order and refer only to nodes in
the same snapshot.

Containment and causality are deliberately different. The parent field says which
stage visually contains a node; it is not a causal edge. Parallel attempts fork from
their actual prerequisite rather than from each other, a joined stage references every
evidenced prerequisite completion, and a retry follows its own failed or interrupted
attempt. Reopened stages receive distinct visit identities. A node may legitimately
have several incoming edges, which is how a join is represented, and several nodes may
share one prerequisite, which is how a fork is represented.

Unknown history stays unknown. A node record written before this field existed loads
with an empty edge list, which means either a genuine root of the current snapshot or
a legacy gap. Consumers must not infer a sequence from array position and must show
the gap as unavailable. An incomplete snapshot may show an open frontier; no future
dispatch, completion, edge or final event is invented.

The contract refuses a self-edge, a repeated edge, a reference to a node outside the
snapshot, a repeated node identity and a directed cycle. A snapshot that cannot
describe an acyclic causal graph is rejected instead of being rendered as if it were
valid. The published graph schema, the shared status examples and the fake command
are generated from the same contract, so they cannot drift apart silently.

The shared examples cover a fork and join with a running frontier, a retry chain with
a reopened stage, and a legacy snapshot with no edge field. They are inputs for the
interface and workflow workstreams; this workstream does not render the graph, project
workflow events into it, or add a second status authority.

## Structured watch snapshot and system-check outcomes

The status record can carry an optional structured watch table alongside its
ordinary console text. When present, the table uses the same fixed column set as
the command-line watch: agent, status, attempt, provider, model, elapsed time, last
system-local activity, checks and output. Each row keeps its logical agent identity
and, when one exists, its attempt identity. Every row has exactly those nine text
cells in that order, and the table refuses a wrong column set, a short or padded
row, a repeated row identity or an unknown field.

The output cell is the complete permitted watch output for that observation, kept
as literal text. It is not expected to be reconstructed from terminal colours,
wrapped table borders or console layout. The interface applies its five-line preview
and truncation marker, while the command line keeps the full output. The ordinary
watch text remains a separate complete console rendering. An older status record
without the structured table keeps its watch text and is shown as having an
unavailable structured table rather than pretending that rows were recovered.

System checks now have their own outcome record instead of reusing reviewer fields.
Each record names the run, cycle, worker, attempt, issue, assignment, repair ordinal,
result, whether it charges a failed repair, its supporting evidence and an explicit
UTC recording time. The record's operation identity is derived from those run,
issue, assignment, ordinal and attempt parts; a mismatched identity is refused. Only
a repair that was actually dispatched can be reported. A successful check can never
charge a failed repair.

The records are strictly separated from review outcomes. Repeating identical
evidence is idempotent and adds nothing; reusing an operation identity with different
evidence is refused. A failed repair ordinal cannot be charged by both a system check
and a review outcome, and a record cannot claim an ordinal that was never dispatched.
Historical counters, outcomes and lineage are never reset, zeroed or backfilled, and
missing or conflicting evidence remains classified as inconclusive rather than
being turned into a zero expectation. These are record and validation guarantees;
the workflow that writes current outcomes and the audit that classifies history are
separate workstreams.

## Canonical plan reference and recorded node output

A run's status can now carry an optional authoritative reference to that exact
development's current canonical plan document, with the hash recorded when the
plan was approved. The reference is not resolved from the project root, the
directory the command happened to run in, or another development. When the
metadata is unavailable the status says so honestly instead of falling back and
inventing an approval. An older status record without the field behaves as if the
metadata were unavailable.

The reference exists so the interface can distinguish the approved revision from
an edited draft. When the observed document hash equals the recorded approval
hash, the document may be labelled the approved revision. A different hash is the
current unapproved draft. No usable approval identity means the approval identity
is shown as unavailable. The current hash is never substituted for the approval
hash, and a concurrent change is never silently labelled approved.

Recorded node output has its own read-only read. It is scoped to the selected
run's evidenced node and to that node attempt's recorded output references, so a
historical selection opens its own attempt's handover, verdict or other recorded
Markdown rather than a later attempt's or another run's file. The request must
name the node and the recorded document reference; there is no arbitrary file
read, no filename guessing and no widening of the ordinary plan or answer file
reads to all run files.

The returned reference, text and hash describe one coherent observation. A file
whose content no longer matches its recorded hash is reported as stale. A
document the run never recorded for that node is refused as an invalid request,
and a missing file is a clear invalid request rather than an empty document.
Reading is always read-only, node output has no save operation, and a missing or
removed output never falls back to the latest output.

The strict records and shared examples are delivered here; resolving the actual
run, node and file is the workflow workstream's work, and the visible action and
safe Markdown viewer are the interface workstream's work. Neither is claimed
implemented by this guide.

## Human-test feedback records

The current human-test gate now has its own shared record language. A feedback
record is bound to exactly one run, one evidenced human-test visit, the candidate
under test and the lifecycle cycle of that gate. Blank, missing or malformed
identities are refused, and a caller cannot substitute browser selection, node
order, the current Git revision or the newest timestamp for that authority. When
no current gate is evidenced, the honest answer is unavailable; a historical
NOTIFY visit is not promoted into the current gate merely because its label
matches.

A status observation may carry an optional projection of the current gate: its
context, the canonical feedback document when one exists, and the latest saved
answer for that context. Older observations and runs without a current gate have
no projection and keep existing behavior. The projection is a read; observing it
never creates the feedback file, changes a revision or writes lifecycle evidence.

Feedback reading returns the canonical document text exactly, or an explicitly
empty read when the document does not yet exist. Callers cannot choose a path,
and the read never falls back to the planning question record or a project-root
file. A saved feedback answer keeps the complete multiline operator wording, the
canonical document reference, a context-local version, the saved revision and a
stable delivery state.

Saving and sending are different states. Saving the editor document persists a new
version and reports it as saved; it does not start a model, notify the planner or
approve anything. First creation must confirm that no document exists yet and that
no earlier version is current; later saves must match the document content the
editor actually loaded and the latest saved version. An older cycle's existing
file is retained and treated as observable prior content rather than erased, and a
correction creates a new version instead of rewriting history. Recognizable
credentials are removed before persistence and the record says it was redacted
rather than claiming a verbatim original.

Sending submits one exact durable saved version, never loose editor text. If the
feedback conversation is missing, unavailable or busy, the saved version remains
saved and the interface must say so rather than claim a submission. Only an
accepted conversation marks the version submitted; consumption is claimed only
with an actual receipt. Repeating an identical request, or submitting the same
version again, cannot duplicate feedback or create a duplicate model turn. A
changed request under the same identity is a conflict, stale content is reported
with reload guidance, and an interrupted delivery is reconciled before any resend.

A testing-feedback conversation is bound to the same run, gate context and purpose,
and uses the planner-capable configuration rather than quietly reusing a planning
session that happens to share the run and round. Planning conversations keep their
existing requests and answers; the two purposes are refused when their required
binding is missing or when the wrong binding is supplied.

These are strict shared records, generated examples and a fake command. Resolving
the real current gate, writing durable versioned feedback, redacting configured
secrets, delivering to a real conversation and drawing the new feedback editor
remain the workflow and interface workstreams' work. Saving or sending feedback
can never execute done, grant execution approval, advance a stage, reopen work or
dispatch a repair.

### Recovery after an external edit

A feedback observation now also carries the latest durable version for that exact
context, reported separately from whether the saved answer still matches the
observed file. When someone edits the feedback file outside the interface, the
observation reports the new text and content hash, keeps the latest durable version
visible and withholds the saved answer because its recorded content no longer
matches. The saved history itself is not erased. Observations written before this
version information existed are treated as unknown rather than as an empty history
or as version zero.

This separation is what makes recovery possible without pretending the external
edit was an ordinary save. The interface can refresh the observed content and the
latest version, keep the operator's unsaved draft and its base, and ask explicitly
whether to keep or reapply the draft or to replace it with the canonical text.
It must not overwrite, merge or discard silently, and automatic refresh must not
make that decision. A following save names the newly observed content and the
latest version, so it records a new version instead of looping on a stale one, and
a send delivers exactly that new version rather than the older matching answer.
The external content and its provenance are retained before replacement, and the
same redaction rules apply.

The shared examples cover a matching read, an externally changed read, a removed
file whose history survives, a context with no history yet, an older observation
without version metadata, a stale context and a save after an external change.
They are examples and contracts only. Durable version storage, the production
gateway behavior, the browser draft and conflict experience, and real broker
delivery remain other workstreams' work. Initial Save and Reload success does not
pass the later external-edit recovery case, and Send remains unconfirmed until the
operator records it.

## Packaging policy

The browser work uses only the standard library for its local server and plain
browser JavaScript for its interface. The already-locked Markdown parser is promoted
to a direct runtime dependency at its existing locked version; no new wheel or
framework is introduced. Future interface assets are included by packaging policy
even before that directory exists, and the policy is tested with temporary fixture
assets in a copied project. Native file selection and a browser executable remain
host prerequisites, not Python dependencies.

## Verification and limits

The delivered contract, storage, fixture and packaging tests use stub data and fake
command invocations only. No paid or live model call is made. The checks run in this
worktree were the focused contract tests and the repository test and lint suites;
their actual outcomes are recorded in the worker handover.

The browser interface, conversation broker, workflow authority, archival execution
and cleanup execution are separate workstreams. This guide does not claim they are
implemented or accepted here. Human testing feedback for the round-three
candidates, including the cycle-four reopen, the cycle-five connector and
NOTIFY-gate findings, the cycle-six connector-detour retest, the later
external-edit recovery failure and the cycle-seven revision failures, has been
recorded verbatim in the designated product record; every overall result was not
passed. The cycle-four status-panel screenshot, the earlier timeline reference, the
two cycle-five screenshots and the cycle-six connector screenshot are retained
externally because this workstream's exact write scope does not include a product
image asset; no relative product image is claimed. Human acceptance remains pending
and is not claimed here. The connector routing, current-gate projection, feedback
editor and save/send delivery, compact status rows, overflow growth allowed by Q036,
timeline spine, plan action placement and output viewer are other workstreams'
visible behavior, not this guide's delivery. Native Windows execution was not
available in this environment, so no Windows verification is claimed. Native
desktop file-picker and browser behavior remain host-level acceptance evidence for
a later stage.
