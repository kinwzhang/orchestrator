# Round three testing feedback

## Provenance

- Source record: the operator's round-three human-testing reopen for candidate
  `970a0df4d965006167a3bc32c771e48863860ad9`.
- Candidate tested: `970a0df4d965006167a3bc32c771e48863860ad9`.
- Recorded by: the operator as human testing input.
- Tester, test date, timezone and tested platform: still marked "to be
  completed" in the source record and are not invented here.
- This product record is raw operator-authored feedback. Planner
  interpretations and dispositions are kept in a separate section below.

## Raw operator feedback (verbatim)

## Delivery tested

- Candidate: 970a0df4d965006167a3bc32c771e48863860ad9
- Tester: to be completed
- Test date and timezone: to be completed
- Platform and checkout tested: to be completed

## Tests performed and observations

### UI Layout
    - head bar is OK
    - the "Timeline" panel: expecting a flowchart from top to button linking each node, node doesn't have to be boarder cards, the panel should has a vertical timeline with appropriate axis, and the flowchart should indicate is certain nodes are run in parallel, whether the node is rooted from a previous node. Excepting all finished nodes should have their root and later node, except the planner node(without a precedent node) and the done node(has no following node)
    - the "Timeline" panel: should be visible when clicking any "In Progress", and "Interaction" session should be available to those section where user input/feedback is needed. The Interaction is technically a chatbox to interact with LLM. For nodes with no intended to get user input/feedback, don't need the input box, save, or send buttons, but still a section to stream the current agent activities. but that should be avaialble once user clicks certain nodes, instead of showing it constantly.
    - The "Status" could be an auto updating label right next to the development name. 
    - For the "Status" card, once "Auto refresh" enabled, it should pull the orch watch output. To enhance visibility, only show "Output" from Orch Watch for max 5 rows, if longer than that, just truncate.
    - the "Next" button should be avaiable (appear) under the node, not constantly on the top right, for node that has been pass, there shouldn't be "next" button visible.
    - for nodes: also show the time elasped for that node.
    - the collapse panel can be just an left arror when expaned, and a right arrow when collasped.

### Setting
    - the "archive path" cannot be set, error message: capability_unavailable: 'NoneType' object is not subscriptable. Picked:/home/zwj808/PycharmProjects/orc2610_archives from file picker.

### New project setup
    - Error message after clicking "Start planning Q&A": invalid_request: invalid gateway request: <root>: value_error
        ```
        New Development
            Select a project root and its requirement Markdown with the native Fedora picker.

            /home/zwj808/PycharmProjects/fin2410_security_analysis
            Browse project…
            /home/zwj808/PycharmProjects/fin2410_security_analysis/feature_requirement/20261026_redis_live_session_chart.md
            Browse requirement…
        ```


## Overall result

Not passed

## Requested changes and disposition

Record issues requiring rework, accepted limitations and deferred requests. Presentation feedback recorded separately in 20261116_issue_details_presentation_feedback.md is deferred to round four.

## Acceptance decision

Pending. Completing this record does not execute orch done or approve new work.

### Round 2 — added 20261116

#### UI Layout
    - The "node-detail" should go to the right of the timeline card. The timeline card should not take the whole width of the page. And the "node-detail" is the place to show interaction section, or node details.
    - The "status-panel" should park at the end of page, by default it is collapsed, showing as a floating buttom. Once user expands that, take 1/4 max of the screen height for it, but user can still scroll on the timeline to check node status.
    - The "status-panel" should render a better looking HTML table with columns from "orch watch", for the "output" columns of each agent, show the maximiun of 5 rows, but show the complete output at the moment with an overlay when user hover mouse over the output message, and the overlay message should be static(not updating within the overlay as orch watch updates) for user to inspect or select the text and copy. If user not hovering, so 5 rows of output per agent.
    - The "status-panel" table should adapt its column length to fit the screen width.
    - the timeline visual: check ## Round 2 retest — timeline visual reference

## Round 2 retest — timeline visual reference

Candidate under test: 3984ec4392cf650f1647680c1a3d8d744d9321bd.
This timeline item has not passed. The operator supplied the screenshot below as
an example of the expected flowchart structure.

