"""An unrelated or repeated disconnect must not change another server count."""

from unittest.mock import MagicMock

import pytest

from kollabor_events.models import Event, EventType
from plugins.mcp_status_plugin import MCPStatusPlugin


@pytest.mark.asyncio
async def test_repeated_disconnect_does_not_decrement_another_server():
    plugin = MCPStatusPlugin(name='fixture', event_bus=MagicMock(), renderer=MagicMock(), config=MagicMock())
    plugin.mcp_servers = {
        'connected': {'status': 'connected', 'tools': ['probe'], 'error': None},
        'stopped': {'status': 'disconnected', 'tools': [], 'error': None},
    }
    plugin.connected_servers = 1
    event = Event(type=EventType.MCP_SERVER_DISCONNECT, data={'server_name': 'stopped'}, source='test')
    await plugin._on_server_disconnect(event.data, event)
    assert plugin.connected_servers == 1
