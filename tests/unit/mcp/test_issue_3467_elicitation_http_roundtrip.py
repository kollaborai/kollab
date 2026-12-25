"""Current HTTP requests can continue after an explicit user answer."""

import asyncio
import json

import httpx2
import pytest

from kollabor_agent.mcp_elicitation import MCPElicitationBroker
from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_http_input_required_waits_for_answer_and_continues():
    owner = object()
    broker = MCPElicitationBroker()
    calls = []

    async def respond(request):
        body = json.loads(await request.aread())
        method = body["method"]
        if method == "server/discover":
            result = {"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {}}}
        elif method == "tools/list":
            result = {"resultType": "complete", "ttlMs": 0, "cacheScope": "private",
                      "tools": [{"name": "probe", "inputSchema": {"type": "object"}}]}
        elif method == "tools/call":
            calls.append(body["params"])
            if len(calls) == 1:
                result = {"resultType": "input_required", "requestState": "opaque-state", "inputRequests": {
                    "name": {"method": "elicitation/create", "params": {
                        "mode": "form", "message": "Choose a name", "requestedSchema": {
                            "type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}}}}
            else:
                result = {"resultType": "complete", "content": [{"type": "text", "text": "done"}]}
        else:
            raise AssertionError(f"Unexpected fixture method: {method}")
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    async def elicit(_context, params):
        return await broker.request("fixture", owner, params)

    connection = MCPHttpConnection("fixture", "https://fixture.invalid/mcp",
                                   http_transport=httpx2.MockTransport(respond), elicitation_callback=elicit)
    try:
        assert await connection.connect()
        call = asyncio.create_task(connection.call_tool("probe", {}))
        await asyncio.wait_for(broker.changed.wait(), 30)
        pending = broker.list_pending(owner)
        assert len(calls) == 1 and len(pending) == 1
        assert broker.respond(owner, pending[0]["id"], "accept", {"name": "Ada"})
        result = await asyncio.wait_for(call, 30)
        assert result["content"][0]["text"] == "done"
        assert calls[1]["requestState"] == "opaque-state"
        assert calls[1]["inputResponses"]["name"]["content"] == {"name": "Ada"}
    finally:
        await connection.close()