Screenshot reference (external source, not embedded or delivered as a relative
product asset): `testing-feedback-assets/20261116_timeline_layout_reference.png`
within the external planning record at
`/home/zwj808/.local/state/orch/runs/orch-round-3-ca9148ee/worktrees/feature/.plans/orch-round-3/`.

Original screenshot: /home/zwj808/Pictures/Screenshots/Screenshot From 2026-11-16 22-34-09.png.
A byte-identical copy is retained with this feedback so the reference does not
depend on the screenshot remaining in the Pictures folder.

Screenshot retention note for this product record: the byte-identical copy lives
in the external planning record at
`/home/zwj808/.local/state/orch/runs/orch-round-3-ca9148ee/worktrees/feature/.plans/orch-round-3/testing-feedback-assets/20261116_timeline_layout_reference.png`.
It is not copied into this product tree by this worker's exact write scope, so no
relative product image asset is claimed here.

### Expected behavior

- Render a connected top-to-bottom flowchart, rather than a flat list of cards
  or text merely saying that a stage forks. Draw visible directed connectors
  between actual predecessor and successor nodes.
- Draw parallel branches side by side with a shared fork point. Each branch can
  contain its own sequence of nodes, so branches may have different depths.
- Draw an explicit join: connectors from each prerequisite branch converge on
  the subsequent shared node, then continue downward through later stages.
- In this example PLAN, WORK, CHECK and REVIEW form the upper sequence; the
  illustrative Fork 1 and Fork 2 branches then diverge, one branch has an extra
  node, and both converge before later steps. These labels illustrate layout,
  not a demand to invent events or hardcode this exact workflow.
- Populate actual stage/attempt nodes, relationships and completed/open frontiers
  from recorded evidence. Preserve retries and reopen history; show unknown
  relationships honestly rather than guessing edges from list order.
- Nodes show readable stage/agent identity, status and browser-local start/end
  timestamps. Show elapsed duration for non-planner nodes; planner shows session
  timestamps only. The screenshot is a structural reference, not acceptance of
  its example timestamp ordering or any fabricated node data.
- Retain the previously requested node selection, pinned historical output,
  contextual chat/action controls and state colors with text labels. Keep graph
  connectors intelligible when the panel is resized; allow scrolling as needed.

### Verification requested

Exercise real UI fork/join rendering with unequal branch depths, sequential and
retry/reopen nodes, narrow and wide panels, and historical node selection. Confirm
actual visible connectors and node placement, not only textual relationship labels
or graph fields in a status response. Confirm browser-local timestamps and no
invented successors at the current execution frontier. Overall acceptance remains
pending; this note does not authorize implementation or change run state.

## Round 2 retest — operator CLI results

Candidate: 3984ec4392cf650f1647680c1a3d8d744d9321bd. Results below
are based on the operator's supplied terminal output from the feature checkout.

| Check | Result | Observation |
|---|---|---|
| Status and invocation evidence | Partial pass | Phase/cycle/human gate and per-attempt provider/model are shown; displayed activity timestamps use +08:00. Reviewer status and role-inappropriate pending checks remain misleading. |
| Reviewer completion and watch counter | Fail | review-code attempt 3 is still running in status/watch after its recorded successful exit and accepted pass verdict. Watch elapsed continues growing (4826.5 seconds in supplied output). Earlier journal inspection confirmed terminal completion and no matching live process. |
| Accounting audit visibility and investigation | Detection exercised; integrity unresolved | audit show displays a discrepant report. Investigator produced evidence-only findings. This does not establish correct underlying repair accounting or retention. |
| System-check outcome accounting | Fail/incomplete evidence | check-w01 through check-w04 have repair counters without retained outcomes. Expected zero from empty outcomes is not proof that no historical repair happened: reconstruct/classify from journal evidence; do not zero counters or fabricate outcomes. W01 additionally has the disputed failed-repair charge. |
| Retained worker behavior | Fail | Audit reports retained W02 redispatched after reopen and reviewed-commit mismatch. Its no-edit revalidation does not satisfy the approved no-redispatch requirement. |
| Full package validation | Pass | orch validate package .plans/orch-round-3 returned Valid package (ready). This validates planning inputs, not implementation correctness or acceptance. |
| Next at human-test gate | Observed pass; exit code not captured | Printed Human gate: HUMAN_TEST and one status summary; run remained AWAITING_TEST / NOTIFY / cycle 3, with unchanged displayed last-updated time. No exit-code evidence was supplied for this invocation. |

