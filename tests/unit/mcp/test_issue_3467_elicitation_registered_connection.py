"""The normal integration path registers the SDK interaction handler."""

import asyncio
import json

import httpx2
import pytest

from kollabor_agent import mcp_integration
from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_registered_http_connection_resumes_a_user_reviewed_call(monkeypatch, tmp_path):
    calls = []

    async def serve(request):
        body = json.loads(await request.aread())
        method = body["method"]
        if method == "server/discover":
            result = {"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {}}}
        elif method == "tools/list":
            result = {"resultType": "complete", "ttlMs": 0, "cacheScope": "private", "tools": [
                {"name": "probe", "inputSchema": {"type": "object"}}]}
        elif method == "tools/call":
            calls.append(body["params"])
            result = ({"resultType": "input_required", "requestState": "opaque", "inputRequests": {
                "name": {"method": "elicitation/create", "params": {"mode": "form", "message": "Name",
                    "requestedSchema": {"type": "object", "properties": {"name": {"type": "string"}}}}}}}
                if len(calls) == 1 else {"resultType": "complete", "content": [{"type": "text", "text": "done"}]})
        else:
            raise AssertionError("Unexpected fixture method")
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": "https://fixture.invalid/mcp"}
    connection = MCPHttpConnection("fixture", "https://fixture.invalid/mcp", http_transport=httpx2.MockTransport(serve))
    call = waiter = None
    try:
        await integration._connect_and_list_tools_unlocked("fixture", connection.url, connection)
        tool = next(iter(integration.tool_registry))
        call = asyncio.create_task(integration.call_mcp_tool(tool, {}, timeout=30))
        waiter = asyncio.create_task(integration.elicitation_broker.changed.wait())
        completed, _ = await asyncio.wait({call, waiter}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
        assert waiter in completed and not call.done(), "The operation did not request user input"
        request = integration.elicitation_broker.list_pending(connection)[0]
        assert integration.elicitation_broker.respond(connection, request["id"], "accept", {"name": "Ada"})
        result = await asyncio.wait_for(call, 30)
        assert result["content"][0]["text"] == "done"
        assert calls[1]["requestState"] == "opaque"
        assert calls[1]["inputResponses"]["name"]["content"] == {"name": "Ada"}
    finally:
        for task in (call, waiter):
            if task is not None:
                task.cancel()
        await asyncio.gather(*(task for task in (call, waiter) if task is not None), return_exceptions=True)
        await integration.shutdown()
