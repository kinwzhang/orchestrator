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
