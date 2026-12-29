import subprocess

import pytest

from kollabor.code_service import git


def run_git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()




@pytest.fixture
def repo(tmp_path):
    run_git(tmp_path, "init", "-q")
    run_git(tmp_path, "config", "user.name", "Test")
    run_git(tmp_path, "config", "user.email", "test@example.com")
    (tmp_path / "file").write_text("base\n")
    run_git(tmp_path, "add", "file")
    run_git(tmp_path, "commit", "-qm", "base")
    for message in ("first", "second"):
        (tmp_path / "file").write_text(message)
        run_git(tmp_path, "stash", "push", "-qm", message)
    return tmp_path


@pytest.mark.asyncio
async def test_drop_requested_commit_only(repo):
    before = run_git(repo, "stash", "list", "--format=%H").splitlines()
    assert (await git._drop_stash(str(repo), {"stashCommit": before[1]}))["ok"]
    assert run_git(repo, "stash", "list", "--format=%H").splitlines() == before[:1]


@pytest.mark.asyncio
async def test_moved_stash_is_restored(repo, monkeypatch):
    before = run_git(repo, "stash", "list", "--format=%H").splitlines()
    original = git._git
    async def shifted(root, args, **kwargs):
        if args[:2] == ["stash", "drop"]:
            (repo / "file").write_text("new")
            run_git(repo, "stash", "push", "-qm", "new")
        return await original(root, args, **kwargs)
    monkeypatch.setattr(git, "_git", shifted)
    with pytest.raises(git.GitRequestError) as exc:
        await git._drop_stash(str(repo), {"stashCommit": before[0]})
    assert (exc.value.status, exc.value.code) == (409, "stash_moved")
    after = run_git(repo, "stash", "list", "--format=%H").splitlines()
    assert len(after) == 3
    assert set(before) < set(after)
