"""Generate the version-1 gateway golden cases from the shared contracts.

This script is repository tooling, not runtime code. It is deterministic: the
same contracts produce byte-identical JSON, so a reviewer can diff contract drift.
Run with ``uv run python tests/contracts/fixtures/gateway_v1/generate_cases.py``.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

from orch.contracts import (
    WATCH_SNAPSHOT_COLUMNS,
    GatewayEvent,
    GatewayRequest,
    GatewayResponse,
    GatewayStatus,
)

HERE = Path(__file__).resolve().parent
RUN_ID = "run-1"
REVISION = f"run:{RUN_ID}:7"
REVISION_AFTER = f"run:{RUN_ID}:8"
REGISTRY = "registry:3"
CONFIG = "config:" + "c" * 64
SHA = "a" * 64
COMMIT = "b" * 40
TARGET = "c" * 40


def uid(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"orch-gateway-v1:{name}"))


def ref(name: str = "doc.md") -> dict:
    return {"path": f"/tmp/orch-gateway/{name}", "sha256": SHA}


def ref_with_hash(name: str, sha256: str) -> dict:
    return {"path": f"/tmp/orch-gateway/{name}", "sha256": sha256}


def run() -> dict:
    return {
        "id": RUN_ID, "slug": "demo", "project_root": "/tmp/project",
        "requirement_path": "/tmp/project/feat_requirement/demo.md",
        "original_target_ref": "main", "baseline_commit": COMMIT,
        "phase": "RUNNING", "stage": "PREPARE", "revision": REVISION,
        "planning_ready": True, "execution_approved": True,
        "delivery_accepted": False, "finally_finished": False,
        "blocked_reason": None,
    }


def node(node_id: str = "node-1", *, parent_id: str | None = None,
         visit_id: str = "v1", attempt_id: str | None = "a1", stage: str = "PLAN",
         kind: str = "stage", state: str = "complete",
         started_at: str | None = "2026-11-16T00:00:00+00:00",
         completed_at: str | None = "2026-11-16T00:01:00+00:00",
         predecessor_ids: list[str] | None = None) -> dict:
    value = {"id": node_id, "parent_id": parent_id, "visit_id": visit_id,
             "attempt_id": attempt_id, "stage": stage, "kind": kind, "state": state,
             "started_at": started_at, "completed_at": completed_at,
             "output_refs": []}
    if predecessor_ids is not None:
        value["predecessor_ids"] = list(predecessor_ids)
    return value


def legacy_node(node_id: str = "node-1", *, stage: str = "PLAN",
                state: str = "complete") -> dict:
    """Legacy status node with no predecessor field at all (unknown history)."""
    value = node(node_id, stage=stage, state=state)
    value.pop("predecessor_ids", None)
    return value


def status() -> dict:
    return {
        "run": run(), "actions": [{"id": "next", "enabled": True, "reason": None}],
        "nodes": [node(predecessor_ids=[])], "current_node_id": "node-1",
        "issues_summary": {"open": 0, "blocked": 0, "integrity": None},
        "planner_sessions": [{"attempt_id": "a1",
                              "started_at": "2026-11-16T00:00:00+00:00",
                              "completed_at": "2026-11-16T00:01:00+00:00"}],
        "agent_activity": [{"logical_id": "planner", "attempt_id": "a1",
                            "status": "done",
                            "started_at": "2026-11-16T00:00:00+00:00",
                            "completed_at": "2026-11-16T00:01:00+00:00"}],
        "watch_text": "PREPARE",
    }


def status_with(nodes: list[dict], current_node_id: str | None) -> dict:
    value = status()
    value["nodes"] = nodes
    value["current_node_id"] = current_node_id
    return value


def fork_join_status() -> dict:
    """Two parallel attempts fork from one prerequisite and join at review."""
    return status_with([
        node("stage-plan", stage="PLAN", predecessor_ids=[]),
        node("attempt-review-a1", visit_id="attempt-review-a1", stage="REVIEW",
             kind="attempt", attempt_id="a1", parent_id="stage-plan",
             predecessor_ids=["stage-plan"]),
        node("attempt-review-a2", visit_id="attempt-review-a2", stage="REVIEW",
             kind="attempt", attempt_id="a2", parent_id="stage-plan",
             predecessor_ids=["stage-plan"]),
        node("stage-review-1", visit_id="visit-2", attempt_id=None, stage="REVIEW",
             parent_id=None,
             predecessor_ids=["attempt-review-a1", "attempt-review-a2"]),
        node("stage-prepare-1", visit_id="visit-3", attempt_id=None, stage="PREPARE",
             state="running", completed_at=None, predecessor_ids=["stage-review-1"]),
        node("placeholder-merge", visit_id="placeholder-merge", attempt_id=None,
             stage="MERGE", kind="placeholder", state="future", started_at=None,
             completed_at=None, predecessor_ids=[]),
    ], "stage-prepare-1")


def retry_status() -> dict:
    """A retry follows its own failed attempt; the reopened stage has a new visit."""
    return status_with([
        node("stage-plan", stage="PLAN", predecessor_ids=[]),
        node("attempt-code-a1", visit_id="attempt-code-a1", stage="CODE",
             kind="attempt", attempt_id="a1", parent_id="stage-plan",
             predecessor_ids=["stage-plan"]),
        node("attempt-code-a2", visit_id="attempt-code-a2", stage="CODE",
             kind="retry", attempt_id="a2", parent_id="stage-plan", state="failed",
             predecessor_ids=["attempt-code-a1"]),
        node("attempt-code-a3", visit_id="attempt-code-a3", stage="CODE",
             kind="retry", attempt_id="a3", parent_id="stage-plan",
             predecessor_ids=["attempt-code-a2"]),
        node("stage-review-2", visit_id="visit-2", attempt_id=None, stage="REVIEW",
             predecessor_ids=["attempt-code-a3"]),
    ], "stage-review-2")


def legacy_status() -> dict:
    """Legacy snapshot without the edge field: unknown history, never inferred."""
    return status_with([
        legacy_node("stage-plan", stage="PLAN"),
        legacy_node("stage-prepare", stage="PREPARE"),
    ], "stage-prepare")


def watch_row(logical_id: str, attempt_id: str | None, output: str, *,
              status_text: str = "done", checks: str = "ok") -> dict:
    """One literal watch row with the nine declared cells in order."""
    cells = [
        logical_id, status_text, attempt_id or "—", "codex", "provider/model",
        "12.5s", "2026-11-16 09:00:00 +08:00", checks, output,
    ]
    assert len(cells) == len(WATCH_SNAPSHOT_COLUMNS)
    return {"logical_id": logical_id, "attempt_id": attempt_id, "cells": cells}


def watch_status(rows: list[dict], watch_text: str) -> dict:
    value = status()
    value["watch_snapshot"] = {
        "columns": list(WATCH_SNAPSHOT_COLUMNS), "rows": rows}
    value["watch_text"] = watch_text
    return value


def watch_empty_status() -> dict:
    """A row whose complete output is empty (zero preview lines)."""
    return watch_status(
        [watch_row("planner", "a1", "")],
        "Agent   Status  Attempt  Output\nplanner done    a1       \n")


def watch_five_line_status() -> dict:
    """A row whose complete output is exactly five lines."""
    lines = [f"working line {number}" for number in range(1, 6)]
    return watch_status(
        [watch_row("w01", "a1", "\n".join(lines))],
        "Agent  Status  Attempt  Output\nw01    done    a1       "
        + "\n                              ".join(lines) + "\n")


def watch_over_five_line_status() -> dict:
    """A row with more than five output lines, retained complete on the wire."""
    lines = [f"trace line {number}" for number in range(1, 9)]
    return watch_status(
        [watch_row("w01", "a1", "\n".join(lines), checks="pass"),
         watch_row("planner", None, "", status_text="idle")],
        "Agent    Status  Attempt  Output\nw01      done    a1       "
        + "\n                                ".join(lines)
        + "\nplanner  idle    —\n")


def plan_status(approved_sha256: str | None) -> dict:
    """Status carrying the canonical plan reference with its approval identity."""
    value = status()
    value["plan_document"] = {"document": ref("plan.md"),
                              "approved_sha256": approved_sha256}
    return value


def plan_missing_status() -> dict:
    """Status whose canonical plan metadata is honestly unavailable."""
    value = status()
    value["plan_document"] = None
    return value


def handover_ref() -> dict:
    return ref("w01-10.md")


def historical_handover_ref() -> dict:
    return ref("round-1/handover/w01-3.md")


def handover_text() -> str:
    return "# Handover\n\nFinished worker output for this exact historical attempt.\n"


def historical_handover_text() -> str:
    return "# Handover\n\nEarlier attempt output, not the latest attempt document.\n"


def receipt(name: str = "receipt") -> dict:
    return {"id": uid(name), "state": "complete", "original_response": {"ok": True}}


def answer() -> dict:
    return {
        "question_id": "Q004", "answer_version": 2, "document": ref("qa.md"),
        "raw_response": "line one\n\nline two with ``` fence\n",
        "redacted": False, "saved_revision": REVISION,
        "delivery": {"id": uid("delivery"), "state": "saved", "conversation_id": None},
    }


def conversation() -> dict:
    return {"id": "conv-1", "attempt_id": "a1", "adapter": "opencode",
            "adapter_session_id": "session-1", "state": "ready", "resumed": True}


def feedback_context(candidate_sha: str = "e" * 40) -> dict:
    return {"node_id": "node-notify", "visit_id": "visit-notify-6",
            "candidate_sha": candidate_sha, "cycle": 6}


def feedback_answer(version: int = 1, *, state: str = "saved",
                    raw_response: str = "first line\n\nsecond line\n",
                    document: dict | None = None) -> dict:
    return {
        "question_id": "testing_feedback", "answer_version": version,
        "document": document or ref("testing-feedback.md"),
        "raw_response": raw_response,
        "redacted": False, "saved_revision": REVISION,
        "delivery": {"id": uid(f"feedback-delivery-{version}"), "state": state,
                     "conversation_id": ("conv-feedback" if state != "saved" else None)},
    }


def feedback_status(*, document: dict | None = None,
                    answer: dict | None = None,
                    latest_answer_version: int | None = 1,
                    include_latest: bool = True) -> dict:
    """Status carrying the current human-test feedback projection.

    ``include_latest=False`` produces a legacy projection written before the
    optional ``latest_answer_version`` field existed; consumers must treat the
    missing version as unknown rather than as version zero.
    """
    value = status()
    projection = {
        "context": feedback_context(),
        "document": document,
        "answer": answer,
    }
    if include_latest:
        projection["latest_answer_version"] = latest_answer_version
    value["testing_feedback"] = projection
    return value


def feedback_status_absent_answer() -> dict:
    return feedback_status(document=ref("testing-feedback.md"), answer=None,
                           latest_answer_version=None)


def feedback_status_external_change() -> dict:
    """The external file bytes changed while a durable version still exists."""
    return feedback_status(document=ref_with_hash("testing-feedback.md", "d" * 64),
                           answer=None, latest_answer_version=1)


def feedback_status_legacy() -> dict:
    """Legacy observation with a saved answer but no version metadata field."""
    return feedback_status(document=ref("testing-feedback.md"),
                           answer=feedback_answer(), include_latest=False)


def feedback_status_unavailable() -> dict:
    """Status explicitly reporting no current human-test feedback gate."""
    value = status()
    value["testing_feedback"] = None
    return value


def settings() -> dict:
    return {
        "scope": "feature", "target_project": None,
        "config_revision": CONFIG,
        "roles": [{"role": "planner", "adapter": "codex", "model": "provider/model",
                   "reasoning": "high", "model_source": "global",
                   "reasoning_source": "global"}],
        "archive_destination": "/tmp/archives",
        "approval_required": False,
    }


def verification() -> dict:
    return {"id": "ver-1", "acceptance_id": "acc-1", "candidate_commit": COMMIT,
            "target_ref": "main", "target_commit": TARGET, "proof": "ancestry",
            "reasons": [], "evidence": ref("integration.md")}


def make_request(name: str, operation: str, params: dict, *,
                 run_id: str | None = RUN_ID,
                 revision: str | None = None) -> dict:
    request = {
        "version": 1, "request_id": uid(name), "operation": operation,
        "run_id": run_id, "expected_revision": revision, "params": params,
    }
    GatewayRequest.model_validate(request)
    return request


def make_response(operation: str, request: dict, result: dict | None, *,
                  error: dict | None = None, run_id: str | None = None,
                  revision: str | None = None, replayed: bool = False) -> dict:
    response = {
        "version": 1, "request_id": request["request_id"], "operation": operation,
        "run_id": request["run_id"] if run_id is None else run_id,
        "revision": revision, "replayed": replayed, "result": result, "error": error,
    }
    model = GatewayResponse.model_validate(response)
    model.validate_result()
    return response


def error(category: str, code: str, message: str, retryable: bool = False) -> dict:
    return {"category": category, "code": code, "message": message,
            "retryable": retryable, "details": {}}


_UNSET = object()


def case(name: str, operation: str, params: dict, result: dict, *,
         run_id: str | None = RUN_ID, revision: str | None = None,
         response_revision: object = _UNSET) -> dict:
    request = make_request(name, operation, params, run_id=run_id, revision=revision)
    answered_revision = revision if response_revision is _UNSET else response_revision
    response = make_response(operation, request, result, revision=answered_revision)
    return {"request": request, "response": response, "exit_status": 0}


CASES: dict[str, dict] = {}


def add(case_id: str, value: dict) -> None:
    CASES[case_id] = value


add("operation_receipt_success", case(
    "operation_receipt", "operation.receipt",
    {"id": uid("lookup")}, {"receipt": receipt()}, run_id=None))
add("development_list_success", case(
    "development_list", "development.list", {},
    {"developments": [run()]}, run_id=None))
add("development_create_success", case(
    "development_create", "development.create",
    {"slug": "demo", "project_root": "/tmp/project",
     "requirement_path": "/tmp/project/feat_requirement/demo.md", "target_ref": None},
    {"run": run()}, run_id=None, revision=REGISTRY))
add("status_get_success", case(
    "status_get", "status.get", {}, status(), response_revision=REVISION))
add("status_get_fork_join", case(
    "status_get_fork_join", "status.get", {}, fork_join_status()))
add("status_get_retry", case(
    "status_get_retry", "status.get", {}, retry_status()))
add("status_get_legacy", case(
    "status_get_legacy", "status.get", {}, legacy_status()))
add("status_get_legacy_null_revision", case(
    "status_get_legacy_null_revision", "status.get", {}, legacy_status(),
    response_revision=None))
add("status_get_watch_empty", case(
    "status_get_watch_empty", "status.get", {}, watch_empty_status()))
add("status_get_watch_five_lines", case(
    "status_get_watch_five_lines", "status.get", {}, watch_five_line_status()))
add("status_get_watch_over_five_lines", case(
    "status_get_watch_over_five_lines", "status.get", {}, watch_over_five_line_status()))
add("status_get_plan_approved", case(
    "status_get_plan_approved", "status.get", {}, plan_status(SHA)))
add("status_get_plan_unapproved_draft", case(
    "status_get_plan_unapproved_draft", "status.get", {}, plan_status("d" * 64)))
add("status_get_plan_approval_unavailable", case(
    "status_get_plan_approval_unavailable", "status.get", {}, plan_status(None)))
add("status_get_plan_missing", case(
    "status_get_plan_missing", "status.get", {}, plan_missing_status()))
add("workflow_action_success", case(
    "workflow_action", "workflow.action", {"action": "next", "notes_document": None},
    {"status": status(), "receipt": receipt()}, revision=REVISION))
add("conversation_start_success", case(
    "conversation_start", "conversation.start",
    {"purpose": "planning", "adapter": "opencode", "resume_id": None},
    {"conversation": conversation()}, revision=REVISION,
    response_revision=REVISION_AFTER))
add("conversation_attach_success", case(
    "conversation_attach", "conversation.attach", {"conversation_id": "conv-1"},
    {"conversation": conversation()}))
add("conversation_history_success", case(
    "conversation_history", "conversation.history", {"conversation_id": "conv-1"},
    {"conversation": conversation(),
     "exchanges": [{"user_message_id": "m1", "user_text": "hello",
                    "assistant_text": "hi", "complete": True}],
     "transient_history_available": False}))
add("conversation_finish_planning_success", case(
    "conversation_finish", "conversation.finish_planning", {"conversation_id": "conv-1"},
    {"conversation": conversation(), "planning_ready": True,
     "execution_approved": False}, revision=REVISION))
add("conversation_exit_success", case(
    "conversation_exit", "conversation.exit", {"conversation_id": "conv-1"},
    {"conversation": conversation(), "receipt": receipt()}, revision=REVISION))
add("chat_send_success", case(
    "chat_send", "chat.send",
    {"conversation_id": "conv-1", "purpose": "answer", "question_id": "Q004",
     "text": "answer text", "prior_answer_version": 1},
    {"answer": answer()}, revision=REVISION))
add("answers_save_success", case(
    "answers_save", "answers.save",
    {"question_id": "Q004", "raw_response": "answer text",
     "prior_answer_version": 1, "expected_document_sha256": SHA},
    {"answer": answer()}, revision=REVISION))
add("answers_notify_success", case(
    "answers_notify", "answers.notify",
    {"question_id": "Q004", "answer_version": 2, "conversation_id": None},
    {"answer": answer(), "conversation": None}, revision=REVISION))
add("status_get_feedback_current", case(
    "status_get_feedback_current", "status.get", {},
    feedback_status(document=ref("testing-feedback.md"), answer=feedback_answer(),
                    latest_answer_version=1)))
add("status_get_feedback_absent_answer", case(
    "status_get_feedback_absent_answer", "status.get", {},
    feedback_status_absent_answer()))
add("status_get_feedback_unavailable", case(
    "status_get_feedback_unavailable", "status.get", {},
    feedback_status_unavailable()))
add("status_get_feedback_external_change", case(
    "status_get_feedback_external_change", "status.get", {},
    feedback_status_external_change()))
add("status_get_feedback_legacy", case(
    "status_get_feedback_legacy", "status.get", {},
    feedback_status_legacy()))
add("feedback_get_success", case(
    "feedback_get", "feedback.get", {"context": feedback_context()},
    {"context": feedback_context(), "document": ref("testing-feedback.md"),
     "text": "# Testing feedback\n\nfirst line\n\nsecond line\n",
     "answer": feedback_answer(), "latest_answer_version": 1},
    response_revision=REVISION))
add("feedback_get_empty", case(
    "feedback_get_empty", "feedback.get", {"context": feedback_context()},
    {"context": feedback_context(), "document": None, "text": "", "answer": None,
     "latest_answer_version": None}))
add("feedback_get_external_change", case(
    "feedback_get_external_change", "feedback.get", {"context": feedback_context()},
    {"context": feedback_context(),
     "document": ref_with_hash("testing-feedback.md", "d" * 64),
     "text": "# Testing feedback\n\nexternally edited line one\n\n"
             "externally edited line two\n",
     "answer": None, "latest_answer_version": 1}))
add("feedback_get_missing_file", case(
    "feedback_get_missing_file", "feedback.get", {"context": feedback_context()},
    {"context": feedback_context(), "document": None, "text": "", "answer": None,
     "latest_answer_version": 1}))
add("feedback_get_no_history", case(
    "feedback_get_no_history", "feedback.get", {"context": feedback_context()},
    {"context": feedback_context(), "document": ref("testing-feedback.md"),
     "text": "# Testing feedback\n\nno saved version yet\n",
     "answer": None, "latest_answer_version": None}))
legacy_get = {
    "context": feedback_context(), "document": ref("testing-feedback.md"),
    "text": "# Testing feedback\n\nfirst line\n\nsecond line\n",
    "answer": feedback_answer(),
}
add("feedback_get_legacy", case(
    "feedback_get_legacy", "feedback.get", {"context": feedback_context()},
    legacy_get))
add("feedback_save_first_version", case(
    "feedback_save_first", "feedback.save",
    {"context": feedback_context(), "text": "first line\n\nsecond line\n",
     "expected_document_sha256": "0" * 64, "prior_answer_version": None},
    {"context": feedback_context(), "answer": feedback_answer()}, revision=REVISION))
replay_request = make_request(
    "feedback_save_replay", "feedback.save",
    {"context": feedback_context(), "text": "first line\n\nsecond line\n",
     "expected_document_sha256": "0" * 64, "prior_answer_version": None},
    revision=REVISION)
add("feedback_save_replay", {
    "request": replay_request,
    "response": make_response(
        "feedback.save", replay_request,
        {"context": feedback_context(), "answer": feedback_answer()},
        revision=REVISION, replayed=True),
    "exit_status": 0,
})
add("feedback_save_correction", case(
    "feedback_save_correction", "feedback.save",
    {"context": feedback_context(), "text": "corrected wording\n",
     "expected_document_sha256": SHA, "prior_answer_version": 1},
    {"context": feedback_context(),
     "answer": feedback_answer(2, raw_response="corrected wording\n")},
    revision=REVISION))
add("feedback_save_after_external_change", case(
    "feedback_save_after_external_change", "feedback.save",
    {"context": feedback_context(),
     "text": "kept local draft after external edit\n",
     "expected_document_sha256": "d" * 64, "prior_answer_version": 1},
    {"context": feedback_context(),
     "answer": feedback_answer(2, raw_response="kept local draft after external edit\n")},
    revision=REVISION))
add("feedback_submit_success", case(
    "feedback_submit", "feedback.submit",
    {"context": feedback_context(), "answer_version": 2,
     "conversation_id": "conv-feedback"},
    {"context": feedback_context(),
     "answer": feedback_answer(2, state="submitted"),
     "conversation": {"id": "conv-feedback", "attempt_id": "feedback-6-visit-notify-6",
                      "adapter": "opencode", "adapter_session_id": "session-feedback",
                      "state": "ready", "resumed": False}}, revision=REVISION))
add("feedback_submit_conversation_unavailable", case(
    "feedback_submit_unavailable", "feedback.submit",
    {"context": feedback_context(), "answer_version": 1, "conversation_id": None},
    {"context": feedback_context(), "answer": feedback_answer(1), "conversation": None},
    revision=REVISION))
add("conversation_start_feedback_success", case(
    "conversation_start_feedback", "conversation.start",
    {"purpose": "testing_feedback", "adapter": "opencode", "resume_id": None,
     "feedback_context": feedback_context()},
    {"conversation": {"id": "conv-feedback",
                      "attempt_id": "feedback-6-visit-notify-6", "adapter": "opencode",
                      "adapter_session_id": "session-feedback", "state": "ready",
                      "resumed": False}}, revision=REVISION,
     response_revision=REVISION_AFTER))
feedback_stale_request = make_request(
    "feedback_stale_context", "feedback.get", {"context": feedback_context()})
add("feedback_stale_context", {
    "request": feedback_stale_request,
    "response": make_response(
        "feedback.get", feedback_stale_request, None,
        error=error("conflict", "stale_revision",
                    "feedback context does not match the current human-test gate",
                    retryable=True)),
    "exit_status": 3,
})
feedback_unavailable_request = make_request(
    "feedback_context_unavailable", "feedback.get",
    {"context": feedback_context()})
add("feedback_context_unavailable", {
    "request": feedback_unavailable_request,
    "response": make_response(
        "feedback.get", feedback_unavailable_request, None,
        error=error("validation", "invalid_request",
                    "no evidenced current human-test gate for this run")),
    "exit_status": 2,
})
feedback_stale_document_request = make_request(
    "feedback_stale_document", "feedback.save",
    {"context": feedback_context(), "text": "changed\n",
     "expected_document_sha256": SHA, "prior_answer_version": 1},
    revision=REVISION)
add("feedback_save_stale_document", {
    "request": feedback_stale_document_request,
    "response": make_response(
        "feedback.save", feedback_stale_document_request, None,
        error=error("conflict", "stale_document",
                    "feedback document changed since it was loaded", retryable=True)),
    "exit_status": 3,
})
feedback_busy_request = make_request(
    "feedback_busy", "feedback.submit",
    {"context": feedback_context(), "answer_version": 1,
     "conversation_id": "conv-feedback"}, revision=REVISION)
add("feedback_submit_input_busy", {
    "request": feedback_busy_request,
    "response": make_response(
        "feedback.submit", feedback_busy_request, None,
        error=error("conflict", "input_busy",
                    "conversation is busy; saved feedback is unchanged",
                    retryable=True)),
    "exit_status": 3,
})
add("models_catalog_success", case(
    "models_catalog", "models.catalog", {"adapter": "opencode"},
    {"adapter": "opencode", "available": True,
     "models": [{"id": "provider/model", "display_name": "Model",
                 "provider": "provider", "reasoning_choices": ["low", "high"],
                 "source": "adapter"}]}, run_id=None))
add("settings_get_success", case(
    "settings_get", "settings.get",
    {"scope": "feature", "target_project": None}, settings()))
add("settings_models_set_success", case(
    "settings_models_set", "settings.models.set",
    {"scope": "feature", "target_project": None, "role": "planner",
     "adapter": "codex", "model": "provider/model", "reasoning": "high"},
    settings(), revision=CONFIG))
add("settings_archive_set_success", case(
    "settings_archive_set", "settings.archive.set",
    {"scope": "feature", "target_project": None,
     "archive_destination": "/tmp/archives"}, settings(), revision=CONFIG))
add("files_pick_success", case(
    "files_pick", "files.pick",
    {"kind": "requirement_markdown", "initial_path": "/tmp/project"}, 
    {"cancelled": False, "path": "/tmp/project/req.md"}, run_id=None))
add("files_pick_cancelled", case(
    "files_pick_cancel", "files.pick",
    {"kind": "archive_directory", "initial_path": None},
    {"cancelled": True, "path": None}, run_id=None))
add("files_read_success", case(
    "files_read", "files.read",
    {"kind": "qa", "path": "/tmp/project/qa.md"},
    {"document": ref("qa.md"), "text": "# Q&A\n", "editable": True}))
add("files_save_success", case(
    "files_save", "files.save",
    {"kind": "qa", "path": "/tmp/project/qa.md", "text": "# Q&A\n",
     "expected_document_sha256": SHA},
    {"document": ref("qa.md"), "planning_ready": False,
     "approval_required": True, "answer_updates": [answer()]}, revision=REVISION))
add("files_read_plan_success", case(
    "files_read_plan", "files.read",
    {"kind": "plan", "path": "/tmp/project/.plans/demo/plan.md"},
    {"document": ref("plan.md"), "text": "# Plan\n", "editable": True}))
add("node_output_read_success", case(
    "node_output_read", "node.output.read",
    {"node_id": "node-1", "document": handover_ref()},
    {"document": handover_ref(), "text": handover_text(), "editable": False}))
add("node_output_read_historical_attempt", case(
    "node_output_read_historical", "node.output.read",
    {"node_id": "attempt-code-a1", "document": historical_handover_ref()},
    {"document": historical_handover_ref(), "text": historical_handover_text(),
     "editable": False}))
node_output_stale_request = make_request(
    "node_output_read_stale", "node.output.read",
    {"node_id": "node-1", "document": handover_ref()})
add("node_output_read_stale_document", {
    "request": node_output_stale_request,
    "response": make_response(
        "node.output.read", node_output_stale_request, None,
        error=error("conflict", "stale_document",
                    "recorded node output no longer matches its expected hash",
                    retryable=True)),
    "exit_status": 3,
})
node_output_unrecorded_request = make_request(
    "node_output_read_unrecorded", "node.output.read",
    {"node_id": "node-1", "document": handover_ref()})
add("node_output_read_unrecorded_reference", {
    "request": node_output_unrecorded_request,
    "response": make_response(
        "node.output.read", node_output_unrecorded_request, None,
        error=error("validation", "invalid_request",
                    "requested document is not a recorded output of this node")),
    "exit_status": 2,
})
node_output_missing_request = make_request(
    "node_output_read_missing", "node.output.read",
    {"node_id": "node-1", "document": handover_ref()})
add("node_output_read_missing_file", {
    "request": node_output_missing_request,
    "response": make_response(
        "node.output.read", node_output_missing_request, None,
        error=error("validation", "invalid_request",
                    "recorded node output file is missing")),
    "exit_status": 2,
})
add("audit_get_success", case(
    "audit_get", "audit.get", {},
    {"audit_id": "audit-1", "result": "clean", "report": ref("audit.md"),
     "investigation": None, "decision": None}))
add("audit_decide_success", case(
    "audit_decide", "audit.decide",
    {"audit_id": "audit-1", "action": "accept_integrity_risk",
     "reason": "reviewed", "operator": "operator"},
    {"decision": ref("decision.md"), "status": status()}, revision=REVISION))
add("integration_verify_success", case(
    "integration_verify", "integration.verify",
    {"acceptance_id": "acc-1", "target_ref": "main"}, verification(),
    revision=REVISION))
add("integration_review_success", case(
    "integration_review", "integration.review", {"verification_id": "ver-1"},
    {"review": {"id": "rev-1", "verification_id": "ver-1", "state": "complete",
                "report": ref("review.md"), "achieved": ["AC01"], "missing": [],
                "deviations": []}, "receipt": receipt()}, revision=REVISION))
add("integration_decide_success", case(
    "integration_decide", "integration.decide",
    {"verification_id": "ver-1", "review_id": "rev-1", "action": "accept_as_is",
     "overrides_integration_proof": True, "reason": "accepted", "operator": "operator"},
    {"decision": ref("final.md"), "target_commit": TARGET, "status": status()},
    revision=REVISION))
add("archive_create_success", case(
    "archive_create", "archive.create",
    {"acceptance_id": "acc-1", "final_decision_id": "final-1",
     "destination": "/tmp/archives"}, 
    {"id": "arc-1", "state": "verified", "path": "/tmp/archives/run-1",
     "inventory": ref("inventory.json"), "receipt": ref("receipt.json"),
     "retained_resources": []}, revision=REVISION))
add("cleanup_preview_success", case(
    "cleanup_preview", "cleanup.preview",
    {"verification_id": "ver-1", "final_decision_id": "final-1", "archive_id": "arc-1"},
    {"token": "preview-token", "verification_id": "ver-1",
     "final_decision_id": "final-1", "archive_id": "arc-1",
     "resources": [{"id": "wt-1", "kind": "worktree", "path": "/tmp/wt",
                    "ref": None, "head": COMMIT}],
     "blocked_reasons": [], "expires_on_change": True}))
add("cleanup_confirm_success", case(
    "cleanup_confirm", "cleanup.confirm",
    {"preview_token": "preview-token", "operator": "operator", "reason": "done"},
    {"status": status(), "removed_resources": ["wt-1"], "retained_resources": [],
     "receipt": ref("cleanup.md")}, revision=REVISION))

# Required error paths. Each request is otherwise valid.
ERROR_SPECS = [
    ("invalid_request", "validation", "invalid_request", False),
    ("unsupported_version", "validation", "unsupported_version", False),
    ("stale_revision", "conflict", "stale_revision", True),
    ("stale_document", "conflict", "stale_document", True),
    ("idempotency_conflict", "conflict", "idempotency_conflict", False),
    ("approval_required", "approval_required", "approval_required", True),
    ("capability_unavailable", "infrastructure", "capability_unavailable", True),
    ("input_busy", "conflict", "input_busy", True),
    ("preflight_required", "approval_required", "preflight_required", True),
    ("cursor_gap", "conflict", "cursor_gap", True),
    ("operation_interrupted", "interrupted", "operation_interrupted", True),
]
for index, (name, category, code, retryable) in enumerate(ERROR_SPECS):
    request = make_request(f"error_{name}", "status.get", {})
    response = make_response(
        "status.get", request, None,
        error=error(category, code, f"{code} message", retryable))
    add(f"error_{name}", {"request": request, "response": response,
                          "exit_status": {"validation": 2, "conflict": 3,
                                          "approval_required": 4, "infrastructure": 5,
                                          "check": 6, "interrupted": 7}[category]})

# Replay and conflict share one request identity to prove idempotency ordering.
replay_request = make_request("replay", "answers.save",
                              {"question_id": "Q004", "raw_response": "answer text",
                               "prior_answer_version": 1,
                               "expected_document_sha256": SHA}, revision=REVISION)
add("answers_save_replay", {
    "request": replay_request,
    "response": make_response("answers.save", replay_request, {"answer": answer()},
                              revision=REVISION, replayed=True),
    "exit_status": 0,
})
conflict_request = dict(replay_request)
conflict_request["params"] = dict(replay_request["params"], raw_response="different")
add("answers_save_idempotency_conflict", {
    "request": conflict_request,
    "response": make_response(
        "answers.save", conflict_request, None,
        error=error("conflict", "idempotency_conflict",
                    "request identity already used for different content")),
    "exit_status": 3,
})


def stream(request: dict, frames: list[dict]) -> dict:
    for frame in frames:
        GatewayEvent.model_validate(frame)
    return {"request": request, "frames": frames, "exit_status": 0}


def frame(name: str, kind: str, request: dict, payload: dict, *,
          cursor: str | None = None, revision: str | None = None) -> dict:
    return {"version": 1, "request_id": request["request_id"],
            "stream_id": uid(name), "kind": kind, "cursor": cursor,
            "revision": revision, "at": "2026-11-16T00:00:00+00:00",
            "payload": payload}


STREAMS: dict[str, dict] = {}


def add_stream(case_id: str, source: str, frames_builder) -> None:
    request = make_request(f"stream_{case_id}", "events.subscribe",
                           {"source": source,
                            "conversation_id": ("conv-1" if source == "conversation" else None),
                            "after": None}, revision=None)
    STREAMS[case_id] = stream(request, frames_builder(request))


def journal_frames(request: dict) -> list[dict]:
    return [
        frame("j_open", "open", request, {"source": "journal"}),
        frame("j_event_1", "event", request,
              {"type": "stage_started", "attempt_id": "a1",
               "data": {"node": node()}},
              cursor="journal:1", revision=REVISION),
        frame("j_event_2", "event", request,
              {"type": "answer_saved", "attempt_id": None,
               "data": {"question_id": "Q004", "answer_version": 2,
                        "delivery_id": uid("delivery")}},
              cursor="journal:2", revision=REVISION),
        frame("j_heartbeat", "heartbeat", request, {}),
        frame("j_end", "end", request, {"reason": "completed"}),
    ]


def conversation_frames(request: dict) -> list[dict]:
    return [
        frame("c_open", "open", request, {"source": "conversation"}),
        frame("c_event_1", "event", request,
              {"type": "assistant_text", "attempt_id": "a1",
               "data": {"message_id": "m1", "text": "hello", "final": True}},
              cursor="conversation:conv-1:1:1", revision=REVISION),
        frame("c_event_2", "event", request,
              {"type": "activity", "attempt_id": "a1",
               "data": {"summary": "tool completed"}},
              cursor="conversation:conv-1:1:2", revision=REVISION),
        frame("c_end", "end", request, {"reason": "subscription_closed"}),
    ]


def gap_frames(request: dict) -> list[dict]:
    return [
        frame("g_open", "open", request, {"source": "conversation"}),
        frame("g_gap", "gap", request,
              {"code": "cursor_gap", "reason": "expired cursor", "history_available": True}),
        frame("g_event", "event", request,
              {"type": "assistant_text", "attempt_id": "a1",
               "data": {"message_id": "m1", "text": "retained reply", "final": True}},
              cursor="conversation:conv-1:2:1", revision=REVISION),
        frame("g_end", "end", request, {"reason": "completed"}),
    ]


def error_frames(request: dict) -> list[dict]:
    return [
        frame("e_open", "open", request, {"source": "journal"}),
        frame("e_error", "error", request,
              error("interrupted", "operation_interrupted", "stream interrupted", True)),
        frame("e_end", "end", request, {"reason": "subscription_closed"}),
    ]


add_stream("journal_open_event_heartbeat_end", "journal", journal_frames)
add_stream("conversation_open_replay_end", "conversation", conversation_frames)
add_stream("conversation_gap_then_replay", "conversation", gap_frames)
add_stream("journal_error_then_end", "journal", error_frames)


def write(name: str, value: object) -> None:
    (HERE / name).write_text(
        json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8")


if __name__ == "__main__":
    write("cases.json", CASES)
    write("streams.json", STREAMS)
    write("request.schema.json", GatewayRequest.model_json_schema())
    write("response.schema.json", GatewayResponse.model_json_schema())
    write("event.schema.json", GatewayEvent.model_json_schema())
    write("graph.schema.json", GatewayStatus.model_json_schema())
    print(f"wrote {len(CASES)} cases and {len(STREAMS)} streams")
