"""Loopback UI server safety, proxy and presentation tests."""

from __future__ import annotations

import json
import re
import select
import socket
import subprocess
import sys
import textwrap
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pytest

from orch.ui import create_server
from orch.ui.markdown import render_markdown


def post(harness, path, payload, *, token=True, origin=None):
    request = urllib.request.Request(
        harness.base_url + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            **({"X-Orch-Token": harness.token} if token else {}),
            **({"Origin": origin} if origin else {}),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def gateway_body(operation, params=None, run_id="run-1", revision="run:run-1:7"):
    return {
        "version": 1,
        "request_id": str(uuid.uuid4()),
        "operation": operation,
        "run_id": run_id,
        "expected_revision": revision,
        "params": params or {},
    }


def test_only_loopback_serving_is_supported(tmp_path):
    with pytest.raises(ValueError):
        create_server(data_dir=tmp_path, host="0.0.0.0")
    with pytest.raises(ValueError):
        create_server(data_dir=tmp_path, host="192.168.1.10")


def test_static_page_carries_token_never_in_url(ui_server):
    with urllib.request.urlopen(ui_server.base_url + "/", timeout=10) as response:
        page = response.read().decode("utf-8")
        assert response.headers["Cache-Control"] == "no-store"
        assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert ui_server.token in page
    assert page.count('meta name="orch-token"') == 1
    assert "?token" not in page


def test_missing_or_foreign_caller_is_rejected(ui_server):
    body = gateway_body("development.list", run_id=None, revision=None)
    assert post(ui_server, "/api/request", body, token=False)[0] == 403
    assert post(ui_server, "/api/request", body, origin="https://evil.example")[0] == 403


def test_request_proxy_returns_exact_gateway_response(ui_server):
    body = gateway_body("status.get", run_id="run-1", revision=None)
    status, payload = post(ui_server, "/api/request", body)
    assert status == 200
    value = json.loads(payload)
    assert value["request_id"] == body["request_id"]
    assert value["operation"] == "status.get"
    assert value["result"]["run"]["id"] == "run-1"
    logged = ui_server.request_log()
    assert logged[-1] == body


def test_capability_failure_maps_to_service_unavailable(ui_server, monkeypatch):
    monkeypatch.setenv("ORCH_FAKE_FAIL_OPERATION", "models.catalog")
    body = gateway_body("models.catalog", {"adapter": "codex"}, run_id=None, revision=None)
    status, payload = post(ui_server, "/api/request", body)
    assert status == 503
    value = json.loads(payload)
    assert value["error"]["code"] == "capability_unavailable"


def test_oversized_request_is_refused(ui_server):
    body = gateway_body("status.get", run_id="run-1", revision=None)
    body["params"] = {"padding": "x" * (1024 * 1024 + 10)}
    status, _ = post(ui_server, "/api/request", body)
    assert status == 413


def test_events_stream_is_ndjson_with_open_frame(ui_server):
    body = gateway_body("events.subscribe", {"source": "journal", "conversation_id": None,
                                             "after": None}, revision=None)
    request = urllib.request.Request(
        ui_server.base_url + "/api/events",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Orch-Token": ui_server.token},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        assert response.status == 200
        assert response.headers["Content-Type"].startswith("application/x-ndjson")
        lines = [json.loads(line) for line in response.read().decode("utf-8").splitlines() if line]
    assert lines[0]["kind"] == "open"
    assert lines[-1]["kind"] == "end"
    assert any(line["kind"] == "heartbeat" for line in lines)


def test_markdown_endpoint_escapes_raw_html_and_active_links(ui_server):
    text = "# Title\n\n<script>alert(1)</script>\n\n<img src=x onerror=alert(1)>\n\n[bad](javascript:alert(1))"
    status, payload = post(ui_server, "/api/markdown", {"text": text})
    assert status == 200
    rendered = json.loads(payload)["html"]
    assert "<script>" not in rendered
    assert "<img" not in rendered
    assert '<a href="javascript' not in rendered
    assert "&lt;script&gt;" in rendered


def test_recorded_output_markdown_never_activates_unsafe_content():
    text = (
        "<iframe src=\"https://evil.example\"></iframe>\n\n"
        "<script>fetch('https://evil.example')</script>\n\n"
        "[file](file:///etc/passwd)\n\n"
        "[data](data:text/html,<script>alert(1)</script>)\n\n"
        "[js](javascript:alert(1))\n\n"
        "![image](https://evil.example/pixel.png)\n")
    rendered = render_markdown(text)
    assert "<iframe" not in rendered
    assert "<script>" not in rendered
    assert "<img" not in rendered
    assert 'href="file:' not in rendered
    assert 'href="data:' not in rendered
    assert 'href="javascript:' not in rendered
    assert 'src="' not in rendered
    assert "&lt;iframe" in rendered and "&lt;script&gt;" in rendered
    assert "[file](file:///etc/passwd)" in rendered


def test_markdown_renders_tables_and_code_as_literal_text():
    rendered = render_markdown(
        "| a | b |\n|---|---|\n| 1 | 2 |\n\n```\n<b>literal</b>\n```\n\n"
        "[ok](https://example.com)\n")
    assert "<table>" in rendered and "<td>1</td>" in rendered
    assert "&lt;b&gt;literal&lt;/b&gt;" in rendered
    assert '<a href="https://example.com"' in rendered


def test_ui_factory_accepts_shared_fake_cli_prefix(tmp_path, gateway_fake_cli):

    handle = gateway_fake_cli("development_list_success")
    server = create_server(data_dir=tmp_path / "data", port=0,
                           cli_argv_prefix=handle.argv_prefix)
    import threading
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        harness = type("Harness", (), {
            "base_url": f"http://{host}:{port}", "token": server.token})()
        body = gateway_body("development.list", run_id=None, revision=None)
        status, payload = post(harness, "/api/request", body)
        assert status == 200
        value = json.loads(payload)
        assert value["operation"] == "development.list"
        assert value["result"]["developments"][0]["id"] == "run-1"
        assert handle.request_log.is_file()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _serve_script(tmp_path: Path, port: int) -> str:
    return textwrap.dedent(f"""
        import sys
        from pathlib import Path
        from orch.ui.server import serve_ui
        serve_ui(data_dir=Path({str(tmp_path / 'data')!r}), port={port},
                 cli_argv_prefix=(sys.executable, "-c", "raise SystemExit(2)"))
    """)


def _read_announcement(process: subprocess.Popen, timeout: float = 15.0) -> str:
    assert process.stdout is not None
    ready, _, _ = select.select([process.stdout], [], [], timeout)
    assert ready, "serve_ui did not announce its bound origin"
    line = process.stdout.readline()
    assert line, "serve_ui closed its announcement pipe without a line"
    return line.strip()


def test_serve_ui_announces_real_port_zero_origin_before_serving(tmp_path):
    process = subprocess.Popen(
        [sys.executable, "-c", _serve_script(tmp_path, 0)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=tmp_path,
    )
    try:
        line = _read_announcement(process)
        match = re.fullmatch(r"orch ui listening on (http://127\.0\.0\.1:\d+)", line)
        assert match, line
        origin = match.group(1)
        port = int(origin.rsplit(":", 1)[1])
        assert port > 0
        assert "token" not in line.lower()
        with urllib.request.urlopen(origin + "/", timeout=10) as response:
            page = response.read().decode("utf-8")
            assert response.status == 200
        token = re.search(r'name="orch-token" content="([^"]+)"', page).group(1)
        assert token not in line
        assert process.poll() is None, "serve_ui must keep serving after the announcement"
    finally:
        process.terminate()
        process.wait(timeout=10)
        if process.stdout:
            process.stdout.close()
        if process.stderr:
            process.stderr.close()


def test_serve_ui_announces_explicit_bound_port(tmp_path):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-c", _serve_script(tmp_path, port)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=tmp_path,
    )
    try:
        line = _read_announcement(process)
        assert line == f"orch ui listening on http://127.0.0.1:{port}"
    finally:
        process.terminate()
        process.wait(timeout=10)
        if process.stdout:
            process.stdout.close()
        if process.stderr:
            process.stderr.close()


def test_bind_failure_prints_no_success_url(tmp_path, capsys):
    from orch.ui.server import serve_ui

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        port = occupied.getsockname()[1]
        with pytest.raises(OSError):
            serve_ui(data_dir=tmp_path / "data", port=port,
                     cli_argv_prefix=(sys.executable, "-c", "raise SystemExit(2)"))
    captured = capsys.readouterr()
    assert "listening on" not in captured.out
    assert "http://" not in captured.out
