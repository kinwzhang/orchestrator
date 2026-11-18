# Planner Q&A record

Current status — 20261116: Q001–Q032 and R1/R2 handoff corrections are reconciled
for the restored four-worker package. Earlier pending labels/proposals below are historical; latest Q032
answers and the separate decision record govern. This is not execution approval.

## Session context

Run: orch-round-3-ca9148ee. Initial layout/navigation group, resumed on
2026-11-15. Operator supplied answers in the canonical project requirement:
/home/zwj808/PycharmProjects/orc2610_orchestrator/feat_requirement/20261115_round_3_requirement.md
Read after the operator requested a reread. Exact submission time unavailable.
The following block preserves the source question/response text verbatim.
No earlier answer versions were present in the retained planning artifacts.
Filename and future machine-editing format remain proposals pending discussion.

## Q001–Q003 — submitted source record, version 1

1. Project panel: Should each project contain its own “New Development,” “In Progress,” and “Finished” groups, or should these be global groups with project names on each development?
  Response: No, those are global groups, and each project should be in one of the status once created. If a planner session hasn't been carried out, it should stay under "New Development" 
2. Development tabs: Does “new tab item” mean an entry in the left panel, tabs inside the main body, or a separate browser tab?
  Response: tabs inside the main body, the whole application remains in the same browswer tab currently.
3. Viewing past stages: When you select a historical stage, should that view stay selected until you leave it, with a “Return to current stage” button, or automatically follow new activity?
  Response: stay until leave, and a "Return to current stage" button is good, do not automatically follow the new activity.


## Planner interpretation — separate from raw answers

- Q001: Use global status groups. A created project is in one status group;
  before any planner session it stays under New Development.
- Q002: Development tabs live inside the main body; retain one browser tab.
- Q003: Historical stage selection stays selected. Provide Return to current
  stage; new activity does not change selection automatically.

## Q004 — Q&A record, pending

May we use qa.md in the canonical planning directory, with stable question IDs,
ordered questions, raw answer versions and separate planner interpretations?
For this CLI session, may answers be supplied in that file or the requirement,
with a chat message notifying the planner to reread?

Response: It is OK, but this qa.md should be placed under the main branch alongside with the original requirement markdown. Also, name it with the {requirement_name}_qa.md.

## Q005 — save, submit and corrections, pending

Should editor Save preserve a draft without sending it, and Submit explicitly
send that saved answer to the planner? Should chat Send save and submit in one
action? Proposed behavior: keep previous submitted answers, append corrections,
reject stale conflicting edits for resolution, and make retries submit only once.

Response: Yes, editor should preserve a draft before user hit save. And once user hit save, effect the change into disk. Also, once it is save, let planner read it again.

## Q006 — changed answers and sensitive text, pending

Should a submitted correction mark affected decisions for reassessment, keep
planning unready until reconciled, and invalidate execution approval when approved
inputs change? If an answer contains a secret, may persistence use an explicitly
labelled redacted record rather than claim a verbatim original, retaining no secret?

Response: Yes, any updates are subject to reassessment, so planning need to incorporate changes and taking into consideration. However, answers from previous round should still be effective. If any secret, credential found from response, voice out that clearly. Remove the secret from response.


## Planner interpretation of Q004–Q006 — 20261115

Operator responses above were read from this file after the chat notification
“Updated in qa.md”. Response wording is retained without modification. The pending
headings above describe the earlier question state; these three responses are now
received. Exact edit/submission timestamps are unavailable.

- Q004 requests {requirement_name}_qa.md beside the original requirement on main.
  This differs from the requirement's canonical external planning location and
  exclusion of orchestration-only evidence from source integration. Clarification
  Q007 is required; no main file has been created or changed.
- Q005: editing stays a browser draft until Save; Save writes to disk and tells
  the planner to reread. A separate Submit action is not required by this answer.
  Delivery acknowledgement, resume and deduplication remain implementation design
  obligations; chat input details remain to be settled.
- Q006: updates require reassessment; earlier answers remain effective unless
  corrected/superseded. Detect credentials/secrets, explicitly notify the operator
  and remove the secret from persisted response text. Label any affected record
  redacted, never verbatim; do not retain secret-bearing prior versions.

## Q007 — Q&A location conflict, pending

Your answer places {requirement_name}_qa.md beside the requirement on main, while
 the requirement calls for a canonical external planning record and excludes
orchestration exchanges from project integration. Should the requirement-adjacent
file be the canonical operator-editable product record, with a versioned external
run copy for audit/resume, explicitly excepting this Q&A file from the exclusion?
Or should the external record stay canonical, with a requirement-adjacent editable
copy whose saves are imported with conflict checks? Is writing main intended
only for the delivered feature, or also during this planning session?

Response: OK, then follow original requirement, don't make exchange outside of the project integration, but planner/integrator must include this qa file during integration.
Writing main intended only for delivered feature, including code changes, related documentation, user input, planning Q&A, analysis, findings, but excluding orch agent handovers or orch artifacts.

## Q008 — planner approval and exit, pending

Should planner Approve mean “finish Q&A and prepare the validated plan”, followed
by Exit Interaction to let the planner save and exit, then a separate explicit
Approve execution action that records orch approval? Or do you intend a different
sequence? Saving answers must never grant execution approval.

Response: "Approve" only happens after the plan is confirmed with foreseable gaps closed by Q&A. Saving answers never mean for execution approval. In the web ui, saving in editor only mean wirting changes/input into disk. That's it. An "approval" issue to planner only indicates the planing session come to an end. The official approval should come with "orch approve" command otherwise issued.

## Q009 — human review interaction, pending

At human acceptance, should chat collect your testing feedback and route requested
changes back to the planner, while independent code/docs reviewers remain read-only
results? Or do you also want a separate conversational review assistant? Independent
review passes and human acceptance remain distinct actions.

Response: Yes, chat should collect, and document feedback, either in chatbox Q&A or a markdown interaction like qa.md. If the answer happens in chat, the planner should bookkeeping and record user's response in {requirement_name}_testing_feedback.md, which should be commited during integration. From workflow perspective, there should be conversational review agent for that, from functional perspective, planner should be able to handle the feedback. If the feedback is able fixing an issue, no approval is needed, planner just compose the handover instruction. If it is about new feature, that need to be approved. Regardless of approval or not, those should be documented.


## Planner interpretation of Q007–Q009 — 20261115

