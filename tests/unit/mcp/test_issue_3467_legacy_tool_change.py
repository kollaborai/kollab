"""A 2025 stdio notification refreshes the live MCP tool list."""

import asyncio
import sys

import pytest

from kollabor_agent import mcp_integration
from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_legacy_stdio_change_notification_refreshes_tools(monkeypatch, tmp_path):
    fixture = tmp_path / "server.py"
    fixture.write_text('''import json, sys
changed = False
for line in sys.stdin:
    request = json.loads(line)
    method = request.get("method")
    if method == "notifications/initialized":
        continue
    if method == "server/discover":
        result = {"error": {"code": -32601, "message": "not found"}}
    elif method == "initialize":
        result = {"result": {"protocolVersion": "2025-11-25", "capabilities": {"tools": {"listChanged": True}},
                             "serverInfo": {"name": "fixture", "version": "1"}}}
    elif method == "tools/list":
        result = {"result": {"tools": [{"name": "new" if changed else "old", "inputSchema": {"type": "object"}}]}}
    elif method == "tools/call":
        changed = True
        result = {"result": {"content": [{"type": "text", "text": "ok"}]}}
    else:
        result = {"error": {"code": -32601, "message": "not found"}}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], **result}), flush=True)
    if method == "tools/call":
        print(json.dumps({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}), flush=True)
''')
    updated = asyncio.Event()

    class EventBus:
        async def emit_with_hooks(self, event, payload, **_kwargs):
            if event == EventType.MCP_TOOL_REGISTER and payload.get("mcp_tool_name") == "new":
                updated.set()

        def get_service(self, _name):
            return None

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=EventBus())
    integration.mcp_servers = {"fixture": {"type": "stdio", "command": sys.executable, "args": [str(fixture)]}}
    try:
        await integration.connect_mcp_server("fixture")
        original_connection = integration.server_connections["fixture"]
        old = next(iter(integration.tool_registry))
        assert (await integration.call_mcp_tool(old, {}))["content"][0]["text"] == "ok"
        await asyncio.wait_for(updated.wait(), 30)
        assert [item["remote_name"] for item in integration.tool_registry.values()] == ["new"]
        assert integration.server_connections["fixture"] is original_connection
    finally:
        await integration.shutdown()
