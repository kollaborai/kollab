"""A lost change stream retires tools instead of keeping stale permissions."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_lost_tool_subscription_retires_only_that_server(monkeypatch, tmp_path):
    class Connection:
        initialized = False
        change_notifications_available = True

        def __init__(self, name, _url):
            self.server_name = name

        def set_tools_changed_handler(self, _handler):
            pass

        def set_tools_subscription_lost_handler(self, handler):
            self.lost = handler

        async def connect(self):
            return True

        async def initialize(self):
            self.initialized = True
            return True

        async def list_tools(self):
            return [{"name": self.server_name, "inputSchema": {"type": "object"}}]

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", Connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers = {
        "one": {"type": "http", "url": "https://one.invalid/mcp"},
        "two": {"type": "http", "url": "https://two.invalid/mcp"},
    }
    try:
        await integration.connect_mcp_server("one")
        await integration.connect_mcp_server("two")
        one, two = integration.server_connections["one"], integration.server_connections["two"]
        assert callable(getattr(one, "lost", None))
        await one.lost()
        assert "one" not in integration.server_connections
        assert integration.server_connections["two"] is two
        assert {item["server"] for item in integration.tool_registry.values()} == {"two"}
        assert integration.server_errors["one"] == "change_notifications_unavailable"
    finally:
        await integration.shutdown()
