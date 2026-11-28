# Web UI and interactive agent sessions

This guide describes the local Fedora browser interface and the interactive agent
session bridge delivered in round three. It explains operator-visible behaviour and
the boundaries between the interface, the conversation broker and the workflow
authority. It deliberately contains no source excerpts, signatures or schemas; the
plan package and code review carry technical detail.

## What the interface is for

The interface is a loopback-only browser client for the same orch workflow that the
command line drives. It is not a second lifecycle and does not hold workflow state of
its own. Every lifecycle action, configuration change, question-and-answer write and
file mutation is expressed as a fixed orch gateway request. The browser never edits
state directly, never runs a shell and never chooses its own executable.

The command line remains fully supported. The interface is an additional control
surface, not a replacement. A UI process that closes or crashes leaves the recorded
run, its evidence and its agent sessions accessible from the command line.

## Layout and interaction model

The application header stays pinned at the top and exposes Settings on the right. The
project panel on the left groups developments as New, In Progress and Finished, and
can be collapsed or resized. A development opens in its own tab inside the single
browser page; several developments may be open independently without sharing process
or accounting state.

New Development uses the native Fedora picker for the project folder and the
requirement Markdown, then offers Start planning Q&A. It does not substitute a browser
directory tree or file upload for the native picker.

Within a development, the timeline is a connected top-to-bottom causal graph rather
than a flat list of cards. Nodes are measured boxes placed in causal ranks: a
directed routed connector is drawn from the bottom of each evidenced predecessor to
the top of its successor, and every single relationship carries its own visible
arrowhead. Parallel branches sit side by side on the same rank, may have different
depths, and converge visibly on the later shared node. Retries follow their own
failed attempt instead of an unrelated neighbour. When causal evidence is missing
from older records, the gap is labelled as unavailable, the node is not linked by
array position and no branch is invented. Future placeholders are kept separate
from the evidenced graph and never gain a fabricated successor or edge.

Connector routing prefers the shortest clear orthogonal path. Clear vertically aligned
neighbouring ports receive one straight downward segment with no bend and no detour.
A local offset between neighbouring ranks uses one short two-bend path inside its own
gap, so a fork to two parallel reviewers and their join into the next node stay local
and traceable instead of running out to a distant gutter. Stable identity decides
which of several equally short, equally bent paths is drawn. A gutter channel is used
only when an intervening node body genuinely obstructs the straight or local route;
unrelated horizontal runs never share one collinear line, a crossing over an unrelated
line is drawn with a visible bridge gap rather than a junction, and a relationship
never passes through a node body. Each relationship keeps its own visible arrowhead,
a real fork leaves distinct source ports and a real join arrives on distinct target
ports. When the graph is denser the gutters, row gaps and scrollable canvas grow
instead of dropping an edge, sharing a false trunk or moving a dead-end branch onto
the main spine. Hovering or focusing a connector emphasises it together with its
source and target cards so an unavoidable long route can be traced without moving the
timeline. Selection, refresh, resize and scrolling do not change the routing policy or
the viewport. Node text can be selected and copied; releasing the pointer after a
selection does not activate the card or clear the selection, ordinary clicks and
keyboard activation still open the detail, and a background status refresh or resize
defers redrawing the current run's timeline while its text is selected.

The retained accumulated production history keeps all 115 recorded nodes and its
interruption evidence. A same-visit retry still follows its own earlier turn, while a
cross-visit continuation follows its current stage visit even when an older attempt was
interrupted, so the two current reviewers appear together on their own stage row
instead of being pulled apart by old history. Ordinary column gaps are classified
before any gutter space is reserved, so unused gutters no longer push the main spine
far right. A genuinely long cross-cycle worker input keeps one narrow, traceable gutter.
At a shared-gap four-way join the gutter return claims the highest arrival track, so
peer arrivals never share a track or cut across a short arrival stub and the cluster
does not read as one merged band; every member keeps its own port and arrowhead.

The reproduced cycle-seven relationship chain confirms the same rule on the reported
shape: the upstream stage to REVIEW, REVIEW's fork to both reviewers, both reviewer
inputs into MERGE and MERGE to the current NOTIFY use direct or short local paths with
one visible arrowhead per relationship and no turn to the left of their own endpoints.
The investigator branch stays attached on the right. A long horizontal run appears
only where a genuinely wider relationship span requires it, never as a shared trunk or
a false junction, and the drawing is unchanged by selection, refresh, narrow or wide
resize and horizontal scrolling.


