# orch round three: lifecycle integrity and interactive UI

## Planning mandate

Plan the third enhancement round for orch, including the complete round-three backlog and the supplied Web UI requirement below. These are planning inputs, not execution approval. Start with a requirement-gap assessment and focused questions; explicitly report if no gaps are identified. Settle scope, dependencies, acceptance and delivery order with the operator before marking discussion ready. Do not silently drop requirements or infer approval from a planner chat message.

CLI remains preferred and fully supported. The UI must use the same workflow authority and durable evidence, not a parallel lifecycle. Resolve how interactive planner sessions, streaming, user messages, approval and graceful exit work with current agent capabilities. Resolve the distinction between planner readiness and recorded execution approval, and between independent reviewers and human acceptance. Resolve browser-local UI timestamps versus system-local CLI timestamps while preserving UTC records. Define the local browser/server file-selection boundary, supported hosting/access model and safe filesystem scope. Resolve archive availability after delivery acceptance versus verified integration and final cleanup. These are open planning questions, not predetermined implementation choices. Do not build UI code during planning.

## Confirmed round-two defects requiring fixes

Alongside the deterministic audit, explicitly plan fixes for completed-worker retention across reopen, repair outcome attribution, and retained documentation review inputs. Round-two investigation confirmed that reopen unchecked all workers and redispatched completed W03 despite the approved retention instruction. Its unchanged retained-file declaration failed against an empty new diff; declaring no changed files would have omitted retained documentation from review. That failure charged ordinal one on an already finished issue whose earlier repair had succeeded. Avoid creating artificial edits to preserve review inputs, or charging unchanged revalidation against historical repairs. Preserve counters and lineage; diagnose inconsistent historical records through supported audited mechanisms rather than manual state edits.

Read external round-two investigation evidence at /home/zwj808/.local/state/orch/runs/orch-round-2-2286d3e6/w03_reopen_investigation.md and cycle_two_invocation_unknown.md if present. Archived fallback: /home/zwj808/PycharmProjects/orc2610_archives/20261115_round_2_completed_124205. Round-two unknown invocation identities were expected because its launcher predated capture; do not backfill from preferences or dispatch/completion strings. Historical runs are evidence, not dispatch targets.

## Delivery documentation principle

Product documentation stays alongside code and tests in each assigned worker worktree and implementation commit. Do not create separate documentation branches. Plans, handovers, verdicts, investigation exchanges and orchestration evidence stay in external plan/run locations and must be excluded from the final project integration. Explicit orch product requirements, backlogs and operator guides belong in the project. Read canonical repository AGENTS.md, including the operator's uncommitted documentation-principle update; the feature checkout may initially contain its earlier committed version. Preserve unrelated local changes. No main merge, remote push, cleanup or paid/live implementation calls are authorized by this planning mandate.

## Round-three backlog snapshot

The original backlog is documentation/20261115_round_3_enhancement_backlog.md in the canonical project. Its recorded future-scope notes do not exclude these items from current planning; all require explicit approved assignments before implementation.

# Round-three enhancement backlog

Items recorded during round two for future planning. This backlog does not amend round-two scope or authorize implementation or live dispatch.

## Round-three enhancement checklist

- [ ] Extend delivery through post-acceptance integration verification, archival and explicit cleanup. Treat the current done action as delivery acceptance, allowing further operator testing; distinguish it from final requirement closure. The operator integrates into the intended project branch and then informs orch. Before deleting any owned worktree or temporary integration/feature branch, orch must verify that the accepted delivery is present in the explicitly identified target branch (main for orch), not merely trust the operator notification, run status or branch name. Define evidence for ordinary merge/fast-forward and for squash/cherry-pick integration; when equivalence cannot be established deterministically, refuse cleanup and request explicit resolution without treating an assertion as proof. Bind verification to the accepted candidate and target commit; detect changes since acceptance, incomplete integration and dirty/unfinished work. Preserve all work on failure. Archive plans, handovers, verdicts, investigation reports, journal/state and integration/verification evidence outside the target project's source tree, with an inventory and integrity verification, before removing owned resources. Commit delivered code, tests and product documentation together; exclude orchestration-only plans, instructions, handovers and back-and-forth from project integration. Make archive and cleanup resumable and idempotent, with explicit operator authority and exact resource ownership; never remove unrelated resources or reset historical counters. Mark the requirement finally finished only after verified integration and successful archival/cleanup, reporting retained resources and failures honestly. Do not automatically merge, push, deploy or infer remote publication from a local main check. Verify missing/partial integration, ordinary and rewritten integration histories, changed target/candidate, dirty resources, archive failure and crash/replay. This is future lifecycle scope; it does not authorize cleanup or alter the accepted round-two run.

