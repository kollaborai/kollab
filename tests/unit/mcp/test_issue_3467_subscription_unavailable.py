"""A server without its advertised change stream cannot leave stale tools callable."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_refused_tool_subscription_does_not_publish_tools(monkeypatch, tmp_path):
    class Connection:
        initialized = False
        change_notifications_available = False

        def __init__(self, _name, _url):
            pass

        def set_tools_changed_handler(self, _handler):
            pass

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
        assert "one" not in integration.server_connections
        assert not integration.tool_registry
        assert integration.server_errors["one"] == "change_notifications_unavailable"
    finally:
        await integration.shutdown()
