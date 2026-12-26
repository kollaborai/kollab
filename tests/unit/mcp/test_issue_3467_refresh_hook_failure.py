"""A tool-refresh hook outage must not leave a misleading connected state."""

import pytest

from kollabor_agent import mcp_integration
from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_unregistration_hook_failure_disconnects_only_affected_server(monkeypatch, tmp_path):
    class EventBus:
        async def emit_with_hooks(self, event, _payload, **_kwargs):
            if event == EventType.MCP_TOOL_UNREGISTER:
                raise RuntimeError("fixture hook unavailable")

        def get_service(self, _name):
            return None

    class Connection:
        initialized = False

        def __init__(self, name, _url):
            self.name = name

        def set_tools_changed_handler(self, handler):
            self.changed = handler

        async def connect(self):
            return True

        async def initialize(self):
            self.initialized = True
            return True

        async def list_tools(self):
            return [{"name": self.name, "inputSchema": {"type": "object"}}]

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", Connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=EventBus())
    integration.mcp_servers = {
        "one": {"type": "http", "url": "https://one.invalid/mcp"},
        "two": {"type": "http", "url": "https://two.invalid/mcp"},
    }
    try:
        await integration.connect_mcp_server("one")
        await integration.connect_mcp_server("two")
        one, two = integration.server_connections["one"], integration.server_connections["two"]
        await one.changed()
        assert "one" not in integration.server_connections
        assert integration.server_connections["two"] is two
        assert {item["server"] for item in integration.tool_registry.values()} == {"two"}
        assert integration.server_errors["one"] == "tool_refresh_failed"
    finally:
        await integration.shutdown()