- [ ] Add a deterministic accounting audit before advancing to human acceptance testing. Reconcile persisted issue/assignment repair counts, failed-repair counts, review rounds, reassignments and worker attempts against attempt-correlated journal events and actual recorded outcomes. Validate lineage, completed-work retention and dispatch eligibility against approved scope, including reopen and approval-only revalidation. Detect duplicate charges, unsupported increments, missing or conflicting evidence, and charges incorrectly attached to previously finished issues. Preserve historical counters; never silently repair state or reset allowances. Run the audit after checks/reviews and before the human-test transition, with revision/evidence binding so subsequent changes invalidate the audit. Persist a Markdown audit report with expected versus recorded counts, evidence references, discrepancies and an explicit clean/discrepant/inconclusive result. Deterministic checks decide whether investigation is needed; an optional bounded investigator receives only the relevant evidence and returns an investigation report, without editing implementation, plans, counters, state or journal, dispatching workers, or granting approval. Invoke it through normal tracked agent dispatch under existing configured limits, with durable identity and resumable completion; avoid duplicate investigation after interruption. After investigation, present the audit and investigation findings at the human-test gate, explicitly marking unresolved integrity concerns as requiring an operator decision rather than implying a clean delivery. The investigator cannot waive failed mandatory checks, exhausted allowances or existing escalation guards; those retain their normal blocking behavior. Verify clean and discrepant histories, repeated approval, reopen of unrelated work, duplicate events, missing evidence, concurrent review completion, and crash/replay. Motivating case: W03 was redispatched after reopen despite retained completion, then a handover/diff mismatch increased the failed-repair count on an already finished issue. This is future scope, not authorization to modify the active round-two run.

- [ ] Begin every planner engagement with an explicit requirement-gap assessment. Read the canonical requirement and retained discussion before proposing a delivery plan; identify missing, ambiguous or conflicting outcomes, scope boundaries, acceptance criteria, constraints and dependencies. Ask the operator focused clarification questions for identified gaps and record answers, assumptions and unresolved blockers in discussion.md. On resumed sessions, reassess against retained decisions without repeating resolved questions. If no gaps are identified, explicitly state that no requirement gaps were found in the reviewed material and record that assessment; do not silently skip it or claim completeness beyond available evidence. Keep planning unready while blocking gaps remain, and preserve the separate human execution-approval gate. Verify both gap-present and no-gap paths, including resumed planning.

- [ ] Capture and display planner session reference timestamps without an elapsed counter. Persist attempt-specific session start and completion timestamps in UTC, and display them in the system-local timezone with numeric offset in status/watch and the summary after next where planner details appear. Label session timestamps explicitly rather than implying ongoing LLM activity. Preserve timestamps across resumed planning attempts; use existing attempt-correlated journal evidence where available, and show unavailable for legacy gaps instead of inventing values. Verify normal exit, interrupted sessions, repeated planning attempts and read-only presentation. Planner rows do not need an elapsed duration or running timer. Coordinate with the current round-two timestamp work without expanding its approved scope.

- [ ] Fix stale reviewer activity/status after completion. In run orch-round-2-2286d3e6, status showed review-code as running and the watch counter continued despite a completed pass verdict, process exit code 0, accepted code/docs review results, and transition to MERGE. No reviewer process remained active. Journal events 667–674 recorded agent completion, review acceptance, dual-role pass and transition; the cause of the stale worker status remains unconfirmed. Reconcile reviewer status and activity with durable attempt-correlated completion evidence so status/watch show completion and stop active counters. Verify both reviewer completion orders, concurrent result persistence, step-mode stage transitions, and interruption/replay without redispatching completed reviews or overwriting newer attempts. Preserve review results, issue lifecycle, historical counters and audit evidence; distinguish completed agent activity from pending verdict application or stage advancement.

