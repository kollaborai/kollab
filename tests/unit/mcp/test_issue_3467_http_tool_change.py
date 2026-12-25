"""Current Streamable HTTP subscriptions refresh the live tool list."""

import asyncio
import json

import httpx2
import pytest

from kollabor_agent import mcp_integration
from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_current_http_tool_change_subscription(monkeypatch, tmp_path):
    changed, updated, end = asyncio.Event(), asyncio.Event(), asyncio.Event()
    state = {"changed": False}

    class Stream(httpx2.AsyncByteStream):
        def __init__(self, request_id):
            self.request_id = request_id

        async def __aiter__(self):
            meta = {"io.modelcontextprotocol/subscriptionId": self.request_id}
            ack = {"jsonrpc": "2.0", "method": "notifications/subscriptions/acknowledged",
                   "params": {"_meta": meta, "notifications": {"toolsListChanged": True}}}
            yield f"event: message\ndata: {json.dumps(ack)}\n\n".encode()
            await changed.wait()
            notice = {"jsonrpc": "2.0", "method": "notifications/tools/list_changed", "params": {"_meta": meta}}
            yield f"event: message\ndata: {json.dumps(notice)}\n\n".encode()
            await end.wait()

    async def respond(request):
        body = json.loads(await request.aread())
        method = body["method"]
        if method == "server/discover":
            result = {"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {"listChanged": True}}}
        elif method == "subscriptions/listen":
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream(body["id"]))
        elif method == "tools/list":
            result = {"resultType": "complete", "ttlMs": 0, "cacheScope": "private",
                      "tools": [{"name": "new" if state["changed"] else "old", "inputSchema": {"type": "object"}}]}
        elif method == "tools/call":
            state["changed"] = True
            changed.set()
            result = {"resultType": "complete", "content": [{"type": "text", "text": "ok"}]}
        else:
            raise AssertionError(f"Unexpected fixture method: {method}")
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    class EventBus:
        async def emit_with_hooks(self, event, payload, **_kwargs):
            if event == EventType.MCP_TOOL_REGISTER and payload.get("mcp_tool_name") == "new":
                updated.set()

        def get_service(self, _name):
            return None

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", lambda name, url: MCPHttpConnection(
        name, url, http_transport=httpx2.MockTransport(respond)
    ))
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=EventBus())
    integration.mcp_servers = {"fixture": {"type": "http", "url": "https://fixture.invalid/mcp"}}
    try:
        await integration.connect_mcp_server("fixture")
        connection = integration.server_connections["fixture"]
        assert connection.protocol_version == "2026-07-28"
        assert connection.change_notifications_available is True
        old = next(iter(integration.tool_registry))
        assert (await integration.call_mcp_tool(old, {}))["content"][0]["text"] == "ok"
        await asyncio.wait_for(updated.wait(), 30)
        assert [item["remote_name"] for item in integration.tool_registry.values()] == ["new"]
        assert integration.server_connections["fixture"] is connection
    finally:
        end.set()
        await integration.shutdown()
