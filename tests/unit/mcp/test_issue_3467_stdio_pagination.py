"""Stdio discovery honors MCP pagination and rejects repeated cursors."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp.types import Tool

from kollabor_agent.mcp_integration import MCPServerConnection


@pytest.mark.asyncio
async def test_stdio_discovery_requests_each_tool_page():
    connection = MCPServerConnection('fixture', 'unused')
    connection.initialized = True
    connection.capabilities = ['tools']
    pages = [
        SimpleNamespace(tools=[Tool(name='one', inputSchema={'type': 'object'})], next_cursor='next'),
        SimpleNamespace(tools=[Tool(name='two', inputSchema={'type': 'object'})], next_cursor=None),
    ]
    connection._client = SimpleNamespace(list_tools=AsyncMock(side_effect=pages))
    assert [tool['name'] for tool in await connection.list_tools()] == ['one', 'two']
    assert connection._client.list_tools.await_args_list[0].kwargs == {'cursor': None}
    assert connection._client.list_tools.await_args_list[1].kwargs == {'cursor': 'next'}


@pytest.mark.asyncio
async def test_stdio_discovery_rejects_repeated_cursor():
    connection = MCPServerConnection('fixture', 'unused')
    connection.initialized = True
    connection.capabilities = ['tools']
    connection._client = SimpleNamespace(
        list_tools=AsyncMock(return_value=SimpleNamespace(tools=[], next_cursor='same'))
    )
    with pytest.raises(ValueError, match='pagination'):
        await connection.list_tools()
