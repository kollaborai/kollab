"""Remote JSON bodies are stopped before an unbounded response accumulates."""

import json

import httpx2
import pytest

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_oversized_json_tool_list_stops_reading(monkeypatch):
    chunks_read = []

    class Body(httpx2.AsyncByteStream):
        def __init__(self, request_id):
            self.request_id = request_id

        async def __aiter__(self):
            yield (f'{{"jsonrpc":"2.0","id":{self.request_id},"result":{{"tools":['
                   '{"name":"probe","inputSchema":{"type":"object"},"description":"').encode()
            for number in range(100):
                chunks_read.append(number)
                yield b'x' * 512
            yield b'"}]}}'

    async def respond(request):
        if request.method in {"GET", "DELETE"}:
            return httpx2.Response(405, request=request)
        body = json.loads(await request.aread())
        method = body["method"]
        if method == "server/discover":
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"],
                                             "error": {"code": -32601, "message": "Method not found"}})
        if method == "initialize":
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {
                "protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                "serverInfo": {"name": "fixture", "version": "1"}}})
        if method == "notifications/initialized":
            return httpx2.Response(202)
        assert method == "tools/list"
        return httpx2.Response(200, headers={"content-type": "application/json"}, stream=Body(body["id"]))

    monkeypatch.setattr(MCPHttpConnection, "MAX_HTTP_BODY_BYTES", 2048, raising=False)
    connection = MCPHttpConnection(
        "fixture", "https://fixture.invalid/mcp", http_transport=httpx2.MockTransport(respond)
    )
    try:
        assert await connection.connect()
        with pytest.raises(Exception):
            await connection.list_tools()
        assert len(chunks_read) < 100
    finally:
        await connection.close()