- [ ] Define a canonical planner plan output template and explicit validation contract. Currently src/orch/templates/planner.md supplies instructions, not a plan.md output template or schema; validate_plan additionally requires the literal heading prefix “## Interfaces”, which the planner instructions do not specify. Provide documented required sections and any machine-readable fields, align generated output with readiness validation, and expose full plan-package validation before planner exit with actionable file-specific errors. Verify that the supplied template passes the same readiness checks used at planner exit and approval, and that missing sections produce clear diagnostics. Preserve code-free acceptance context for documentation review when technical content is omitted. Motivating incident: round-two individual contracts validated, but planner exit rejected the heading “## Exact interfaces and ownership”. This backlog entry does not amend round-two scope or authorize implementation.


## UI requirement snapshot

Source: feat_requirement/20261115_ui_requirement.md in the canonical project. Preserve the operator intent; clarify ambiguities through discussion.

This is a requirement for establishing a Web UI to interact with Orch, and manipulate its workflow.
It is expected to do interactive elements through the UI, although the command line interface is still preferred.

Web UI layout
- Application header: always at the top of the page and visible to user, with a Setting button on the right.
- Project Panel: a left panel(width adjustable, collapsable) listing: all project: New Development button, In Progress Development list, and Finished Development list
- the remaining area is main body

- Main Body
  - New Development: Allow file picker for project root, and requirement Markdown.
    - Once user selects both, offer a button: "Start planning Q&A", establish a new tab item under "In Progress Development", and 
    - lead the user to the page should start the planning session(chatbox interface). 
    - The planner's output should be streamed live into the web page, and user is able to provide response in the webpage as well. Also offer an "Approve" button, which will send approve message to planner, then the button turns "Exit Interaction", which will gracefully exit the planner.
    - For a planner node, after it is finished, provide a button to "Show approved plan", which will open the parse Markdown view, as well as a simple editor, which can modify and save the file.
  - In Progress Development: Allow user to interact and monitor the workflow
    - Layout within the main body
      - Left panel: to display the timeline for different orch stages, show nodes like "Plan", "Approved", "Prepare", "Review", "Finished", however, these are hypothesis node by default, if back and forth happens, the timeline should reflect actual stages happened, and being happened.  For each stage, should capture the beginning timestamp and finished timestamp(display in browser timezone).
      - Button panel: to display output from orch status, add a button to start/stop auto refresh, default refresh every second.
      - Remaining area is for interaction
        - By default: it shows the current active node, or the latest finished node. Offer's button "Next", which issue next command to Orch.
        - user can also click previous node to see the final returns of that stage, as well as stage begin and end time.
        - For finished node: assign a green light on the timeline, for ongoing node, assign an orange light, for node's pending human review, assign a red light. For nodes require human review, also bring up a chatbox for user to interactive within the planner/reviewer, with similar Approve/Exit Interaction to finish the node.
        - For the human review, also the user to supplement further requirement base on review, those requirement/commentary should be routed back to planner for another round of workflow.
    - Once a development reached the done stage, offer an archive step, to pack and compress files generated from the development. 
  - Setting:
    - allow user to see current model setup for different agents

## Operation of this delivery run

Per the operator's Q032 execution-mode change, conduct round three through the CLI in supervised automatic mode (run_mode: auto), superseding the earlier manual-only requirement. These answers authorize finalizing the plan, not execution. Human execution approval remains explicit through orch approve; starting the automatic run remains an explicit operator action. Automatic operation must stop for changed approval inputs, human acceptance, pause/abort, escalation and budget exhaustion, and must not perform operator target integration or cleanup. Verify current-runner behavior with isolated stub tests rather than assuming round-three fixes already exist. The unfinished Web UI is a deliverable and later acceptance-test surface, not a prerequisite for operating this run.

## Planner Q&A record and UI answer editing

The planner must maintain a dedicated Q&A Markdown document in the canonical external planning location throughout each planning session. Record each question and its associated raw user response faithfully, preserving wording and multiline content rather than replacing it with a planner summary. Keep planner interpretations, derived decisions and assumptions clearly separate from the raw response. Retain question identity, ordering and session context so later sessions can continue from files alone. Discussion records should refer to the Q&A evidence when recording decisions.

When the planner asks a question in the Web UI, the user must be able either to answer through the chatbox or to edit the Q&A Markdown in the interaction area. Both input methods must feed the same canonical Q&A record and make the submitted response available to the planner. Clearly distinguish draft edits, saved records and answers submitted to the planner. User edits must not silently erase earlier raw answers or produce duplicate submissions. Preserve earlier versions/corrections with provenance; distinguish verbatim user text from planner-authored text. Preserve the existing no-secrets persistence rules and resolve any redaction exception explicitly rather than claiming redacted text is a verbatim original.