Review applications shown in normal output include only the earlier candidate
entries. Cycle-three review pass had no findings or resolutions; verify whether
absence of an application row is expected for an empty verdict, and avoid implying
that the displayed historical rows enumerate all completed reviews.

Presentation-only issue tables, opaque review identifiers and role-aware result
columns remain deferred to round four as previously directed. The actual stale
completion, accounting and retention behaviors remain applicable round-three
acceptance concerns. Automatic runtime accounting, session reuse, watchdog and
worktree-enforcement enhancements remain round-four scope. Overall testing is
still not passed; no acceptance or state/counter mutation is authorized here.

## Operator context retained with this record

- The presentation-only issue-details feedback recorded separately was assigned
  by the operator to round four and is not part of the round-three rework.
- The human acceptance decision remains pending. Recording this feedback does not
  grant execution approval, mark the delivery accepted, or claim that any
  reported error is already fixed.

## Planner interpretation (not operator text)

The raw feedback above is the authority. The round-three rework treats it as
bounded repair work rather than a new feature request:

- The timeline must show causal relationships, including parallel attempts,
  forks, joins and retries, with an explicit unavailable state for unknown
  legacy history.
- Selecting an In Progress development or a node drives the visible timeline,
  node output and any interaction controls; non-interactive nodes show activity
  without input controls.
- Status becomes an auto-updating label near the development name, and the
  watch preview is limited with a visible truncation marker.
- Next is offered under the authoritative current node only.
- Non-planner actual nodes show evidenced elapsed time; planner nodes show
  start and end timestamps without an elapsed counter.
- Collapse controls become directional arrows.
- Global archive settings must save without an active run, and starting planning
  Q&A with the reported underscore/numeric Markdown filename must create exactly
  one valid development.

These interpretations were recorded as rework scope in the round-three plan.
They are not a claim that the reported errors have been reproduced or fixed in
the tested candidate.

### Round 2 interpretation added 20261116

The round-two observations are also repair scope, not a new feature round. They
require:

- A connected, evidence-derived timeline drawing with visible directed connectors,
  side-by-side fork branches of unequal depth, explicit joins, retries and reopen
  visits, browser-local node timestamps, frozen completed durations and no invented
  successors at the open frontier. The screenshot is a structural reference only.
- Node detail to the right of a bounded timeline, and a bottom floating status
  control that starts collapsed, expands to no more than one quarter of the viewport
  height and leaves the timeline independently scrollable.
- A responsive watch table with the exact watch columns and rows, complete captured
  output per agent, at most five preview lines, and a static selectable overlay that
  later refreshes cannot mutate. The availability table is explicit, while legacy
  records without a structured table stay usable with their ordinary watch text.
- Reviewer terminal completion reflected promptly in status and watch, with frozen
  elapsed time and no stale legacy attempt overriding a newer attempt.
- Attempt-bound system-check outcomes so a real failed repair charge is retained
  once and provable, while initial failures, infrastructure retries and unchanged
  revalidation are not turned into failed repairs. Historical gaps stay honestly
  inconclusive instead of being zeroed or backfilled.
- Retained completed work is validated without being redispatched, and its retained
  documentation remains reviewable.
- The interface announces its actual bound address before serving.

These points are recorded in the round-four plan and the product requirement
amendment. They do not claim the reported failures are reproduced or fixed, do not
constitute human acceptance, and do not authorize run-state or counter changes.

## Round 3, Cycle 4 Feedback (verbatim, added 20261117)

This section imports the operator's round-three cycle-four reopen verbatim. It is
raw operator-authored feedback. The assistant-prepared clarification that follows
it is labelled separately and is not operator text or an observed test result.

### Enhancement

1. The timeline should keep the longest path, which leading to current latest node, as the main path, which should be left aligned all the time.
2. Dead end nodes stay on the right side of the timeline chart
3. When clicking a node, the timeline stay at current view point, do not go back to the top of the timeline chart
4. there are some standalone failure nodes on the lower left corner, they must have precedence nodes to be mapped with, not standalone.
5. When check a node, if the node has an output markdown, provide a click to load the markdown file in UI.
6. The status panel, when expanded, make sure status of all ran agents can be seen without scrolling. The output column is showing too many rows, keep that compact. check screenshot in: /home/zwj808/Pictures/Screenshots/Screenshot From 2026-11-17 11-09-59.png
7. The approved plan button should be on the far right in the same line of "orch-round-3
NOTIFY · AWAITING_TEST"

