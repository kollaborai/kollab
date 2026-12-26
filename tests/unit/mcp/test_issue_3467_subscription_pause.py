"""A recovering subscription cannot leave previously exposed tools available."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_recovering_subscription_hides_tools_until_refreshed(monkeypatch, tmp_path):
    class Connection:
        initialized = False
        change_notifications_available = True

        def __init__(self, name, _url):
            self.name = name
            self.names = ["old"] if name == "one" else ["sibling"]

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
            return [{"name": name, "inputSchema": {"type": "object"}} for name in self.names]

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
        assert callable(getattr(one, "paused", None))
        one.change_notifications_available = False
        assert await one.paused()
        assert integration.server_connections["one"] is one
        assert integration.server_connections["two"] is two
        assert {item["server"] for item in integration.tool_registry.values()} == {"two"}
        assert integration.server_errors["one"] == "change_notifications_recovering"
        one.names = ["new"]
        one.change_notifications_available = True
        await one.changed()
        assert {(item["server"], item["remote_name"]) for item in integration.tool_registry.values()} == {
            ("one", "new"), ("two", "sibling")
        }
        assert "one" not in integration.server_errors
    finally:
        await integration.shutdown()
