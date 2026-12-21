"""Workspace Git metadata replacement must not redirect structured reads."""

import shutil
import subprocess
from unittest.mock import AsyncMock, MagicMock

import pytest

import kollabor_agent.tool_executor as tool_executor_module
from kollabor_agent.tool_executor import ToolExecutor


def _git(*args, cwd):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    )


@pytest.mark.asyncio
async def test_git_does_not_read_replaced_dotgit_directory(tmp_path, monkeypatch):
    private = tmp_path / "private"
    workspace = tmp_path / "workspace"
    for path in (private, workspace):
        _git("init", "-q", "-b", "main", str(path), cwd=tmp_path)
    (private / "secret.txt").write_text("PRIVATE_DIRECTORY_SWAP_MARKER\n")
    _git(
        "-C", str(private), "-c", "user.name=Test", "-c",
        "user.email=test@example.invalid", "add", "secret.txt", cwd=tmp_path,
    )
    _git(
        "-C", str(private), "-c", "user.name=Test", "-c",
        "user.email=test@example.invalid", "commit", "-qm", "private", cwd=tmp_path,
    )
    executor = ToolExecutor(
        None, MagicMock(emit_with_hooks=AsyncMock(return_value={})), workspace=workspace
    )
    executor.set_bundle_scope(["git"])
    original = tool_executor_module._workspace_git_dirs

    def replace_dotgit_after_validation(root):
        result = original(root)
        (workspace / ".git").rename(workspace / ".git.validated")
        shutil.copytree(private / ".git", workspace / ".git")
        return result

    monkeypatch.setattr(
        tool_executor_module, "_workspace_git_dirs", replace_dotgit_after_validation
    )
    result = await executor.execute_tool({"type": "git", "id": "race", "action": "show"})

    assert not result.success
    assert "PRIVATE_DIRECTORY_SWAP_MARKER" not in result.output
    assert "PRIVATE_DIRECTORY_SWAP_MARKER" not in result.error
