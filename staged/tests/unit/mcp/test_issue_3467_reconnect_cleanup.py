"""Failed closes must not leave executable tools behind."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_failed_reconnect_retires_existing_tools(monkeypatch, tmp_path):
    starts = []

    class Connection:
        initialized = False

        def __init__(self, name, _url):
            self.name = name
            starts.append(name)

        async def connect(self):
            return True

        async def initialize(self):
            self.initialized = True
            return True

        async def list_tools(self):
            return [{"name": "probe", "inputSchema": {"type": "object"}}]

        async def close(self):
            raise RuntimeError("fixture server still running")

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", Connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers = {"one": {"type": "http", "url": "https://one.invalid/mcp"}}
    try:
        await integration.connect_mcp_server("one")
        assert integration.tool_registry
        await integration._connect_and_list_tools("one", "https://one.invalid/mcp")
        assert starts == ["one"]
        assert integration.server_errors["one"] == "server_stop_failed"
        assert not integration.tool_registry
        assert "one" not in integration.server_connections
    finally:
        await integration.shutdown()
