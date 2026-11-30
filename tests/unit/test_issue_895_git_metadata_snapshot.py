"""Structured Git snapshots stay isolated if workspace metadata changes mid-call."""

import asyncio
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
async def test_git_does_not_read_object_store_symlink_added_after_validation(
    tmp_path, monkeypatch
):
    private = tmp_path / "private"
    workspace = tmp_path / "workspace"
    _git("init", "-q", "-b", "main", str(private), cwd=tmp_path)
    _git(
        "-C", str(private), "-c", "user.name=Test", "-c",
        "user.email=test@example.invalid", "commit", "--allow-empty", "-qm",
        "PRIVATE_COMMIT_MARKER", cwd=tmp_path,
    )
    private_head = _git("-C", str(private), "rev-parse", "HEAD", cwd=tmp_path).stdout.strip()
    _git("-C", str(private), "repack", "-adq", cwd=tmp_path)

    _git("init", "-q", "-b", "main", str(workspace), cwd=tmp_path)
    (workspace / ".git" / "refs" / "heads" / "main").write_text(private_head + "\n")
    executor = ToolExecutor(
        None, MagicMock(emit_with_hooks=AsyncMock(return_value={})), workspace=workspace
    )
    executor.set_bundle_scope(["git"])

    original = tool_executor_module._workspace_git_dirs

    def add_symlink_after_validation(root):
        result = original(root)
        objects = root / ".git" / "objects"
        (objects / "pack").rename(objects / "pack.original")
        (objects / "pack").symlink_to(
            private / ".git" / "objects" / "pack", target_is_directory=True
        )
        return result

    monkeypatch.setattr(tool_executor_module, "_workspace_git_dirs", add_symlink_after_validation)
    result = await executor.execute_tool({"type": "git", "id": "race", "action": "log"})

    assert "PRIVATE_COMMIT_MARKER" not in result.output
