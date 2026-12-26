"""Interactive replies belong to the selected session and connection."""

import asyncio
from types import SimpleNamespace

import pytest
from mcp import types

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_elicitation import MCPElicitationBroker


@pytest.mark.asyncio
async def test_session_lists_and_resolves_only_its_current_connection():
    broker = MCPElicitationBroker()
    connection = SimpleNamespace(initialized=True)
    integration = SimpleNamespace(server_connections={"docs": connection}, elicitation_broker=broker)
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    params = types.ElicitRequestFormParams(message="Choose", requestedSchema={"type": "object", "properties": {}})
    pending = asyncio.create_task(broker.request("docs", connection, params))
    try:
        await asyncio.wait_for(broker.changed.wait(), 30)
        requests = await state.get_mcp_elicitations()
        request_id = requests[0]["id"]
        assert requests[0]["server"] == "docs"
        assert not await state.respond_mcp_elicitation("other", request_id, "accept", {})
        integration.server_connections["docs"] = SimpleNamespace(initialized=True)
        assert await state.get_mcp_elicitations() == []
        assert not await state.respond_mcp_elicitation("docs", request_id, "accept", {})
        await broker.cancel_owner(connection)
        assert (await asyncio.wait_for(pending, 30)).action == "cancel"
    finally:
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
