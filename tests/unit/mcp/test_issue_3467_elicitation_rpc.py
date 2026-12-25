"""Attached sessions can answer only their own pending MCP request."""

import asyncio
from types import SimpleNamespace

import pytest
from mcp import types

from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_agent.mcp_elicitation import MCPElicitationBroker


@pytest.mark.asyncio
async def test_attached_session_round_trip_does_not_echo_response():
    broker = MCPElicitationBroker()
    connection = SimpleNamespace(initialized=True)
    integration = SimpleNamespace(server_connections={"docs": connection}, elicitation_broker=broker)
    local = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    handlers = {}
    register_state_handlers(SimpleNamespace(register=handlers.__setitem__), local)

    class Rpc:
        async def call(self, method, params, **_kwargs):
            return await handlers[method](params)

    remote = RemoteStateService(Rpc())
    params = types.ElicitRequestFormParams(message="Name", requestedSchema={
        "type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]})
    task = asyncio.create_task(broker.request("docs", connection, params))
    try:
        await asyncio.wait_for(broker.changed.wait(), 30)
        requests = await remote.get_mcp_elicitations()
        assert len(requests) == 1
        assert await remote.respond_mcp_elicitation("docs", requests[0]["id"], "accept", {"name": "Ada"})
        assert (await asyncio.wait_for(task, 30)).content == {"name": "Ada"}
        assert await remote.get_mcp_elicitations() == []
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
