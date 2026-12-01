"""Only generated batches carrying a release version change may edit changelogs."""

from pathlib import Path

from tests.unit.test_issue_1745_changelog_namespaced_release_branch import (
    BASE,
    _git,
    changelog,
)


def test_batch_branch_without_release_version_change_cannot_edit_changelog(
    tmp_path: Path,
) -> None:
    (tmp_path / "kollabor" / "updates").mkdir(parents=True)
    (tmp_path / "changes").mkdir()
    for copy in changelog.COPIES:
        (tmp_path / copy).write_text(BASE, encoding="utf-8")

    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    (tmp_path / "CHANGELOG.md").write_text(BASE + "\n- Unrelated direct edit (#3).\n")
    _git(tmp_path, "add", "CHANGELOG.md")
    _git(tmp_path, "commit", "-q", "-m", "unrelated change")

    result = changelog.main(
        ["check", "--diff-base", "HEAD~1", "--branch", "merge-flow/batch-ordinary"],
        root=tmp_path,
    )

    assert result != 0, "unrelated batch branch unexpectedly bypassed the release changelog guard"