Responses received by rereading this file after the operator's Q007–Q009 update
notification. Raw text above remains unchanged; exact edit times are unavailable.

- Q007 supersedes the earlier blanket exclusion for explicitly requested product
  records: delivered integration includes user input, planning Q&A, analysis,
  findings and related documentation; exclude orch agent handovers and runtime
  orchestration artifacts. Keep the active canonical planning record external per
  the original requirement, and explicitly deliver its product Q&A counterpart
  as {requirement_name}_qa.md beside the requirement. Main writes are intended
  only for delivered integration, not current planning. Final plan must assign
  these product records and distinguish them from excluded runtime artifacts.
- Q008: planner approval is available after the plan is confirmed and foreseeable
  gaps are closed; it ends planning, not execution authorization. Official
  approval is a distinct orch approve action. Save means disk persistence only.
  This corrects any earlier interpretation that Save itself submits to an agent;
  reread/notification delivery must be separately specified (Q010).
- Q009: a conversational review role, functionally served by the planner, collects
  and records feedback through chat or Markdown. Chat feedback is recorded in
  {requirement_name}_testing_feedback.md and delivered in integration. Defect fixes
  need no extra feature approval; new features do. Both are documented. Independent
  reviewers retain their separate roles. Approval-hash boundary requires Q011.

## Q010 — saved answers and live chat delivery, pending

After editor Save writes to disk, should the UI automatically notify an active
planner to reread it (without treating this as approval), and queue that notice
for the next resumed session if no planner is active? Should chat Send both record
and deliver the answer? If the planner is busy, may responses queue visibly until
it can consume them, with acknowledgements and no duplicate delivery on reconnect?

Response: Typically, the planner session should remain active. So the UI should trigger a message via the Chatbox to advise agent reread the file. If no planner is active, UI should bring back the previous planner session(possible?), if no way to bring back previous planner session, then start a new planner session. But, the planner shouldn't be busy, let's park that first. I assume planner would be available.

## Q011 — feedback fixes versus new features, pending

May fixes proceed without a new human approval only when they fit the existing
approved scope, ownership and checks, while changes to approved plan/settings
still require orch approve? If feedback classification is ambiguous, should the
planner ask you before dispatch? This would retain existing approval hashes and
budget/escalation guards while avoiding a separate approval for an in-scope fix.

Response: Yes, only within existing approved scope. If plan/settings changed, orch approve is expexcted. If classification is ambiguous, make clear about ambiguous, and ask what is proper handling.

## Q012 — hosting and file selection, pending

Is this round a local-only UI: browser and orch server on the same computer,
server bound to loopback, with no LAN/remote hosting? May a server-side file browser
select existing project directories and Markdown requirements within explicitly
operator-allowed filesystem roots, rather than uploading a browser folder? If you
need remote access or a native OS picker specifically, please describe that.

Response:  Currently, it is a local-only, but retain capability to expand that a remote machine can run the UI interface only, allow to connect on remote host within the same LAN. Project directories should retain on machine running orch. However, for now, let's make it work locally on Fedora. Further UI hosting machine would be a Debian machine.


## Planner interpretation of Q010–Q012 — 20261115

Read after the operator's Q010–Q012 notification; raw responses above are retained
unchanged. Exact edit times are unavailable.

- Q010: keep the planner session active normally; Save triggers a chatbox message
  telling it to reread the file. If inactive, resume the previous agent session
  where supported, otherwise start a new session using retained records. Busy
  planner interaction is explicitly parked, not an assumed concurrent-send feature.
  Plan must verify adapter resume/message capabilities instead of claiming them.
- Q011: no fresh approval for fixes within existing approved scope. Changes to
  plan/settings require orch approve; ambiguous classification requires explaining
  the ambiguity and asking the operator before dependent dispatch.
- Q012: initial UI operation is local Fedora. Preserve architectural ability for
  a future LAN browser/UI client; project files stay on the orch host. Future UI
  hosting is Debian. This answer does not authorize current LAN exposure or imply
  Debian/Windows UI verification. Core CLI platform support remains in force.
  Exact local picker presentation remains to be settled, not silently selected.

## Q013 — streaming and graceful exit, pending

For the planner chat, should the UI stream user-visible assistant text and concise
activity/tool summaries, excluding hidden reasoning and secrets, and keep a
replayable transcript after reconnect? After planner Approve ends Q&A, should
Exit Interaction request final saves and graceful process exit, preserving records
and showing a recoverable error if exit fails? Closing a browser tab would leave
orch/session running unless you explicitly exit. Is that the behavior you want?

Response: Yes, stream user-visible assistant text, but don't have to keep those after brower close, only keep user input and model response for the last five rounds. Tool calling, background shell, reasoning, etc, only need to show during the active browser session. If browswer close, everything keep running, but no need to save intermediate model output. For Exit Interaction, yes, save final changes and graceful exit planner. Not sure if an exit will fail. Orch session is separated with the UI session, UI session just one interface for orch, even browser closed, or UI process terminate, it has no binding with orch session. Orch session would still accessible via CLI.

## Q014 — settings and file picker, pending

Should Settings be read-only initially, showing effective per-role model/provider
and reasoning settings with their configuration source? For local Fedora file
selection, is an in-app browser of server-side directories sufficient, restricted
to roots you explicitly allow, or do you require the desktop's native file picker?
Requirements may be selected separately from the project root within allowed roots.

Response: Read-only setting initially, but allow user to update model/provider, etc. desktop's native file picker. And the picker should always pass absolut path.

## Q015 — acceptance, archive and Finished grouping, pending

After delivery acceptance, should the UI offer a downloadable snapshot archive
without deleting resources, while final verified archive/cleanup remains a separate
explicit action after integration verification? Should the project stay In Progress
with an Accepted / awaiting integration label until verified integration, archival
and cleanup finish, then move to Finished? Or should Finished include accepted
projects with a visible pending-closure status?

Response: No need, after the acceptance, user will perform push or PR or merge of the working branch. Once user come back, Orch should validate the change in the branch are effective from the project root. Orch should remember which branch the project root is under when a requirement is initiated. And Orch will use that snap as baseline for all later workflow steps. Yes, move to finished after archival and clean up finished.  No, if clean up pending, the requirement is not finished.


## Planner interpretation of Q013–Q015 — 20261115

Read after the Q013–Q015 update notification; raw answers are unchanged. Exact
edit timestamps are unavailable.

