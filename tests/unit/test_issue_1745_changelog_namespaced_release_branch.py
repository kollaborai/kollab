"""A namespaced release branch can update the release changelog copies."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "changelog.py"
_spec = importlib.util.spec_from_file_location("changelog_script", SCRIPT)
changelog = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(changelog)

BASE = """# Changelog

## [Unreleased]

### Fixed
- Existing fix (#1).
"""


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-c",
            "user.email=test@example.com",
            "-c",
            "user.name=test",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.hooksPath=/dev/null",
            *args,
        ],
        cwd=root,
        check=True,
        capture_output=True,
    )


@pytest.mark.parametrize(
    "branch",
    ["codex/release-20261201", "merge-flow/batch-20261201-194349"],
)
def test_check_allows_release_branches_direct_edits(tmp_path: Path, branch: str) -> None:
    (tmp_path / "kollabor" / "updates").mkdir(parents=True)
    (tmp_path / "changes").mkdir()
    if branch.startswith("merge-flow/batch-"):
        (tmp_path / "pyproject.toml").write_text(
            '[project]\nname = "kollab"\nversion = "0.23.0"\n',
            encoding="utf-8",
        )
    for copy in changelog.COPIES:
        (tmp_path / copy).write_text(BASE, encoding="utf-8")

    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    if branch.startswith("merge-flow/batch-"):
        (tmp_path / "pyproject.toml").write_text(
            '[project]\nname = "kollab"\nversion = "0.24.0"\n',
            encoding="utf-8",
        )
    (tmp_path / "CHANGELOG.md").write_text(
        BASE.replace("- Existing fix (#1).", "- Existing fix (#1).\n- Release fix (#2)."),
        encoding="utf-8",
    )
    _git(tmp_path, "commit", "-q", "-am", "prepare release changelog")

    assert (
        changelog.main(
            ["check", "--diff-base", "HEAD~1", "--branch", branch],
            root=tmp_path,
        )
        == 0
    )