The longest evidenced causal path that leads to the current node is drawn as a stable
left-aligned main spine. When the recorded current node is absent, the primary endpoint
is the latest-started evidenced frontier node, with an unstarted node ranking oldest and
the node identifier breaking an exact tie. Equal-length alternative paths compare their
complete ordered node identifiers and the lexicographically smaller sequence becomes
the spine. Dead-end, failed and retired branches stay to the right of the spine, and
their real fork and join connectors remain visible; a failed attempt never becomes
disconnected merely because it is off the main path. Other concurrent current branches
stay visible on the right and are labelled active. Because the rule is fixed, a refresh
or resize cannot silently reshuffle the drawing. Unknown legacy components remain
right-hand labelled gaps rather than receiving guessed connections. Selection does not
change the spine.

The timeline occupies a bounded left column; selecting a node opens its detail and
interaction area in the right column. The graph scrolls horizontally when the panel is
narrow instead of flattening causality, and the timeline scrolls independently of the
detail. At a narrow browser width the detail moves below the graph so it stays
reachable. Future placeholders are grey, completed work is green, active work is blue,
failed or interrupted work is orange and human-action gates are red. Every node also
states its condition in text, so colour is never the only signal.

Selecting a node shows that node's retained activity and recorded Markdown output. A
recorded output opens in a read-only viewer inside the node detail; an earlier
historical attempt uses its own document, never the latest attempt's file, and the
viewer reports missing, changed or unrecorded references in place without changing the
workflow. Selecting an earlier node pins that historical view; the Return action
resumes the current node, and refresh, detail loading and output reading never silently
follow history, reset the timeline viewport or drop the selected node. Only an explicit
navigation action moves the timeline to the current node. Planner chat, Save, Send and
Approve appear only when the selected current node is the planner. The testing-feedback
editor appears only for the exact authoritative current human-test gate; other agent
nodes, historical NOTIFY visits and an unavailable gate show their permitted activity
and output without input controls, and no unrelated stream stays visible.

The development name carries an auto-updating status label, and the approved-plan action
sits at the far right of that same header line, wrapping accessibly on narrow screens.
The action reads the selected development's own canonical plan reference recorded in
status. It never guesses a project-root plan, uses another development's document or
substitutes the current content hash for the approval hash. A document that matches the
recorded approval hash is labelled the approved revision; a different current document
is labelled an unapproved draft; an unavailable approval identity is labelled as such.
Saving uses the hash from the observed read, and stale or concurrent edits are reported
without claiming approval.

A floating status control parks at the bottom of the page, collapsed to a single button
at first, so the timeline keeps its height. Expanding it shows the structured watch
table. At ordinary desktop sizes the complete current agent roster stays visible inside
a quarter-height panel without vertical scrolling; rows are compact, long provider and
model labels are shortened visually while remaining available in full, and the output
column is capped by rendered visual line height rather than only by stored newline
count. On shorter or narrower viewports the panel may grow taller while remaining
bounded by the window, with a reachable collapse control and internal scrolling when a
much larger roster cannot fit; the interface never promises unlimited fit. The timeline
stays independently scrollable behind the panel. Refresh is off by default, observes
the watch once per second when started, and only reads status; it never advances the
workflow.

The watch table uses the shared watch columns and rows rather than parsing terminal
text. Output previews prefer recognized readable transport text and fall back to a
compact literal form for unknown or malformed data; the durable output is never
truncated. Hovering or focusing a cell opens a fixed overlay containing that cell's
complete permitted observation as captured at entry. Later refreshes and graph
rerenders cannot change the open overlay, so it can be inspected, selected and copied.
Moving the pointer into the overlay keeps it open, and Escape or leaving closes it.
Reopening captures a fresh observation. The ordinary complete console watch text remains
available in an expandable section.

Next appears under the current selected node only when the authoritative next action
is enabled. Completed, historical, placeholder and blocked nodes never offer an
actionable Next. One click issues exactly one ordinary next request with the current
revision; a stale rejection refreshes the view without retrying the action. Non-planner
nodes show an evidenced elapsed duration: it freezes when the node completes, derives
from the UTC start while active, and reads unavailable when timestamps are missing or
would be negative. Planner nodes show start and end timestamps only, with no elapsed
counter. The panel shows a left arrow while expanded and a right arrow while collapsed,
keeps its accessible name and expanded state, and remains width-adjustable.

