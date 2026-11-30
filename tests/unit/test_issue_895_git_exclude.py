"""Structured Git status respects repository-local exclude patterns."""

import subprocess
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor


@pytest.mark.asyncio
@pytest.mark.parametrize("linked", [False, True], ids=["repository", "linked-worktree"])
async def test_status_honors_info_exclude(tmp_path, linked):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "--allow-empty",
            "-qm",
            "initial",
        ],
        check=True,
    )
    (repo / ".git" / "info" / "exclude").write_text("ignored.txt\n")
    root = repo
    if linked:
        root = tmp_path / "linked"
        subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "worktree",
                "add",
                "-q",
                "-b",
                "linked",
                str(root),
            ],
            check=True,
        )
    (root / "ignored.txt").write_text("ignored")
    (root / "visible.txt").write_text("visible")
    executor = ToolExecutor(
        None, MagicMock(emit_with_hooks=AsyncMock(return_value={})), workspace=root
    )
    executor.set_bundle_scope(["git"])

    result = await executor.execute_tool(
        {"type": "git", "id": "status", "action": "status"}
    )

    assert result.success, result.error
    assert "visible.txt" in result.output
    assert "ignored.txt" not in result.output


@pytest.mark.asyncio
async def test_terminal_grant_still_runs_git(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "visible.txt").write_text("visible")
    executor = ToolExecutor(
        None, MagicMock(emit_with_hooks=AsyncMock(return_value={})), workspace=tmp_path
    )
    executor.set_bundle_scope(["terminal"])

    result = await executor.execute_tool(
        {"type": "terminal", "id": "terminal", "command": "git status --short"}
    )

    assert result.success, result.error
    assert "visible.txt" in result.output
    assert result.metadata.get("scope_denied") is None