- Q013: orch execution/session lifetime is independent of browser and UI process.
  Closing either leaves orch accessible through CLI. Retain user/model chat for
  the last five rounds in the chat view; transient tool/shell/activity output is
  session-only, with no intermediate model-output persistence required. Required
  durable Q&A, feedback, outcomes and audit evidence remain separately retained.
  Hidden reasoning is not an available UI data source; show user-visible text and
  safe activity summaries only. Exit Interaction saves final changes and requests
  graceful planner exit. Interrupted/failed exit must remain honestly reported.
- Q014: native desktop picker is required and returns absolute paths. This is
  current local Fedora scope; future remote clients cannot assume client-local
  picker paths refer to the orch host. Settings answer combines initial read-only
  presentation with requested updates; edit timing/authority requires Q016.
- Q015: no acceptance-time snapshot download is needed. Operator performs external
  push/PR/merge and returns; orch verifies delivered changes from the project root.
  Capture the project-root branch and baseline at requirement initiation and use
  that snapshot in subsequent workflow evidence. Final Finished grouping requires
  successful archival AND cleanup; pending cleanup means unfinished. Branch
  presence alone cannot establish integration; clarify target binding in Q017.

## Q016 — model settings editing, pending

Does “read-only initially, but allow user to update” mean display mode with an Edit
button in this round? If so, should edits use existing orch model configuration
commands and precedence, affect future dispatches only, leave running attempts
unchanged, and require orch approve again whenever effective approved settings
change? Or should model editing be deferred beyond this round?

Response: Yes, after Edit button tirggered, user can pick models from a dropdown, which should pull current avaiable models from providers. Currently only OpenCode and Codex are configured as providers.
The editing only effect from next agent summon, existing agents will work with current model. Yes, needs approval again.

## Q017 — project-root baseline and integration target, pending

May orch capture the original project-root branch name and commit at initiation,
use that branch as the default integration target (main for this orch delivery),
and later verify the accepted candidate against a newly resolved target commit,
while preserving the original baseline? If the root is detached, changes branch,
or the operator wants another target, should orch require an explicit target
choice and verify it, rather than silently adopt the current checkout branch?
Push/PR notification alone would never prove local integration or remote publication.

Response: Yes, use that branch as default integration target. Do not silently adopt current checkout branch. 
Workers and integrator, reviewers are working on their own worktree, should not be impacted by branch changes.
But when merging changes, merge into the original branch. 

## Q018 — errors, edit conflicts and plan changes, pending

May the UI show actionable errors with retained work, explicit Retry/Resume and
no automatic repeat of mutating actions; reject conflicting stale chat/editor
saves for user resolution; and show disabled actions with reasons when stage or
approval rules block them? For Show approved plan editing, should Save preserve
the edit, clearly invalidate affected approval/readiness and require revalidation
and orch approve before execution continues? These rules would also keep historical
stage views read-only and direct mutations through the current workflow stage.

Response: give me an example with analogy.

## Planner interpretation of Q016–Q018 — 20261115

Q016: Include Edit mode and a model dropdown populated from currently available
models through the configured OpenCode/Codex tooling. Technically these are agent
adapters/tools and may expose underlying model providers; preserve accurate labels.
Changes apply to future summons, leave existing agents unchanged and require
renewed approval. Model discovery failure behavior still needs acceptance design.
Q017: Original project-root branch is the default integration target; never
silently follow checkout branch changes. Workers, integrator and reviewers use
separate worktrees. Integration is into the original branch under explicit operator
authority; this is not authorization for automatic merging during current planning.
Q018: No policy answer received yet; the operator requested an analogy/example.
Original wording and raw response above remain intact.

## Q018 — revised wording, version 2, pending

Think of the UI as a control panel for a workshop. The work order is the approved
plan; the machines are the orch agents. Please answer these three cases:

A. A button fails halfway: like a machine stopping mid-job, should the UI show what
happened and retain progress, then let you choose Retry/Resume, rather than start
the job again automatically? Unavailable buttons would explain why they are blocked.

Response: orch has its own retry/resume/escalate protocol, but orch retry/resume should be treat as a separate nodes in the web ui.
If failed after three retry, I am expecting 4 nodes in the timeline.

B. Two editors change the same answer: like two people editing different copies of
a work order, should the second save show the conflict and ask you which version
to keep, rather than overwrite the newer saved answer? Earlier submitted answer
versions would remain available, except removed secrets.

Response: Will not be the case, but ask which version to honor.

C. You edit an approved plan: like changing a signed work order, should Save keep
your edits but mark the old approval invalid, requiring validation and orch approve
again before more execution? Viewing an old stage would show its historical result;
changes/actions would be made through the current stage.

Response: Yes, updated plan required another "orch approve" before valid. the deterministric integrator should stop to next step but ask for approval again, before more dispatch happens.


## Planner interpretation of Q018 version 2 — 20261115

Read after the operator's “check it.” notification; raw A/B/C responses remain
unchanged above. Exact edit timestamps are unavailable.

- A: Preserve orch's existing retry/resume/escalation authority. Timeline shows
  each actual attempt as a separate node, including initial plus three retries
  as four nodes where that retry budget applies. This does not expand any existing
  repair, failed-repair, infrastructure or escalation allowance. UI adds no retry
  policy of its own and must not imply every assignment can always run four times.
- B: If conflicting answer versions occur, ask which version to honor.
- C: Saving changed approved plan inputs invalidates approval; deterministic
  workflow must stop before further dispatch and request orch approve again.

## Q019 — five-round chat retention and failure presentation, pending

May “last five rounds” mean five completed user/assistant exchanges plus any current
unfinished exchange in the chat view, while all canonical Q&A and testing feedback
remain durable? If model discovery or native picking fails, may the UI show the
error and an explicit retry, without guessing a model or changing saved settings?
If a planner cannot gracefully exit, may it show still-running/interrupted state
and offer the existing orch interruption/resume controls without force-killing it?

Response: in other word, retain the last 5 input from user + only resposne from agent, without tool summaries, shell execution response, reasoning, or etc.
Only those immediate follow up toward user prompts.

## Q020 — timeline and stage actions, pending

May the timeline show actual stage visits and attempt nodes, with future stages
shown only as labelled placeholders; green completed, orange active and red awaiting
human action, plus text labels for failures/interruption? Next would invoke exactly
one normal orch next action; auto-refresh defaults to one second and never advances
the workflow. Historical views stay pinned; actions use current state. Does this
cover your intended stage interaction?

