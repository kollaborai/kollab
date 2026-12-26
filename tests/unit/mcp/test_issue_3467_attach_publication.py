"""An attach must still own its server when tools are published."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_events.models import EventType


@pytest.mark.asyncio
@pytest.mark.parametrize("interference", ["expiry", "change"])
async def test_attach_rechecks_ownership_before_publication(monkeypatch, tmp_path, interference):
    clock = [0.0]
    events = []

    class Bus:
        async def emit_with_hooks(self, event, _payload, **_kwargs):
            events.append(event)
            if event == EventType.MCP_SERVER_CONNECTED:
                if interference == "expiry":
                    clock[0] = 10.0
                else:
                    async def change():
                        integration.session_servers["fixture"] = {"enabled": False}

                    await asyncio.create_task(change())

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path, event_bus=Bus())
    integration._mcp_mutations._now = lambda: clock[0]
    connection = Connection()
    integration._active_connections.add(connection)
    operation = integration._mcp_mutations.begin(["fixture"], lifetime=10, preserve_expired=True)

    with integration._mcp_mutations.own(operation, "fixture"):
        with pytest.raises(ValueError, match="no longer|changed"):
            await integration._publish_mcp_tools(
                "fixture", "https://fixture.invalid/mcp", connection,
                [{"name": "probe", "inputSchema": {"type": "object"}}],
                integration._connection_generation, True,
            )

    assert "fixture" not in integration.server_connections
    assert not integration.tool_registry
    assert not integration._pending_tool_aliases
    assert EventType.MCP_TOOL_REGISTER not in events
    assert EventType.MCP_SERVER_DISCONNECT in events
    connection.close.assert_awaited_once()
    if interference == "change":
        assert integration.session_servers["fixture"]["enabled"] is False


@pytest.mark.asyncio
async def test_child_task_cannot_publish_using_inherited_attach_scope(monkeypatch, tmp_path):
    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    connection = Connection()
    integration._active_connections.add(connection)
    operation = integration._mcp_mutations.begin(["fixture"], lifetime=10)
    with integration._mcp_mutations.own(operation, "fixture"):
        task = asyncio.create_task(integration._publish_mcp_tools(
            "fixture", "https://fixture.invalid/mcp", connection,
            [{"name": "probe", "inputSchema": {"type": "object"}}],
            integration._connection_generation, True,
        ))
        with pytest.raises(ValueError, match="no longer"):
            await task

    assert "fixture" not in integration.server_connections
    assert not integration.tool_registry
    assert not integration._pending_tool_aliases
    connection.close.assert_awaited_once()
