import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions

from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_disconnect_is_session_scoped_and_can_be_reconnected(monkeypatch, tmp_path):
    from kollabor.state.snapshots import McpServerInfo, McpSnapshot
    from kollabor_agent import MCPManager

    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    manager.save_config({"servers": {"server-a": {"enabled": True}}})

    class MCPState:
        @property
        def settings_enabled(self):
            return manager.load_config()["servers"]["server-a"]["enabled"]

        def __init__(self):
            self.connected = True

        async def get_mcp_state(self):
            server = McpServerInfo(
                name="server-a",
                enabled=self.settings_enabled,
                connected=self.connected,
                tool_count=2 if self.connected else 0,
                tools=[{"name": "read"}, {"name": "write"}] if self.connected else [],
            )
            return McpSnapshot(
                total_servers=1,
                connected_servers=int(self.connected),
                total_tools=server.tool_count,
                servers=[server],
            )

        async def disable_mcp_server(self, name):
            manager.disable_server(name)

        async def disconnect_mcp_server(self, name):
            self.connected = False

        async def enable_mcp_server(self, name, *, persist=True):
            assert persist is False

        async def connect_mcp_server(self, name):
            self.connected = True

        async def reload_mcp_servers(self):
            self.connected = True

    state = MCPState()
    session = SimpleNamespace(
        session_id="issue-2492",
        state=state,
        _mcp_lock=asyncio.Lock(),
        mcp_server_names=["server-a"],
    )
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {session.session_id: session})

    disconnected = await sessions.disconnect_server(session.session_id, "server-a")

    assert disconnected["status"] == "disconnected"
    assert disconnected["tools_removed"] == 2
    assert manager.load_config()["servers"]["server-a"]["enabled"] is True
    assert session.mcp_server_names == []
    snapshot = await sessions.get_session_mcp(session.session_id)
    assert snapshot["servers"]["server-a"]["status"] == "disconnected"

    connected = await sessions.connect_server(session.session_id, "server-a")
    assert connected["status"] == "connected"
    assert manager.load_config()["servers"]["server-a"]["enabled"] is True


@pytest.mark.asyncio
async def test_integration_disconnect_closes_connection_and_drops_tools(monkeypatch):
    class Connection:
        def __init__(self):
            self.closed = False

        async def close(self):
            self.closed = True

    integration = MCPIntegration.__new__(MCPIntegration)
    integration.mcp_servers = {"server-a": {"command": "server", "enabled": True}}
    integration.session_servers = {}
    integration.tool_registry = {
        "read": {"server": "server-a"},
        "other": {"server": "server-b"},
    }
    connection = Connection()
    integration.server_connections = {"server-a": connection}
    integration._active_connections = {connection}
    integration.event_bus = None
    refreshed = False

    async def refresh():
        nonlocal refreshed
        refreshed = True

    monkeypatch.setattr(integration, "_refresh_native_tools_after_reload", refresh)

    await integration.disconnect_mcp_server("server-a")

    assert connection.closed is True
    assert "server-a" not in integration.server_connections
    assert connection not in integration._active_connections
    assert integration.tool_registry == {"other": {"server": "server-b"}}
    assert integration.session_servers["server-a"]["enabled"] is False
    assert integration.mcp_servers["server-a"]["enabled"] is True
    assert refreshed is True
