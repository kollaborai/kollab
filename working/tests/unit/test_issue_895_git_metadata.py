"""Structured Git reads only the workspace's own repository, never a redirected one."""

import shutil
import subprocess
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor

PRIVATE_MARK = "PRIVATE_REPOSITORY_CONTENT"
OWN_MARK = "WORKSPACE_REPOSITORY_CONTENT"
ACTIONS = ("status", "log", "diff", "show")


def _git(*args, cwd):
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def _head(repo):
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _executor(root):
    executor = ToolExecutor(
        None, MagicMock(emit_with_hooks=AsyncMock(return_value={})), workspace=root
    )
    executor.set_bundle_scope(["git"])
    return executor


def _commit_own(repo):
    (repo / "tracked.txt").write_text(OWN_MARK)
    _git("add", "tracked.txt", cwd=repo)
    _git("commit", "-qm", "own", cwd=repo)


@pytest.fixture
def private(tmp_path):
    """Another repository on this machine, holding content no workspace may read."""
    repo = tmp_path / "private"
    _git("init", "-q", "-b", "main", str(repo), cwd=tmp_path)
    (repo / "private.txt").write_text(PRIVATE_MARK)
    _git("add", "private.txt", cwd=repo)
    _git("commit", "-qm", "private data", cwd=repo)
    return repo


def _plain_workspace(base):
    """A workspace that is its own repository, with no commits of its own."""
    workspace = base / "workspace"
    _git("init", "-q", "-b", "main", str(workspace), cwd=base)
    return workspace


def _branch_names_private_commit(workspace, private):
    (workspace / ".git" / "refs" / "heads" / "main").write_text(_head(private) + "\n")


def _pointer_to_sibling(base, private):
    workspace = base / "workspace"
    workspace.mkdir()
    (workspace / ".git").write_text(f"gitdir: {private / '.git'}\n")
    return workspace


def _pointer_to_sibling_worktree(base, private):
    _git("worktree", "add", "-q", "-b", "other", str(base / "other"), cwd=private)
    workspace = base / "workspace"
    workspace.mkdir()
    admin = private / ".git" / "worktrees" / "other"
    (workspace / ".git").write_text(f"gitdir: {admin}\n")
    return workspace


def _dotgit_symlink(base, private):
    workspace = base / "workspace"
    workspace.mkdir()
    (workspace / ".git").symlink_to(private / ".git", target_is_directory=True)
    return workspace


def _commondir(base, private):
    workspace = _plain_workspace(base)
    (workspace / ".git" / "commondir").write_text(f"{private / '.git'}\n")
    return workspace


def _objects_symlink(base, private):
    workspace = _plain_workspace(base)
    _branch_names_private_commit(workspace, private)
    shutil.rmtree(workspace / ".git" / "objects")
    (workspace / ".git" / "objects").symlink_to(
        private / ".git" / "objects", target_is_directory=True
    )
    return workspace


def _alternates_file(base, private):
    workspace = _plain_workspace(base)
    _branch_names_private_commit(workspace, private)
    alternates = workspace / ".git" / "objects" / "info" / "alternates"
    alternates.write_text(f"{private / '.git' / 'objects'}\n")
    return workspace


def _pack_symlink(base, private):
    _git("repack", "-adq", cwd=private)
    workspace = _plain_workspace(base)
    _branch_names_private_commit(workspace, private)
    shutil.rmtree(workspace / ".git" / "objects" / "pack")
    (workspace / ".git" / "objects" / "pack").symlink_to(
        private / ".git" / "objects" / "pack", target_is_directory=True
    )
    return workspace


def _index_symlink(base, private):
    workspace = _plain_workspace(base)
    (workspace / ".git" / "index").symlink_to(private / ".git" / "index")
    return workspace


def _info_symlink(base, private):
    (private / ".git" / "info" / "exclude").write_text("*.secret\n")
    workspace = _plain_workspace(base)
    shutil.rmtree(workspace / ".git" / "info")
    (workspace / ".git" / "info").symlink_to(private / ".git" / "info", target_is_directory=True)
    (workspace / "note.secret").write_text("untracked")
    return workspace


HOSTILE = {
    "pointer-to-sibling": _pointer_to_sibling,
    "pointer-to-sibling-worktree": _pointer_to_sibling_worktree,
    "dotgit-symlink": _dotgit_symlink,
    "commondir": _commondir,
    "objects-symlink": _objects_symlink,
    "alternates-file": _alternates_file,
    "pack-symlink": _pack_symlink,
    "index-symlink": _index_symlink,
    "info-symlink": _info_symlink,
}


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("build", list(HOSTILE.values()), ids=list(HOSTILE))
async def test_workspace_git_refuses_another_repository(tmp_path, private, build, action):
    workspace = build(tmp_path, private)

    result = await _executor(workspace).execute_tool(
        {"type": "git", "id": "hostile", "action": action}
    )

    assert not result.success, f"{action} accepted another repository: {result.output!r}"
    assert PRIVATE_MARK not in result.output


@pytest.mark.asyncio
async def test_plain_repository_reads_its_own_history(tmp_path):
    repo = tmp_path / "repo"
    _git("init", "-q", "-b", "main", str(repo), cwd=tmp_path)
    _commit_own(repo)

    result = await _executor(repo).execute_tool(
        {"type": "git", "id": "own", "action": "show"}
    )

    assert result.success, result.error
    assert OWN_MARK in result.output


@pytest.mark.asyncio
@pytest.mark.parametrize("relative", [False, True], ids=["absolute", "relative"])
async def test_linked_worktree_refuses_shared_repository_history(tmp_path, relative):
    repo = tmp_path / "repo"
    _git("init", "-q", "-b", "main", str(repo), cwd=tmp_path)
    _commit_own(repo)
    linked = tmp_path / "linked"
    _git("worktree", "add", "-q", "-b", "linked", str(linked), cwd=repo)
    if relative:
        (linked / ".git").write_text("gitdir: ../repo/.git/worktrees/linked\n")
        backlink = repo / ".git" / "worktrees" / "linked" / "gitdir"
        backlink.write_text("../../../../linked/.git\n")

    result = await _executor(linked).execute_tool(
        {"type": "git", "id": "own", "action": "show"}
    )

    assert not result.success
    assert OWN_MARK not in result.output
