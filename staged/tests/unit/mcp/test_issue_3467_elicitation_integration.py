"""Only an active MCP operation can request session-scoped input."""

import asyncio

import pytest
from mcp import types

from kollabor_agent.mcp_elicitation import MCPElicitationBroker
from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_active_connection_routes_interaction_to_its_owner():
    integration = MCPIntegration.__new__(MCPIntegration)
    integration.elicitation_broker = MCPElicitationBroker()
    assert callable(integration._handle_mcp_elicitation)
    connection = MCPHttpConnection("docs", "https://example.com/mcp")
    connection.initialized = True
    integration.server_connections = {"docs": connection}
    params = types.ElicitRequestFormParams(message="Name", requestedSchema={
        "type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]})

    async def operation():
        with connection._elicitation_operation():
            return await integration._handle_mcp_elicitation("docs", connection, params)

    task = asyncio.create_task(operation())
    try:
        await asyncio.wait_for(integration.elicitation_broker.changed.wait(), 30)
        request = integration.elicitation_broker.list_pending(connection)[0]
        assert integration.elicitation_broker.respond(connection, request["id"], "accept", {"name": "Ada"})
        result = await asyncio.wait_for(task, 30)
        assert result.action == "accept" and result.content == {"name": "Ada"}
        assert (await integration._handle_mcp_elicitation("docs", connection, params)).action == "cancel"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
