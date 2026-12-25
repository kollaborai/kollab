"""Streamable HTTP handshake-era interoperability fixtures for issue 3467."""

import json

import httpx2
import pytest
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
@pytest.mark.parametrize("revision", ["2025-03-26", "2025-06-18", "2025-11-25"])
@pytest.mark.parametrize("response_format", ["json", "sse"])
async def test_handshake_era_server_uses_session_and_negotiated_version(revision, response_format):
    methods = []
    later_headers = []

    async def endpoint(request):
        if request.method == "GET":
            return Response(status_code=405)
        if request.method == "DELETE":
            return Response(status_code=200)
        body = await request.json()
        method = body["method"]
        methods.append(method)
        if method == "server/discover":
            return JSONResponse(
                {"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32601, "message": "Method not found"}}
            )
        if method == "initialize":
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "protocolVersion": revision,
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "legacy-fixture", "version": "1"},
                    },
                },
                headers={"Mcp-Session-Id": "fixture-session"},
            )
        later_headers.append((request.headers.get("mcp-session-id"), request.headers.get("mcp-protocol-version")))
        if method == "notifications/initialized":
            return Response(status_code=202)
        if method == "tools/list":
            result = {"tools": [{"name": "read", "inputSchema": {"type": "object"}}]}
        elif method == "tools/call":
            result = {"content": [{"type": "text", "text": "ok"}]}
        else:
            return JSONResponse(
                {"jsonrpc": "2.0", "id": body.get("id"), "error": {"code": -32601, "message": "Method not found"}}
            )
        payload = {"jsonrpc": "2.0", "id": body["id"], "result": result}
        if response_format == "sse":
            return Response(
                f"event: message\ndata: {json.dumps(payload)}\n\n",
                media_type="text/event-stream",
            )
        return JSONResponse(payload)

    app = Starlette(routes=[Route("/mcp", endpoint, methods=["GET", "POST", "DELETE"])])
    connection = MCPHttpConnection("legacy", "https://fixture.test/mcp", http_transport=httpx2.ASGITransport(app=app))
    try:
        assert await connection.connect()
        assert connection.protocol_version == revision
        assert [tool["name"] for tool in await connection.list_tools()] == ["read"]
        assert (await connection.call_tool("read", {}))["content"][0]["text"] == "ok"
        assert methods[:2] == ["server/discover", "initialize"]
        assert later_headers and all(
            session == "fixture-session" and version == revision for session, version in later_headers
        )
    finally:
        await connection.close()
