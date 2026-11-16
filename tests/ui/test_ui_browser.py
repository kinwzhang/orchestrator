"""Real headless Chrome DOM tests for the delivered UI modules."""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")


def chrome_executable() -> str | None:
    for name in CHROME_CANDIDATES:
        found = shutil.which(name)
        if found:
            return found
    return None


def run_scenario(harness, scenario: str, tmp_path: Path, monkeypatch,
                 fail_operation: str | None = None) -> dict:
    chrome = chrome_executable()
    if chrome is None:
        pytest.skip("Chrome/Chromium headless prerequisite is not installed")
    if fail_operation:
        monkeypatch.setenv("ORCH_FAKE_FAIL_OPERATION", fail_operation)
    user_data = tmp_path / f"chrome-{scenario}"
    user_data.mkdir()
    url = f"{harness.base_url}/harness/runtime.html?scenario={scenario}"
    command = [
        chrome,
        "--headless",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        f"--user-data-dir={user_data}",
        "--virtual-time-budget=30000",
        "--dump-dom",
        url,
    ]
    completed = subprocess.run(
        command, capture_output=True, text=True, timeout=120, check=False)
    assert completed.returncode == 0, completed.stderr[-3000:]
    match = re.search(r'<pre id="results">(.*?)</pre>', completed.stdout, re.DOTALL)
    assert match, "The harness did not publish a result element"
    payload = json.loads(html.unescape(match.group(1)))
    assert payload.get("pass") is True, json.dumps(payload, indent=2)
    return payload


def test_ui_shell_timeline_refresh_and_history(ui_server, tmp_path, monkeypatch):
    payload = run_scenario(ui_server, "shell", tmp_path, monkeypatch)
    assert all(item["ok"] for item in payload["results"])
    operations = [item["operation"] for item in ui_server.request_log()]
    assert "development.list" in operations
    assert "status.get" in operations
    assert operations.count("workflow.action") == 1


def test_new_development_chat_save_send_and_approval(ui_server, tmp_path, monkeypatch):
    run_scenario(ui_server, "new_development", tmp_path, monkeypatch)
    operations = [item["operation"] for item in ui_server.request_log()]
    for operation in ("development.create", "conversation.start", "answers.save",
                      "chat.send", "conversation.finish_planning", "conversation.exit",
                      "events.subscribe"):
        assert operation in operations
    assert operations.count("chat.send") == 1
    picks = [item for item in ui_server.request_log() if item["operation"] == "files.pick"]
    assert [item["params"]["kind"] for item in picks] == [
        "project_directory", "requirement_markdown"]


def test_settings_display_edit_catalog_and_archive_picker(ui_server, tmp_path, monkeypatch):
    run_scenario(ui_server, "settings", tmp_path, monkeypatch)
    operations = [item["operation"] for item in ui_server.request_log()]
    assert operations.count("settings.get") == 1
    assert operations.count("models.catalog") == 2
    assert operations.count("settings.models.set") == 1
    assert "settings.archive.set" not in operations


def test_model_capability_failure_popup_blocks_save(ui_server, tmp_path, monkeypatch):
    run_scenario(ui_server, "capability_failure", tmp_path, monkeypatch,
                 fail_operation="models.catalog")
    operations = [item["operation"] for item in ui_server.request_log()]
    assert "settings.models.set" not in operations
