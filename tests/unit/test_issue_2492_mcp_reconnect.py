"""A chat's disconnected MCP server stays in its snapshot, so Connect can find it (#2492)."""

from types import SimpleNamespace

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_engine.routes.sessions import _find_server


@pytest.mark.asyncio
async def test_disconnected_server_stays_in_the_chat_snapshot():
    class Connection:
        initialized = True

        async def close(self):
            return None

    async def refresh():
        return None

    connection = Connection()
    integration = MCPIntegration.__new__(MCPIntegration)
    integration.mcp_servers = {
        "memory": {"command": "server", "enabled": True},
        "unrelated": {"command": "other", "enabled": True},
    }
    integration.session_servers = {}
    integration.server_connections = {"memory": connection}
    integration._active_connections = {connection}
    integration.tool_registry = {"memory_read": {"server": "memory"}}
    integration.event_bus = None
    integration._refresh_native_tools_after_reload = refresh
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)

    await state.disconnect_mcp_server("memory")
    snapshot = await state.get_mcp_state()

    server = _find_server(snapshot, "memory")
    assert server is not None
    assert server.connected is False
    assert server.tool_count == 0
    assert [listed.name for listed in snapshot.servers] == ["memory"]