## Questions, editing and approval

The interaction area keeps only the last five user prompts and direct assistant
replies for display. Intermediate tool activity is transient, and hidden reasoning is
never shown or stored. The canonical question-and-answer record remains a separate,
fully retained product record.

## Current human-test feedback

When the run is awaiting human testing, the authoritative current NOTIFY gate is
identified from the run record, not from browser selection, list order, a matching
card label or the newest timestamp. That exact node is labelled as awaiting human
testing and, when selected, shows the testing-feedback editor with Save and Send.
Earlier NOTIFY visits, including ones with the same label, remain historical and
read-only: they keep their retained activity and output but never gain active
feedback, Approve or Next controls. If the current identity is absent or ambiguous,
the interface says so honestly and offers no feedback controls rather than
synthesizing a gate.

The editor loads the complete canonical feedback document for that exact run,
candidate hash, cycle and visited gate. It keeps four facts separate: the observed
external document hash, the latest durable saved version for this gate, the saved
answer whose hash may or may not still match those bytes, and the local draft with the
base it was edited against. Reload always refreshes the observed hash and the latest
saved version even when no saved answer matches the externally edited bytes, so a
changed file no longer produces a repeated stale-version loop. A read never creates a
saved version. Multiline wording and explicit corrections are saved as new monotonic
versions without erasing earlier versions, and the external base that was replaced is
preserved as provenance. Saving uses the hash of the document actually observed (or
the empty-document marker on first creation) and the latest version for this gate; a
concurrent change or a moved gate is reported as a typed conflict with reload guidance,
and the unsaved draft is retained.

When the canonical bytes change outside the editor, the interface never overwrites the
draft or silently merges. It shows the refreshed hash and latest version and offers an
explicit choice: keep the draft and reapply it after review, or replace the editor with
the canonical text while keeping the replaced draft recoverable and restorable. An
automatic refresh never makes that choice. Delaying the choice leaves Save and the draft
untouched. If an older observation omits version metadata for an existing document, the
interface reports the version as unknown and blocks Save and Send rather than sending a
null prior version that would repeat the same conflict; no version is written and the
notice explains the capability gap. A missing or removed file is likewise reported
honestly while earlier saved versions remain addressable.

Send first saves any changed text and then submits that exact durable saved version to
a planner-capable testing-feedback conversation bound to the same gate context. After an
external edit it can never send the older matching bytes; a new save receives a new
request identity while a retry of the same request keeps its identity, and a late reply
for an older read, save or submit is discarded so it cannot populate a newer
observation. The interface labels saved, submitted, consumed and accepted separately and
never presents any of them as accepted. A missing, busy or failed conversation leaves
the saved version and the editor text intact and reports that the submission did not
happen; it does not promise a concurrent turn. Feedback actions never approve execution,
accept delivery, advance a stage, reopen work or dispatch repairs. Selecting away and
back, refresh, reconnect and a restarted browser or server reload the durable document
and version; an auto-refresh never overwrites an unsaved draft, and a late reply for a
previous development or gate cannot replace the current editor.

The browser adopts run authority as a fact separate from the document hash, saved
version, draft base, request identity and conversation identity. A successful response
may report the current run revision; only a revision for the selected run and with a
valid numeric counter is adopted, and an older late reply never rolls authority
backwards. A successful save applies its reported authority before any later action is
built. Starting a feedback conversation is itself a mutation, so Send waits for the
startup's post-effect authority and then submits with that value; it never submits with
the pre-start token. Where an older gateway observation reports no run revision, the
interface treats authority as unknown, reads current status or feedback explicitly and
keeps Save and Send disabled if authority remains unavailable rather than guessing the
next token or retrying a null revision.

A genuine competing writer still causes a typed stale conflict. The successful earlier
save remains durable, the unsaved draft and its base stay in the editor, and the
interface gives no new authority to the failed request. Reload refreshes run authority
together with the document hash and latest saved version, keeps the draft for explicit
reconciliation, and a deliberate Save or Send after that reconciliation succeeds
without a stale loop. Duplicate Save or Send clicks issue one request and reuse the
existing conversation instead of creating another model turn; background status refresh
cannot replace newer authority. A read that was already in flight when a save or
submission completed is discarded rather than applied, so a deliberately slow reply
that carries an older document, saved version or authority cannot replace the newer
result, and the editor stays usable for an explicit reload afterwards.


