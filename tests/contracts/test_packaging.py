"""Frozen P1 packaging policy tests (W01-owned)."""
from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).parents[2]


def test_markdown_parser_is_direct_pinned_and_version_preserved():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"markdown-it-py>=4.2,<5"' in pyproject
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    assert 'name = "markdown-it-py"\nversion = "4.2.0"' in lock
    assert '{ name = "markdown-it-py", specifier = ">=4.2,<5" }' in lock
    # The fixed stack introduces no forbidden runtime dependency.
    for forbidden in ("fastapi", "playwright", "websockets", "aiohttp", "flask"):
        assert f'name = "{forbidden}"' not in lock


def test_wheel_includes_future_ui_assets_by_policy(tmp_path):
    project = tmp_path / "project"
    (project / "src" / "orch").mkdir(parents=True)
    shutil.copy2(ROOT / "pyproject.toml", project / "pyproject.toml")
    for source in (ROOT / "src" / "orch").glob("*.py"):
        shutil.copy2(source, project / "src" / "orch" / source.name)
    (project / "README.md").write_text("# Fixture\n", encoding="utf-8")
    ui = project / "src" / "orch" / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<html>ui</html>\n", encoding="utf-8")
    (ui / "app.css").write_text("body{}\n", encoding="utf-8")
    (ui / "app.js").write_text("export const ready = true;\n", encoding="utf-8")

    result = subprocess.run(
        ["uv", "build", "--wheel", "--offline", "--out-dir", "dist"],
        check=False, cwd=project, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    wheel = next((project / "dist").glob("*.whl"))
    names = set(zipfile.ZipFile(wheel).namelist())
    assert "orch/ui/index.html" in names
    assert "orch/ui/app.css" in names
    assert "orch/ui/app.js" in names
    assert "orch/contracts.py" in names
