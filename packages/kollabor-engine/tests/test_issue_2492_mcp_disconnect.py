"""Session MCP disconnect must close only that daemon's live server connection."""

import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions

from kollabor.state.snapshots import McpServerInfo, McpSnapshot


class _SessionMcpState:
    def __init__(self, manager):
        self.manager = manager
        self.connected = True
        self.tool_names = ["memory_read", "memory_write"]

    async def get_mcp_state(self):
        tools = self.tool_names if self.connected else []
        return McpSnapshot(
            total_servers=1,
            total_tools=len(tools),
            connected_servers=int(self.connected),
            servers=[
                McpServerInfo(
                    name="memory",
                    enabled=True,
                    connected=self.connected,
                    tool_count=len(tools),
                    tools=tools,
                )
            ],
        )

    async def disconnect_mcp_server(self, name):
        assert name == "memory"
        self.connected = False
        self.tool_names = []
        return await self.get_mcp_state()

    async def enable_mcp_server(self, name, *, persist=True):
        assert name == "memory"
        assert persist is False
        return await self.get_mcp_state()

    async def reload_mcp_servers(self):
        self.connected = True
        self.tool_names = ["memory_read", "memory_write"]
        return await self.get_mcp_state()

    async def disable_mcp_server(self, name):
        result = self.manager.disable_server(name)
        assert result["success"]
        return await self.get_mcp_state()


@pytest.mark.asyncio
async def test_disconnect_closes_session_connection_without_changing_saved_settings(
    tmp_path, monkeypatch
):
    from kollabor_agent import MCPManager

    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    manager.save_config(
        {"servers": {"memory": {"command": "memory-server", "enabled": True}}}
    )
    state = _SessionMcpState(manager)
    session = SimpleNamespace(
        session_id="session-2492",
        state=state,
        _mcp_lock=asyncio.Lock(),
        mcp_server_names=["memory"],
    )
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session-2492": session})
    monkeypatch.setattr(
        sessions,
        "_mcp_snapshot",
        lambda current: current.state.get_mcp_state(),
    )

    result = await sessions.disconnect_server("session-2492", "memory")
    snapshot = await sessions.get_session_mcp("session-2492")

    assert result["status"] == "disconnected"
    assert result["tools_removed"] == 2
    assert snapshot["servers"]["memory"]["status"] == "disconnected"
    assert snapshot["total_tools"] == 0
    assert manager.load_config()["servers"]["memory"]["enabled"] is True

    reconnect = await sessions.connect_server("session-2492", "memory")
    assert reconnect["status"] == "connected"
    assert reconnect["tools"] == ["memory_read", "memory_write"]
    assert manager.load_config()["servers"]["memory"]["enabled"] is True
