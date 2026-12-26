"""A failed attach must not undo a later direct agent action."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


class AttachRollbackRace(AssertionError):
    """A rollback changed state that a later agent action owns."""


@pytest.mark.xfail(strict=True, raises=AttachRollbackRace, reason="Attach rollback loses a later disconnect")
@pytest.mark.asyncio
async def test_failed_attach_preserves_later_direct_disconnect(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["example"] = {
        "type": "http", "url": "https://fixture.invalid/mcp", "enabled": True,
    }
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    previous = await state.capture_mcp_overrides(["example"])
    # Model the first successful step of an attach that later fails.
    integration.session_servers["example"] = {"enabled": True}
    await integration.disconnect_mcp_server("example")
    assert integration.session_servers["example"]["enabled"] is False

    await state.restore_mcp_overrides(previous)

    if integration.session_servers.get("example", {}).get("enabled") is not False:
        raise AttachRollbackRace("Rollback erased the later disconnect")


@pytest.mark.xfail(strict=True, raises=AttachRollbackRace, reason="Attach rollback closes a later reconnect")
@pytest.mark.asyncio
async def test_failed_attach_preserves_later_reconnect_with_same_setting(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["example"] = {
        "type": "http", "url": "https://fixture.invalid/mcp", "enabled": True,
    }
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    async def connect(name):
        integration.server_connections[name] = Connection()

    integration._connect_mcp_server_without_reload = connect
    previous = await state.capture_mcp_overrides(["example"])
    try:
        await state.connect_mcp_server("example")
        first = integration.server_connections["example"]
        await state.disconnect_mcp_server("example")
        await state.connect_mcp_server("example")
        later = integration.server_connections["example"]
        assert later is not first
        assert integration.session_servers["example"]["enabled"] is True

        await state.restore_mcp_overrides(previous)

        if integration.server_connections.get("example") is not later:
            raise AttachRollbackRace("Rollback removed the later connection")
        later.close.assert_not_awaited()
    finally:
        await integration.shutdown()
