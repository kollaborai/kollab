"""Missing subscription metadata must not block a permitted resource read."""

from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_missing_session_metadata_allows_read_and_warns():
    async def read(_uri):
        return SimpleNamespace(model_dump=lambda **_kwargs: {"contents": []})

    connection = MCPHttpConnection("one", "https://example.com/mcp")
    connection._client = SimpleNamespace(read_resource=read)
    connection.initialized = True
    assert await connection.read_resource("docs://guide") == {"contents": []}
    assert connection.resource_notifications_available is False
