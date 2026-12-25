"""Existing stdio discovery must honor the MCP pagination contract."""

from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_integration import MCPServerConnection


@pytest.mark.asyncio
async def test_stdio_discovery_requests_each_tool_page():
    connection = MCPServerConnection("fixture", "unused")
    connection.initialized = True
    connection._send_request = AsyncMock(side_effect=[
        {"result": {"tools": [{"name": "one"}], "nextCursor": "next"}},
        {"result": {"tools": [{"name": "two"}]}},
    ])
    assert [tool["name"] for tool in await connection.list_tools()] == ["one", "two"]
    assert connection._send_request.await_args_list[0].args[0]["params"] == {}
    assert connection._send_request.await_args_list[1].args[0]["params"] == {"cursor": "next"}


@pytest.mark.asyncio
async def test_stdio_discovery_rejects_repeated_cursor():
    connection = MCPServerConnection("fixture", "unused")
    connection.initialized = True
    connection._send_request = AsyncMock(return_value={"result": {"tools": [], "nextCursor": "same"}})
    with pytest.raises(ValueError, match="pagination"):
        await connection.list_tools()
