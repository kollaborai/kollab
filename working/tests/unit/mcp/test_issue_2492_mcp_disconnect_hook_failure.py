import pytest

from kollabor_agent.mcp_integration import MCPIntegration


class _Connection:
    def __init__(self):
        self.closed = False

    async def close(self):
        self.closed = True


class _RaisingEventBus:
    async def emit_with_hooks(self, *args, **kwargs):
        raise RuntimeError("hook backend unavailable")


def _integration_with_connection(connection):
    integration = MCPIntegration.__new__(MCPIntegration)
    integration.mcp_servers = {"server-a": {"enabled": True}}
    integration.session_servers = {}
    integration.server_connections = {"server-a": connection}
    integration._active_connections = {connection}
    integration.tool_registry = {"read": {"server": "server-a"}}
    integration.event_bus = _RaisingEventBus()
    return integration


@pytest.mark.asyncio
async def test_disconnect_cleans_connection_and_tools_when_hook_raises():
    connection = _Connection()
    integration = _integration_with_connection(connection)

    with pytest.raises(RuntimeError, match="hook backend unavailable"):
        await integration.disconnect_mcp_server("server-a")

    assert connection.closed is True
    assert connection not in integration._active_connections
    assert integration.session_servers["server-a"]["enabled"] is False
    assert "read" not in integration.tool_registry


@pytest.mark.asyncio
async def test_shutdown_closes_connection_when_disconnect_hook_raises():
    connection = _Connection()
    integration = _integration_with_connection(connection)

    await integration.shutdown()

    assert connection.closed is True
    assert integration.server_connections == {}
    assert integration._active_connections == set()
    assert integration.tool_registry == {}
