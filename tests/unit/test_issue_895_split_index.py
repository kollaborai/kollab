"""Structured Git status supports repositories using a split index."""

import subprocess
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor


@pytest.mark.asyncio
async def test_status_supports_split_index(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "core.splitIndex", "true"],
        check=True,
    )
    (tmp_path / "tracked.txt").write_text("content")
    subprocess.run(["git", "-C", str(tmp_path), "add", "tracked.txt"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(tmp_path),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "initial",
        ],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "update-index", "--split-index"], check=True
    )
    (tmp_path / "untracked.txt").write_text("new")
    executor = ToolExecutor(
        None, MagicMock(emit_with_hooks=AsyncMock(return_value={})), workspace=tmp_path
    )

    result = await executor.execute_tool({"type": "git", "id": "status", "action": "status"})

    assert result.success, result.error
    assert "untracked.txt" in result.output
