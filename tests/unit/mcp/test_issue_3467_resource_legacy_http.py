"""Older HTTP servers can deliver resource updates over the event stream."""

import asyncio
import json

import httpx2
import pytest

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_legacy_http_resource_update():
    stream_open, trigger, delivered, end = (asyncio.Event() for _ in range(4))
    methods = []

    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            stream_open.set()
            await trigger.wait()
            notice = {"jsonrpc": "2.0", "method": "notifications/resources/updated", "params": {"uri": "docs://guide"}}
            yield f"event: message\ndata: {json.dumps(notice)}\n\n".encode()
            await end.wait()

    async def respond(request):
        if request.method == "GET":
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream())
        if request.method == "DELETE":
            return httpx2.Response(200)
        body = json.loads(await request.aread())
        method = body["method"]
        methods.append(method)
        if method == "server/discover":
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"],
                                             "error": {"code": -32601, "message": "not found"}})
        if method == "initialize":
            return httpx2.Response(200, headers={"Mcp-Session-Id": "fixture"},
                                   json={"jsonrpc": "2.0", "id": body["id"], "result": {
                                       "protocolVersion": "2025-11-25",
                                       "capabilities": {"resources": {"subscribe": True}},
                                       "serverInfo": {"name": "fixture", "version": "1"}}})
        if method == "notifications/initialized":
            return httpx2.Response(202)
        if method == "resources/subscribe":
            result = {}
        elif method == "resources/read":
            result = {"contents": [{"uri": "docs://guide", "text": "hello"}]}
        else:
            raise AssertionError(f"Unexpected fixture method: {method}")
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    connection = MCPHttpConnection(
        "fixture", "https://fixture.invalid/mcp", http_transport=httpx2.MockTransport(respond)
    )
    try:
        assert await connection.connect()
        await asyncio.wait_for(stream_open.wait(), 30)
        invalidate = connection._invalidate_content

        def observe_invalidation():
            invalidate()
            delivered.set()

        connection._invalidate_content = observe_invalidation
        assert (await connection.read_resource("docs://guide"))["contents"][0]["text"] == "hello"
        assert "resources/subscribe" in methods
        assert connection.resource_notifications_available is False
        before = connection.content_revision
        trigger.set()
        await asyncio.wait_for(delivered.wait(), 30)
        assert connection.content_revision != before
    finally:
        end.set()
        await connection.close()
