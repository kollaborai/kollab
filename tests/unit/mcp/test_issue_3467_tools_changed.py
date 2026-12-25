"""A live tool-list change updates only its owning server without a restart."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_tool_list_change_refreshes_the_connected_server(monkeypatch, tmp_path):
    starts, connections = [], {}

    class Connection:
        initialized = False

        def __init__(self, name, _url):
            self.server_name = name
            self.names = ["old"] if name == "first" else ["sibling"]
            self.on_tools_changed = None
            connections[name] = self
            starts.append(name)

        def set_tools_changed_handler(self, handler):
            self.on_tools_changed = handler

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
        "first": {"type": "http", "url": "https://first.invalid/mcp"},
        "second": {"type": "http", "url": "https://second.invalid/mcp"},
    }
    try:
        await integration.connect_mcp_server("first")
        await integration.connect_mcp_server("second")
        sibling = integration.server_connections["second"]
        first = connections["first"]
        first.names = ["new"]
        assert callable(first.on_tools_changed)
        await first.on_tools_changed()
        assert {(item["server"], item["remote_name"]) for item in integration.tool_registry.values()} == {
            ("first", "new"), ("second", "sibling")
        }
        assert integration.server_connections["first"] is first
        assert integration.server_connections["second"] is sibling
        assert starts == ["first", "second"]
    finally:
        await integration.shutdown()
