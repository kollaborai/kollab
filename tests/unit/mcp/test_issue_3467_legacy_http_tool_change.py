"""A 2025 HTTP notification refreshes only its connected server."""

import asyncio
import json

import httpx2
import pytest

from kollabor_agent import mcp_integration
from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_legacy_http_tool_change_notification(monkeypatch, tmp_path):
    stream_open, changed, updated, end = (asyncio.Event() for _ in range(4))
    state = {"changed": False}

    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            stream_open.set()
            await changed.wait()
            notice = {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}
            yield f"event: message\ndata: {json.dumps(notice)}\n\n".encode()
            await end.wait()

    async def respond(request):
        if request.method == "GET":
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream())
        if request.method == "DELETE":
            return httpx2.Response(200)
        body = json.loads(await request.aread())
        method = body["method"]
        if method == "server/discover":
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"],
                                             "error": {"code": -32601, "message": "not found"}})
        if method == "initialize":
            return httpx2.Response(200, headers={"Mcp-Session-Id": "fixture"},
                                   json={"jsonrpc": "2.0", "id": body["id"], "result": {
                                       "protocolVersion": "2025-11-25",
                                       "capabilities": {"tools": {"listChanged": True}},
                                       "serverInfo": {"name": "fixture", "version": "1"}}})
        if method == "notifications/initialized":
            return httpx2.Response(202)
        if method == "tools/list":
            result = {"tools": [{"name": "new" if state["changed"] else "old", "inputSchema": {"type": "object"}}]}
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
        assert connection.protocol_version == "2025-11-25"
        await asyncio.wait_for(stream_open.wait(), 30)
        state["changed"] = True
        changed.set()
        await asyncio.wait_for(updated.wait(), 30)
        assert [item["remote_name"] for item in integration.tool_registry.values()] == ["new"]
        assert integration.server_connections["fixture"] is connection
    finally:
        end.set()
        await integration.shutdown()