Response: Yes. Future nodes can be in grey indicator. Failure/Interruption should be nodes in the timeline, let's give those orange indicator, and the current running node should have blue indicator.
Auto-refresh: yes, that only refresh the orch watch, nothing to do with workflow. 
Historical views stay pinned. Do not auto join into latest update/working node.

## Q021 — scope, delivery order and acceptance, pending

Proposed delivery order for the complete round-three scope:
1. Durable contracts, Q&A/feedback records, plan templates/package validation and
   explicit retained-work interfaces.
2. Lifecycle/accounting fixes and audit, integration verification/archive/cleanup,
   and agent chat/resume/model-discovery support using those contracts.
3. Local Fedora UI using the shared workflow authority, plus CLI timestamp/reviewer
   status fixes, native picker, settings and acceptance coverage.
4. Integrated stub-agent checks and independent code/docs review, then operator CLI
   manual-stage testing and UI acceptance; operator integrates into the original
   branch, and orch verifies, archives and explicitly cleans up before Finished.

Acceptance includes every backlog item and Q&A decision, deterministic crash/replay
and accounting tests, both answer paths/corrections, native Fedora UI evidence and
honest separate reporting for native Windows CLI verification. No live/paid calls
in automated tests, automatic merge/push or implementation dispatch in planning.
Is this scope/order/acceptance direction right, or what should change before I draft
the concrete four-worker package and exact interfaces for your review?
Response: any more gaps remain open?



## Planner interpretation of Q019–Q021 — 20261115

Raw responses above were read after “check it again, please.” Exact edit times
are unavailable. Q019 resolves retained chat content as the last five user inputs
and their direct assistant replies only, excluding tool/shell/reasoning output.
Required Q&A and feedback records remain independently durable. The failure-policy
parts of Q019 were not answered and remain open, not implicitly accepted.
Q020 confirms future grey, completed green, awaiting-human red; changes current
running to blue and failure/interruption to orange, with separate attempt/event
nodes. Refresh updates watch only; history remains pinned. This supersedes the
original active-orange proposal. Q021 asks whether gaps remain; scope/order is NOT
approved by that question. Technical inspection confirms session-ID capture and a
Codex interactive argv builder, but no established browser conversation/resume or
model-catalog interface in the current agent layer. These must be designed and
verified, not assumed available from session-ID capture alone.

## Q022 — unavailable capabilities and failed actions, pending

If model discovery, the native picker, or graceful planner exit fails, may the UI
show the specific failure and let you retry through orch's applicable controls,
without silently choosing another model, pretending exit succeeded, or starting
a duplicate agent? If a configured adapter/version cannot support browser chat or
resume, should planning be blocked with an actionable compatibility message until
supported tooling is available, while existing CLI operation remains usable?

Response: Yes, voice the failure with browser pop up. Do not make any changes. In that case, planning should be block, however, the UI should also utilize the CLI to operate with Orch in all cases, from my understanding.

## Q023 — archive destination and cleanup authority, pending

Where should final archives live by default: a sibling directory outside the
project (for example <project-name>_archives), or a configurable platform-data
archive directory? May orch preview the exact owned branches/worktrees to remove
and require one explicit cleanup action after verified archival, with resumable
continuation under that same recorded authorization? Dirty/unfinished resources,
changed verification inputs or archive failures would stop deletion and retain work.

Response: Archive target should be a configurable item via Setting page, offer a file picker. Currently, it is /home/zwj808/PycharmProjects/orc2610_archives.; Yes, the exact owned branches/worktrees.; Yes, only delete after verification passed. If verification failed, escalate for human review

## Q024 — multiple developments for one project, pending

Should one project be allowed multiple simultaneous requirements/development tabs?
If yes, may each run have its own In Progress/Finished entry labelled with project
and requirement, so a project can appear in both groups through different runs?
Or is this round limited to one active requirement per project, with completed
requirements kept as history under that project? Your earlier “each project should
be in one status” needs this distinction before defining navigation and run storage.

Response: Yes, that's allowed, and treat those as different developments, each have its own worktrees/branches/tracking local branches/process/progress/accoutings.

## Planner interpretation of Q022–Q024 — 20261115

Read after the operator's Q022–Q024 completion notice; raw responses unchanged.
Q022: Report capability/action failure in a browser popup; do not silently mutate
configuration or select fallbacks. Block dependent planning on unsupported required
capability. UI operations must use orch CLI authority in all cases; add structured
CLI commands/output where needed instead of a separate browser lifecycle engine.
The long-lived orch service/agent ownership must remain independent of the UI
process even when the UI is a CLI client. Safe retries still follow orch protocol.
Q023: Archive destination is configurable in Settings via native picker. Current
operator destination: /home/zwj808/PycharmProjects/orc2610_archives (the sentence's
trailing punctuation is not interpreted as part of the directory). Preview exact
owned resources; delete only after successful verification and archive integrity
checks with explicit authority. Failed verification escalates to human review.
Q024: Multiple requirements per project are separate developments, each with its
own worktrees, branches, tracking refs, processes, progress and accounting. This
resolves global status-group membership per development rather than per repository;
completed and active developments from one project can appear in different groups.

## Q025 — audit investigation and human decision, pending

For a discrepant or inconclusive accounting audit, should orch automatically run
one bounded evidence-only investigator when configured, then stop at a clearly
flagged human-test gate for your decision? Or should investigator dispatch itself
require your explicit action? Either way it cannot edit counters/state, reset
allowances or waive mandatory checks/escalation. Should your decision be recorded
as accept integrity risk / request further investigation / reopen in-scope work,
with rationale and evidence binding, while preserving the original audit finding?

Response: Yes. Orch can dispatch investigaor, investigator should provide analsys and review for human-test gate.
Correct, investigator will not make any changes other than its own analysis or reivew documentation.
User decision should be recorded within the context of investigator analysis/review/finding, these should be commited to project deliveries/outputs.

## Q026 — rewritten integration and verification failure, pending

Proposed proof: ordinary merges use accepted-candidate ancestry; squash/cherry-pick
requires exact delivered file contents, deletion state and executable/symlink modes
on all approved delivery paths, compared to the frozen accepted candidate. Unrelated
target-branch changes outside those paths are allowed. A later edit to a delivered
file means equivalence is not proven, even if it looks harmless: retain resources,
escalate and require explicit resolution with renewed deterministic verification,
not a human assertion that bypasses proof. Is this strict policy acceptable, or
must integration allow additional changes within delivered files this round?

