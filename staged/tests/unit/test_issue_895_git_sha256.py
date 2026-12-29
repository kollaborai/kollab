"""Structured Git reads preserve the repository's object format."""

import subprocess
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor


@pytest.mark.asyncio
async def test_structured_git_reads_sha256_repository(tmp_path):
    subprocess.run(
        ["git", "init", "-q", "--object-format=sha256", str(tmp_path)], check=True
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.name", "Test"], check=True
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "test@example.invalid"],
        check=True,
    )
    (tmp_path / "tracked.txt").write_text("committed content")
    subprocess.run(["git", "-C", str(tmp_path), "add", "tracked.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "commit", "-qm", "sha256 commit"], check=True
    )

    executor = ToolExecutor(
        None, MagicMock(emit_with_hooks=AsyncMock(return_value={})), workspace=tmp_path
    )
    executor.set_bundle_scope(["git"])

    for action in ("status", "log", "diff", "show"):
        result = await executor.execute_tool(
            {"type": "git", "id": action, "action": action}
        )
        assert result.success, f"{action}: {result.error}"
    assert "committed content" in result.output
