"""A current-protocol subscription refreshes a connected stdio server."""

import asyncio
import sys

import pytest

from kollabor_agent import mcp_integration
from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_current_stdio_tool_change_subscription(monkeypatch, tmp_path):
    fixture = tmp_path / "server.py"
    fixture.write_text('''import json, sys
changed = False
subscription = None
for line in sys.stdin:
    request = json.loads(line)
    method = request.get("method")
    if method == "server/discover":
        result = {"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {"listChanged": True}}}
    elif method == "subscriptions/listen":
        subscription = request["id"]
        meta = {"io.modelcontextprotocol/subscriptionId": subscription}
        notice = {"jsonrpc": "2.0", "method": "notifications/subscriptions/acknowledged",
                  "params": {"_meta": meta, "notifications": {"toolsListChanged": True}}}
        print(json.dumps(notice), flush=True)
        continue
    elif method == "tools/list":
        result = {"resultType": "complete", "ttlMs": 0, "cacheScope": "private",
                  "tools": [{"name": "new" if changed else "old", "inputSchema": {"type": "object"}}]}
    elif method == "tools/call":
        changed = True
        result = {"resultType": "complete", "content": [{"type": "text", "text": "ok"}]}
    else:
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
    if method == "tools/call" and subscription is not None:
        notice = {"jsonrpc": "2.0", "method": "notifications/tools/list_changed",
                  "params": {"_meta": {"io.modelcontextprotocol/subscriptionId": subscription}}}
        print(json.dumps(notice), flush=True)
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
        connection = integration.server_connections["fixture"]
        assert connection.protocol_version == "2026-07-28"
        old = next(iter(integration.tool_registry))
        assert (await integration.call_mcp_tool(old, {}))["content"][0]["text"] == "ok"
        await asyncio.wait_for(updated.wait(), 30)
        assert [item["remote_name"] for item in integration.tool_registry.values()] == ["new"]
        assert integration.server_connections["fixture"] is connection
    finally:
        await integration.shutdown()
