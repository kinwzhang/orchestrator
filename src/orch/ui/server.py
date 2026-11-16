"""Loopback-only HTTP server for the local orch Web UI.

The server is a plain custom handler over ThreadingHTTPServer. It serves a
fixed asset whitelist and proxies the exact version-1 gateway command over
stdin/stdout; it never imports workflow or state authority and never exposes a
directory tree, shell or generic file endpoint.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from orch.ui.markdown import render_markdown

MAX_BODY = 1024 * 1024
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
CATEGORY_STATUS = {
    "validation": 400,
    "conflict": 409,
    "interrupted": 409,
    "approval_required": 428,
    "infrastructure": 503,
    "check": 422,
}


class UiServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, *, data_dir: Path, cli_argv_prefix=None,
                 test_harness_dir: Path | None = None):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.cli_argv_prefix = tuple(cli_argv_prefix) if cli_argv_prefix is not None else (
            sys.executable, "-m", "orch", "--data-dir", str(self.data_dir))
        self.token = secrets.token_urlsafe(32)
        self.static_root = Path(__file__).resolve().parent / "static"
        self.test_harness_dir = Path(test_harness_dir) if test_harness_dir else None
        super().__init__(address, UiRequestHandler)

    @property
    def origin(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"


class UiRequestHandler(BaseHTTPRequestHandler):
    server: UiServer
    protocol_version = "HTTP/1.1"

    # -- common helpers ----------------------------------------------------
    def log_message(self, fmt, *args):  # never log tokens or bodies
        return

    def _security_headers(self, content_type: str, *, csp: str | None = None) -> None:
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            csp or (
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'none'; "
                "connect-src 'self'; base-uri 'none'; form-action 'none'; "
                "frame-ancestors 'self'"),
        )

    def _host_allowed(self) -> bool:
        host = self.headers.get("Host", "")
        port = self.server.server_address[1]
        return host in {
            f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}",
        }

    def _origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        port = self.server.server_address[1]
        return origin in {
            f"http://127.0.0.1:{port}", f"http://localhost:{port}", f"http://[::1]:{port}",
        }

    def _authorized(self) -> bool:
        if not self._host_allowed() or not self._origin_allowed():
            return False
        token = self.headers.get("X-Orch-Token", "")
        return secrets.compare_digest(token, self.server.token)

    def _body(self) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if length < 0:
            return None
        if length > MAX_BODY:
            # Bounded drain so an oversized body can be refused without resetting
            # the connection while the client is still writing to it.
            remaining = MAX_BODY + 1
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
            self.close_connection = True
            return None
        return self.rfile.read(length)

    def _send(self, status: int, payload: bytes, content_type: str,
              *, csp: str | None = None) -> None:
        self.send_response(status)
        self._security_headers(content_type, csp=csp)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _send_json(self, status: int, value: object) -> None:
        self._send(status, (json.dumps(value, ensure_ascii=False) + "\n").encode("utf-8"),
                   "application/json; charset=utf-8")

    def _deny(self, message: str = "Request rejected") -> None:
        self._send_json(HTTPStatus.FORBIDDEN, {"error": message})

    # -- routing -----------------------------------------------------------
    def do_GET(self) -> None:
        if not self._host_allowed():
            self._deny()
            return
        path = self.path.split("?", 1)[0]
        if self.server.test_harness_dir is not None and path.startswith("/harness/"):
            name = path.removeprefix("/harness/")
            if "/" in name or "\\" in name or name.startswith(".") or not name.endswith(".html"):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            target = self.server.test_harness_dir / name
            if not target.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            # The harness is test-only and drives same-origin UI modules; it is
            # never part of a production `orch ui` launch.
            self._send(
                HTTPStatus.OK, target.read_bytes(), "text/html; charset=utf-8",
                csp=("default-src 'self'; script-src 'self' 'unsafe-inline'; "
                     "style-src 'self'; img-src 'none'; connect-src 'self'; "
                     "frame-src 'self'; base-uri 'none'; frame-ancestors 'self'"))
            return
        if path not in STATIC_FILES:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        name, content_type = STATIC_FILES[path]
        target = self.server.static_root / name
        if not target.is_file():
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "asset missing"})
            return
        body = target.read_bytes()
        if name == "index.html":
            body = body.replace(
                b"__ORCH_TOKEN__", self.server.token.encode("ascii"))
        self._send(HTTPStatus.OK, body, content_type)

    def do_POST(self) -> None:
        if not self._authorized():
            self._deny()
            return
        body = self._body()
        if body is None:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                            {"error": "request body is missing or too large"})
            return
        path = self.path.split("?", 1)[0]
        if path == "/api/request":
            self._gateway_request(body)
        elif path == "/api/events":
            self._gateway_events(body)
        elif path == "/api/markdown":
            self._markdown(body)
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    # -- gateway proxying --------------------------------------------------
    def _argv(self, mode: str) -> list[str]:
        return [*self.server.cli_argv_prefix, "gateway", mode, "--input", "-"]

    def _gateway_request(self, body: bytes) -> None:
        try:
            completed = subprocess.run(
                self._argv("request"), input=body, capture_output=True, timeout=120,
                cwd=self.server.data_dir, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            self._ambiguous()
            return
        line = completed.stdout.decode("utf-8", errors="replace").strip()
        try:
            response = json.loads(line)
        except json.JSONDecodeError:
            self._ambiguous()
            return
        if not isinstance(response, dict):
            self._ambiguous()
            return
        error = response.get("error")
        status = 200
        if isinstance(error, dict):
            status = CATEGORY_STATUS.get(str(error.get("category")), 503)
        self._send_json(status, response)

    def _ambiguous(self) -> None:
        # An unparseable child response is infrastructure/invalid_gateway_response.
        # The UI never retries a mutation automatically; the operator refreshes
        # status or queries the original receipt.
        self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {
            "error": {
                "category": "infrastructure",
                "code": "invalid_gateway_response",
                "message": "The local gateway returned no usable response; check status "
                           "or the original request receipt before retrying.",
                "retryable": False,
                "details": {},
            }
        })

    def _gateway_events(self, body: bytes) -> None:
        try:
            child = subprocess.Popen(
                self._argv("events"), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, cwd=self.server.data_dir,
                start_new_session=True,
            )
        except (OSError, ValueError):
            self._ambiguous()
            return
        try:
            assert child.stdin is not None and child.stdout is not None
            child.stdin.write(body)
            child.stdin.close()
            first = child.stdout.readline()
            try:
                frame = json.loads(first)
            except json.JSONDecodeError:
                frame = None
            if not isinstance(frame, dict) or frame.get("kind") != "open":
                # Malformed subscribe uses the normal error response/status.
                remainder = first + child.stdout.read()
                child.wait(timeout=10)
                try:
                    response = json.loads(remainder.decode("utf-8", errors="replace").strip())
                except json.JSONDecodeError:
                    self._ambiguous()
                    return
                error = response.get("error")
                status = 200
                if isinstance(error, dict):
                    status = CATEGORY_STATUS.get(str(error.get("category")), 503)
                self._send_json(status, response)
                return
            self.send_response(HTTPStatus.OK)
            self._security_headers("application/x-ndjson; charset=utf-8")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(first)
            self.wfile.flush()
            while chunk := child.stdout.read(8192):
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            if child.poll() is None:
                child.terminate()
        finally:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
            if child.stdout:
                child.stdout.close()

    # -- markdown presentation --------------------------------------------
    def _markdown(self, body: bytes) -> None:
        try:
            value = json.loads(body)
            text = value["text"]
            if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_BODY:
                raise ValueError
        except (json.JSONDecodeError, KeyError, TypeError, ValueError, UnicodeDecodeError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid markdown request"})
            return
        self._send_json(HTTPStatus.OK, {"html": render_markdown(text)})


def create_server(
    *, data_dir: Path, host: str = "127.0.0.1", port: int = 0,
    cli_argv_prefix=None, test_harness_dir: Path | None = None,
) -> UiServer:
    if host not in LOOPBACK_HOSTS:
        raise ValueError("This round supports loopback UI serving only")
    server = UiServer(
        (host, port), data_dir=data_dir, cli_argv_prefix=cli_argv_prefix,
        test_harness_dir=test_harness_dir)
    return server


def serve_ui(
    *, data_dir: Path, host: str = "127.0.0.1", port: int = 0,
    cli_argv_prefix=None, test_harness_dir: Path | None = None,
) -> None:
    server = create_server(
        data_dir=data_dir, host=host, port=port, cli_argv_prefix=cli_argv_prefix,
        test_harness_dir=test_harness_dir)
    # Print only the reachable loopback origin, flushed before serving, so an
    # operator or supervising process sees the real bound port (including an
    # allocated port when zero was requested). The one-time access token is
    # never announced here or placed in the URL.
    print(f"orch ui listening on {server.origin}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
