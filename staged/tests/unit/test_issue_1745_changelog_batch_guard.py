"""Only generated batches carrying a release version change may edit changelogs."""

from pathlib import Path

import pytest

from tests.unit.test_issue_1745_changelog_namespaced_release_branch import (
    BASE,
    _git,
    changelog,
)


@pytest.mark.parametrize("change_pyproject_without_version_bump", [False, True])
def test_batch_branch_without_release_version_change_cannot_edit_changelog(
    tmp_path: Path, change_pyproject_without_version_bump: bool
) -> None:
    (tmp_path / "kollabor" / "updates").mkdir(parents=True)
    (tmp_path / "changes").mkdir()
    if change_pyproject_without_version_bump:
        (tmp_path / "pyproject.toml").write_text(
            '[project]\nname = "kollab"\nversion = "0.24.0"\n',
            encoding="utf-8",
        )
    for copy in changelog.COPIES:
        (tmp_path / copy).write_text(BASE, encoding="utf-8")

    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    if change_pyproject_without_version_bump:
        (tmp_path / "pyproject.toml").write_text(
            '[project]\nname = "kollab"\nversion = "0.24.0"\ndescription = "not a release"\n',
            encoding="utf-8",
        )
        _git(tmp_path, "add", "pyproject.toml")
    (tmp_path / "CHANGELOG.md").write_text(BASE + "\n- Unrelated direct edit (#3).\n")
    _git(tmp_path, "add", "CHANGELOG.md")
    _git(tmp_path, "commit", "-q", "-m", "unrelated change")

    result = changelog.main(
        ["check", "--diff-base", "HEAD~1", "--branch", "merge-flow/batch-ordinary"],
        root=tmp_path,
    )

    assert result != 0, "unrelated batch branch unexpectedly bypassed the release changelog guard"
