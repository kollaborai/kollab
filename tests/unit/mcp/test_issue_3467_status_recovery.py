"""MCP status errors clear when the affected server reconnects."""

from unittest.mock import MagicMock

import pytest

from kollabor_events.models import Event, EventType
from plugins.mcp_status_plugin import MCPStatusPlugin


@pytest.mark.asyncio
async def test_recovered_server_does_not_remain_in_error_count():
    plugin = MCPStatusPlugin(name='fixture', event_bus=MagicMock(), renderer=MagicMock(), config=MagicMock())
    error = Event(type=EventType.MCP_SERVER_ERROR, data={'server_name': 'first', 'error': 'failed'}, source='test')
    connected = Event(type=EventType.MCP_SERVER_CONNECTED, data={'server_name': 'first'}, source='test')
    await plugin._on_server_error(error.data, error)
    assert plugin.error_count == 1
    await plugin._on_server_connected(connected.data, connected)
    assert plugin.error_count == 0
