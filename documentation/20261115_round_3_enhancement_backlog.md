# Round-three enhancement backlog

Items recorded during round two for future planning. This backlog does not amend round-two scope or authorize implementation or live dispatch.

## Round-three enhancement checklist

- [ ] Extend delivery through post-acceptance integration verification, archival and explicit cleanup. Treat the current done action as delivery acceptance, allowing further operator testing; distinguish it from final requirement closure. The operator integrates into the intended project branch and then informs orch. Before deleting any owned worktree or temporary integration/feature branch, orch must verify that the accepted delivery is present in the explicitly identified target branch (main for orch), not merely trust the operator notification, run status or branch name. Define evidence for ordinary merge/fast-forward and for squash/cherry-pick integration; when equivalence cannot be established deterministically, refuse cleanup and request explicit resolution without treating an assertion as proof. Bind verification to the accepted candidate and target commit; detect changes since acceptance, incomplete integration and dirty/unfinished work. Preserve all work on failure. Archive plans, handovers, verdicts, investigation reports, journal/state and integration/verification evidence outside the target project's source tree, with an inventory and integrity verification, before removing owned resources. Commit delivered code, tests and product documentation together; exclude orchestration-only plans, instructions, handovers and back-and-forth from project integration. Make archive and cleanup resumable and idempotent, with explicit operator authority and exact resource ownership; never remove unrelated resources or reset historical counters. Mark the requirement finally finished only after verified integration and successful archival/cleanup, reporting retained resources and failures honestly. Do not automatically merge, push, deploy or infer remote publication from a local main check. Verify missing/partial integration, ordinary and rewritten integration histories, changed target/candidate, dirty resources, archive failure and crash/replay. This is future lifecycle scope; it does not authorize cleanup or alter the accepted round-two run.

- [ ] Add a deterministic accounting audit before advancing to human acceptance testing. Reconcile persisted issue/assignment repair counts, failed-repair counts, review rounds, reassignments and worker attempts against attempt-correlated journal events and actual recorded outcomes. Validate lineage, completed-work retention and dispatch eligibility against approved scope, including reopen and approval-only revalidation. Detect duplicate charges, unsupported increments, missing or conflicting evidence, and charges incorrectly attached to previously finished issues. Preserve historical counters; never silently repair state or reset allowances. Run the audit after checks/reviews and before the human-test transition, with revision/evidence binding so subsequent changes invalidate the audit. Persist a Markdown audit report with expected versus recorded counts, evidence references, discrepancies and an explicit clean/discrepant/inconclusive result. Deterministic checks decide whether investigation is needed; an optional bounded investigator receives only the relevant evidence and returns an investigation report, without editing implementation, plans, counters, state or journal, dispatching workers, or granting approval. Invoke it through normal tracked agent dispatch under existing configured limits, with durable identity and resumable completion; avoid duplicate investigation after interruption. After investigation, present the audit and investigation findings at the human-test gate, explicitly marking unresolved integrity concerns as requiring an operator decision rather than implying a clean delivery. The investigator cannot waive failed mandatory checks, exhausted allowances or existing escalation guards; those retain their normal blocking behavior. Verify clean and discrepant histories, repeated approval, reopen of unrelated work, duplicate events, missing evidence, concurrent review completion, and crash/replay. Motivating case: W03 was redispatched after reopen despite retained completion, then a handover/diff mismatch increased the failed-repair count on an already finished issue. This is future scope, not authorization to modify the active round-two run.

- [ ] Begin every planner engagement with an explicit requirement-gap assessment. Read the canonical requirement and retained discussion before proposing a delivery plan; identify missing, ambiguous or conflicting outcomes, scope boundaries, acceptance criteria, constraints and dependencies. Ask the operator focused clarification questions for identified gaps and record answers, assumptions and unresolved blockers in discussion.md. On resumed sessions, reassess against retained decisions without repeating resolved questions. If no gaps are identified, explicitly state that no requirement gaps were found in the reviewed material and record that assessment; do not silently skip it or claim completeness beyond available evidence. Keep planning unready while blocking gaps remain, and preserve the separate human execution-approval gate. Verify both gap-present and no-gap paths, including resumed planning.

