"""Untrusted servers cannot make discovery accumulate unbounded entries."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_http import MCPHttpConnection


class Item:
    def model_dump(self, **_kwargs):
        return {"name": "fixture"}


@pytest.mark.asyncio
async def test_tool_discovery_rejects_oversized_list():
    connection = MCPHttpConnection("fixture", "https://example.com/mcp")
    connection.initialized = True
    connection._client = SimpleNamespace(
        session=SimpleNamespace(server_capabilities=SimpleNamespace(tools={})),
        list_tools=AsyncMock(return_value=SimpleNamespace(tools=[Item()] * 10001, next_cursor=None)),
    )
    with pytest.raises(ValueError, match="too many tools"):
        await connection.list_tools()
    assert not connection._pending_requests


@pytest.mark.asyncio
async def test_resource_discovery_rejects_oversized_list():
    connection = MCPHttpConnection("fixture", "https://example.com/mcp")
    connection.initialized = True
    connection._client = SimpleNamespace(
        list_resources=AsyncMock(return_value=SimpleNamespace(resources=[Item()] * 10001, next_cursor=None)),
    )
    with pytest.raises(ValueError, match="too many entries"):
        await connection.list_resources()
    assert not connection._pending_requests
