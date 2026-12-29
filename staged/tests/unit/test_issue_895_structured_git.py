"""The Git bundle capability is structured and never grants a shell."""

import subprocess
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.tool_call_contract import normalize_native_tool_call
from kollabor_agent.tool_definitions.git import git_tool
from kollabor_agent.tool_executor import ToolExecutor


@pytest.fixture
def git_executor(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    executor = ToolExecutor(None, MagicMock(emit_with_hooks=AsyncMock(return_value={})), workspace=tmp_path)
    executor.set_bundle_scope(["git"])
    return executor, tmp_path


def test_git_has_dedicated_schema_and_dispatch():
    assert git_tool.xml_tag_name == "git"
    assert git_tool.expose_native
    assert normalize_native_tool_call({"name": "git", "input": {"action": "status"}})["type"] == "git"
    assert "<terminal>" not in git_tool.to_markdown()


@pytest.mark.asyncio
async def test_git_status_and_terminal_scope(git_executor):
    executor, root = git_executor
    (root / "untracked").write_text("hello")
    result = await executor.execute_tool({"type": "git", "id": "1", "action": "status"})
    assert result.success, result.error
    assert "untracked" in result.output
    denied = await executor.execute_tool({"type": "terminal", "id": "2", "command": "git status"})
    assert not denied.success


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [
    {"action": "commit"},
    {"action": "status", "options": ["--ignored"]},
    {"action": "status", "command": "git status"},
    {"action": "status", "cwd": "/tmp"},
    {"action": "status --short"},
])
async def test_rejects_unrecognised_actions_and_arguments(git_executor, payload):
    executor, _ = git_executor
    result = await executor.execute_tool({"type": "git", "id": "3", **payload})
    assert not result.success


@pytest.mark.asyncio
async def test_hostile_git_configuration_and_environment_do_not_execute(git_executor, monkeypatch):
    executor, root = git_executor
    marker = root / "executed"
    subprocess.run(["git", "-C", str(root), "config", "core.fsmonitor", f"touch {marker}"], check=True)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.fsmonitor")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", f"touch {marker}")
    result = await executor.execute_tool({"type": "git", "id": "4", "action": "status"})
    assert result.success, result.error
    assert not marker.exists()
