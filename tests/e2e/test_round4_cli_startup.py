"""The UI subprocess announces its real reachable origin before blocking."""
from __future__ import annotations

import re
import select
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _start(data_dir: Path, *extra):
    return subprocess.Popen(
        [sys.executable, "-m", "orch", "--data-dir", str(data_dir), "ui",
         "--host", "127.0.0.1", "--port", *extra],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        bufsize=1,
    )


def _await_line(process, timeout=20.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ready, _, _ = select.select([process.stdout], [], [], 0.2)
        if ready:
            line = process.stdout.readline()
            if line:
                return line
        if process.poll() is not None:
            return ""
    return ""


def test_port_zero_prints_reachable_origin_before_serving(tmp_path):
    process = _start(tmp_path / "state", "0")
    try:
        line = _await_line(process)
        assert line, process.stderr.read() if process.poll() is not None else "no announcement"
        match = re.search(r"orch ui listening on (http://127\.0\.0\.1:\d+)", line)
        assert match, line
        origin = match.group(1)
        assert "token" not in origin.lower()
        port = int(origin.rsplit(":", 1)[1])
        with socket.create_connection(("127.0.0.1", port), timeout=5):
            pass
        # The process is still serving, not a one-shot that exited after printing.
        assert process.poll() is None
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


def test_bind_failure_prints_no_success_origin(tmp_path):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        port = blocker.getsockname()[1]
        completed = subprocess.run(
            [sys.executable, "-m", "orch", "--data-dir", str(tmp_path / "state"),
             "ui", "--host", "127.0.0.1", "--port", str(port)],
            check=False, cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert completed.returncode != 0
    assert "listening on" not in completed.stdout