Response: if the late edit toward a delivered file(not the plan) during the orch run, changes are subject to be reviewed against the requirement.
If the later edit happens outside of orch workflow(finished), the change is not in orch scope to review, etc.

## Q027 — filesystem scope and simultaneous development actions, pending

May selecting a project root grant access to that project's files only, selecting
a requirement grant access to that file, and selecting an archive folder grant
archive writes there, rather than exposing the whole host filesystem to browser
requests? Native picker can navigate desktop locations, but subsequent UI reads/
edits remain limited to explicitly selected resources and owned run/plan paths.
For developments sharing one project, may orch serialize actual integration/cleanup
operations on shared git resources, report “waiting for project operation” and
otherwise allow independent work? This prevents one development deleting another's
resources without restricting separate worker activity.

Response: it depends on how many access the Orch session is getting from operating system. Nothing more, nor nothing less.


## Planner interpretation of Q025–Q027 — 20261115

Raw responses read after the operator's “responsed provided” notification; original
text remains unchanged. Exact edit times are unavailable.

- Q025: orch may dispatch the bounded investigator automatically. It produces only
  its own analysis/review documentation for human-test consideration. Record human
  decisions in context with findings. Those product analysis/finding/decision
  documents must be delivered with the project, separate from excluded runtime
  handovers/state/journal. Investigator cannot mutate implementation/counters or
  waive checks. Integrating new product evidence must not silently change an
  already-reviewed/accepted candidate; include before candidate freeze or perform
  applicable review/acceptance again.
- Q026: late delivered-file edits during an active orch workflow require review
  against the requirement; edits after workflow completion are outside orch review
  scope. Definition of “finished” at the pre-cleanup integration boundary needs
  Q028 because prior Q015 requires cleanup before Finished.
- Q027: filesystem access follows the orch session's actual OS permissions, with
  neither additional privilege nor the proposed user-selected-root allowlist.
  Use the same OS identity and existing sandbox constraints; do not elevate or
  silently narrow authority. This does not authorize arbitrary workflow mutation,
  unowned resource deletion or bypass of plan/approval/ownership checks. Exact
  concurrent shared-git operation policy was not answered; see Q029.

## Q028 — late edits before final closure, pending

You previously defined Finished as after archival and cleanup. May we therefore
treat acceptance through integration verification/cleanup as still inside the orch
workflow? Example: you accept candidate A, then change a delivered file while merging
into the original branch. Orch would retain resources and request requirement
review of that change; if accepted, freeze a new candidate and reverify before
cleanup. After final Finished, later edits would be outside this run's review.
Is that your intended boundary, or should delivery acceptance already end review
responsibility even though final closure is pending?

Response: This is not requirement review, but to provide feedback for the human testing.
Within the feedback, there could be bugs/enhancements found/noticed. So need to engage the planner-style review.
For those identifed as bugs, go ahead and dispatch agents, for those enahacnement, review to make sure no gaps arise.
Yes, delivery acceptance already end review responsibility even though final closure is pending.

## Q029 — coordination between developments sharing a repository, pending

Separate worktrees allow independent development. However, git branch/ref deletion
and integration touch shared repository resources. May orch briefly serialize
those shared operations per repository, show which development it is waiting for,
and recheck ownership and verification after acquiring the lock? Worker/reviewer
activity in separate worktrees would continue independently. This changes no OS
access permissions and prevents two runs racing over shared git resources.

Response: worker worktrees should not be cleaned up before final removal. 

## Q029 — revised wording, version 2, pending

Imagine two developments, A and B, for the same project. Their agents work in
separate worktrees, but both worktrees belong to the same Git repository.

If A and B both need to change shared Git records at the same time, may orch let
one finish that operation before the other starts? The waiting UI would say, for
example, “Waiting for development A to finish its repository operation.” Once it
can proceed, B would check again that its target branch and owned resources have
not changed. Their independent coding and reviews would keep running.

This is like two people working at separate desks but taking turns at one shared
filing cabinet. It does not mean orch automatically merges either development.

Should orch coordinate those shared Git operations this way?

Response: Yes, first come first served.


## Q029 version 2 — response provenance and interpretation

Raw response “Yes.” was received through chat after the rephrased question.
Serialize shared Git mutations per repository; independent coding/reviews continue.
Show the waiting development and recheck target/ownership/verification after the
operation lock is acquired. This grants no automatic merge authority.


## Q028 — chat response, version 1

Raw user response:

delivery acceptance already end review responsibility even though final closure is pending. so no more review or renewed verification.

Planner interpretation: Delivery acceptance ends this run's requirement/code/docs
review responsibility. Do not reopen review automatically for later external edits.
The phrase “no ... renewed verification” needs reconciliation with the original
mandatory post-integration proof before cleanup; Q030 distinguishes these actions.
Do not silently drop the cleanup verification requirement or infer another review.

## Q030 — final integration check versus another review cycle, pending

After acceptance, no more agent review or renewed acceptance is required. Should
orch still perform the final deterministic integration check before archival and
cleanup, as originally requested? This check only establishes whether accepted
changes reached the original target branch; it does not review later edits.

If it cannot prove integration (for example, later edits changed delivered files),
should orch retain resources and escalate for human resolution, without launching
another review? Or does “no renewed verification” mean you want to remove this final
integration check as well, changing the earlier verify-before-delete requirement?

Response: OK, orch should still perform an impact analysis(what is achieving or not achieving), subject to user decision to revert or accept as-is.

## Q030 — follow-up clarification and interpretation

Raw user clarification from chat:

That analysis should be more like code review

Q030 raw file response remains above. Operator requests a final impact analysis
in the form of code review: assess what the integrated result achieves or misses,
and present findings for an explicit revert or accept-as-is decision. This is a
specific exception/clarification to Q028's no further review statement; it is not
an automatic worker repair or renewed full delivery cycle. Scope, dispatch budgets,
review evidence and cleanup authority must be explicit in the final plan.

## Q029 — later file correction observed

The operator amended the version-2 file response to:

Yes, first come first served.

This supplements the earlier chat response “Yes.”; both are retained. Shared
repository operations use first-come-first-served ordering, with durable ordering
and interruption recovery rather than starvation-prone polling.

