"""Regression tests for MCP server status transitions."""

from unittest.mock import MagicMock

import pytest

from plugins.mcp_status_plugin import MCPStatusPlugin


@pytest.fixture
def plugin():
    config = MagicMock()
    config.get.side_effect = lambda key, default=None: default
    return MCPStatusPlugin("mcp", MagicMock(), MagicMock(), config)


@pytest.mark.asyncio
async def test_tool_failure_does_not_change_connected_status(plugin):
    await plugin._on_server_connect({"server_name": "s"}, None)
    await plugin._on_server_connected({"server_name": "s", "tools": ["read"]}, None)
    await plugin._on_server_error(
        {"server_name": "s", "tool_name": "read", "error": "missing"}, None
    )
    assert plugin.get_status_lines()["B"] == ["MCP: 1 servers, 1 tools"]
    assert plugin.mcp_servers["s"]["status"] == "connected"


@pytest.mark.asyncio
async def test_failed_connection_recovers_and_lost_server_is_removed(plugin):
    await plugin._on_server_connected({"server_name": "healthy", "tools": ["a"]}, None)
    await plugin._on_server_connect({"server_name": "s"}, None)
    await plugin._on_server_error({"server_name": "s", "error": "offline"}, None)
    await plugin._on_server_error({"server_name": "s", "error": "offline"}, None)
    assert plugin.get_status_lines()["B"] == ["MCP: 1 servers, 1 error(s)"]
    await plugin._on_server_connect({"server_name": "s"}, None)
    await plugin._on_server_connected({"server_name": "s", "tools": ["b"]}, None)
    await plugin._on_server_connected({"server_name": "s", "tools": ["b"]}, None)
    assert plugin.get_status_lines()["B"] == ["MCP: 2 servers, 2 tools"]
    await plugin._on_server_error({"server_name": "s", "error": "lost"}, None)
    assert plugin.get_status_lines()["B"] == ["MCP: 1 servers, 1 error(s)"]
    await plugin._on_server_disconnect({"server_name": "s"}, None)
    assert plugin.get_status_lines()["B"] == ["MCP: 1 servers, 1 tools"]


@pytest.mark.asyncio
async def test_interleaved_connecting_servers_are_counted_individually(plugin):
    await plugin._on_server_connect({"server_name": "a"}, None)
    await plugin._on_server_connect({"server_name": "a"}, None)
    await plugin._on_server_connect({"server_name": "b"}, None)
    await plugin._on_server_error({"server_name": "a", "error": "offline"}, None)
    assert plugin.get_status_lines()["B"] == ["MCP: Connecting (1 servers)"]
    await plugin._on_server_disconnect({"server_name": "a"}, None)
    assert plugin.get_status_lines()["B"] == ["MCP: Connecting (1 servers)"]
