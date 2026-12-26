"""Interactive requests cannot outlive the operation that owns them."""

import asyncio

import pytest
from mcp import types

from kollabor_agent.mcp_elicitation import MCPElicitationBroker


@pytest.mark.asyncio
async def test_operation_completion_cancels_its_pending_request():
    broker = MCPElicitationBroker()
    owner = object()
    finish = asyncio.Event()
    operation = asyncio.create_task(finish.wait())
    params = types.ElicitRequestFormParams(message="Choose", requestedSchema={"type": "object", "properties": {}})
    pending = None
    try:
        pending = asyncio.create_task(broker.request("docs", owner, params, operation=operation))
        await asyncio.wait_for(broker.changed.wait(), 30)
        assert len(broker.list_pending(owner)) == 1
        finish.set()
        await asyncio.wait_for(operation, 30)
        assert (await asyncio.wait_for(pending, 30)).action == "cancel"
        assert broker.list_pending(owner) == []
    finally:
        operation.cancel()
        if pending is not None:
            pending.cancel()
        await asyncio.gather(operation, *([pending] if pending is not None else []), return_exceptions=True)
