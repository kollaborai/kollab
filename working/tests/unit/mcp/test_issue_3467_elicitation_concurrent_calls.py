"""Overlapping tool calls retain distinct interactive owners."""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_http_tool_calls_keep_their_owner_in_callback_tasks():
    started = {"a": asyncio.Event(), "b": asyncio.Event()}
    proceed = asyncio.Event()
    owners = {}
    connection = MCPHttpConnection("one", "https://example.com/mcp")

    class Client:
        async def call_tool(self, name, _arguments, **_kwargs):
            started[name].set()
            await proceed.wait()

            async def callback():
                owners[name] = connection._elicitation_operation_owner()

            await asyncio.create_task(callback())
            return SimpleNamespace(model_dump=lambda **_kwargs: {"content": []})

    connection._client = Client()
    connection.initialized = True
    tasks = {name: asyncio.create_task(connection.call_tool(name, {})) for name in ("a", "b")}
    try:
        await asyncio.wait_for(asyncio.gather(*(event.wait() for event in started.values())), 30)
        proceed.set()
        await asyncio.wait_for(asyncio.gather(*tasks.values()), 30)
        assert owners == tasks
    finally:
        proceed.set()
        await asyncio.gather(*tasks.values(), return_exceptions=True)
