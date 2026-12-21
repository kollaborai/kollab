"""A workspace cannot borrow another repository's linked-worktree admin directory."""

import subprocess
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor


def _git(*args, cwd):
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


@pytest.mark.asyncio
async def test_git_refuses_forged_linked_worktree_backlink(tmp_path):
    sibling = tmp_path / "sibling"
    sibling.mkdir()
    _git("init", "-q", "-b", "main", str(sibling), cwd=tmp_path)
    (sibling / "secret.txt").write_text("PRIVATE_REPOSITORY_CONTENT")
    _git("add", "secret.txt", cwd=sibling)
    _git("commit", "-qm", "private", cwd=sibling)

    workspace = tmp_path / "workspace"
    _git("worktree", "add", "-q", "-b", "linked", str(workspace), cwd=sibling)
    admin = (workspace / ".git").read_text().strip()[8:]
    (workspace / ".git").write_text(f"gitdir: {admin}\n")
    (tmp_path / admin / "gitdir").write_text(f"{workspace / '.git'}\n")

    executor = ToolExecutor(
        None, MagicMock(emit_with_hooks=AsyncMock(return_value={})), workspace=workspace
    )
    executor.set_bundle_scope(["git"])

    result = await executor.execute_tool(
        {"type": "git", "id": "forged-worktree", "action": "show"}
    )

    assert not result.success
    assert "PRIVATE_REPOSITORY_CONTENT" not in result.output
