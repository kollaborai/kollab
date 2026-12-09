import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions


@pytest.mark.asyncio
async def test_disconnect_is_session_scoped_and_can_be_reconnected(monkeypatch):
    from kollabor.state.snapshots import McpServerInfo, McpSnapshot

    class MCPState:
        def __init__(self):
            self.settings_enabled = True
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
            self.settings_enabled = False

        async def disconnect_mcp_server(self, name):
            self.connected = False

        async def enable_mcp_server(self, name, *, persist=True):
            assert persist is False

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
    assert state.settings_enabled is True
    assert session.mcp_server_names == []
    snapshot = await sessions.get_session_mcp(session.session_id)
    assert snapshot["servers"]["server-a"]["status"] == "disconnected"
    assert snapshot["servers"]["server-a"]["tools"] == []

    connected = await sessions.connect_server(session.session_id, "server-a")
    assert connected["status"] == "connected"
    assert state.settings_enabled is True