- [ ] Capture and display planner session reference timestamps without an elapsed counter. Persist attempt-specific session start and completion timestamps in UTC, and display them in the system-local timezone with numeric offset in status/watch and the summary after next where planner details appear. Label session timestamps explicitly rather than implying ongoing LLM activity. Preserve timestamps across resumed planning attempts; use existing attempt-correlated journal evidence where available, and show unavailable for legacy gaps instead of inventing values. Verify normal exit, interrupted sessions, repeated planning attempts and read-only presentation. Planner rows do not need an elapsed duration or running timer. Coordinate with the current round-two timestamp work without expanding its approved scope.

- [ ] Fix stale reviewer activity/status after completion. In run orch-round-2-2286d3e6, status showed review-code as running and the watch counter continued despite a completed pass verdict, process exit code 0, accepted code/docs review results, and transition to MERGE. No reviewer process remained active. Journal events 667–674 recorded agent completion, review acceptance, dual-role pass and transition; the cause of the stale worker status remains unconfirmed. Reconcile reviewer status and activity with durable attempt-correlated completion evidence so status/watch show completion and stop active counters. Verify both reviewer completion orders, concurrent result persistence, step-mode stage transitions, and interruption/replay without redispatching completed reviews or overwriting newer attempts. Preserve review results, issue lifecycle, historical counters and audit evidence; distinguish completed agent activity from pending verdict application or stage advancement.

- [ ] Define a canonical planner plan output template and explicit validation contract. Currently src/orch/templates/planner.md supplies instructions, not a plan.md output template or schema; validate_plan additionally requires the literal heading prefix “## Interfaces”, which the planner instructions do not specify. Provide documented required sections and any machine-readable fields, align generated output with readiness validation, and expose full plan-package validation before planner exit with actionable file-specific errors. Verify that the supplied template passes the same readiness checks used at planner exit and approval, and that missing sections produce clear diagnostics. Preserve code-free acceptance context for documentation review when technical content is omitted. Motivating incident: round-two individual contracts validated, but planner exit rejected the heading “## Exact interfaces and ownership”. This backlog entry does not amend round-two scope or authorize implementation.

## Implementation progress (20261116)

The round-three planning package was approved for implementation as four disjoint
workstreams. Only the first workstream's verified contract, record and packaging
foundations are recorded here; this note does not claim that the checklist items
above are fully delivered across every workstream, and it is not a claim of manual
acceptance.

Verified foundations from the first workstream:

- The canonical plan output template and complete package validation share one
  required-section check, with file-specific diagnostics and a draft mode that never
  grants readiness.
- Planning answers have strict versioned records, exact multiline preservation,
  save/notify/consume state separation, revision-checked corrections, idempotent
  delivery identities and explicit credential redaction labels.
- Retained worker completion and retained documentation are bound to reviewed
  provenance and immutable content rather than declared as fresh edits.
- Accounting, attempt-time, acceptance, verification, archive and cleanup records
  exist as strict storage contracts; the reducer and command integration remain
  separate work.
- The versioned gateway request, response and event language and its golden fixtures
  and fake command exist for browser and workflow consumers; the real interface and
  end-to-end integration remain separate work.
- The fixed packaging policy promotes the already-locked Markdown parser and includes
  future interface assets without introducing a browser framework or new runtime
  dependency.
- The status node contract now carries explicit incoming causal edges separately
  from containment, with ordering, uniqueness and cycle rejection, and shared
  fork/join, retry and legacy status snapshots for the interface and workflow
  consumers. The lifecycle projection, interface rendering and real round-trip
  behavior remain separate work.

Post-acceptance verification execution, archive execution, cleanup execution, the
accounting audit reducer, the browser interface and the conversation broker are not
claimed complete.

## R3 human-testing rework (20261116)

The operator retested candidate `970a0df4d965006167a3bc32c771e48863860ad9` and
recorded a not-passed result. The raw feedback is preserved in the designated
testing-feedback product record. The following rework items are open; checking one
requires delivered, verified implementation in the reworked candidate.

- [ ] Timeline graph rendering with a vertical axis, directed connectors, explicit
  fork/join/root relationships, parallel attempts and retries, and honest unavailable
  labels for unknown legacy gaps.
- [ ] Node selection driving activity and output, with interaction controls only for
  the selected current planner or human-feedback session, and pinned finished views.
- [ ] Auto-updating status label using real watch output with a five-line preview and
  visible truncation marker.
