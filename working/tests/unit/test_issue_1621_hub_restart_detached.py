"""Regression coverage for restarting detached Hub agents in place."""

import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.tool_executor import ToolExecutionResult
from plugins.hub.plugin import HubPlugin


@pytest.mark.asyncio
async def test_hub_restart_keeps_detached_mode_and_resumes_same_conversation(
    monkeypatch,
):
    from kollabor import binary, daemon

    plugin = HubPlugin.__new__(HubPlugin)
    plugin._identity = SimpleNamespace(identity="lapis")
    plugin._self_restart_requested = False
    plugin._self_restart_exec_started = False
    plugin.network_turn_open = lambda: False
    conversation = SimpleNamespace(
        current_session_id="session-1621",
        messages=[{"role": "user", "content": "keep this conversation"}],
        save_conversation=MagicMock(),
    )
    llm = SimpleNamespace(is_processing=False, conversation_manager=conversation)
    plugin.event_bus = SimpleNamespace(get_service=lambda name: llm if name == "llm_service" else None)
    plugin.shutdown = AsyncMock(return_value=True)
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setattr(sys, "argv", ["kollab", "--detached"])
    monkeypatch.setattr(binary, "kollab_argv", lambda: ["/opt/kollab"])
    monkeypatch.setattr(daemon, "wait_until_idle", AsyncMock(return_value=True))
    monkeypatch.setattr("plugins.hub.plugin.asyncio.sleep", AsyncMock())
    monkeypatch.setattr(plugin, "_self_restart_watchdog", AsyncMock())
    monkeypatch.setattr(plugin, "_perform_self_restart", AsyncMock())
    execvp = MagicMock()
    monkeypatch.setattr("plugins.hub.plugin.os.execvp", execvp)

    result = await plugin._handle_hub_restart_tool({"id": "tool-1621"})
    await plugin._restart_task

    assert isinstance(result, ToolExecutionResult)
    assert (result.tool_id, result.tool_type, result.success) == (
        "tool-1621",
        "hub_restart",
        True,
    )
    assert result.output == "lapis restarting..."
    conversation.save_conversation.assert_called_once_with()
    assert plugin._self_restart_cmd == ["/opt/kollab", "--detached"]
    assert os.environ[daemon.DETACHED_CHILD_ENV] == "1"
    assert os.environ[daemon.RESUME_SESSION_ENV] == "session-1621"
    execvp.assert_not_called()


@pytest.mark.asyncio
async def test_hub_restart_keeps_existing_non_detached_window_path(monkeypatch):
    from kollabor import daemon

    monkeypatch.delenv(daemon.DETACHED_CHILD_ENV, raising=False)  # the test may itself run under a detached agent
    plugin = HubPlugin.__new__(HubPlugin)
    plugin._identity = SimpleNamespace(identity="lapis")
    monkeypatch.setattr(sys, "argv", ["kollab", "--workspace", "/work"])
    queued = []

    def capture(coro):
        queued.append(coro)
        coro.close()
        return MagicMock()

    monkeypatch.setattr("plugins.hub.plugin.asyncio.ensure_future", capture)
    monkeypatch.setattr("plugins.hub.plugin.asyncio.create_task", capture)

    result = await plugin._handle_hub_restart_tool({"id": "window-tool"})

    assert isinstance(result, ToolExecutionResult)
    assert (result.tool_id, result.tool_type, result.success) == (
        "window-tool",
        "hub_restart",
        True,
    )
    assert plugin._self_restart_cmd == [
        sys.executable,
        "kollab",
        "--workspace",
        "/work",
    ]
    assert len(queued) == 2
