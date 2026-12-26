"""Subscription loss during publication remains visible to status listeners."""

import asyncio

import pytest

from kollabor_agent import mcp_integration
from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_subscription_loss_during_tool_publication_emits_error(monkeypatch, tmp_path):
    events, lost_tasks = [], []
    connection = None

    class EventBus:
        async def emit_with_hooks(self, event, payload, **_kwargs):
            events.append(event)
            if event == EventType.MCP_TOOL_REGISTER and payload.get("mcp_tool_name") == "new-one":
                connection.change_notifications_available = False
                lost_tasks.append(asyncio.create_task(connection.lost()))

        def get_service(self, _name):
            return None

    class Connection:
        initialized = False
        change_notifications_available = True

        def __init__(self, _name, _url):
            self.names = ["old"]

        def set_tools_changed_handler(self, handler):
            self.changed = handler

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
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=EventBus())
    integration.mcp_servers = {"one": {"type": "http", "url": "https://one.invalid/mcp"}}
    try:
        await integration.connect_mcp_server("one")
        connection = integration.server_connections["one"]
        connection.names = ["new-one", "new-two"]
        await connection.changed()
        await asyncio.gather(*lost_tasks)
        assert EventType.MCP_SERVER_ERROR in events
        assert not integration.tool_registry
        assert integration.server_errors["one"] == "change_notifications_unavailable"
    finally:
        await integration.shutdown()
