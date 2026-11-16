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
