"""The 2025 elicitation schema supports labeled enum choices."""

import asyncio

import pytest
from mcp import types

from kollabor_agent.mcp_elicitation import MCPElicitationBroker


@pytest.mark.asyncio
async def test_legacy_enum_names_are_preserved_for_display():
    broker = MCPElicitationBroker()
    owner = object()
    params = types.ElicitRequestFormParams(message="Choose", requestedSchema={
        "type": "object", "properties": {"color": {"type": "string", "enum": ["r", "b"],
                                                         "enumNames": ["Red", "Blue"]}},
    })
    task = asyncio.create_task(broker.request("docs", owner, params))
    waiter = asyncio.create_task(broker.changed.wait())
    try:
        done, _ = await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
        if task in done:
            await task
        request = broker.list_pending(owner)[0]
        assert request["schema"]["properties"]["color"]["enumNames"] == ["Red", "Blue"]
        assert broker.respond(owner, request["id"], "accept", {"color": "r"})
        assert (await asyncio.wait_for(task, 30)).content == {"color": "r"}
    finally:
        waiter.cancel()
        task.cancel()
        await asyncio.gather(waiter, task, return_exceptions=True)