### Bugs

1. The approved plan is invalid: "invalid_request: Missing document: /home/zwj808/PycharmProjects/orc2610_orchestrator/plan.md"

### Clarified interpretation and acceptance checks

The operator's original Enhancement and Bugs lists above are retained verbatim.
The following is an assistant-prepared clarification for planning, not additional
observed test results or implementation approval. This feedback concerns lifecycle
cycle 4 of orch-round-3; it is not the separately deferred round-four product backlog.
Recorded run candidate at enrichment: 6ab4c6c7105a895be6942f2184965ed5fb339b65. The operator should confirm
that the UI process used this candidate; a browser screenshot alone does not prove
which server code was loaded. Overall result remains Not passed; acceptance pending.

#### Timeline layout and navigation

- **Main path:** identify the longest evidenced causal path ending at the latest
  current node and draw it as a stable left-aligned spine. Keep branch/retry paths
  that do not lead to that node to its right. Longest path means graph edges, not
  elapsed duration. Preserve real fork/join edges and existing chronological labels;
  do not hide failed attempts or invent connections to improve appearance. Define
  a deterministic tie rule for equal-length paths and clarify behavior if multiple
  current frontier nodes are active concurrently.
- **Viewport stability:** selecting a node updates the right-hand detail panel
  without returning the timeline to its top. Preserve its scroll offset and selected
  node through detail loads, status refresh and harmless graph rerender. Automatic
  movement should occur only through an explicit navigation action such as Return
  to current, not an incidental state refresh.
- **Failure-node ancestry:** investigate the observed standalone failure nodes at
  the lower left. Bind each to its real stage/attempt/predecessor from durable
  evidence. If evidence genuinely is missing, label an unknown relationship rather
  than fabricate one; distinguish that case from a projection/layout defect. A
  failed attempt must not appear disconnected when its predecessor is known.
- **Verification:** use sequential/fork/join/unequal-depth/retry/reopen graphs,
  equal-length alternatives and unknown legacy history. Assert actual node positions
  and connector geometry, including failed branches on the right and the main spine
  on the left. Scroll down, select several nodes, refresh and load details; verify
  the timeline remains at the same viewport.

#### Node output documents

When a selected node has a recorded Markdown output, provide a visible action in
its detail area to open that document in the UI's safe Markdown viewer. Resolve the
reference for that exact run/node/attempt; historical selections must not show the
latest attempt's document. Do not infer arbitrary filenames or use the operator's
current shell directory. Missing outputs show a clear unavailable state; report read
errors usefully without changing workflow. Preserve safe Markdown rendering and
existing read permissions. Verify finished worker handovers, review verdicts and
other actually recorded Markdown outputs, plus missing/changed references. Opening
output is read-only and must preserve timeline selection/scroll.

#### Compact expanded status panel

Screenshot reference (external source, not embedded or delivered as a relative
product asset): `testing-feedback-assets/20261117_cycle4_status_panel.png` within
the external planning record at
`/home/zwj808/.local/state/orch/runs/orch-round-3-ca9148ee/worktrees/feature/.plans/orch-round-3/`.
Source screenshot: /home/zwj808/Pictures/Screenshots/Screenshot From 2026-11-17 11-09-59.png.
A byte-identical copy is retained beside that external feedback because this
worker's exact write scope has no product image asset path; no relative product
image is claimed here.

The screenshot shows raw transport JSON in the Output cell wrapping into many
visible lines; even one worker row occupies most of the panel. Preserve the existing
collapsed-by-default floating control and previously agreed maximum panel height,
but make rows compact enough to show all agents from this run without vertical
scrolling at the tested ordinary desktop viewport. Cap output by rendered visual
lines/row height, not merely newline count before browser wrapping. Prefer concise
readable agent activity/reply text over JSON envelopes and metadata; absent output
has a short explicit marker. Long model/provider labels must not make rows explode.