Before planning readiness, discuss and document the Q&A filename/format, save versus submit behavior, how edited answers are communicated to an active or resumed planner, concurrent chat/editor updates, correction history, interruption recovery and effects on already-recorded decisions or execution approval. The UI must not infer execution approval merely from saving or submitting an answer. Define deterministic acceptance checks for both answer paths, raw-response fidelity, corrections, duplicate/conflicting updates and resume. This round is operated through the CLI in supervised auto mode per Q032; preserve an appropriate CLI planning record path as well as the delivered UI behavior. Incorporate this requirement before finishing the current round-three planning session; no implementation dispatch is authorized here.


## Q032 confirmed planning amendments

The operator confirmed the four-worker scope/order and requires explicit acceptance
mapping for every UI behavior and Q&A decision. Final impact review is evidence-only
with no automatic repair; a changed target invalidates its bound decision and
requires a fresh assessment. Performing deterministic integration verification is
mandatory before cleanup; it cannot be skipped. Q031's explicit final accept-as-is
can override a recorded failed proof, without mislabelling it as successful proof.
Archive integrity, ownership, dirty/unfinished-work protections and exact explicit
cleanup authority remain mandatory even with that override.

Findings and contextual user decisions stay in the external run/archive by default;
export into project delivery only when explicitly designated as product documentation.
Requirement-named Q&A and testing feedback were explicitly designated earlier and
remain product deliverables. No automatic writes or commits to main. Saved busy-
planner input is retained and visibly distinguished as saved/submitted/consumed;
explicit reread/resume is supported without promising simultaneous turns.

The raw Q032 answers remain verbatim in qa.md. These amendments finalize planning
for review only and do not authorize implementation, live calls or run advancement.

## R3 human-testing rework (20261116)

The operator retested candidate `970a0df4d965006167a3bc32c771e48863860ad9` and
recorded a not-passed result. The raw testing feedback is preserved verbatim in the
designated testing-feedback product record. The following outcomes reconcile that
feedback with this requirement; they refine the existing UI requirement and do not
authorize execution approval or claim that the reported errors are already fixed.

### Timeline graph

The In Progress timeline is a top-to-bottom vertical axis with directed connectors
between nodes. It shows actual visits, parallel attempts, forks, joins and retries
from authoritative causal evidence, not from card order. Hierarchical containment is
not a causal relationship. Every finished node with known history shows the edge to
its evidenced successor; the planner root has no predecessor and the final terminal
node has no successor. Unknown legacy history is labelled unavailable rather than
linked by array position, and an incomplete snapshot may show an open frontier
without inventing future completions. The authoritative status source, current node,
actions, watch text, agent activity and output references remain unchanged; the
interface does not add a second workflow authority.

### Selection and interaction

Opening any In Progress development shows its timeline. Selecting a node opens that
node's activity and permitted output, and a finished view stays pinned while the rest
of the interface refreshes. Chat, Save and Send controls appear only for the selected
current planner or human-feedback session that accepts input. Non-interactive agent
nodes show permitted activity and output without input controls, and no unrelated
stream is shown constantly. Returning to the current node restores the current view.
Hidden reasoning and transient shell or tool streams are never displayed or persisted.

### Status, Next, time and collapse

- Status is an auto-updating label next to the development name. Its preview uses
  real watch output and displays at most five logical lines with a visible truncation
  marker; the full command output remains available. Start/stop observation never
  advances the workflow or unpins history.
- Next appears under the current selected node only when its authoritative next
  action is enabled. Completed, historical, placeholder and blocked nodes never show
  an actionable Next. One click issues one ordinary next request with the current
  revision; a stale rejection refreshes without automatically advancing twice.
- Non-planner actual nodes display evidenced elapsed duration: completed duration
  freezes, an active duration derives from the UTC start and stops on terminal
  evidence, and missing timestamps show unavailable with no negative duration.
  Planner nodes display start and end timestamps only, with no elapsed counter.
  System-local display and UTC persistence are unchanged.
- The panel shows a left arrow when expanded and a right arrow when collapsed, keeps
  its accessible name, keyboard activation and expanded state, and retains
  adjustable width.

### Archive settings and new development

- With no selected development, the native archive picker plus global Save succeeds,
  survives reload and does not require a run entry. Repository-scoped configuration
  and active-development settings remain supported. Cancelling changes nothing, and
  stale revisions or invalid or inaccessible destinations produce actionable typed
  errors without partial configuration writes.
