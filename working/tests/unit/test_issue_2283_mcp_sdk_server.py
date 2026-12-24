"""Regression coverage for the MCP 2.3 low-level Hub server API."""

import pytest
from mcp import Client

from kollabor import mcp_hub


@pytest.mark.asyncio
async def test_hub_server_lists_tools_and_serves_status_with_mcp_client():
    server = mcp_hub.build_hub_server(binding=lambda: {"roster": [{"identity": "parent"}]})

    async with Client(server) as client:
        listed = await client.list_tools()
        assert "hub_status" in {tool.name for tool in listed.tools}

        result = await client.call_tool("hub_status", {})
        assert result.is_error is False
        assert "parent" in result.content[0].text
