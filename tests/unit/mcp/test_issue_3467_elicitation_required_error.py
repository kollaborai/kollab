"""Legacy URL requirements are shown without replaying the original call."""

import asyncio

import pytest
from mcp import types
from mcp.shared.exceptions import MCPError

from kollabor_agent.mcp_elicitation import MCPElicitationBroker
from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.mcp_stdio_client import MCPServerConnection


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["http", "stdio"])
async def test_required_url_is_reviewed_without_replaying_call(transport):
    connection = (MCPHttpConnection("docs", "https://fixture.invalid/mcp") if transport == "http"
                  else MCPServerConnection("docs", "unused"))
    integration = MCPIntegration.__new__(MCPIntegration)
    integration.elicitation_broker = MCPElicitationBroker()
    integration.server_connections = {"docs": connection}
    calls = []

    class Client:
        async def call_tool(self, *_args, **_kwargs):
            calls.append(1)
            raise MCPError(types.URL_ELICITATION_REQUIRED, "requires step", {"elicitations": [{
                "mode": "url", "message": "Continue", "url": "https://identity.example/authorize",
                "elicitationId": "one"}]})

    async def callback(_context, params):
        return await integration._handle_mcp_elicitation("docs", connection, params)

    connection.set_elicitation_callback(callback)
    connection._client = Client()
    connection.initialized = True
    connection.protocol_version = "2025-11-25"
    call = asyncio.create_task(connection.call_tool("probe", {}))
    waiter = asyncio.create_task(integration.elicitation_broker.changed.wait())
    try:
        completed, _ = await asyncio.wait({call, waiter}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
        assert waiter in completed and not call.done()
        request = integration.elicitation_broker.list_pending(connection)[0]
        assert request["url"] == "https://identity.example/authorize"
        assert integration.elicitation_broker.respond(connection, request["id"], "accept", None)
        result = await asyncio.wait_for(call, 30)
        assert "retry" in result["error"].lower()
        assert calls == [1]
    finally:
        call.cancel()
        waiter.cancel()
        await asyncio.gather(call, waiter, return_exceptions=True)


@pytest.mark.asyncio
async def test_invalid_later_url_does_not_show_an_earlier_prompt():
    connection = MCPHttpConnection("docs", "https://fixture.invalid/mcp")
    offered = []

    async def callback(_context, params):
        offered.append(params)
        return types.ElicitResult(action="accept")

    connection.set_elicitation_callback(callback)
    error = MCPError(types.URL_ELICITATION_REQUIRED, "requires step", {"elicitations": [
        {"mode": "url", "message": "First", "url": "https://identity.example/", "elicitationId": "one"},
        {"mode": "url", "message": "Second", "url": "javascript:alert(1)", "elicitationId": "two"},
    ]})
    result = await connection._offer_required_url_interactions(error)
    assert "unsupported" in result["error"].lower()
    assert offered == []
