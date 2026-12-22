"""The agent shell OS sandbox is opt-in, and Trust All always runs without it (#1947)."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor
from kollabor_config.loader import ConfigLoader


@pytest.fixture(autouse=True)
def isolated_user_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")


def _config(values: dict) -> MagicMock:
    config = MagicMock()
    config.get = lambda key, default=None: values.get(key, default)
    return config


def _executor(workspace: Path, values: dict, *, tmux: bool) -> ToolExecutor:
    event_bus = MagicMock()
    event_bus.emit_with_hooks = AsyncMock(return_value=None)
    tmux_plugin = None
    if tmux:
        tmux_plugin = MagicMock()
        tmux_plugin.execute_foreground = AsyncMock(
            return_value={"success": True, "output": "ok", "error": "", "exit_code": 0}
        )
        tmux_plugin.execute_background = AsyncMock(
            return_value={"success": True, "message": "started", "session_name": "s"}
        )
    return ToolExecutor(
        mcp_integration=MagicMock(),
        event_bus=event_bus,
        terminal_timeout=10,
        workspace=workspace,
        config=_config(values),
        tmux_plugin=tmux_plugin,
    )


async def _terminal(executor: ToolExecutor, **extra):
    return await executor.execute_tool(
        {"type": "terminal", "id": "t1", "command": "echo hi", **extra}
    )


ON = {"tools.agent_shell_sandbox.enabled": True}
CASES = [
    # config, trust_all, sandbox expected
    ({}, False, False),
    ({}, True, False),
    (ON, False, True),
    (ON, True, False),
    ({"tools.agent_shell_sandbox.enabled": "yes"}, False, False),
]


def test_default_config_leaves_the_sandbox_off():
    tools = ConfigLoader.get_base_config(MagicMock())["tools"]

    assert tools["agent_shell_sandbox"]["enabled"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("values, trust_all, expected", CASES)
@pytest.mark.parametrize("background", [False, True])
async def test_terminal_plugin_gets_the_sandbox_only_when_on_and_not_trust_all(
    tmp_path, values, trust_all, expected, background
):
    executor = _executor(tmp_path, values, tmux=True)
    executor.trust_all = trust_all

    result = await _terminal(executor, background=background)

    assert result.success, result.error
    call = (
        executor.tmux_plugin.execute_background
        if background
        else executor.tmux_plugin.execute_foreground
    )
    assert call.await_args.kwargs["agent_sandbox"] is expected


@pytest.mark.asyncio
@pytest.mark.parametrize("values, trust_all, expected", CASES)
async def test_plain_shell_gets_the_sandbox_only_when_on_and_not_trust_all(
    tmp_path, values, trust_all, expected
):
    executor = _executor(tmp_path, values, tmux=False)
    executor.trust_all = trust_all
    seen = []

    async def run(command, **kwargs):
        seen.append(executor.agent_shell_executor.agent_sandbox)
        result = MagicMock(success=True, stdout="ok", stderr="", error="", exit_code=0)
        result.execution_time = 0.0
        return result

    executor.agent_shell_executor.run = run

    await _terminal(executor)

    assert seen == [expected]


@pytest.mark.asyncio
async def test_default_terminal_command_really_runs_unsandboxed(tmp_path):
    """With defaults a command can write outside its run folder, as before 0.25."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.txt"
    executor = _executor(workspace, {}, tmux=False)

    result = await _terminal(executor, command=f"echo hi > {outside} && echo wrote")

    assert result.success, result.error
    assert outside.read_text().strip() == "hi"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "values, session_state, allowed",
    [
        ({}, "inactive", True),
        (ON, "inactive", False),
        (ON, "active", True),
    ],
)
async def test_session_input_needs_a_sandboxed_session_only_when_the_sandbox_is_on(
    tmp_path, values, session_state, allowed
):
    executor = _executor(tmp_path, values, tmux=True)
    executor.tmux_plugin.get_session_status = AsyncMock(
        return_value={"success": True, "sandbox_state": session_state}
    )
    executor.tmux_plugin.send_to_session = MagicMock(
        return_value={"success": True, "message": "sent"}
    )

    result = await executor.execute_tool(
        {"type": "terminal_send", "id": "s1", "session_name": "build", "text": "y\n"}
    )

    assert result.success is allowed, result.error
    assert executor.tmux_plugin.send_to_session.called is allowed