The prior maximum of five output lines is an upper bound, not a requirement to
spend five lines per agent when that prevents the complete agent roster fitting.
Keep the full text available through the existing static hover/focus overlay, which
must remain selectable/copyable and unchanged while inspected. Do not delete or
truncate durable logs. Verify actual bounding boxes and visible rows for this run's
agent count, long unbroken JSON/text, multiline output and refresh. For smaller
screens or substantially more agents, clarify the responsive fallback with the
operator rather than promising that unlimited rows fit a fixed-height panel.

#### Approved-plan action and path-resolution bug

- Place the approved-plan button at the far right of the development header row,
  aligned with the development name and phase/stage label, rather than in an
  unrelated panel. Preserve accessible controls and usable narrow-screen wrapping.
- Observed error: `invalid_request: Missing document: /home/zwj808/PycharmProjects/orc2610_orchestrator/plan.md`.
  This is a failed read of the approved plan, not evidence that planning did not
  produce one. Expected source for this run is its canonical
  `.plans/orch-round-3/plan.md` in the owned feature checkout, resolved through the
  run's authoritative plan/document reference. Investigate the UI request and
  gateway path mapping before assigning a cause; do not create a dummy plan.md in
  the project root to hide the error.
- Open the selected development's plan and indicate which revision is shown.
  Distinguish the currently approved plan from an edited/unapproved draft; never
  label arbitrary current file contents as approved without evidence. Editing or
  saving must retain the existing renewed-approval rules and never approve execution.
- Verify real browser-to-gateway opening for a project whose root contains no
  plan.md, two developments with different canonical plans, and different command
  launch directories. Confirm correct selected-run content and clear missing-ref
  errors, without falling back to another project's plan.

#### Retest and disposition

Retest each item above separately and record actual Pass/Fail/Not tested results.
Previously reported reviewer completion, accounting and retention concerns remain
open unless separately verified; visual improvements alone do not resolve them.
Preserve all earlier feedback and original user wording. Update scope/ownership,
regressions and the repair plan through the normal planning/approval path; this
clarification does not reopen, dispatch, approve, accept or change counters.

### Overall result for cycle 4

Not passed. Acceptance remains pending. Recording this feedback does not execute
`orch done`, approve execution, or claim that any reported error is fixed.

## Round 3, Cycle 5 Feedback — connectors and human-test interaction (verbatim, added 20261117)

Recorded candidate: cd158d862fe04a723278fdfe84dbd4dfc6a72c02. Operator supplied the screenshots below during
human retesting. These observations remain failed acceptance items, not approval
of the current delivery or permission to alter state/counters.

### Ambiguous overlapping timeline connectors

Screenshot reference (external source, not embedded or delivered as a relative
product asset): `testing-feedback-assets/20261117_cycle5_overlapping_connectors.png`
within the external planning record at
`/home/zwj808/.local/state/orch/runs/orch-round-3-ca9148ee/worktrees/feature/.plans/orch-round-3/`.
Original screenshot: /home/zwj808/Pictures/Screenshots/Screenshot From 2026-11-17 11-09-59.png.
A byte-identical copy is retained beside that external feedback because this
worker's exact write scope has no product image asset path; no relative product
image is claimed here.

**Observed:** some connector segments overlap lines belonging to other nodes. It
is difficult to identify where an individual connection starts and ends. A long
shared horizontal line can imply relationships or junctions that are not clear.

**Expected:** every actual directed relationship must be visually traceable from
its source to its destination and have an arrowhead indicating direction. Route
connectors around node bodies and separate unrelated edges into distinguishable
lanes/offsets. Distinguish crossings from genuine fork/join junctions; overlapping
segments must not imply additional causal edges. Where a genuine fork/join uses a
shared trunk, make the junction and each directed branch unambiguous. Do not
rely only on textual predecessor IDs, color or an arrow on an unrelated shared
segment to communicate direction. Preserve the recorded graph, left-aligned main
spine, right-side branches, selection and viewport stability.

**Retest:** render the pictured history shape plus unequal-depth parallel branches,
multiple joins, retries and failure branches. At narrow/wide sizes and after refresh,
verify every edge has visible direction and recognizable source/destination, no
node-body intersections and no false junctions. Test actual routed geometry and
arrowheads rather than only the presence of SVG lines or graph metadata.

### Current NOTIFY / AWAITING_TEST must offer testing feedback

Screenshot reference (external source, not embedded or delivered as a relative
product asset): `testing-feedback-assets/20261117_cycle5_notify_feedback.png`
within the same external planning record.
Original screenshot: the operator-supplied cycle-five notify screenshot referenced
by the external planning record; no product image copy is claimed here.

