"""A current HTTP server can notify that a read resource has changed."""

import asyncio
import json

import httpx2
import pytest

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_http_resource_read_subscribes_and_receives_update():
    trigger, delivered, end = asyncio.Event(), asyncio.Event(), asyncio.Event()
    methods = []

    class Stream(httpx2.AsyncByteStream):
        def __init__(self, request_id):
            self.request_id = request_id

        async def __aiter__(self):
            meta = {"io.modelcontextprotocol/subscriptionId": self.request_id}
            ack = {"jsonrpc": "2.0", "method": "notifications/subscriptions/acknowledged",
                   "params": {"_meta": meta, "notifications": {"resourceSubscriptions": ["docs://guide"]}}}
            yield f"event: message\ndata: {json.dumps(ack)}\n\n".encode()
            await trigger.wait()
            notice = {"jsonrpc": "2.0", "method": "notifications/resources/updated",
                      "params": {"_meta": meta, "uri": "docs://guide"}}
            yield f"event: message\ndata: {json.dumps(notice)}\n\n".encode()
            await end.wait()

    async def respond(request):
        body = json.loads(await request.aread())
        method = body["method"]
        methods.append(method)
        if method == "server/discover":
            result = {"supportedVersions": ["2026-07-28"], "capabilities": {"resources": {"subscribe": True}}}
        elif method == "subscriptions/listen":
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream(body["id"]))
        elif method == "resources/read":
            result = {"resultType": "complete", "contents": [{"uri": "docs://guide", "text": "hello"}]}
        else:
            raise AssertionError(f"Unexpected fixture method: {method}")
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    connection = MCPHttpConnection(
        "fixture", "https://fixture.invalid/mcp", http_transport=httpx2.MockTransport(respond)
    )
    try:
        assert await connection.connect()
        invalidate = connection._invalidate_content

        def observe_invalidation():
            invalidate()
            delivered.set()

        connection._invalidate_content = observe_invalidation
        assert (await connection.read_resource("docs://guide"))["contents"][0]["text"] == "hello"
        assert methods == ["server/discover", "subscriptions/listen", "resources/read"]
        assert connection.resource_notifications_available is True
        before = connection.content_revision
        trigger.set()
        await asyncio.wait_for(delivered.wait(), 30)
        assert connection.content_revision != before
    finally:
        end.set()
        await connection.close()
