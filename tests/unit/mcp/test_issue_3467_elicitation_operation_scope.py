"""Concurrent MCP calls keep interactive requests tied to their owner."""

import asyncio
import contextvars

import pytest

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_interaction_scope_tracks_concurrent_operations_without_guessing():
    connection = MCPHttpConnection("one", "https://example.com/mcp")
    assert callable(connection._elicitation_operation)
    started = [asyncio.Event(), asyncio.Event()]
    finish = asyncio.Event()
    observed = []

    async def operation(index):
        with connection._elicitation_operation():
            owner = connection._elicitation_operation_owner()
            observed.append((index, owner is asyncio.current_task()))
            started[index].set()
            await finish.wait()

    tasks = [asyncio.create_task(operation(index)) for index in range(2)]
    try:
        await asyncio.wait_for(asyncio.gather(*(event.wait() for event in started)), 30)

        async def unscoped():
            return connection._elicitation_operation_owner()

        legacy = asyncio.create_task(unscoped(), context=contextvars.Context())
        assert await asyncio.wait_for(legacy, 30) is None
        assert sorted(observed) == [(0, True), (1, True)]
    finally:
        finish.set()
        await asyncio.gather(*tasks, return_exceptions=True)
