"""Local MCP state disconnects one live connection without editing settings."""

from types import SimpleNamespace

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_disconnect_mcp_server_closes_connection_and_removes_its_tools():
    class Connection:
        initialized = True

        def __init__(self):
            self.closed = False

        async def close(self):
            self.closed = True

    connection = Connection()
    integration = MCPIntegration.__new__(MCPIntegration)
    integration.server_connections = {"memory": connection}
    integration.tool_registry = {
        "memory_read": {"server": "memory"},
        "other_search": {"server": "other"},
    }
    integration.mcp_servers = {
        "memory": {"enabled": True},
        "unrelated": {"enabled": True},
    }
    integration.session_servers = {}
    integration.event_bus = None
    integration._active_connections = set()
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)

    snapshot = await state.disconnect_mcp_server("memory")

    assert connection.closed is True
    assert "memory" not in integration.server_connections
    assert "memory_read" not in integration.tool_registry
    assert "other_search" in integration.tool_registry
    assert snapshot.servers[0].name == "memory"
    assert snapshot.servers[0].connected is False
    assert [server.name for server in snapshot.servers] == ["memory"]