## Q031 — effect of accepting final review findings on cleanup, pending

Example: accepted delivery adds a validation check. During integration that check
is removed. Final impact review reports that the requirement is no longer met,
and you choose accept as-is. Should that explicit decision authorize archival and
cleanup despite the mismatch, recording the deviation and preserving the original
accepted candidate in the archive? Or must cleanup still wait until deterministic
integration proof passes, with accept-as-is closing the review findings only?

The first option changes the original rule that a human assertion cannot replace
integration proof; the second keeps that rule. Neither option automatically edits,
reverts, merges or dispatches repair work. Please choose the intended authority.

Resposne: Yes, accepted as-is means final acceptance, and a override of integration proof.

## Q031 — interpretation and package continuation, 20261115

Raw response above confirms accept-as-is is final acceptance and explicitly
overrides integration proof. This supersedes the original no-human-override proof
rule. Keep failed proof distinct from final human authorization, bound to exact
accepted/target snapshots and final impact review. Archive integrity, ownership,
dirty/unfinished-work protections and explicit deletion authority remain mandatory.

## Q032 — concrete draft package confirmation, pending

The draft plan.md, manifest.md, workers/w01–w04.md and independent reviewer
instructions now exist. Please review this concrete scope/order before readiness:
contracts/records first; Git/archive and UI/agent support next in parallel;
workflow/CLI integration last; full checks and same-candidate independent reviews;
manual CLI/UI testing, acceptance, operator integration, impact review/final decision,
verified archive and explicit cleanup. All backlog items and Q&A decisions are
mapped to acceptance criteria. No execution approval is implied by confirming this.

A. Does this scope, four-worker ownership/dependency order and acceptance direction
match your intent? Any scope/acceptance changes before the package is finalized?

B. Proposed final impact review: one normal tracked code-review attempt per frozen
accepted/target evidence set, existing infrastructure retry limits and worker
45-minute timeout/runtime budgets, evidence-only output, no automatic repair.
Target changes invalidate the bound final decision; present a fresh comparison/
impact assessment for the new target before cleanup. Is that acceptable?

C. Final impact findings/user decisions occur after delivery acceptance. May orch
export these as named product closure documents beside the requirement for your
later integration, while also preserving them in the external verified archive?
It would not silently edit the already-accepted commit or write/commit main.

D. Busy-planner interaction remains parked as requested: saved input is retained,
not falsely marked consumed; show not-ready and allow reread/resume when available.
No simultaneous-turn capability is promised. Is that an acceptable bounded behavior?

Response:
```text
A. Yes, the scope, four-worker ownership/dependency order, and acceptance direction match my intent. Ensure all UI behaviors and Q&A decisions map to explicit acceptance criteria.

B. Accepted. Final impact review is evidence-only, with no automatic repair. Target changes invalidate the bound decision and require fresh assessment. Deterministic integration verification remains mandatory before cleanup.

C. Keep findings and user decisions in the external run/archive by default. Export into the project only when I explicitly designate them as product documentation. No automatic writes or commits to main.

D. Accepted. Retain busy-planner input and clearly distinguish saved, submitted, and consumed responses. Support explicit reread/resume without promising simultaneous turns.

Execution-mode change: Supersede my earlier manual-advancement requirement. Set run_mode: auto for a supervised automatic run, updating the requirement and discussion consistently. Verify automatic stopping behavior using the current runner; do not assume planned round-three fixes already exist. Preserve explicit execution approval, human acceptance, escalation, operator integration, and cleanup gates.

Record these answers verbatim in the Q&A Markdown. Finalize and validate the package for review. These responses do not authorize execution.```


## Worker-count discussion — 20261115, chat provenance

Raw user question:

Whether four workers sufficient? What is your suggestion on amoutn of parallel workers?

Planner proposal (interpretation, not user text): six focused assignments—contracts,
Git/archive, agent protocols, workflow integrity, CLI/presentation and browser UI—
with at most four running concurrently. Current runner limits total assignments
as well as concurrency; compatibility or supported staging must be resolved.

Raw user decision:

OK, let's go with 6 worker approach and let them run in parallel.

Decision: replace the overloaded four-worker split with six focused assignments.
After W01 foundations, W02/W03/W04/W06 run concurrently up to the existing four
process limit; W05 performs final CLI/end-to-end integration. This is authorization
to revise planning, not execution approval or permission to spawn agents now.
Current code rejects six Manifest workers; coordinator-provided compatible runner
support is a blocking prerequisite, not assumed to be implemented by this plan.

Q032A's four-worker proposal is superseded. Revised six scopes/order/criteria are
in plan.md and manifest.md; remaining Q032B–D are not answered by this count decision.


## Worker-count correction — chat response, 20261115

Raw user instruction:

Let's revert back to 4 worker assignment then.

Planner interpretation: This supersedes the six-worker selection. Restore W01
contracts/records, W02 Git/archive, W03 agents plus UI, W04 workflow plus CLI.
W01 first, then W02/W03 in parallel, W04 integration last; no six-assignment runner
change is required or included. Preserve six-worker draft as historical evidence
only. All scope/Q&A decisions remain effective. Q032B–D remain unanswered.


## Q032 receipt and final interpretation — 20261116

The operator directed the planner to read Q032. The original A–D and execution-mode
response above is preserved verbatim, including multiline wording. No raw response
was replaced by this interpretation.

- A confirms four workers, their dependency order and acceptance direction. Plan
  now maps every UI/Q&A decision explicitly to AC01–AC14 and interfaces I1–I9.
- B confirms one evidence-only final impact review per frozen evidence set, no
  automatic repair; changed target invalidates decision and requires fresh
  assessment. Deterministic integration verification must actually run before
  cleanup. Q031's explicit accept-as-is override applies only to its recorded
  failed result, never permits skipping the check or fabricating a proof pass.
- C supersedes earlier automatic product-export interpretations for findings and
  user decisions: external run/archive by default; product export only on explicit
  operator designation. Previously explicitly designated Q&A/testing-feedback
  product records remain in scope. No automatic target writes/commits.
- D distinguishes saved, submitted/notified and consumed, retains input while busy
  and supports explicit reread/resume; simultaneous turns remain unpromised.
