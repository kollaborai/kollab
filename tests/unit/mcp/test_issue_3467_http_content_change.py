"""Current HTTP subscriptions deliver content changes through the SDK."""

import asyncio
import json

import httpx2
import pytest

from kollabor_agent import mcp_integration
from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["resources", "prompts"])
async def test_http_content_change_invalidates_revision(monkeypatch, tmp_path, kind):
    trigger, delivered, end = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class Stream(httpx2.AsyncByteStream):
        def __init__(self, request_id):
            self.request_id = request_id

        async def __aiter__(self):
            meta = {"io.modelcontextprotocol/subscriptionId": self.request_id}
            ack = {"jsonrpc": "2.0", "method": "notifications/subscriptions/acknowledged",
                   "params": {"_meta": meta, "notifications": {
                       "resourcesListChanged": True, "promptsListChanged": True}}}
            yield f"event: message\ndata: {json.dumps(ack)}\n\n".encode()
            await trigger.wait()
            notice = {"jsonrpc": "2.0", "method": f"notifications/{kind}/list_changed",
                      "params": {"_meta": meta}}
            yield f"event: message\ndata: {json.dumps(notice)}\n\n".encode()
            await end.wait()

    async def respond(request):
        body = json.loads(await request.aread())
        if body["method"] == "server/discover":
            result = {"supportedVersions": ["2026-07-28"], "capabilities": {
                "resources": {"listChanged": True}, "prompts": {"listChanged": True}}}
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})
        if body["method"] == "subscriptions/listen":
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream(body["id"]))
        raise AssertionError(f"Unexpected fixture method: {body['method']}")

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", lambda name, url: MCPHttpConnection(
        name, url, http_transport=httpx2.MockTransport(respond)
    ))
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers = {"fixture": {"type": "http", "url": "https://fixture.invalid/mcp"}}
    try:
        await integration.connect_mcp_server("fixture")
        connection = integration.server_connections["fixture"]
        assert connection.protocol_version == "2026-07-28"
        assert connection.content_notifications_available is True
        before = connection.content_revision
        invalidate = connection._invalidate_content

        def observe_invalidation():
            invalidate()
            delivered.set()

        connection._invalidate_content = observe_invalidation
        trigger.set()
        await asyncio.wait_for(delivered.wait(), 30)
        assert connection.content_revision != before
        assert integration.server_connections["fixture"] is connection
    finally:
        end.set()
        await integration.shutdown()