- Starting planning Q&A with the reported underscore and numeric Markdown filename
  and absolute project and requirement paths creates exactly one valid development
  and attaches its planning conversation. A valid nonempty feature slug is generated
  with collision handling, and the original selected file paths are never altered.
  Empty, cancelled or missing inputs create no partial run, and a duplicate retry
  reuses its request identity without creating a second run or conversation.

### Preserved constraints

Retained W02 work is not redispatched, its documentation remains reviewable, earlier
successful fixes are preserved, and all historical attempt, issue, repair and review
accounting remains intact. The reworked candidate must pass full checks and both
independent reviews before returning for explicit human retest. The rework is
sequential: contracts and shared fixtures first, then the interface and agent work,
then the workflow, CLI and real round-trip integration. Presentation-only feedback
recorded separately is deferred to round four.

## R4 second-human-test amendment — 20261116

The operator retested the round-three candidate and recorded a not-passed result.
The second pass concerns candidate `3984ec4392cf650f1647680c1a3d8d744d9321bd` in
lifecycle cycle 3. The complete raw feedback is preserved verbatim in the designated
testing-feedback product record, including the timeline screenshot reference. This
amendment refines the existing requirements; it does not claim that any reported
failure is already fixed, and human acceptance remains pending. All earlier AC01–16
and the R3 rework outcomes remain required.

### Watch table and output preview

The In Progress status area renders a real watch table using the ordinary watch
columns for agent, status, attempt, provider, model, elapsed time, last system-local
activity, checks and output. Each row keeps a logical agent identity and, when one
exists, its attempt identity. The elapsed column and the activity column remain
system-local presentation of UTC-backed evidence; node timestamps in the interface
remain browser-local and separate from the watch table.

Every output cell carries the complete permitted watch output captured at that
observation, not text parsed from a terminal rendering, wrapped console table or
color markup. The interface shows at most five output lines per agent in the
ordinary table. Output with zero, exactly five and more than five lines is rendered
honestly, with a visible truncation marker only when content was withheld. Hovering
or focusing an output cell opens the complete captured text in a static, selectable
overlay; later automatic refreshes cannot mutate that inspected snapshot. Moving
the pointer into the overlay keeps it open, leaving or dismissing it closes it, and
reopening captures a fresh observation. Observation never advances the workflow.
The command line retains complete watch output, and a legacy record without the
structured table remains usable with an explicitly unavailable table state plus its
existing watch text.

### Timeline visual structure

The timeline reference retained with the testing feedback is a structural example,
not acceptance of its illustrative labels, node data or timestamp order. The
interface draws a connected top-to-bottom flowchart from actual recorded evidence:
sequential nodes, side-by-side parallel branches with possibly unequal depth, and an
explicit join where prerequisite branches converge on their shared successor. It
preserves retry and reopen visits, draws no invented successor at the current open
frontier, and labels unknown legacy relationships honestly. The node detail stays to
the right of a bounded timeline at ordinary desktop width; the status area collapses
to a bottom floating control and expands to no more than one quarter of the viewport
height while the timeline remains independently scrollable. The previous selection,
pinned historical output, node-scoped interaction controls, elapsed and planner
timestamp rules, directional collapse controls and adjustable project panel remain
required.

### Startup, review completion and retained work

The local interface command prints its actual reachable loopback address promptly,
before it blocks serving, and never prints a secret token. A requested port of zero
reports the port actually bound; a bind failure reports no success address. The
browser uses that printed address rather than an assumed fixed port.

Reviewer completion must stop the visible running state and elapsed counter when
terminal evidence exists, in either reviewer completion order, including concurrent
results and interruption between process exit, result persistence and stage change.
A stale legacy snapshot must not override newer attempt identity, and reads must not
write durable state. Retained completed work is never redispatched merely to validate
it, and retained documentation remains reviewable even when the latest retained
handover declares no changed files.

### System-check accounting

System checks have their own attempt-bound outcome record, separate from reviewer
findings. Each outcome names the run, cycle, worker, attempt, issue, assignment,
repair ordinal, result, whether it charges a failed repair, evidence and a UTC
recording time. A check can only report a repair that was actually dispatched for
that assignment. A successful result never charges a failed repair, and neither a
review outcome nor a system-check outcome may charge the same repair ordinal twice.
An initial check failure creates an issue but is not itself a failed repair. A later
failure must not charge the ordinal of an already finished issue; unrelated new
failures need their own lineage and normal allowances.

