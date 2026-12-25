"""A resource read cannot start after disconnect during subscription."""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_agent.mcp_stdio_client import MCPServerConnection


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["http", "stdio"])
async def test_disconnect_during_subscription_blocks_pending_read(transport):
    started, release = asyncio.Event(), asyncio.Event()
    reads = []

    class Client:
        session = SimpleNamespace(server_capabilities=SimpleNamespace(resources=SimpleNamespace(subscribe=True)))

        async def subscribe_resource(self, _uri):
            started.set()
            await release.wait()

        async def read_resource(self, uri):
            reads.append(uri)
            return SimpleNamespace(model_dump=lambda **_kwargs: {})

    connection = (MCPHttpConnection("one", "https://example.com/mcp") if transport == "http"
                  else MCPServerConnection("one", "fixture"))
    connection._client = Client()
    connection.initialized = True
    connection.protocol_version = "2025-11-25"
    task = asyncio.create_task(connection.read_resource("docs://guide"))
    await asyncio.wait_for(started.wait(), 30)
    connection._stop_tools_changed()
    release.set()
    with pytest.raises(RuntimeError):
        await asyncio.wait_for(task, 30)
    assert reads == []
