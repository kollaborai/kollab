"""The file API must not expose files under Git metadata directories."""

import pytest

from kollabor.code_service.files import read_file
from kollabor.code_service.settings import CodeSettings


@pytest.mark.parametrize("path", [".git/private.txt", "nested/.git/objects/private.txt", ".git/missing.txt"])
def test_git_paths_are_refused(tmp_path, path):
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    if not path.endswith("missing.txt"):
        target.write_text("synthetic-marker")

    result = read_file(str(tmp_path), {"path": path})

    assert result.status_code == 403
    assert "synthetic-marker" not in str(result.content)


def test_git_symlink_aliases_are_refused(tmp_path):
    git = tmp_path / ".git"
    git.mkdir()
    (git / "private.txt").write_text("synthetic-marker")
    (tmp_path / "alias").symlink_to(git, target_is_directory=True)
    (tmp_path / "ordinary.txt").write_text("ordinary")
    (git / "outside-link.txt").symlink_to(tmp_path / "ordinary.txt")

    for path in ("alias/private.txt", ".git/outside-link.txt"):
        result = read_file(str(tmp_path), {"path": path}, CodeSettings(follow_symlinks=True))
        assert result.status_code == 403
        assert "synthetic-marker" not in str(result.content)


def test_non_git_paths_remain_readable(tmp_path):
    target = tmp_path / ".github" / "café.txt"
    target.parent.mkdir()
    target.write_text("hello")

    result = read_file(str(tmp_path), {"path": ".github/café.txt"})

    assert result.status_code == 200
    assert result.content["data"]["content"] == "hello"