Replaying identical evidence is idempotent. Reusing an operation identity with
different evidence is refused. Historical counters and outcomes are never reset,
zeroed, overwritten or backfilled with synthesized records. Historical accounting
gaps are classified only as proven actual charge, proven incorrect or duplicate
charge, or inconclusive missing or conflicting evidence, and a report must cite its
supporting journal, check and commit evidence rather than invent numeric
expectations from absence.

### Runtime and operational boundary

Q034 raw response: “Yes, yes, give extra 72 hours in one go”. The approved wall-clock
limit gains 4320 minutes on the original start, yielding 5166.161 minutes in total;
it is not a new 72-hour start. All other allowances, lineage and history remain.

Q035 operational clarification accepts a staged runner restart: the existing feature
runner performs work only, a fresh process from the completed repair checkout
performs checks, reviews and audit, and a fresh feature process is used for retest
after promotion. This is an operating boundary, not execution approval, a new runtime
policy or a hidden coordinator patch. Workers do not operate the restart or dispatch
agents themselves.

### Deferred and preserved scope

Issue-detail presentation restructuring, review-result naming, role-aware columns,
session reuse, runtime-policy changes, watchdog and full worktree enforcement remain
deferred as previously directed. The current-scope watch table, timeline geometry,
status placement, startup announcement, reviewer completion, accounting and retained
work fixes do not reopen those deferred items. No execution, worker dispatch or
run-state, journal or counter edit is authorized by this requirement text.

## R5 cycle-4 human-feedback amendment — 20261117

The operator retested the promoted round-three candidate, recorded a not-passed
result and supplied cycle-four feedback. The complete raw feedback, requested
changes and Q036 response are preserved in the designated testing-feedback and
Q&A product records. This amendment defines the required outcomes; it does not
claim that any reported failure is already fixed, that R5 work has been
implemented, or that human acceptance has occurred. All earlier acceptance
criteria and rework outcomes remain required.

### Canonical approved-plan reference and revision

A run's status must carry an optional authoritative reference to the current
canonical plan document for that exact development, together with the recorded
approval hash for that canonical input. The reference is the plan document in the
selected development's own plan location; it is never resolved from the project
root, the process launch directory or another development. When the metadata is
unavailable, the status says so honestly instead of falling back to another path
or inventing an approval.

Opening a plan through the interface must resolve only that registered canonical
plan file. The read returns the document reference, its text and whether it is
editable, and the returned path, content and hash describe one coherent
observation. A read whose observed hash matches the recorded approval hash may be
labelled the approved revision; a mismatch is the current unapproved draft; an
unavailable approval identity is shown as such. The interface shows the hash or
revision it displays and never labels an arbitrary current file approved. A
concurrent edit must never be silently labelled approved. Saving a plan retains
the existing renewed-approval rules, never approves execution and never uses an
all-zero hash as the optimistic expectation.

### Recorded node output reading

When a selected node has recorded Markdown output, the interface can open that
exact output in a read-only viewer. Reading is scoped to the selected run's
authoritative evidence graph: the requested document must be one of that node
attempt's recorded output references, so a historical selection shows its own
attempt's document rather than a later attempt's or another run's file. The
reader requires a Markdown file and ordinary operating-system read permission,
and it rejects caller-invented paths, traversal, symbolic-link escapes,
substituted latest-attempt outputs and references the run never recorded.

The read is a single bounded observation whose content and hash agree. A file
whose content no longer matches the recorded hash is reported as stale; an
unrecorded or unauthorized reference is an invalid request; a missing file is a
useful invalid request. Node output has no save operation, and the general file
read is not widened to arbitrary run files. Missing or removed output never
falls back to current output. Opening output is read-only and must preserve the
timeline scroll position and node selection.

### Bounded status panel and overflow

At the tested ordinary desktop viewport the expanded status panel must show the
current run's complete agent roster without vertical scrolling, using compact
rows. The output column shows a concise readable preview rather than raw
transport envelopes; the previous five-line maximum is an upper bound, not a
requirement to occupy five lines per agent. The complete permitted observation
remains available in a static, selectable overlay that does not change while it
is inspected, and durable logs are never truncated or deleted.

