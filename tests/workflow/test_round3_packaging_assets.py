"""Proof that the real delivered UI assets land in a wheel built offline.

W01 owns the packaging-policy test, which copies fixture assets. This check
builds from the actual project tree so the round-three console files the
operator receives are verified, not only the include policy.
"""
from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).parents[2]
REAL_ASSETS = (
    "orch/ui/static/index.html",
    "orch/ui/static/app.js",
    "orch/ui/static/styles.css",
)


def _real_project_copy(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    project.mkdir()
    shutil.copytree(
        ROOT / "src", project / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(ROOT / "pyproject.toml", project / "pyproject.toml")
    if (ROOT / "README.md").is_file():
        shutil.copy2(ROOT / "README.md", project / "README.md")
    return project


def test_real_delivered_ui_assets_are_present_in_offline_wheel(tmp_path):
    project = _real_project_copy(tmp_path)
    result = subprocess.run(
        ["uv", "build", "--wheel", "--offline", "--out-dir", "dist"],
        check=False, cwd=project, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    wheel = next((project / "dist").glob("*.whl"))
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        assert "orch/contracts.py" in names
        assert "orch/workflow.py" in names
        assert "orch/cli.py" in names
        installed = ROOT / "src"
        for asset in REAL_ASSETS:
            assert asset in names, f"{asset} missing from {wheel.name}"
            packaged = archive.read(asset)
            source = (installed / "orch" / "ui" / "static" / asset.rsplit("/", 1)[1])
            assert packaged == source.read_bytes(), asset
