"""A completed operation cannot accept an answer before its done callback runs."""

import asyncio

import pytest
from mcp import types

from kollabor_agent.mcp_elicitation import MCPElicitationBroker


@pytest.mark.asyncio
async def test_completed_operation_is_immediately_ineligible():
    broker = MCPElicitationBroker()
    owner = object()
    release = asyncio.Event()
    operation = asyncio.create_task(release.wait())
    observations = []

    def check(_):
        requests = broker.list_pending(owner)
        accepted = broker.respond(owner, request_id, "accept", {})
        observations.append((requests, accepted))

    operation.add_done_callback(check)
    params = types.ElicitRequestFormParams(message="Choose", requestedSchema={"type": "object", "properties": {}})
    pending = asyncio.create_task(broker.request("docs", owner, params, operation=operation))
    try:
        await asyncio.wait_for(broker.changed.wait(), 30)
        request_id = broker.list_pending(owner)[0]["id"]
        release.set()
        assert (await asyncio.wait_for(pending, 30)).action == "cancel"
        assert observations == [([], False)]
    finally:
        operation.cancel()
        pending.cancel()
        await asyncio.gather(operation, pending, return_exceptions=True)