Q036 raw response: “Allow a taller panel for overflow”. On smaller screens or
with a larger roster the expanded panel may grow beyond one quarter of the
viewport height, bounded by the viewport, with accessible overflow for content
that cannot physically fit. The collapse control stays reachable and the
timeline remains independently scrollable. No promise is made that an unlimited
number of agents fits a fixed-height panel.

### Timeline main path and preserved structure

The longest evidenced causal path ending at the latest current node is drawn as
a stable left-aligned spine, and other branches and dead ends remain visible to
its right. Longest path means graph edges, not elapsed duration. Equal-length
paths use a deterministic tie rule, and concurrently active frontier nodes keep
the spine policy deterministic while remaining visibly active. Selecting a node
does not change the primary endpoint or produce a jump to the top of the
timeline. Only explicit navigation such as Return to current moves the view.

Failure and escalation nodes must attach to their real evidenced predecessors;
where the evidence is genuinely missing the relationship is labelled unknown
rather than fabricated. Retries, reopen visits, forks, joins and unequal branch
depths remain represented, and no relationship is inferred from timestamp or
array adjacency alone.

### Preserved scope and authority

The earlier deferred items remain deferred: session reuse, runtime-policy
changes, watchdog, full worktree enforcement, presentation-only issue-table
restructuring and opaque review identifiers. No implementation, worker dispatch,
execution approval, run-state, journal or counter change is authorized by this
requirement text. Overall human acceptance remains pending and is not implied by
this amendment.

## R6 cycle-five feedback amendment — 20261117

This amendment records the operator's cycle-five human-test findings and the
effective feedback requirements for the current repair. The original wording is
preserved in the designated testing-feedback product record; the two screenshot
references stay external to product delivery because the exact assigned write
scope contains no product image asset path. Overall acceptance remains pending.

### Traceable timeline connectors

Every actual directed causal relationship on the timeline must be visually
traceable from its source to its destination and must show a direction marker.
Connector routes must avoid node bodies, unrelated edges must not overlap into a
shared undifferentiated line, and a genuine fork or join must show its junction
and each branch unambiguously. Crossings are distinguishable from junctions, and
direction is never communicated only by a text predecessor list or by a marker on
an unrelated shared segment. The recorded graph remains the authority: unknown
relationships stay labelled unknown, and the left main spine, right-side branches,
selection and viewport stability are preserved. Routing density grows scrollable
space rather than dropping edges.

### Current human-test gate feedback

At the run's authoritative AWAITING_TEST / NOTIFY gate, selecting the current
human-test node must offer a testing-feedback editor with Save and Send controls.
The gate is identified from run phase, exact visit and node identity; a historical
NOTIFY visit with a matching label remains read-only and never gains current
controls. The editor loads the canonical current feedback record, preserves
multiline text and corrections across selection changes, refresh, reconnect and
server restart, and distinguishes saved, submitted and accepted states. It binds
input to the exact run, candidate and test cycle.

Saving feedback is durable and requires no model capability. Sending uses a
testing-feedback planner-capable conversation and never replaces saved text when
that capability is missing, busy or fails. Neither saving nor sending executes
done, grants execution approval, advances a stage, reopens work or dispatches
repairs. Stale candidate, cycle, visit, revision, document hash or answer version
is refused before effects; repeating an identical request or submitting the same
saved version cannot duplicate feedback or create a duplicate model turn.
Planning question-and-answer records remain separate and are never used as the
feedback record.

### Preserved scope and authority

The earlier deferred items remain deferred, including session reuse, runtime-policy
changes, watchdog, full worktree enforcement, presentation-only issue-table
restructuring and opaque review identifiers. No implementation, worker dispatch,
execution approval, run-state, journal or counter change is authorized by this
requirement text. Human acceptance remains pending and is not implied here.

## R7 cycle-six recovery amendment — 20261117

Complete reopen-7.md and the raw session-7 correction in the canonical Q&A record
control this bounded continuation. This amendment preserves all earlier
requirements and adds no acceptance or execution authority.

### Feedback recovery after external edits

Reading the canonical feedback record must report the observed document bytes,
the observed document hash and the latest durable feedback version for the exact
run, candidate and lifecycle cycle independently of each other. When the external
file changed after the last save, the read reports the new bytes and hash, keeps
the latest durable version visible, and withholds any saved answer whose document
hash no longer matches. Reading never creates a version and never rewrites the
external file.

