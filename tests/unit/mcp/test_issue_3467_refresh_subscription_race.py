"""A lost subscription must not publish a concurrent refresh."""

import asyncio

import pytest

from kollabor_agent import mcp_integration
from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_subscription_loss_during_refresh_does_not_publish_new_tools(monkeypatch, tmp_path):
    waiting, release = asyncio.Event(), asyncio.Event()
    published_after_loss = []
    connection = None

    class EventBus:
        async def emit_with_hooks(self, event, payload, **_kwargs):
            if (
                event == EventType.MCP_TOOL_REGISTER
                and connection
                and connection.change_notifications_available is False
            ):
                published_after_loss.append(payload["tool_name"])

        def get_service(self, _name):
            return None

    class Connection:
        initialized = False
        change_notifications_available = True
        count = 0

        def __init__(self, _name, _url):
            pass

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
            self.count += 1
            if self.count > 1:
                waiting.set()
                await release.wait()
            return [{"name": "probe", "inputSchema": {"type": "object"}}]

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", Connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=EventBus())
    integration.mcp_servers = {"one": {"type": "http", "url": "https://one.invalid/mcp"}}
    try:
        await integration.connect_mcp_server("one")
        connection = integration.server_connections["one"]
        refresh = asyncio.create_task(connection.changed())
        await waiting.wait()
        connection.change_notifications_available = False
        lost = asyncio.create_task(connection.lost())
        release.set()
        await asyncio.gather(refresh, lost)
        assert not published_after_loss
        assert not integration.tool_registry
        assert integration.server_errors["one"] == "change_notifications_unavailable"
    finally:
        release.set()
        await integration.shutdown()
