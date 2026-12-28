"""With the sandbox on, terminal input cannot cross into an unsandboxed process (#1037)."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor


@pytest.mark.asyncio
async def test_agent_terminal_send_refuses_an_unsandboxed_session():
    config = MagicMock()
    config.get = lambda key, default=None: (
        True if key == "tools.agent_shell_sandbox.enabled" else default
    )
    executor = ToolExecutor(MagicMock(), MagicMock(), config=config)
    plugin = MagicMock()
    plugin.get_session_status = AsyncMock(
        return_value={
            "success": True,
            "sandbox_state": "inactive",
            "network_access": False,
        }
    )
    executor.tmux_plugin = plugin

    result = await executor._execute_terminal_send(
        {
            "id": "send-1037",
            "session_name": "owner-shell",
            "text": "cat ~/.kollab/engine.token",
        }
    )

    assert not result.success
    assert "sandboxed agent terminal" in result.error
    plugin.send_to_session.assert_not_called()