- [ ] Next placed under the authoritative current node only, with one ordinary next
  request and stale-revision refresh that cannot advance twice.
- [ ] Evidenced elapsed duration for non-planner actual nodes; planner nodes show
  timestamps only; missing evidence shows unavailable.
- [ ] Directional collapse controls preserving accessible name, keyboard activation,
  expanded state and adjustable width.
- [ ] Global archive settings save without a selected development, survive reload,
  and reject stale or inaccessible destinations without partial writes.
- [ ] Start planning Q&A with underscore/numeric Markdown filenames and absolute
  paths creates exactly one valid development with a generated nonempty slug and a
  single attached planning conversation.

The reworked candidate must pass full checks and both independent reviews before the
operator retests it. Human acceptance is still pending and is not claimed here.



## R4 contract foundations (20261116)

The operator's second human-test pass recorded a not-passed result. This section
records only verified shared-record and fixture foundations delivered by the
contracts workstream; it does not check the R3 rework items above, does not claim
the interface, workflow or audit repairs, and does not claim human acceptance.

- The status record gained an optional structured watch table using the exact watch
  columns and nine literal cells per row, with complete captured output before the
  interface's five-line preview. Legacy records without the table keep their
  ordinary watch text and an explicitly unavailable table state; no rows are
  reconstructed from console text.
- Shared golden snapshots cover zero, exactly five and more than five output lines,
  plus a null attempt identity, and are exposed to consumers through one role-named
  fixture. The fake command serves the same rows.
- System checks gained a separate attempt-bound outcome record with a derived
  operation identity, explicit UTC time, evidence, result and failed-repair charge.
  A successful check cannot charge failure; identical replay is idempotent,
  conflicting reuse is refused, an undispatched ordinal is refused, and a review
  outcome and a system-check outcome cannot charge the same failed repair ordinal.
- Legacy assignments load with no system-check outcomes and no synthesized
  historical backfill.

The real watch producer, browser table and overlay, reviewer completion projection,
live system-check writers, historical audit classification and all human retest
evidence remain other workstreams. Human acceptance is still pending.

## R5 contract foundations (20261117)

The operator's cycle-four human-test feedback recorded a not-passed result. This
section records only verified shared-contract and fixture foundations delivered by
the contracts workstream. It does not check the open R3 or R4 items, does not claim
the interface, workflow or audit repairs, and does not claim human acceptance.

- The status record gained an optional authoritative canonical plan reference with
  the recorded approval hash, defaulting to unavailable for legacy records.
  Approved, unapproved-draft, unavailable-approval, explicitly missing and absent
  legacy observations are shared golden examples. The current hash is never
  substituted for the approval hash, and no project-root or cross-development
  fallback is part of the record.
- A strict read-only node-output read operation was added for recorded Markdown
  output, scoped to a run and node reference with a null authority revision and no
  save counterpart. Shared examples cover a coherent successful read, an earlier
  historical attempt's own document, a stale document, an unrecorded reference and
  a missing file; the fake command serves the same cases.
- The plan-kind file read keeps the existing coherent document result shape and is
  covered by a plan-specific golden example.
- The published gateway schemas include the optional plan reference and the new
  operation, generated from the same contracts as the golden cases and the fake
  command.

Resolving real runs, nodes and plan files, the authoritative approval binding, the
visible approved-plan action and revision label, the safe Markdown output viewer,
the compact status panel, timeline main-spine rendering and all retest evidence
remain other workstreams. Human acceptance is still pending.

## R6 feedback contract foundations (20261117)

The operator's cycle-five retest recorded a not-passed result for ambiguous
timeline connectors and the missing current NOTIFY / AWAITING_TEST interaction.
This section records only verified shared-contract and fixture foundations
delivered by the contracts workstream. It does not check those open items, does
not claim connector routing, the feedback editor, real gate projection, durable
feedback persistence or broker delivery, and does not claim human acceptance.

- A strict feedback gate context was added: one evidenced node identity, one visit
  identity, the forty-character candidate hash and the positive lifecycle cycle.
  Blank identities, a malformed candidate hash, a non-positive cycle and unknown
  fields are refused.
- Status gained an optional current-feedback projection carrying that context, an
  optional canonical feedback document and an optional latest saved answer. It is
  absent by default for older observations and explicitly absent when no current
  gate is evidenced; historical NOTIFY visits gain no projection or controls.