- Supervised auto supersedes manual-only operation. Updated this package's
  requirement, feature settings, plan and assignments consistently. Explicit
  execution approval/start, human acceptance, escalation, operator integration and
  cleanup gates remain. Q&A authorizes planning finalization only, not execution.

Current-source isolated stub verification: eight temporary tests passed, covering
approval, stale approved inputs, human gate, bounded infrastructure escalation,
CLI next at human test, cleanup refusal before acceptance and plan-exclusion
promotion behavior. Current runner lacks planned final closure checks; its old
clean command must not be used as a substitute. A local Git exclusion of .plans
is an operator execution preflight, tested only in temporary repositories; current
repository Git metadata and source were not changed. Final repository/check
results and canonical raw snapshot are recorded in discussion.md.


## R1 — operator handoff review, raw instruction — 20261116

Current full plan validation passes with four workers; that check doesn’t catch these handoff problems.

1. Documentation-review inputs still conflict with the current runner.
   The plan includes unfenced function signatures starting at line 153 (/home/zwj808/.local/state/orch/runs/orch-round-3-ca9148ee/worktrees/feature/.plans/orch-round-3/plan.md:153), while the reviewer is instructed not to read technical interfaces. The current runner copies the plan and strips only fenced blocks. It also copies declared Markdown documentation, potentially including raw product Q&A.
   Correction: fence technical signatures and define a preflight proving that this run’s actual reviewer inputs are code-free. Don’t assume W04’s future filtering changes will affect the already-running launcher.
2. Packaging has a dependency flowing backward.
   Line 100 (/home/zwj808/.local/state/orch/runs/orch-round-3-ca9148ee/worktrees/feature/.plans/orch-round-3/plan.md:100) says W01 coordinates packaging requested by W03, but W03 starts only after W01 finishes. The UI/browser/native-picker stack remains unspecified. Under auto execution, this could force an avoidable amendment or redispatch.
   Correction: settle required dependencies before W01 dispatch, or explicitly design a supported packaging follow-up.
3. The “fixed” UI/CLI protocol isn’t sufficiently fixed.
   I9 (/home/zwj808/.local/state/orch/runs/orch-round-3-ca9148ee/worktrees/feature/.plans/orch-round-3/plan.md:322) lists command families and a general envelope, but leaves command arguments, result payloads, stream behavior, and revision/idempotency transport unspecified. W03 must implement against a fake gateway before W04 builds the real one.
   Correction: define shared request/result/event contracts and fixtures before W03 implementation, so both workers implement the same interface.

The plan otherwise handles several important points well:

- Auto mode retains explicit human gates and acknowledges the old runner’s limitations.
- Worker ownership is disjoint, with actual parallelism correctly described as two.
- Retained documentation and repair accounting receive explicit fixes.
- Integration-proof override reflects your recorded Q031 decision; it preserves failed evidence and doesn’t waive dirty-work or archive safeguards.
- Archival and cleanup require explicit, bound authority.

## R1 — scope clarification, raw chat

Do you doing worker's job?

## R1 — continuation instruction, raw chat

OK, continue

## R1 — planner interpretation, separate from raw instructions

Correct planning handoffs only; no product UI/gateway/fixture/guard implementation.
D1 freezes the original-launcher docs projection, declares only code-free guides
for current docs inputs, and assigns coordinator an actual per-attempt fail-closed
input/profile/hash receipt preflight. The guard is a prerequisite, not a claim
that current runner already implements it. P1 freezes stdlib HTTP/plain JS, external
Zenity/Chrome and promotion of already locked markdown-it-py to direct dependency;
no later backward W03 packaging request. I9.1–I9.5 fix command grammar, typed request/
response/event payloads, revisions/idempotency and W01 shared schema/golden/fake
milestone; W03 consumes it and W04 real implementation must pass the same cases.

Planning reproduced the existing docs builder in temporary data only, confirmed
technical annex omission plus raw-Q&A leakage on deliberately bad declaration.
This is read-only/derivative verification, not implementing a worker deliverable.
No actual future review inputs or wrapper installation were certified. Preserve
explicit approval/start and all human gates; no execution authorized by this review.


## R1 verification and execution boundary — 20261116

Planning-only structural/package checks pass for corrected four-worker ownership,
AC01–AC16, the single fenced implementation annex, frozen P1 packaging and I9
contracts/fixture milestone. Read-only original-builder projection checks pass;
raw-Q&A negative probe confirms the old launcher limitation. Repository baseline
was rerun: 591 passed, 7 skipped in 27.75s; lint passed.

The external pre-exec wrapper is NOT implemented/installed/tested here, and actual
future reviewer texts cannot be certified now. D1 assigns coordinator bootstrap
provision/stub proof before auto start and exact-input receipts per real attempt.
Planning readiness is for review of the specified package; execution remains
blocked until that prerequisite and the previously documented Git exclusion are
met, and the operator explicitly approves/starts. No product implementation or
worker dispatch was performed.


## R2 — D1 correction, raw operator instruction — 20261116

P1 and I9 resolve the packaging and gateway findings. Reconsider D1: do not introduce an unimplemented external wrapper and per-attempt human attestation as an implicit coordinator assignment. Use the existing documentation-only boundary with explicit code-free handover/guide requirements and the tested projection. If an additional runtime guard is essential, explain the remaining concrete failure and propose a bounded, owned prerequisite for my approval. State clearly whether documentation review will require manual intervention during auto mode.

## R2 — planner interpretation and decision

Keep P1/I9. Replace D1 wrapper/attestation proposal with the existing documentation-
only isolation, explicit code-free handovers/instructions/guides, selected guide
inputs and fenced technical annex, verified using the existing builder projection.
No additional runtime guard is essential to this agreed boundary; none is assigned,
implemented or made an execution prerequisite. Earlier R1 wrapper/receipt proposals
are withdrawn, not implicit coordinator work.

Documentation review requires NO routine manual intervention in auto mode, including
verdict retry. Existing explicit approval/acceptance gates and ordinary escalation
remain; an actual input-boundary failure may require operator attention through
that existing path. A later guard proposal needs a concrete demonstrated failure,
bounded scope, named owner and explicit approval. Tests do not universally certify
future prose, nor does future W04 filtering change the current launcher.

## Q033 — planner elapsed-time conflict — session planner-3-2, 20261116

Question: The earlier requirement explicitly excludes an elapsed timer for planner
nodes, while the new feedback asks for elapsed time on nodes. Should planner nodes
keep start/end timestamps only?