**Observed/requirement:** the run is NOTIFY / AWAITING_TEST. Selecting its current
human-test node should offer an interaction area for entering testing feedback.
Stage name NOTIFY must not cause the UI to treat this human-input gate as an
ordinary non-interactive completed notification. Earlier historical NOTIFY nodes
may appear in the same chart; they must not receive current-run action controls.
The screenshot supplies timeline context, not proof that every visible historical
NOTIFY card is the current gate.

**Expected:** identify the authoritative current human-test node from run phase,
visit and node identity. On selecting it, show the testing-feedback chat/editor and
Save/Send controls in the node detail area. Load and preserve the canonical current
feedback record, distinguish saved/submitted from accepted, and bind input to this
run/candidate/test cycle. Make the need for human testing visible in the node's
state/label rather than merely rendering it complete while the run awaits input.
Saving or submitting feedback must not execute done, grant execution approval,
advance a stage or silently start repairs. Retain operator feedback and corrections
through refresh/reconnect; surface missing/busy conversation capability honestly
while preserving saved text. Historical nodes remain read-only and retain pinned
output without exposing active feedback controls.

**Retest:** verify the real UI/gateway at AWAITING_TEST with current and historical
NOTIFY visits, selecting away/back, saved multiline feedback, refresh/reconnect,
stale candidate/revision and unsupported/busy interaction states. Confirm feedback
is durably recorded for the correct cycle, no duplicate submissions, no implicit
acceptance/dispatch, and no input controls on unrelated non-interactive nodes.

### Disposition

Both findings need repair planning and regressions, followed by independent review
and operator retest. Preserve all prior feedback and explicitly deferred round-four
items. No new implementation, replan, approval or lifecycle action is performed by
recording this feedback.

### Overall result for cycle 5

Not passed. Acceptance remains pending. Recording this feedback does not execute
`orch done`, approve execution, or claim that any reported error is fixed.

## Round 3, Cycle 6 Feedback

Recorded candidate for this cycle: `3a39e987273fa41900fea87e17a00e3cc92668c0`.
The operator supplied the observation below during human retesting. It is a
failed timeline retest; it is not a claim that every other feature failed, and it
does not grant overall acceptance or permission to alter state or counters.

### Raw operator wording (verbatim)

1. The Timeline is chart is broker,

### Clarification of the original observation

The original wording above is retained verbatim. Intended meaning: the timeline
chart's connector routing still looks broken and is difficult to follow.
Candidate recorded for this run: 3a39e987273fa41900fea87e17a00e3cc92668c0. Confirm the serving UI process uses
this delivered candidate. This is a failed timeline retest, not a claim that every
other feature failed.

Screenshot reference (external source, not embedded or delivered as a relative
product asset): `testing-feedback-assets/20261117_cycle6_connector_detours.png`
within the same external planning record. The screenshot is referenced here
without claiming a product image copy.

### Actual versus expected

1. **Unnecessary detours between aligned nodes.** The screenshot shows vertically
   aligned consecutive main-path cards, including the upper stage to REVIEW and
   MERGE to NOTIFY, connected through long leftward U-shaped detours. For unobstructed
   aligned nodes, expect a direct downward connector. Route around genuine obstacles
   only; the existence of an obstacle-routing algorithm is not sufficient if its
   output is visually confusing or needlessly indirect.
2. **Connections disappear outside the visible graph region.** Lines from the
   reviewers towards MERGE extend to the left edge of the scrolled viewport before
   returning to incoming ports. It is difficult to tell whether they belong to
   these nodes or distant history. The screenshot cannot prove permanent clipping,
   but shows poor local traceability. Keep the REVIEW → code/docs reviewers → MERGE
   fork/join understandable together at a practical zoom/viewport. If horizontal
   scrolling is necessary, preserve correct canvas bounds and offer clear edge
   tracing rather than silently clipping or implying unrelated junctions.
3. **Direction and real endpoints must remain clear.** Preserve one visible
   arrowhead per relationship, distinct arrival ports for the two MERGE inputs,
   no node-body intersections, and unambiguous crossings versus real junctions.
   Favor short, few-bend paths and compact fork/join routing while preserving the
   actual causal graph. Do not drop legitimate edges, fabricate predecessors or
   hide failures merely to simplify the picture.
