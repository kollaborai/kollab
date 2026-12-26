"""Agent-local attach cleanup covers expiry at the real publication boundary."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_expiry_during_connection_hook_never_exposes_tools(monkeypatch, tmp_path):
    clock = [0.0]
    registered = []

    class Bus:
        async def emit_with_hooks(self, event, _payload, **_kwargs):
            if event == EventType.MCP_SERVER_CONNECTED:
                clock[0] = 7200.0
            if event == EventType.MCP_TOOL_REGISTER:
                registered.append(event)

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path, event_bus=Bus())
    integration._mcp_mutations._now = lambda: clock[0]
    integration.mcp_servers["fixture"] = {
        "type": "http", "url": "https://fixture.invalid/mcp", "enabled": True,
    }
    connection = Connection()

    async def discover(name, command, *_args):
        integration._active_connections.add(connection)
        return await integration._publish_mcp_tools(
            name, command, connection,
            [{"name": "probe", "inputSchema": {"type": "object"}}],
            integration._connection_generation, True,
        )

    monkeypatch.setattr(integration, "_connect_and_list_tools_unlocked", discover)
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    operation = await state.begin_mcp_attach(["fixture"])
    with pytest.raises(ValueError, match="no longer"):
        await state.attach_mcp_server(operation, "fixture")

    assert "fixture" not in integration.server_connections
    assert "fixture" not in integration.session_servers
    assert not integration.tool_registry
    assert not registered
    assert not integration._mcp_mutations.expired_operations()
    connection.close.assert_awaited_once()
