"""Reload must not forget a server that failed to stop during shutdown."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_shutdown_failure_blocks_a_second_server_start(monkeypatch, tmp_path):
    starts = []
    allow_stop = {"value": False}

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
            if not allow_stop["value"]:
                raise RuntimeError("fixture server still running")
            self.initialized = False

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", Connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers = {"one": {"type": "http", "url": "https://one.invalid/mcp"}}
    try:
        await integration.connect_mcp_server("one")
        await integration.shutdown()
        assert integration.server_errors["one"] == "server_stop_failed"
        await integration.connect_mcp_server("one")
        assert starts == ["one"]
        allow_stop["value"] = True
        await integration.connect_mcp_server("one")
        assert starts == ["one", "one"]
    finally:
        allow_stop["value"] = True
        await integration.shutdown()
