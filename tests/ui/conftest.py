from __future__ import annotations

import json
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

import pytest

from orch.ui import create_server

HERE = Path(__file__).resolve().parent
FAKE = HERE / "fake_gateway.py"


@dataclass
class UiHarness:
    base_url: str
    token: str
    server: object
    fake_dir: Path
    thread: threading.Thread

    def request_log(self) -> list[dict]:
        path = self.fake_dir / "requests.ndjson"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


@pytest.fixture
def ui_server(tmp_path, monkeypatch):
    fake_dir = tmp_path / "fake"
    monkeypatch.setenv("ORCH_FAKE_DATA_DIR", str(fake_dir))
    prefix = (sys.executable, str(FAKE))
    server = create_server(
        data_dir=tmp_path / "data", port=0, cli_argv_prefix=prefix,
        test_harness_dir=HERE / "harness")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    harness = UiHarness(f"http://{host}:{port}", server.token, server, fake_dir, thread)
    try:
        yield harness
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