Save persists the edited text through the shared answer path and requests a visible
reread notice in the chatbox. Send records and delivers the raw text once. The
interface distinguishes saved, submitted and consumed states, and Save never grants
approval. When an agent is busy, an additional message is parked and reported as saved
rather than consumed; the interface does not promise simultaneous turns.

Planner Approve finalizes the planning interaction after gap closure. The button then
becomes Exit Interaction, which requests final writes and a real exit. A request is
not proof of exit: only a terminal session state proves that the interaction ended. A
failed exit remains honestly active or interrupted. Execution approval remains a
separate orch command.

## Settings and model discovery

Settings opens in display mode and requires Edit before changes. Model choices come
from the installed adapters' own catalogs, never from a hardcoded list. Codex catalog
discovery uses its structured local app-server protocol; OpenCode uses its model
listing command. When discovery or a required capability is unavailable, a popup
explains the problem, dependent planning is blocked and no silent fallback model is
chosen. Settings changes apply to future agent summons only, leave a running attempt
unchanged and require approval again through the existing approval-hash rules.

The archive destination is chosen with the native directory picker. It is an external
host path, not a path inside the delivered project. A global archive destination can be
saved even when no development is selected; it does not require a run entry and is
reloaded the next time Settings opens. A cancelled picker changes nothing, and stale
revisions or unusable destinations produce an actionable typed error without a partial
configuration write.

A new development is offered only after both native picks exist. Its slug is derived
from the requirement file name as a nonempty lowercase hyphenated identifier: numeric
prefixes are kept, underscores and other separators become hyphens, and an existing
slug gains a numeric suffix. The selected absolute paths are never rewritten. Retrying
the same failed creation reuses the same request identity, so one click sequence cannot
create two runs or two planning conversations. Missing or cancelled inputs create no
partial run.

## Agent sessions and the independent broker

Interactive sessions are owned by a separate local broker process, not by the browser
or the server that serves pages. Conversations, adapter session identities, retained
exchanges and the event log are durable. A second command-line client can attach to
the same conversation, inspect retained history and request exit while the browser is
closed. A broker that is unavailable is reported as such; saved answers are not lost.

Supported live transports are structured: Codex JSON events with exact session resume
and OpenCode JSON run output with exact session selection. The bridge never scrapes a
terminal, never uses the most recent session for an unrelated run, and never fabricates
continuity. If an exact resume is truly unsupported, a new tracked session is started
only with retained records supplied, and the interface records that fallback plainly.
Unsupported adapter versions produce explicit capability errors rather than guessed
protocol support.

The broker records process identity, supports cancellation of its owned turn process
group and redacts recognizable credentials before persistence. Configured environment
secret values must also be supplied to the broker launch by the integrating workflow;
pattern-based redaction alone is not a complete secret-detection claim.

## Markdown presentation and local safety

Markdown documents are presented through a parser with raw HTML disabled. Text,
code fences and tables render as safe DOM content, code is shown literally, and only
ordinary web links and local anchors remain active. Images and executable, file or
data links are never activated. Markdown rendering is presentation only and cannot
change workflow state.

The server is a custom loopback handler. It binds loopback addresses only, checks its
local token and strict host and origin expectations on both gateway routes, limits
request size, sends no-store responses and serves a fixed asset whitelist rather than a
directory tree. When started, it prints the actual reachable loopback address and port,
flushed before it begins serving, so a requested port of zero is reported with the
allocated real port. The one-time access token is never printed or placed in the
announcement or URL. A bind failure prints no success address. There is no elevation,
no arbitrary shell endpoint and no general remote hosting claim. The client and broker
separation is intended to allow a later approved LAN design, but this round serves
loopback only.

Streaming uses incremental JSON records over an HTTP response and a browser streaming
reader, not WebSockets or server-sent events. A gap in retained history is shown as a
gap and replay covers only retained replies; lost transient activity is never
reconstructed. Disconnecting cancels only the subscription child, not the broker, the
agent or the run.

## Prerequisites and evidence

The UI requires a Fedora desktop session with the Zenity picker installed; headless
tests cannot prove native dialog usability, so a separate operator desktop smoke check
is required. Browser tests require an installed Chrome or Chromium and run real
interface modules in headless Chrome with explicit DOM assertions. Missing browser or
picker support is recorded as an unavailable host prerequisite, never as a passing
verification.

