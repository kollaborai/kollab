"""An actual 2026 subscription ending retires the server's tools."""

import asyncio
import sys

import pytest

from kollabor_agent import mcp_integration
from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_stdio_subscription_end_retires_tools(monkeypatch, tmp_path):
    fixture = tmp_path / "server.py"
    fixture.write_text('''import json, sys
subscription = None
for line in sys.stdin:
    request = json.loads(line)
    method = request.get("method")
    if method == "server/discover":
        result = {"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {"listChanged": True}}}
    elif method == "subscriptions/listen":
        if subscription is not None:
            print(json.dumps({"jsonrpc": "2.0", "id": request["id"],
                              "error": {"code": -32601, "message": "not found"}}), flush=True)
            continue
        subscription = request["id"]
        notice = {"jsonrpc": "2.0", "method": "notifications/subscriptions/acknowledged",
                  "params": {"_meta": {"io.modelcontextprotocol/subscriptionId": subscription},
                             "notifications": {"toolsListChanged": True}}}
        print(json.dumps(notice), flush=True)
        continue
    elif method == "tools/list":
        result = {"resultType": "complete", "ttlMs": 0, "cacheScope": "private",
                  "tools": [{"name": "probe", "inputSchema": {"type": "object"}}]}
    elif method == "tools/call":
        result = {"resultType": "complete", "content": [{"type": "text", "text": "ok"}]}
    else:
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
    if method == "tools/call" and subscription is not None:
        print(json.dumps({"jsonrpc": "2.0", "id": subscription, "result": {"resultType": "complete"}}), flush=True)
''')
    stopped = asyncio.Event()

    class EventBus:
        async def emit_with_hooks(self, event, _payload, **_kwargs):
            if event == EventType.MCP_SERVER_ERROR:
                stopped.set()

        def get_service(self, _name):
            return None

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    original_connection = mcp_integration.MCPServerConnection

    async def immediate_retry(_delay):
        return None

    class FixtureConnection(original_connection):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._subscription_retry_wait = immediate_retry

    monkeypatch.setattr(mcp_integration, "MCPServerConnection", FixtureConnection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=EventBus())
    integration.mcp_servers = {"fixture": {"type": "stdio", "command": sys.executable, "args": [str(fixture)]}}
    try:
        await integration.connect_mcp_server("fixture")
        alias = next(iter(integration.tool_registry))
        assert (await integration.call_mcp_tool(alias, {}))["content"][0]["text"] == "ok"
        await asyncio.wait_for(stopped.wait(), 30)
        assert "fixture" not in integration.server_connections
        assert not integration.tool_registry
        assert integration.server_errors["fixture"] == "change_notifications_unavailable"
    finally:
        await integration.shutdown()
