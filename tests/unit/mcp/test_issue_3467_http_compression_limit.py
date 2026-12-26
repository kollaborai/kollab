"""Compressed response expansion cannot bypass MCP's receive limit."""

import gzip
import json

import httpx2
import pytest

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_unexpected_compression_is_rejected_before_decompression():
    accepted_encodings = []

    async def respond(request):
        if request.method in {"GET", "DELETE"}:
            return httpx2.Response(405)
        accepted_encodings.append(request.headers.get("accept-encoding"))
        body = json.loads(await request.aread())
        if body["method"] == "server/discover":
            result = {"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32601, "message": "not found"}}
        elif body["method"] == "initialize":
            result = {"jsonrpc": "2.0", "id": body["id"], "result": {
                "protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                "serverInfo": {"name": "fixture", "version": "1"}}}
        else:
            return httpx2.Response(202)
        return httpx2.Response(200, headers={"content-type": "application/json", "content-encoding": "gzip"},
                               content=gzip.compress(json.dumps(result).encode()))

    connection = MCPHttpConnection(
        "fixture", "https://fixture.invalid/mcp", http_transport=httpx2.MockTransport(respond)
    )
    try:
        assert not await connection.connect()
        assert accepted_encodings == ["identity"]
    finally:
        await connection.close()
