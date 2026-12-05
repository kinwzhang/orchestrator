"""R3 real-gateway regressions for the reported Settings and creation failures.

These tests drive the actual command-line gateway through the loopback HTTP
proxy used by the browser, with an isolated state directory, isolated global
configuration and a stub adapter executable. No live model or native dialog is
started.
"""
from __future__ import annotations

import http.client
import json
import os
import sys
import threading
import uuid
from pathlib import Path

import pytest

from orch.cli import main
from orch.git_ops import git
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


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "project"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "Test")
    (repo / "base.txt").write_text("base\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "base")
    return repo


def _post(server: UiServer, payload: dict) -> tuple[int, dict]:
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=60)
    try:
        connection.request(
            "POST", "/api/request", body=json.dumps(payload),
            headers={"Content-Type": "application/json",
                     "X-Orch-Token": server.token})
        response = connection.getresponse()
        return response.status, json.loads(response.read().decode("utf-8"))
    finally:
        connection.close()


@pytest.fixture
def stub_codex(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("the stub adapter executable uses a POSIX shell")
    root = tmp_path / "bin"
    root.mkdir()
    executable = root / "codex"
    atomic_write(executable, (
        "#!/bin/sh\n"
        'if [ "$1" = "--version" ]; then echo "codex-cli 0.0-test"; exit 0; fi\n'
        'echo "--json generate-json-schema"\n'
    ))
    executable.chmod(0o755)
    monkeypatch.setenv("PATH", f"{root}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return executable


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


def test_global_archive_settings_save_without_a_run_entry(tmp_path, monkeypatch, capsys):
    from orch.config import global_config_path

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    store = StateStore(tmp_path / "state")
    get = _request("settings.get", {"scope": "global", "target_project": None})
    code, payload = _invoke(store, get, tmp_path, capsys)
    assert code == 0, payload
    token = payload["result"]["config_revision"]

    destination = tmp_path / "archives"
    save = _request("settings.archive.set",
                    {"scope": "global", "target_project": None,
                     "archive_destination": str(destination)},
                    revision=token)
    code, payload = _invoke(store, save, tmp_path, capsys)
    assert code == 0, payload
    assert payload["result"]["archive_destination"] == str(destination)
    assert payload["revision"].startswith("config:")
    assert global_config_path().is_file()
    assert str(destination) in global_config_path().read_text(encoding="utf-8")

    reload_request = _request("settings.get",
                              {"scope": "global", "target_project": None})
    code, payload = _invoke(store, reload_request, tmp_path, capsys)
    assert code == 0, payload
    assert payload["result"]["archive_destination"] == str(destination)


def test_invalid_archive_destination_is_refused_without_partial_write(
        tmp_path, monkeypatch, capsys):
    from orch.config import global_config_path

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    store = StateStore(tmp_path / "state")
    get = _request("settings.get", {"scope": "global", "target_project": None})
    code, payload = _invoke(store, get, tmp_path, capsys)
    assert code == 0, payload
    token = payload["result"]["config_revision"]

    a_file = tmp_path / "not-a-directory"
    a_file.write_text("content\n", encoding="utf-8")
    save = _request("settings.archive.set",
                    {"scope": "global", "target_project": None,
                     "archive_destination": str(a_file)},
                    revision=token)
    code, payload = _invoke(store, save, tmp_path, capsys)
    assert code == 2
    assert payload["error"]["category"] == "validation"
    assert payload["error"]["code"] == "invalid_request"
    assert not global_config_path().exists()


def test_development_create_uses_listing_revision_and_replays_once(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    repo = _repo(tmp_path)
    requirement = repo / "feature_requirement" / "20261026_redis_live_session_chart.md"
    requirement.parent.mkdir()
    requirement.write_text("# Redis session chart\n\nAcceptance.\n", encoding="utf-8")
    store = StateStore(tmp_path / "state")

    listing = _request("development.list")
    code, payload = _invoke(store, listing, tmp_path, capsys)
    assert code == 0, payload
    registry_revision = payload["revision"]
    assert registry_revision.startswith("registry:")
    assert payload["result"]["developments"] == []

    create = _request("development.create", {
        "slug": "20261026-redis-live-session-chart",
        "project_root": str(repo),
        "requirement_path": str(requirement),
        "target_ref": None,
    }, revision=registry_revision, request_id="11111111-1111-4111-8111-111111111111")
    code, payload = _invoke(store, create, tmp_path, capsys)
    assert code == 0, payload
    run = payload["result"]["run"]
    assert run["slug"] == "20261026-redis-live-session-chart"
    assert payload["revision"].startswith("registry:")
    entries = list((store.data_dir / "features").glob("*.json"))
    assert len(entries) == 1
    entry = json.loads(entries[0].read_text(encoding="utf-8"))
    assert Path(entry["repo"]) == repo.resolve()
    plan = Path(entry["plan"])
    assert (plan / "requirement.md").read_text(encoding="utf-8") == requirement.read_text(
        encoding="utf-8")

    # Replaying the exact request identity cannot create a second run.
    code, payload = _invoke(store, create, tmp_path, capsys)
    assert code == 0, payload
    assert payload["replayed"] is True
    assert len(list((store.data_dir / "features").glob("*.json"))) == 1

    second = _invoke(store, _request("development.list"), tmp_path, capsys)
    assert second[0] == 0
    assert len(second[1]["result"]["developments"]) == 1


def test_real_http_new_development_round_trip_attaches_planning(
        tmp_path, stub_codex, live_server):
    store, server = live_server
    repo = _repo(tmp_path)
    requirement = repo / "feature_requirement" / "20261026_redis_live_session_chart.md"
    requirement.parent.mkdir()
    requirement.write_text("# Redis session chart\n\nAcceptance.\n", encoding="utf-8")
    atomic_write(repo / ".orch.toml",
                 "[models.planner]\nmodel = \"stub/planner\"\nreasoning = \"low\"\nadapter = \"codex\"\n")

    status, listing = _post(server, _request("development.list"))
    assert status == 200, listing
    registry_revision = listing["revision"]
    assert registry_revision.startswith("registry:")

    slug = "20261026-redis-live-session-chart"
    create_request = _request("development.create", {
        "slug": slug,
        "project_root": str(repo),
        "requirement_path": str(requirement),
        "target_ref": None,
    }, revision=registry_revision, request_id="22222222-2222-4222-8222-222222222222")
    status, created = _post(server, create_request)
    assert status == 200, created
    run = created["result"]["run"]
    assert run["slug"] == slug
    assert run["project_root"] == str(repo.resolve())
    assert run["requirement_path"] == str(requirement.resolve())

    status, replayed = _post(server, create_request)
    assert status == 200, replayed
    assert replayed["replayed"] is True
    assert len(list((store.data_dir / "features").glob("*.json"))) == 1

    status, current = _post(server, _request("status.get", run_id=run["id"]))
    assert status == 200, current
    revision = current["result"]["run"]["revision"]
    start_request = _request(
        "conversation.start",
        {"purpose": "planning", "adapter": "codex", "resume_id": None},
        run_id=run["id"], revision=revision,
        request_id="33333333-3333-4333-8333-333333333333")
    status, started = _post(server, start_request)
    assert status == 200, json.dumps(started)
    conversation = started["result"]["conversation"]
    assert conversation["state"] == "ready"
    broker_record = store.data_dir / "broker" / "conversations" / f"{conversation['id']}.json"
    assert broker_record.is_file()
    retained = json.loads(broker_record.read_text(encoding="utf-8"))["retained_context"]
    assert any(path.endswith("requirement.md") for path in retained)

    status, started_again = _post(server, start_request)
    assert status == 200, started_again
    assert started_again["replayed"] is True
    assert started_again["result"] == started["result"]
    conversation_files = list((store.data_dir / "broker" / "conversations").glob("*.json"))
    assert len(conversation_files) == 1

    collision = _request("development.create", {
        "slug": slug,
        "project_root": str(repo),
        "requirement_path": str(requirement),
        "target_ref": None,
    }, revision=created["revision"],
        request_id="44444444-4444-4444-8444-444444444444")
    status, refused = _post(server, collision)
    assert status == 409, refused
    assert refused["error"]["code"] == "idempotency_conflict"
    assert len(list((store.data_dir / "features").glob("*.json"))) == 1

    from orch.conversations import BrokerClient
    try:
        client = BrokerClient(store.data_dir)
        assert client.attach(conversation["id"]).id == conversation["id"]
    finally:
        client.stop_broker()


def test_real_http_global_archive_save_without_selected_development(
        tmp_path, live_server):
    from orch.config import global_config_path

    _store, server = live_server
    status, settings = _post(server, _request(
        "settings.get", {"scope": "global", "target_project": None}))
    assert status == 200, settings
    token = settings["result"]["config_revision"]
    destination = tmp_path / "global-archives"
    status, saved = _post(server, _request(
        "settings.archive.set",
        {"scope": "global", "target_project": None,
         "archive_destination": str(destination)},
        revision=token))
    assert status == 200, saved
    assert saved["result"]["archive_destination"] == str(destination)
    assert str(destination) in global_config_path().read_text(encoding="utf-8")

    status, reloaded = _post(server, _request(
        "settings.get", {"scope": "global", "target_project": None}))
    assert status == 200, reloaded
    assert reloaded["result"]["archive_destination"] == str(destination)