Automated evidence covers structured transport capability probing, adapter-backed
model catalogs, exact resume, fallback-with-retained-records, busy parking, credential
redaction, retained exchange limits, real exit acknowledgment, native picker argument
and cancellation behaviour, loopback token and origin rejection, gateway proxying and
error mapping, safe Markdown rendering of untrusted documents, and real Chrome DOM
scenarios for the shell, measured directed graph geometry with a left-aligned main
spine, right-hand dead and failed branches, unequal branch depths, a multi-edge join,
retry and legacy-gap presentation without fabricated edges, shortest-clear routing
with direct downward aligned connectors, short in-gap fork and join paths, gutter
travel only around genuine obstacles, distinct ports, separate tracks, bridged
crossings and a long side edge around the spine at narrow and wide sizes, connector
tracing emphasis, stable routing through refresh, resize, selection and scroll, viewport and selection preservation across refresh and asynchronous
detail loads, delayed replies after a development switch, historical recorded-output
reading with its own attempt document, missing/stale/unrecorded output errors, the
header plan action with canonical paths and approved-versus-draft hashing,
observed-hash saving and stale-save reporting, node selection and interaction
visibility, pinned history across graph rerenders, the current human-test gate with
its versioned feedback editor, save-before-submit, saved/submitted labels that are
never accepted, read-only historical NOTIFY visits, unavailable-gate honesty,
first-creation empty-document handling, capability and busy failures that retain the
saved version and draft, stale-document and stale-gate conflicts with draft
preservation, the reproduced first-save, conversation-start, first-Send and later-Save
authority sequence without a manual conflict reload, duplicate Save and Send clicks
issuing one request with an existing conversation reused, background status not
regressing authority, an in-flight reload discarded rather than replacing a newer save,
a genuine competing writer refusing a stale effect and explicit
Save after Reload succeeding, missing run authority never being guessed or used for a
mutation, the reported cycle-seven graph with no left detour or false join across
desktop and narrow sizes, the retained 115-node production history with its current
reviewers on their own stage row, one necessary narrow gutter, every original node and
interruption retained, a CHECK four-way join without shared arrival tracks or crossings
on arrival stubs, and selectable timeline text that survives pointer release and
status refresh, external-edit recovery that refreshes hash and version
without a
matching answer, save-after-recovery with the refreshed hash and prior version,
send-after-recovery of only the new version, explicit keep-or-replace conflict choice
with recoverable replaced-draft history, legacy metadata blocking a null-version retry,
draft survival across selection and refresh, the left-graph/right-detail
workspace, collapsed and quarter-height status panel with a complete desktop roster,
compact long labels and one-line output previews, taller bounded overflow on short
screens, independent scrolling, the structured watch table with zero/low/multi-line
output observations, frozen output overlay behaviour during refresh, Next placement
and request count, elapsed-time rules including the planner exception, collapse
arrows and panel resizing, global archive save and reload without a selected
development, valid slug generation and collision handling, unchanged absolute paths,
retry identity reuse, and the announced real bound address for a zero or explicit
port. Tests use stub adapters and golden gateway fixtures; no live or paid model call
is made.

No Windows UI verification is claimed from Fedora. Native desktop picker usability,
native dialog appearance, the browser on the operator desktop, the real workflow's
current-gate projection, durable feedback versioning and delivery receipts, real
external-edit provenance and recovery, and the real gateway's resolution of actual
historical plan and output references remain operator or integration evidence rather
than automated proof. Browser tests use shared golden responses served through the real
loopback server; they prove DOM geometry, authority ordering and interaction in headless
Chrome, not the production gateway, real broker delivery or human visual acceptance.

This delivery adopts the reviewed manual timeline repair as a bounded change. The
retained-history browser regression depends on the corrected workflow projection, so
this worker verified the full suite in a temporary copied source tree with that exact
reviewed projection overlaid for composition only; the overlay is not part of this
worker's delivery. Where that projection is absent, as in this worker's own checkout
before integration, the retained-history scenario reports an explicit skip naming the
W04 dependency instead of a routing result, and the same assertion runs unchanged once
the projection is present. W04 owns the same correction in the integrated checkout
and must run the full suite and the focused retained-history and browser checks again
with both owned subsets, and the immutable candidate repeats those checks. The
operator's earlier
“Looks good now” is retained as scoped historical evidence for the manual timeline
patch, not as final acceptance of any normal-delivery candidate. The operator must
still decide on the resulting candidate after the integrated checks, independent review
and audit, and that decision remains separate from earlier feedback and revision
dispositions.