4. **Preserve previously agreed layout and navigation.** Keep the main spine in
   the leftmost graph lane and other branches to its right, independent of current
   horizontal scroll. Selection/detail loads/refresh must not recenter the graph
   or reset its scroll. Verify graph-space lane positions, not just the screenshot's
   current scroll position, before claiming the spine alignment regressed.

### Improvement visible, separate controls still to test

The current NOTIFY card now visibly says awaiting human testing and is highlighted.
That is an improvement over showing this gate merely complete. The screenshot does
not establish whether feedback Save, Reload or Send works. Their results remain
Not tested until the operator exercises them; do not infer a pass from this note.
The investigator card also remains visible as a separate recorded attempt.

### Required regression and human retest

- Use this actual local shape: upstream stage → REVIEW → two parallel reviewers →
  MERGE → current NOTIFY, with the investigator branch retained from evidence.
- Assert direct downward routing for clear aligned source/target rectangles; test
  path length/bend quality as well as obstacle avoidance and arrow visibility.
- Inspect real browser geometry at ordinary desktop and narrow widths, including
  nonzero horizontal/vertical scroll, resize and auto-refresh. Ensure connectors
  cannot be permanently clipped and source/target highlighting or an equivalent
  inspectable affordance makes long unavoidable edges traceable.
- Preserve previously passing node output, plan read, status preview and feedback
  behavior; no new framework or graph semantics are requested by this feedback.

### Pending UI feedback-path test

This enriched text was saved externally to the canonical testing-feedback.md.
Next the operator will test Reload feedback, then Send. Reload should visibly
retrieve this Cycle 6 section and its complete text from the canonical record,
refreshing the observed document hash/version rather than retaining an obsolete
editor buffer. Do not silently discard an unsaved draft; offer explicit conflict/
replacement handling. Save/Send must preserve earlier feedback and bind to the
current run/candidate/cycle. Send should deliver the exact saved version once to
the testing-feedback conversation and report actual delivery state. Neither Reload
nor Save/Send should accept the delivery, approve execution, advance a stage or
start repair workers. Record the actual Reload and Send results separately.

Overall acceptance remains Not passed / pending operator decision. This enrichment
records feedback only and does not authorize implementation or lifecycle changes.

### Cycle 6 operator confirmation — Save and Reload

Raw operator response: “save and reload worked as expected”.

- Save feedback: Pass, per operator confirmation.
- Reload feedback: Pass, per operator confirmation.
- Send/delivery to planner: Not yet confirmed; no delivery or consumption claim.

This confirmation supersedes the earlier Not tested labels for Save and Reload
only. It does not establish concurrent-edit/crash recovery behavior, resolve the
timeline routing findings or grant overall acceptance. Record Send separately.

### Subsequent operator synchronization finding — 20261117

Raw operator response (verbatim):

> Save/Reload initially worked. After an external feedback-file edit, Save/Send returned stale_revision: feedback version is not the latest saved version. Reload did not clear the blockage. Investigate synchronization between file hash, context-local answer version, UI state and submission identity. Preserve the draft and history; add real gateway/browser regression coverage. Include the outstanding timeline-routing feedback. Do not dispatch implementation before renewed approval.

Initial Save/Reload success remains historical. External-edit recovery failed; Send
is not passed. No overall acceptance or dispatch authority follows.

### Overall result for cycle 6

Not passed. Initial Save and Reload worked as expected, then external-edit recovery
failed and Send remains unconfirmed. Acceptance remains pending. Recording this
feedback does not execute `orch done`, approve execution, or claim that any
reported error is fixed.

## Round 3, Cycle 7 Feedback — 20261118

Recorded candidate at capture: a295bf22402e1aaa51606b799511cd420ae712ad. The raw
operator report from reopen-8 is preserved verbatim below.

### Raw operator report (verbatim)