- Three strict operations were added: a read-only feedback read with a null
  authority revision, a mutating save returning a saved version and a mutating
  submit of one exact saved version. Saving and submitting require the run and its
  current revision; reads never create documents.
- The save request requires the zero document hash and a null prior version for
  first creation, then the exact observed hash and latest context-local version.
  The answer uses the reserved feedback question identity, the canonical document,
  a monotonic version and a stable delivery state; a saved response can never
  claim a model turn, and a submit without an accepted conversation keeps the
  saved state.
- Conversation start gained an optional feedback context. A testing-feedback
  conversation requires a matching context and a planning conversation
  refuses one, preserving legacy planning requests.
- Shared golden examples cover current, absent-answer, unavailable and legacy
  status observations plus read, first save, correction, accepted submit,
  unavailable conversation, stale context, unavailable context, stale document and
  busy conversation. One role-named fixture and the fake command expose the same
  cases; published graph and request schemas are generated from the contracts.

Resolving the real current gate, versioned feedback persistence and redaction,
broker delivery and reconciliation, connector geometry, the visible feedback
editor and all retest evidence remain other workstreams. Human acceptance is still
pending.

## R7 feedback recovery contract foundations (20261117)

The operator's cycle-six retest recorded a not-passed result for connector routing
and then a failed external-edit feedback recovery after an initial Save/Reload
pass. This section records only verified shared-contract and fixture foundations
delivered by the contracts workstream. It does not check those open items, does
not claim connector routing, durable version storage, production gateway handlers,
the browser draft/conflict experience or real broker delivery, and does not claim
human acceptance.

- The feedback read result and the optional status feedback projection now carry an
  optional latest durable version for the exact context, defaulting to unknown for
  older observations. It is reported independently of whether the saved answer
  still matches the observed document bytes; an external edit reports the new bytes
  and hash, withholds the mismatched answer and keeps the durable version visible.
- A matching answer in a new observation must agree with the reported latest
  version. A non-integer, zero or negative version is refused. Missing legacy
  metadata is treated as unknown rather than as version zero or as permission to
  erase history.
- Shared golden examples cover a matching read, an externally changed read, a
  removed file with surviving history, no history yet, a legacy observation that
  omits the version field, a stale context and a save after an external change
  using the newly observed hash and prior durable version. Status equivalents cover
  the current matching projection, the external change and the legacy shape.
- One role-named fixture and the fake command expose the same cases; the published
  graph schema is generated from the same contracts as the golden cases.

Durable version storage and redaction, production gateway recovery handlers,
browser draft/base and explicit replace behaviour, send identity and delivery
reconciliation, connector routing repairs and all retest evidence remain other
workstreams. Send is still unconfirmed and human acceptance is still pending.

## R8 run-authority contract foundations (20261118)

The operator's cycle-seven retest recorded a failed first Send and a failed later
Save after a successful initial Save, both reporting a stale run revision, and the
timeline routing detour remained unaccepted. This section records only verified
shared-contract, fixture and schema foundations delivered by the contracts
workstream. It does not claim the production gateway handlers, durable revision
writes, browser authority adoption, ordering of asynchronous observations, conflict
recovery, connector-routing repair or any retest outcome.

- The existing version-one response revision is now explicitly documented as the
  current observed run authority for successful run-scoped operations. Settings keep
  their configuration revision and development creation keeps its registry revision;
  no parallel authority token or result-shape change was introduced.
- A successful conversation start reports its post-effect run revision instead of
  echoing the pre-start token. The next dependent save or send must use the returned
  authority; an older token is refused as stale.
- Status and feedback reads report the authority of the same coherent observation
  that produced their result while still sending no expected revision.
- Older successful observations with no revision stay readable as unknown authority
  and cannot authorize a mutation. Persisted replays keep their original revision
  and replay identity and do not act as fresh authority reads.
- Shared golden examples cover post-start authority, a coherent feedback read, a
  status observation, a legacy null-revision success and a replayed save. A
  role-named shared fixture exposes them, the fake command adopts reported authority
  without rolling back to an older token, and the published schemas are regenerated
  from the same contracts.

Production revision reporting and ordering, browser authority adoption and recovery,
durable version storage, broker delivery, connector routing and human retest remain
other workstreams or the operator. Overall acceptance is still pending.
