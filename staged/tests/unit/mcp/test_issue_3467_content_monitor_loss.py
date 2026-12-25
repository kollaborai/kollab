"""A content-only monitor outage must not disable unrelated tools."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_lost_content_only_subscription_keeps_tools_connected(monkeypatch, tmp_path):
    class Connection:
        initialized = False
        change_notifications_available = True
        tool_notifications_required = False

        def __init__(self, _name, _url):
            pass

        def set_tools_changed_handler(self, handler):
            self.changed = handler

        def set_tools_subscription_paused_handler(self, handler):
            self.paused = handler

        def set_tools_subscription_lost_handler(self, handler):
            self.lost = handler

        async def connect(self):
            return True

        async def initialize(self):
            self.initialized = True
            return True

        async def list_tools(self):
            return [{"name": "probe", "inputSchema": {"type": "object"}}]

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", Connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers = {"one": {"type": "http", "url": "https://one.invalid/mcp"}}
    try:
        await integration.connect_mcp_server("one")
        connection = integration.server_connections["one"]
        original = dict(integration.tool_registry)
        connection.change_notifications_available = False
        assert await connection.paused()
        await connection.lost()
        assert integration.server_connections["one"] is connection
        assert integration.tool_registry == original
        assert all(tool["enabled"] for tool in integration.tool_registry.values())
    finally:
        await integration.shutdown()