> ### Round 3, Cycle 7 Feedback
> 1. The timeline chart detour hasn't been fix, nor the lines looks correct
> 2. Saved feedback via UI, after save success message, tried "Send to planner" , get error: "stale_revision: Stale revision 'run:orch-round-3-ca9148ee:12547'; current is run:orch-round-3-ca9148ee:12548. Reload feedback to refresh the hash and version; the saved version and draft are retained and nothing was approved or advanced."
> 3. After the send to planner error, cannot save feedback updated in UI with the similar  error: "stale_revision: Stale revision 'run:orch-round-3-ca9148ee:12547'; current is run:orch-round-3-ca9148ee:12548. Reload feedback to refresh the observed hash and latest saved version; the unsaved draft is retained and nothing was approved or advanced."

### Clarification recorded with the report

Timeline routing remains a failed retest. Reuse the earlier screenshots and exact
source/destination geometry requirements; passing path tests does not establish an
acceptable visible route. Obtain a current screenshot and serving-candidate identity
when diagnosing rather than assuming which older shape persists.

The interface reports Save success and then sends revision 12547 while authority is
at 12548. This establishes stale run-revision handling in the observed flow, not its
exact cause. Run revision, file hash, context-local answer version and submission
identity are distinct bindings. A successful save must propagate the new
authoritative revision before a subsequent mutation, and an error must not leave the
editor permanently using an obsolete revision. Optimistic concurrency must not be
removed and arbitrary mutations must not be retried automatically.

Required regression: a real browser through the loopback HTTP server and the
production command gateway with a stub broker performs Save, Send, edit and Save
without manual external edits, with every request and response revision, hash,
version and delivery identity inspected independently. Include delayed observation
replies, background refresh, conversation startup, duplicate clicks and genuine
conflicting writes. On a real stale revision, preserve saved text, history and the
draft, refresh authority safely and offer an explicit bounded recovery; never
silently submit different bytes, overwrite newer content, duplicate a model turn or
approve or advance the workflow. A failing Send must not be assumed to have lost a
successful save.

### Source-backed investigation hints (hypothesis, not acceptance)

Read-only inspection of the delivered feature source suggested that feedback Save
updates the cached run revision from its response; that Send starts a conversation
when none is cached; that this startup saves a conversation artifact and increments
run state but returns no revision; that the interface updates authority only when a
revision is returned; and that Reload refreshes the document, hash and saved version
but not run authority. The same omission was suspected for other conversation
mutations. These hints motivated regression coverage but were not treated as an
end-to-end reproduction of the operator's exact sequence.

### Isolated end-to-end diagnosis — 20261118

The full chain was later reproduced on the same unchanged candidate using headless
Chrome, the delivered assets, a real loopback interface server and the production
command gateway handlers, with all state newly created under a temporary directory
and only adapter capability probes and broker startup stubbed. No model or worker was
invoked and no gateway return value or interface behavior was patched. The observed
boundaries were: an initial feedback read succeeded with no envelope revision; the
first Save succeeded with envelope revision two; the first conversation startup
persisted revision three but returned no envelope revision; the first Send used the
older revision and was refused as stale; Reload succeeded without recovering
authority; and the edited-draft Save was refused again. Independent filesystem
readback found the first saved version, its exact text and a saved delivery state with
no conversation attached, and zero broker commands queued. The draft remained in the
browser after the refused second Save.

This confirms the failure mechanism in an isolated environment; it does not capture
the operator's original requests and does not establish a repaired outcome. The
detailed record remains in the canonical plan folder as the cycle-seven revision
diagnosis.

### External visual reference

The cycle-seven report does not introduce a new screenshot. The earlier cycle-six
connector screenshot remains the available visual reference. Its canonical external
source is
`/home/zwj808/.local/state/orch/runs/orch-round-3-ca9148ee/worktrees/feature/.plans/orch-round-3/testing-feedback-assets/20261117_cycle6_connector_detours.png`
(original operator screenshot referenced with the cycle-six report). This
workstream's exact write scope has no product image asset path, so no relative product
image is claimed and the file is not delivered here.

### Result and disposition

- Timeline connector routing: Fail, per the operator's failed retest. Still open.
- Feedback Save (first version, after a success message): succeeded in the user
  flow, matching the isolated reproduction.
- First Send to planner: Fail with stale run revision. No delivery was consumed.
- Save of edited feedback after the failed Send: Fail with stale run revision; the
  draft was retained.
- Reload feedback: did not recover run authority in the reproduced flow.

### Overall result for cycle 7

Not passed. Overall acceptance remains pending. This record does not claim that any
reported error is fixed, does not execute acceptance, and does not authorize
implementation or lifecycle changes.
