"""A failed grant revocation leaves old tools disabled until recovery."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_tool_change_recovers_after_grant_revocation_failure(monkeypatch, tmp_path):
    ready = {"value": False}

    class Service:
        async def revoke_disconnected_mcp_grants(self, _name):
            if not ready["value"]:
                raise RuntimeError("fixture scope service unavailable")

    class EventBus:
        async def emit_with_hooks(self, *_args, **_kwargs):
            return None

        def get_service(self, _name):
            return Service()

    class Connection:
        initialized = False

        def __init__(self, _name, _url):
            self.names = ["old"]

        def set_tools_changed_handler(self, handler):
            self.changed = handler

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
        integration.note_dynamic_mcp_grant("one")
        connection.names = ["new"]
        await connection.changed()
        assert integration.server_errors["one"] == "scope_revoke_pending"
        assert all(not item["enabled"] for item in integration.tool_registry.values())
        ready["value"] = True
        await connection.changed()
        assert "one" not in integration.server_errors
        assert [item["remote_name"] for item in integration.tool_registry.values()] == ["new"]
    finally:
        ready["value"] = True
        await integration.shutdown()