The interface keeps four values separate: the observed document hash, the latest
context-local version, the matching saved answer and the draft with its base. A
reload refreshes the hash and the latest version even when no matching answer is
returned, invalidates stale submission eligibility and discards outstanding older
asynchronous results, but retains an unsaved draft and its base. When the external
bytes and the draft diverge, the operator must be offered an explicit choice to
keep or reapply the draft or to replace it with the canonical bytes. No automatic
overwrite or merge occurs, and replacement preserves recoverable draft history.
Auto-refresh never makes that choice silently.

Saving still requires the observed document hash and the prior context-local
version. A save after an external edit records a new monotonic version for the
explicitly chosen text, preserves the external base content and provenance before
replacing it, and never fabricates verbatim user authorship or bypasses secret
redaction. Missing or changed files and concurrent saves remain conflicts with the
draft intact. Sending first saves the chosen current editor text when needed and
then submits exactly that new saved version and hash in the same run, candidate,
cycle, visit and feedback-purpose conversation; an older matching answer is never
sent after external divergence. A new save or submit payload gets a new request
identity while retries of the same request keep theirs. Unknown or pending
deliveries are not blindly resent, prior delivery receipts remain stable, and a
replayed send reports historical delivery honestly rather than claiming the
current file was delivered.

Missing version metadata on older observations means unknown, not version zero,
and is not permission to erase history. Feedback actions still never imply
acceptance, approval, stage advance, reopen or repair dispatch.

### Timeline connector repair

Unnecessary detours for clear aligned nodes must be replaced by a direct downward
connector with no bends where the ports are aligned and clear. Local fork and join
paths stay short and inside their local gap where clear; obstacle detours are used
only when required. Keep one visible arrowhead per relationship, distinct arrival
ports, unambiguous crossings versus real junctions and no node-body intersections.
Preserve the leftmost graph-space main spine, right-side branches, all causal
edges, selection and viewport stability, and provide inspectable tracing for
unavoidable long routes.

### Evidence and acceptance

Real production gateway and browser regression coverage is required for external
edit, reload, save and send recovery. Initial Save/Reload success does not pass the
subsequently failed external-edit recovery case, and Send remains unconfirmed
until the operator records it. Renewed operator approval and start, independent
review and later human acceptance remain separate mandatory gates.

## R8 cycle-seven revision-authority amendment — 20261118

The cycle-seven human retest reported two failed outcomes and no overall acceptance.
The timeline connector detour still does not look correct. Feedback Save reported
success, the first "Send to planner" then failed with a stale run revision, and a
subsequent Save of edited feedback failed as well. The earlier Save and Reload
success remains historical evidence for that simpler path; it does not cover
conversation startup, the first Send or recovery after the stale error.

Run revision, feedback document hash, context-local saved answer version and
submission/delivery identity are distinct bindings. A successful conversation start
that changes durable run state must return the post-effect run revision, and the
next dependent save or send must use that authority. Every other successful
run-scoped mutation reports the current observed run authority, including when the
operation did not advance state; settings keep the configuration revision and
development creation keeps the registry revision. Status and feedback reads report
the authority of the same coherent observation that produced their gate, hash and
version, and must not mix a new revision with an older snapshot.

Older successful observations with no revision stay readable as unknown authority,
never as revision zero, and cannot authorize a mutation. Reload must recover run
authority as well as the document hash and latest saved version, while preserving
saved text, history and an unsaved draft. After a real stale conflict the operator
must be offered an explicit bounded recovery; no automatic retry of an arbitrary
mutation, hidden overwrite, submission of changed bytes, resend of an unknown
delivery or duplicate model turn is acceptable. Replayed responses remain
historical and must not regress the interface, and errors never grant authority.

The timeline repair keeps all R7 geometry requirements: direct aligned connectors,
compact local fork and join paths, true arrowheads, distinct arrival ports, no node
overlap or false junction, obstacle detours only when required, a stable left main
spine and preserved scroll and tracing. Diagnosis must capture the current serving
candidate and rendered geometry rather than assuming an earlier shape.

Evidence must come from the delivered browser through the loopback server and the
production command gateway to a stub broker: Save version one, start the first
feedback conversation, Send exactly that saved version once, edit, and Save version
two, with delayed observations, duplicate clicks and genuine competing writes, each
request and response revision bound to the tested candidate and the durable state
read back independently. Separately provided fixtures alone do not satisfy this.
Renewed operator approval and start, independent review and later human acceptance
remain mandatory separate gates.
