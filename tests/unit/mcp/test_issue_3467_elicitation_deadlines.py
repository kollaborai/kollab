"""Human interaction pauses network deadlines within a fixed overall budget."""

import asyncio

import pytest

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_network_deadline_is_extended_only_while_waiting_for_person():
    connection = MCPHttpConnection("docs", "https://example.com/mcp")
    task = asyncio.current_task()
    assert task is not None
    loop = asyncio.get_running_loop()
    async with connection._interaction_timeout(30) as deadline:
        original = deadline.when()
        assert original is not None
        with connection._pause_interaction_timeouts(task):
            extended = deadline.when()
            assert extended is not None and extended > original
            assert extended <= original + 120
            with connection._pause_interaction_timeouts(task):
                assert deadline.when() == extended
            assert deadline.when() == extended
        resumed = deadline.when()
        assert resumed is not None and original <= resumed <= original + 120
        assert resumed >= loop.time()
