"""Round-five authoritative plan/reference and gateway integration regressions.

The journeys use the real command-line gateway, an isolated state directory and
isolated plan folders. No model call, native dialog or live run state is used.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import sys
import threading
import uuid
from pathlib import Path

import pytest

from orch.cli import main
from orch.contracts import FeatureSpec, Manifest, RunState, WorkerSpec, write_markdown
from orch.reporting import gateway_nodes
from orch.store import StateStore, atomic_write
from orch.ui.server import UiServer


def _request(operation: str, params: dict | None = None, *, run_id=None,
             revision=None, request_id=None) -> dict:
    return {
        "version": 1,
        "request_id": request_id or str(uuid.uuid4()),
        "operation": operation,
        "run_id": run_id,
        "expected_revision": revision,
        "params": params or {},
    }


def _invoke(store: StateStore, request: dict, tmp_path: Path, capsys) -> tuple[int, dict]:
    path = tmp_path / "request.json"
    atomic_write(path, json.dumps(request))
    code = main(["--data-dir", str(store.data_dir), "gateway", "request", "--input",
                 str(path)])
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1, (captured.out, captured.err)
    return code, json.loads(lines[0])


def _make_development(tmp_path: Path, store: StateStore, slug: str) -> dict:
    repo = tmp_path / f"project-{slug}"
    repo.mkdir(exist_ok=True)
    plan = store.run_dir(f"{slug}-1") / "worktrees" / "feature" / ".plans" / slug
    plan.mkdir(parents=True, exist_ok=True)
    write_markdown(plan / "feature.md", FeatureSpec(
        slug=slug, target_project=repo, requirement=repo / "requirement.md",
        base_branch="main"))
    write_markdown(plan / "manifest.md", Manifest(
        slug=slug, branch=f"feature/{slug}",
        workers=[WorkerSpec(id="w1", title="w1", instruction="workers/w1.md",
                            allowed_paths=["src/**"])]))
    entry = {"slug": slug, "run_id": f"{slug}-1", "repo": str(repo),
             "plan": str(plan), "status": "ready"}
    atomic_write(store.data_dir / "features" / f"{slug}.json",
                 json.dumps(entry, indent=2))
    store.save(RunState(run_id=f"{slug}-1", slug=slug, phase="RUNNING",
                        stage="WORK", workspace={"repo": str(repo),
                                                 "base_sha": "0" * 40}))
    return entry


def _plan_text(slug: str) -> str:
    return f"# Plan {slug}\n\n## Interfaces\n\nCanonical content for {slug}.\n"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# R5-07: canonical plan reference, revision honesty and launch-cwd independence
# ---------------------------------------------------------------------------

def test_plan_read_resolves_registered_canonical_file_not_project_root(
        tmp_path, monkeypatch, capsys):
    store = StateStore(tmp_path / "state")
    first = _make_development(tmp_path, store, "alpha")
    second = _make_development(tmp_path, store, "beta")
    alpha_plan = Path(first["plan"]) / "plan.md"
    beta_plan = Path(second["plan"]) / "plan.md"
    atomic_write(alpha_plan, _plan_text("alpha"))
    atomic_write(beta_plan, _plan_text("beta"))
    # Decoys in the project roots and in the launch directory must never win.
    atomic_write(Path(first["repo"]) / "plan.md", "# Wrong project-root plan\n")
    atomic_write(Path(second["repo"]) / "plan.md", "# Wrong project-root plan\n")
    launch = tmp_path / "elsewhere"
    launch.mkdir()
    atomic_write(launch / "plan.md", "# Wrong launch-directory plan\n")
    monkeypatch.chdir(launch)

    for entry, expected in ((first, "alpha"), (second, "beta")):
        request = _request("files.read", {
            "kind": "plan",
            "path": str(Path(entry["repo"]) / "plan.md"),
        }, run_id=entry["run_id"])
        code, payload = _invoke(store, request, tmp_path, capsys)
        assert code == 0, payload
        result = payload["result"]
        assert result["document"]["path"] == str((Path(entry["plan"]) / "plan.md").resolve())
        assert result["document"]["sha256"] == _sha(Path(entry["plan"]) / "plan.md")
        assert expected in result["text"]
        assert "Wrong" not in result["text"]

    # The two developments never share a plan even with identical caller paths.
    alpha_read = _invoke(store, _request("files.read", {
        "kind": "plan", "path": str(Path(second["repo"]) / "plan.md")},
        run_id=first["run_id"]), tmp_path, capsys)[1]
    assert "alpha" in alpha_read["result"]["text"]
    assert "beta" not in alpha_read["result"]["text"]


def test_status_plan_reference_distinguishes_approved_revision_from_draft(
        tmp_path, capsys):
    store = StateStore(tmp_path / "state")
    entry = _make_development(tmp_path, store, "alpha")
    plan = Path(entry["plan"]) / "plan.md"
    atomic_write(plan, _plan_text("alpha"))
    approved = str(plan.resolve())
    digest = _sha(plan)
    state = store.load(entry["run_id"])
    state.approved_hashes = {approved: digest, "settings:model": "x"}
    store.save(state)

    code, payload = _invoke(store, _request(
        "status.get", run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 0, payload
    observation = payload["result"]["plan_document"]
    assert observation["document"] == {"path": approved, "sha256": digest}
    assert observation["approved_sha256"] == digest

    atomic_write(plan, _plan_text("alpha edited"))
    code, payload = _invoke(store, _request(
        "status.get", run_id=entry["run_id"]), tmp_path, capsys)
    observation = payload["result"]["plan_document"]
    assert observation["document"]["sha256"] == _sha(plan)
    # The recorded approval identity is retained; current content is a draft.
    assert observation["approved_sha256"] == digest
    assert observation["document"]["sha256"] != observation["approved_sha256"]


def test_status_plan_reference_is_absent_without_canonical_metadata(
        tmp_path, capsys):
    store = StateStore(tmp_path / "state")
    entry = _make_development(tmp_path, store, "alpha")
    atomic_write(Path(entry["repo"]) / "plan.md", "# Decoy project-root plan\n")

    code, payload = _invoke(store, _request(
        "status.get", run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 0, payload
    assert payload["result"]["plan_document"] is None


def test_plan_save_uses_observed_canonical_hash_and_refuses_stale_content(
        tmp_path, capsys):
    store = StateStore(tmp_path / "state")
    entry = _make_development(tmp_path, store, "alpha")
    plan = Path(entry["plan"]) / "plan.md"
    atomic_write(plan, _plan_text("alpha"))
    observed = _sha(plan)

    revision = f"run:{entry['run_id']}:{store.load(entry['run_id']).revision}"
    save = _request("files.save", {
        "kind": "plan",
        "path": str(Path(entry["repo"]) / "plan.md"),
        "text": _plan_text("alpha saved"),
        "expected_document_sha256": observed,
    }, run_id=entry["run_id"], revision=revision)
    code, payload = _invoke(store, save, tmp_path, capsys)
    assert code == 0, payload
    assert "alpha saved" in plan.read_text(encoding="utf-8")
    assert payload["result"]["document"]["path"] == str(plan.resolve())

    revision = f"run:{entry['run_id']}:{store.load(entry['run_id']).revision}"
    stale = _request("files.save", {
        "kind": "plan",
        "path": str(plan),
        "text": _plan_text("alpha overwritten"),
        "expected_document_sha256": observed,
    }, run_id=entry["run_id"], revision=revision)
    code, payload = _invoke(store, stale, tmp_path, capsys)
    assert code == 3, payload
    assert payload["error"]["code"] == "stale_document"
    assert "alpha saved" in plan.read_text(encoding="utf-8")


def test_plan_reference_refuses_a_symlink_escape(tmp_path, capsys):
    store = StateStore(tmp_path / "state")
    entry = _make_development(tmp_path, store, "alpha")
    outside = tmp_path / "outside-plan.md"
    atomic_write(outside, "# Outside\n")
    (Path(entry["plan"]) / "plan.md").symlink_to(outside)

    code, payload = _invoke(store, _request("files.read", {
        "kind": "plan", "path": str(Path(entry["plan"]) / "plan.md")},
        run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"


# ---------------------------------------------------------------------------
# R5-04: recorded node output authorization, hash and race cases
# ---------------------------------------------------------------------------

def _output_state(tmp_path: Path, store: StateStore) -> dict:
    entry = _make_development(tmp_path, store, "alpha")
    run_dir = store.run_dir(entry["run_id"])
    output = run_dir / "round-1" / "handover" / "w1.md"
    atomic_write(output, "# Old handover\n\nHistorical attempt content.\n")
    state = store.load(entry["run_id"])
    state.workers = {"w1": {"status": "done", "attempt": 1,
                            "attempt_id": "w1-1-1", "output": str(output)}}
    store.save(state)
    store.event(entry["run_id"], "transition", phase="RUNNING", stage="WORK", cycle=1)
    store.event(entry["run_id"], "dispatch_intent", agent="w1", attempt="w1-1-1",
                role="worker", output=str(output))
    store.event(entry["run_id"], "agent_completed", agent="w1", attempt="w1-1-1",
                exit_code=0, duration_seconds=1.0)
    return entry


def _attempt_ref(capsys, store, entry, tmp_path) -> tuple[str, dict]:
    code, payload = _invoke(store, _request(
        "status.get", run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 0, payload
    node = next(item for item in payload["result"]["nodes"]
                if item["id"] == "attempt-w1-1-1")
    return node["id"], node["output_refs"][0]


def test_node_output_read_returns_the_bound_historical_attempt(
        tmp_path, capsys):
    store = StateStore(tmp_path / "state")
    entry = _output_state(tmp_path, store)
    node_id, ref = _attempt_ref(capsys, store, entry, tmp_path)

    code, payload = _invoke(store, _request("node.output.read", {
        "node_id": node_id, "document": ref}, run_id=entry["run_id"]),
        tmp_path, capsys)
    assert code == 0, payload
    assert payload["result"]["editable"] is False
    assert payload["result"]["document"] == ref
    assert "Historical attempt content" in payload["result"]["text"]


def test_node_output_read_is_bound_to_its_own_attempt_not_the_latest(
        tmp_path, capsys):
    store = StateStore(tmp_path / "state")
    entry = _output_state(tmp_path, store)
    run_dir = store.run_dir(entry["run_id"])
    older = run_dir / "round-1" / "handover" / "w1-1-1.md"
    latest = run_dir / "round-1" / "handover" / "w1-1-2.md"
    atomic_write(older, "# First attempt\n")
    atomic_write(latest, "# Second attempt\n")
    state = store.load(entry["run_id"])
    state.workers = {"w1": {"status": "done", "attempt": 2,
                            "attempt_id": "w1-1-2", "output": str(latest)}}
    store.save(state)
    # Replace the earlier fixture event with two historical attempts.
    journal = run_dir / "events.jsonl"
    events = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()
              if line.strip()]
    events = [event for event in events
              if event.get("kind") not in {"dispatch_intent", "agent_completed"}]
    atomic_write(journal, "\n".join(json.dumps(event) for event in events) + "\n")
    store.event(entry["run_id"], "dispatch_intent", agent="w1", attempt="w1-1-1",
                role="worker", output=str(older))
    store.event(entry["run_id"], "agent_completed", agent="w1", attempt="w1-1-1",
                exit_code=0, duration_seconds=1.0)
    store.event(entry["run_id"], "dispatch_intent", agent="w1", attempt="w1-1-2",
                role="worker", output=str(latest))
    store.event(entry["run_id"], "agent_completed", agent="w1", attempt="w1-1-2",
                exit_code=0, duration_seconds=1.0)

    nodes = gateway_nodes(store.load(entry["run_id"]),
                          store.events(entry["run_id"]))
    first = next(item for item in nodes if item.id == "attempt-w1-1-1")
    assert first.output_refs[0].path == str(older.resolve())

    code, payload = _invoke(store, _request("node.output.read", {
        "node_id": "attempt-w1-1-1",
        "document": first.output_refs[0].model_dump(mode="json")},
        run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 0, payload
    assert "First attempt" in payload["result"]["text"]
    assert "Second attempt" not in payload["result"]["text"]


def test_node_output_read_refuses_changed_missing_and_unrecorded_files(
        tmp_path, capsys):
    store = StateStore(tmp_path / "state")
    entry = _output_state(tmp_path, store)
    node_id, ref = _attempt_ref(capsys, store, entry, tmp_path)
    output = Path(ref["path"])

    atomic_write(output, "# Changed after observation\n")
    code, payload = _invoke(store, _request("node.output.read", {
        "node_id": node_id, "document": ref}, run_id=entry["run_id"]),
        tmp_path, capsys)
    assert code == 3, payload
    assert payload["error"]["code"] == "stale_document"

    # A refreshed reference sees the new content coherently.
    _, fresh = _attempt_ref(capsys, store, entry, tmp_path)
    output.unlink()
    code, payload = _invoke(store, _request("node.output.read", {
        "node_id": node_id, "document": fresh}, run_id=entry["run_id"]),
        tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"
    assert "Missing document" in payload["error"]["message"]

    other = tmp_path / "arbitrary.md"
    atomic_write(other, "# Arbitrary\n")
    code, payload = _invoke(store, _request("node.output.read", {
        "node_id": node_id,
        "document": {"path": str(other), "sha256": _sha(other)}},
        run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"

    code, payload = _invoke(store, _request("node.output.read", {
        "node_id": "attempt-missing", "document": fresh},
        run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"
    assert "Unknown node" in payload["error"]["message"]


def test_node_output_read_never_crosses_into_another_run(
        tmp_path, capsys):
    store = StateStore(tmp_path / "state")
    entry = _output_state(tmp_path, store)
    other = _make_development(tmp_path, store, "beta")
    node_id, ref = _attempt_ref(capsys, store, entry, tmp_path)

    code, payload = _invoke(store, _request("node.output.read", {
        "node_id": node_id, "document": ref}, run_id=other["run_id"]),
        tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"
    assert "Unknown node" in payload["error"]["message"]


def test_node_output_read_refuses_a_recorded_symlink_escape(
        tmp_path, capsys):
    store = StateStore(tmp_path / "state")
    entry = _make_development(tmp_path, store, "alpha")
    run_dir = store.run_dir(entry["run_id"])
    outside = tmp_path / "outside.md"
    atomic_write(outside, "# Outside recorded root\n")
    link = run_dir / "round-1" / "handover" / "linked.md"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside)
    state = store.load(entry["run_id"])
    state.workers = {"w1": {"status": "done", "attempt": 1,
                            "attempt_id": "w1-1-1", "output": str(link)}}
    store.save(state)
    store.event(entry["run_id"], "transition", phase="RUNNING", stage="WORK", cycle=1)
    store.event(entry["run_id"], "dispatch_intent", agent="w1", attempt="w1-1-1",
                role="worker", output=str(link))
    store.event(entry["run_id"], "agent_completed", agent="w1", attempt="w1-1-1",
                exit_code=0, duration_seconds=1.0)

    code, payload = _invoke(store, _request("node.output.read", {
        "node_id": "attempt-w1-1-1",
        "document": {"path": str(outside.resolve()), "sha256": _sha(outside)}},
        run_id=entry["run_id"]), tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"
    assert "escapes" in payload["error"]["message"]


def test_node_output_read_requires_run_and_null_revision(tmp_path, capsys):
    store = StateStore(tmp_path / "state")
    entry = _output_state(tmp_path, store)
    node_id, ref = _attempt_ref(capsys, store, entry, tmp_path)

    code, payload = _invoke(store, _request("node.output.read", {
        "node_id": node_id, "document": ref}), tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"

    code, payload = _invoke(store, _request("node.output.read", {
        "node_id": node_id, "document": ref},
        run_id=entry["run_id"], revision="run:wrong:1"), tmp_path, capsys)
    assert code == 2, payload
    assert payload["error"]["code"] == "invalid_request"


# ---------------------------------------------------------------------------
# R5-03: failure ancestry from retained event bindings
# ---------------------------------------------------------------------------

def test_failure_and_escalation_nodes_attach_to_evidenced_predecessors(
        tmp_path):
    store = StateStore(tmp_path / "state")
    entry = _make_development(tmp_path, store, "alpha")
    run_id = entry["run_id"]
    store.event(run_id, "transition", phase="RUNNING", stage="WORK", cycle=1)
    store.event(run_id, "dispatch_intent", agent="w1", attempt="w1-1-1",
                role="worker")
    store.event(run_id, "agent_completed", agent="w1", attempt="w1-1-1",
                exit_code=0, duration_seconds=1.0)
    store.event(run_id, "worker_check_failed", agent="w1", error="check failed")
    store.event(run_id, "escalated", error="repairs exhausted")

    nodes = gateway_nodes(store.load(run_id), store.events(run_id))
    by_id = {node.id: node for node in nodes}
    failures = [node for node in nodes if node.kind == "failure"]
    assert len(failures) == 2
    check_failure, escalation = failures
    assert check_failure.predecessor_ids == ["attempt-w1-1-1"]
    assert check_failure.attempt_id == "w1-1-1"
    # An escalation without an explicit attempt binds to the evidenced stage
    # visit, never to an arbitrary last node or a guessed attempt.
    assert escalation.predecessor_ids == ["stage-work-1"]
    assert escalation.parent_id == "stage-work-1"
    ids = set(by_id)
    for node in failures:
        assert set(node.predecessor_ids) <= ids
        assert node.id not in node.predecessor_ids


def test_escalation_with_explicit_attempt_binds_to_that_attempt(tmp_path):
    store = StateStore(tmp_path / "state")
    entry = _make_development(tmp_path, store, "alpha")
    run_id = entry["run_id"]
    store.event(run_id, "transition", phase="RUNNING", stage="WORK", cycle=1)
    store.event(run_id, "dispatch_intent", agent="w1", attempt="w1-1-1",
                role="worker")
    store.event(run_id, "escalated", error="agent failed", attempt="w1-1-1")

    nodes = gateway_nodes(store.load(run_id), store.events(run_id))
    escalation = next(node for node in nodes if node.kind == "failure")
    assert escalation.predecessor_ids == ["attempt-w1-1-1"]
    assert escalation.attempt_id == "w1-1-1"


def test_failure_ancestry_stays_unknown_when_no_binding_is_recorded(tmp_path):
    store = StateStore(tmp_path / "state")
    entry = _make_development(tmp_path, store, "alpha")
    run_id = entry["run_id"]
    # A legacy escalation without any transition or attempt evidence must not
    # invent a stage, an attempt or a predecessor.
    state = store.load(run_id)
    state.stage = "WORK"
    store.save(state)
    store.event(run_id, "escalated", error="legacy failure")

    nodes = gateway_nodes(store.load(run_id), store.events(run_id))
    escalation = next(node for node in nodes if node.kind == "failure")
    assert escalation.predecessor_ids == []
    assert escalation.parent_id is None


# ---------------------------------------------------------------------------
# Real HTTP to command-line gateway journeys with isolated registry entries
# ---------------------------------------------------------------------------

@pytest.fixture
def live_server(tmp_path):
    store = StateStore(tmp_path / "state")
    prefix = (sys.executable, "-m", "orch", "--data-dir", str(store.data_dir))
    server = UiServer(("127.0.0.1", 0), data_dir=store.data_dir, cli_argv_prefix=prefix)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield store, server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


def _post(server, payload: dict) -> tuple[int, dict]:
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=60)
    try:
        connection.request(
            "POST", "/api/request", body=json.dumps(payload),
            headers={"Content-Type": "application/json", "X-Orch-Token": server.token})
        response = connection.getresponse()
        return response.status, json.loads(response.read().decode("utf-8"))
    finally:
        connection.close()


def test_real_http_plan_and_node_output_journeys_use_canonical_references(
        tmp_path, monkeypatch, live_server):
    store, server = live_server
    first = _make_development(tmp_path, store, "alpha")
    second = _make_development(tmp_path, store, "beta")
    alpha_plan = Path(first["plan"]) / "plan.md"
    atomic_write(alpha_plan, _plan_text("alpha"))
    atomic_write(Path(first["repo"]) / "plan.md", "# Decoy\n")
    atomic_write(Path(second["plan"]) / "plan.md", _plan_text("beta"))
    launch = tmp_path / "launch-elsewhere"
    launch.mkdir()
    atomic_write(launch / "plan.md", "# Decoy launch plan\n")
    monkeypatch.chdir(launch)

    status, listed = _post(server, _request("development.list"))
    assert status == 200, listed
    status, planned = _post(server, _request("files.read", {
        "kind": "plan", "path": str(Path(first["repo"]) / "plan.md")},
        run_id=first["run_id"]))
    assert status == 200, planned
    assert planned["result"]["document"]["path"] == str(alpha_plan.resolve())
    assert "alpha" in planned["result"]["text"]

    status, current = _post(server, _request("status.get", run_id=first["run_id"]))
    assert status == 200, current
    assert current["result"]["plan_document"]["document"]["path"] == str(
        alpha_plan.resolve())

    # A recorded node output is readable through the same HTTP gateway, and a
    # second development can never resolve the first development's node.
    run_dir = store.run_dir(first["run_id"])
    output = run_dir / "round-1" / "handover" / "w1.md"
    atomic_write(output, "# Real HTTP handover\n")
    state = store.load(first["run_id"])
    state.workers = {"w1": {"status": "done", "attempt": 1,
                            "attempt_id": "w1-1-1", "output": str(output)}}
    store.save(state)
    store.event(first["run_id"], "transition", phase="RUNNING", stage="WORK", cycle=1)
    store.event(first["run_id"], "dispatch_intent", agent="w1", attempt="w1-1-1",
                role="worker", output=str(output))
    store.event(first["run_id"], "agent_completed", agent="w1", attempt="w1-1-1",
                exit_code=0, duration_seconds=1.0)
    status, current = _post(server, _request("status.get", run_id=first["run_id"]))
    node = next(item for item in current["result"]["nodes"]
                if item["id"] == "attempt-w1-1-1")
    ref = node["output_refs"][0]
    status, read = _post(server, _request("node.output.read", {
        "node_id": node["id"], "document": ref}, run_id=first["run_id"]))
    assert status == 200, read
    assert "Real HTTP handover" in read["result"]["text"]
    assert read["result"]["editable"] is False

    status, refused = _post(server, _request("node.output.read", {
        "node_id": node["id"], "document": ref}, run_id=second["run_id"]))
    assert status in {200, 400}, refused
    assert refused["error"]["code"] == "invalid_request"
