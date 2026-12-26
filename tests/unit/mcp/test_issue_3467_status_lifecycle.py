"""MCP status counters follow the named server's actual transition."""

from unittest.mock import MagicMock

import pytest

from kollabor_events.models import Event, EventType
from plugins.mcp_status_plugin import MCPStatusPlugin


@pytest.mark.asyncio
async def test_error_on_connected_server_preserves_other_pending_count():
    plugin = MCPStatusPlugin(name='fixture', event_bus=MagicMock(), renderer=MagicMock(), config=MagicMock())
    plugin.mcp_servers = {
        'first': {'status': 'connected', 'tools': ['probe'], 'error': None},
        'second': {'status': 'connecting', 'tools': [], 'error': None},
    }
    plugin.connected_servers, plugin.connecting_count, plugin.total_tools = 1, 1, 1
    event = Event(type=EventType.MCP_SERVER_ERROR, data={'server_name': 'first', 'error': 'failed'}, source='test')
    await plugin._on_server_error(event.data, event)
    assert plugin.connected_servers == 0
    assert plugin.connecting_count == 1
    assert plugin.total_tools == 0


@pytest.mark.asyncio
async def test_duplicate_connected_event_does_not_inflate_count():
    plugin = MCPStatusPlugin(name='fixture', event_bus=MagicMock(), renderer=MagicMock(), config=MagicMock())
    plugin.mcp_servers = {'first': {'status': 'connected', 'tools': [], 'error': None}}
    plugin.connected_servers = 1
    event = Event(type=EventType.MCP_SERVER_CONNECTED, data={'server_name': 'first'}, source='test')
    await plugin._on_server_connected(event.data, event)
    assert plugin.connected_servers == 1


@pytest.mark.asyncio
async def test_disconnected_pending_server_clears_only_its_own_pending_count():
    plugin = MCPStatusPlugin(name='fixture', event_bus=MagicMock(), renderer=MagicMock(), config=MagicMock())
    plugin.mcp_servers = {
        'first': {'status': 'connecting', 'tools': [], 'error': None},
        'second': {'status': 'connecting', 'tools': [], 'error': None},
    }
    plugin.connecting_count = 2
    event = Event(type=EventType.MCP_SERVER_DISCONNECT, data={'server_name': 'first'}, source='test')
    await plugin._on_server_disconnect(event.data, event)
    assert plugin.connecting_count == 1
