"""Native Zenity picker contract tests (argv only, no shell, absolute paths)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from orch.platform_support import LaunchError, pick_path


@dataclass
class Completed:
    returncode: int
    stdout: str = ""
    stderr: str = ""


def runner(completed):
    calls = []

    def execute(argv, **kwargs):
        calls.append((argv, kwargs))
        return completed

    execute.calls = calls
    return execute


def test_directory_picker_uses_zenity_argv(tmp_path):
    chosen = tmp_path / "project"
    chosen.mkdir()
    execute = runner(Completed(0, str(chosen) + "\n"))
    result = pick_path("project_directory", tmp_path, executable="zenity", runner=execute)
    assert result.cancelled is False
    assert result.path == str(chosen)
    argv = execute.calls[0][0]
    assert argv[1:] == [
        "--file-selection", "--directory", "--title", "Select project directory",
        f"--filename={tmp_path}"]


def test_requirement_picker_limits_markdown_files(tmp_path):
    chosen = tmp_path / "requirement.md"
    chosen.write_text("# Requirement\n", encoding="utf-8")
    execute = runner(Completed(0, str(chosen)))
    result = pick_path("requirement_markdown", executable="zenity", runner=execute)
    assert result.path == str(chosen)
    argv = execute.calls[0][0]
    assert "--file-filter=Markdown | *.md" in argv
    assert "--directory" not in argv


def test_cancel_is_a_successful_observation(tmp_path):
    execute = runner(Completed(1))
    result = pick_path("archive_directory", executable="zenity", runner=execute)
    assert result.cancelled is True
    assert result.path is None


def test_failure_relative_or_wrong_kind_path_is_rejected(tmp_path):
    with pytest.raises(LaunchError):
        pick_path("project_directory", executable="zenity", runner=runner(Completed(5)))
    with pytest.raises(LaunchError):
        pick_path("project_directory", executable="zenity",
                  runner=runner(Completed(0, "relative/path")))
    with pytest.raises(LaunchError):
        pick_path("project_directory", executable="zenity",
                  runner=runner(Completed(0, str(tmp_path / "missing"))))
    file_path = tmp_path / "not-a-directory.md"
    file_path.write_text("x", encoding="utf-8")
    with pytest.raises(LaunchError):
        pick_path("project_directory", executable="zenity",
                  runner=runner(Completed(0, str(file_path))))
    directory = tmp_path / "dir"
    directory.mkdir()
    with pytest.raises(LaunchError):
        pick_path("requirement_markdown", executable="zenity",
                  runner=runner(Completed(0, str(directory))))


def test_missing_zenity_reports_desktop_prerequisite(tmp_path):
    with pytest.raises(LaunchError, match="zenity|desktop"):
        pick_path("project_directory", executable="orch-missing-zenity")