Suggested choices: Keep planner timestamps only; show elapsed for other nodes.
Or show elapsed for planner nodes too, replacing the earlier exception.

Raw user response: Yes, only timestamps for planner node, but show elapsed for other nodes.

Interpretation: resolved. Planner nodes show start/end timestamps only, without
an elapsed counter. Other actual nodes show elapsed duration. All settled
Q001–Q032 decisions remain. Response was read from the operator-edited canonical
Q&A on 20261116 after the operator notified the planning session; precise submission
time is not recorded. Saving this response does not approve execution.

## Q034 — cycle-4 planner runtime clarification, 20261116

Session: planner-4-3. Question submitted through the planner text-question interface.
Exact response time unavailable; recorded during this continuation.

### Question (verbatim)

Q034 — The recorded runtime limit is 846.161 minutes from 2026-11-16 00:57:30 UTC, ending about 23:03:40 Singapore today. At inspection, about 16 minutes remained, insufficient for this repair sequence. Should the plan remain blocked pending a later runtime decision, or do you authorize a specific additional wall-clock allowance? Any extension will preserve the original start and all consumed allowances.

### Raw operator response (verbatim)

Yes, yes, give extra 72 hours in one go

### Planner interpretation

Add 4320 minutes to the existing approved wall-clock total, yielding 5166.161
minutes from the same original start, not 72 hours from a new start. Approximate
new deadline: 2026-11-19 15:03:40 UTC / 23:03:40 Singapore. Preserve elapsed time,
issue lineage, repair/review/reassignment/infrastructure history and other limits.
This answer grants the limit amendment only, not execution approval or dispatch.

## Q035 — existing-runner restart boundary, cycle-4 planner, 20261116

Session: planner-4-3. Exact response time unavailable. The text-question interface
returned the selected option as the raw operator response.

### Question (verbatim submitted text)

Q035 — The existing feature runner can skip currently retained W02, but its running process cannot load W04’s later repairs; its documentation projection can also omit W02’s unchanged guide. May the plan use a bounded restart boundary: execute only WORK with the existing feature runner, then start a fresh runner from the completed W04 worktree for CHECK/reviews/audit, returning to the feature runner after promotion? This preserves ownership and avoids patching main or assigning a hidden coordinator bootstrap.

### Raw operator response (verbatim)

Use the staged runner restart

### Planner interpretation

Use the existing feature runner only for WORK through ordinary next; stop at CHECK.
Start a fresh process from the completed and committed W04 checkout for
CHECK/reviews/audit using the same data directory, unchanged approved plan,
ownership and consumed allowances. Return to a fresh feature runner after
promotion for human retest. This is an explicit planned process boundary, not a
main patch, hidden coordinator bootstrap or execution approval. Do not continue
with the old in-memory engine.

## Q036 — status-panel overflow, planner-5-5, 20261117

Session: planner-5-5. Recorded during the round-five continuation; the exact
response time is unavailable.

### Question (verbatim)

For smaller screens or runs with more agents than fit in the status panel’s 25%-height cap, should it use compact rows with internal scrolling while keeping every agent accessible? I’ll require all rows to fit without scrolling at the tested desktop size.

### Raw operator response (verbatim)

Allow a taller panel for overflow

### Planner interpretation

Retain the quarter-height cap for the tested desktop roster when compact rows
fit. On smaller screens or larger rosters, let the expanded panel grow as needed,
bounded by the viewport, with accessible overflow for content that cannot
physically fit. Keep the timeline independently scrollable and the collapse
control reachable. This supersedes the unconditional quarter-height cap only for
overflow. No execution approval is implied.

## Cycle-five feedback intake — 20261117, no new answered question

The operator's cycle-five human-test feedback was supplied as observed failed
items and requested changes, not as an answer to a planner question. It is
preserved verbatim in the designated testing-feedback product record. No new
question was asked and no operator answer is invented here. Q034, Q035 and Q036
remain the latest effective answers; this section records provenance only and
grants no approval, repair dispatch or acceptance.

## R7 synchronization steering — 20261117, no new answered question

Session: planner session 7. This is an unsolicited operator correction recorded
during the round-seven continuation; no question identity or answer identity is
invented here.

### Raw operator response (verbatim)

> Save/Reload initially worked. After an external feedback-file edit, Save/Send returned stale_revision: feedback version is not the latest saved version. Reload did not clear the blockage. Investigate synchronization between file hash, context-local answer version, UI state and submission identity. Preserve the draft and history; add real gateway/browser regression coverage. Include the outstanding timeline-routing feedback. Do not dispatch implementation before renewed approval.

### Planner interpretation

Initial Save/Reload success is superseded for the external-edit recovery case; Send
remains unconfirmed. Renewed execution approval is mandatory. The cycle-six
human-test feedback is preserved verbatim in the designated testing-feedback
product record, including the external screenshot reference. Q034, Q035 and Q036
remain the latest effective answers; this section records provenance only and
grants no approval, repair dispatch or acceptance.

## R8 cycle-seven revision steering — 20261118, no new answered question

Session: planner session 8. This is unsolicited operator feedback and clarification
recorded during the round-eight continuation; no question identity or answer
identity is invented here. The raw report is preserved verbatim in the designated
testing-feedback product record and matches reopen-8.

### Raw operator response (verbatim)

> 1. The timeline chart detour hasn't been fix, nor the lines looks correct
> 2. Saved feedback via UI, after save success message, tried "Send to planner" , get error: "stale_revision: Stale revision 'run:orch-round-3-ca9148ee:12547'; current is run:orch-round-3-ca9148ee:12548. Reload feedback to refresh the hash and version; the saved version and draft are retained and nothing was approved or advanced."
> 3. After the send to planner error, cannot save feedback updated in UI with the similar  error: "stale_revision: Stale revision 'run:orch-round-3-ca9148ee:12547'; current is run:orch-round-3-ca9148ee:12548. Reload feedback to refresh the observed hash and latest saved version; the unsaved draft is retained and nothing was approved or advanced."

### Planner interpretation

The initial Save success is superseded for the first-Send and later-Save paths.
Run authority changed between the successful Save and the first Send, and Reload did
not restore it. This is distinct from the cycle-six external-file answer-version
defect. Timeline routing remains independently unaccepted. Q034, Q035 and Q036
remain the latest effective answers; this section records provenance only and grants
no approval, repair dispatch or acceptance.
