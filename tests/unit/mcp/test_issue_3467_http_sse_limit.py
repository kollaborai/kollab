"""SSE is bounded per event, rather than over an entire long-lived stream."""

import json

import httpx2
import pytest

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
@pytest.mark.parametrize("oversized", [False, True])
async def test_sse_limits_one_event_without_limiting_the_stream(monkeypatch, oversized):
    chunks = []

    class Body(httpx2.AsyncByteStream):
        def __init__(self, request_id):
            self.request_id = request_id

        async def __aiter__(self):
            if oversized:
                yield b"event: message\ndata: "
                for number in range(100):
                    chunks.append(number)
                    yield b"x" * 16384
                yield b"\n\n"
            else:
                for number in range(200):
                    chunks.append(number)
                    yield b"event: message\ndata:\n\n"
                result = {"jsonrpc": "2.0", "id": self.request_id, "result": {
                    "tools": [{"name": "probe", "inputSchema": {"type": "object"}}]}}
                yield f"event: message\ndata: {json.dumps(result)}\n\n".encode()

    async def respond(request):
        if request.method in {"GET", "DELETE"}:
            return httpx2.Response(405)
        body = json.loads(await request.aread())
        if body["method"] == "server/discover":
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"],
                                             "error": {"code": -32601, "message": "not found"}})
        if body["method"] == "initialize":
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {
                "protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                "serverInfo": {"name": "fixture", "version": "1"}}})
        if body["method"] == "notifications/initialized":
            return httpx2.Response(202)
        assert body["method"] == "tools/list"
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=Body(body["id"]))

    monkeypatch.setattr(MCPHttpConnection, "MAX_HTTP_BODY_BYTES", 2048)
    connection = MCPHttpConnection(
        "fixture", "https://fixture.invalid/mcp", http_transport=httpx2.MockTransport(respond)
    )
    try:
        assert await connection.connect()
        if oversized:
            with pytest.raises(Exception):
                await connection.list_tools()
            assert len(chunks) < 100
        else:
            assert [tool["name"] for tool in await connection.list_tools()] == ["probe"]
            assert len(chunks) == 200
    finally:
        await connection.close()
