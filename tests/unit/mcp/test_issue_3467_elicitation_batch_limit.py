"""Untrusted peers cannot spawn unbounded concurrent input callbacks."""

import json

import httpx2
import pytest
from mcp import types

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
@pytest.mark.parametrize("oversize_round", [1, 2])
async def test_input_required_batch_is_bounded_before_callbacks(oversize_round):
    calls = 0
    shown = []

    async def serve(request):
        nonlocal calls
        body = json.loads(await request.aread())
        method = body["method"]
        if method == "server/discover":
            result = {"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {}}}
        elif method == "tools/list":
            result = {"resultType": "complete", "ttlMs": 0, "cacheScope": "private", "tools": [
                {"name": "probe", "inputSchema": {"type": "object"}}]}
        elif method == "tools/call":
            calls += 1
            if calls <= oversize_round:
                count = 17 if calls == oversize_round else 1
                result = {"resultType": "input_required", "requestState": "state", "inputRequests": {
                    str(i): {"method": "elicitation/create", "params": {"mode": "form", "message": "Name",
                        "requestedSchema": {"type": "object", "properties": {}}}} for i in range(count)}}
            else:
                result = {"resultType": "complete", "content": [{"type": "text", "text": "done"}]}
        else:
            raise AssertionError("Unexpected fixture method")
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    async def callback(_context, _params):
        shown.append(1)
        return types.ElicitResult(action="cancel")

    connection = MCPHttpConnection("fixture", "https://fixture.invalid/mcp",
                                   http_transport=httpx2.MockTransport(serve), elicitation_callback=callback)
    try:
        assert await connection.connect()
        with pytest.raises(ValueError, match="too many"):
            await connection.call_tool("probe", {})
        assert calls == oversize_round
        assert len(shown) == oversize_round - 1
    finally:
        await connection.close()
