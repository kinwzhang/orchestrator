# Plan template — canonical output required sections

This is the canonical `plan.md` output template. Every level-two heading below is
required, and each section must contain substantive content. `orch validate package`
(and planner exit) enforce the same headings; a missing or empty section is an
actionable, file-specific error.

Technical interfaces belong under `## Interfaces`. Keep the scope, acceptance and
verification sections code-free so documentation review retains usable context even
when technical detail is projected away.

## Status and requirement-gap assessment

State whether requirement gaps were found in the reviewed material. Record the
basis for that assessment, unresolved blockers, and the distinct planning-readiness
and execution-approval states. Never infer approval from planning completeness.

## Scope and decisions

List the delivered scope, out-of-scope boundaries, and the decision register with
provenance. Later answers supersede earlier proposals explicitly.

## Repository assessment and retained work

Describe the current repository baseline, retained partial work, confirmed defects
and which reviewed evidence is read-only. Explain how retained work will be
continued instead of restarted.

## Delivery order and exact ownership

Name the workers, their responsibilities, dependencies, disjoint allowed paths and
the order in which their work can start. State the concurrency reality honestly.

## Interfaces

Define the exact public contracts, typed records and commands that workers share.
Use fenced technical detail as needed. Consumers must not invent a second protocol.

## Acceptance criteria

Give deterministic, evidence-backed acceptance criteria. Map operator requirements
and Q&A decisions to checks. Include negative and interruption paths.

## Verification and operator acceptance

Record the commands that will be run, the stub-only testing rule, human acceptance
gates, explicit approval/start, platform evidence limits and what is not claimed.

## Risks and continuation

List delivery risks, honest capability limits, and continuation instructions for a
fresh session that has only files. Explain when reassessment and renewed approval
are required.
