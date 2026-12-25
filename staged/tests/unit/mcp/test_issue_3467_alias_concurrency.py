"""Concurrent discovery cannot publish conflicting provider identities."""

import asyncio

import pytest

from kollabor_agent import mcp_integration
from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_concurrent_servers_cannot_replace_each_others_tools(monkeypatch, tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    class Bus:
        def get_service(self, _name):
            return None

        async def emit_with_hooks(self, event, payload, **_kwargs):
            if event == EventType.MCP_SERVER_CONNECTED and payload['server_name'] == 'first':
                entered.set()
                await release.wait()

    class Connection:
        initialized = False

        def __init__(self, *_args, **_kwargs):
            pass

        async def connect(self):
            return True

        async def initialize(self):
            self.initialized = True
            return True

        async def list_tools(self):
            return [{'name': 'probe', 'inputSchema': {'type': 'object'}}]

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, 'MCPHttpConnection', Connection)
    monkeypatch.setattr(mcp_integration, '_mcp_tool_id', lambda *_args: 'same_alias')
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=Bus())
    integration.mcp_servers = {
        'first': {'type': 'http', 'url': 'https://first.invalid/mcp'},
        'second': {'type': 'http', 'url': 'https://second.invalid/mcp'},
    }
    first = asyncio.create_task(integration._connect_and_list_tools('first', 'https://first.invalid/mcp'))
    try:
        await asyncio.wait_for(entered.wait(), 120)
        await asyncio.wait_for(
            integration._connect_and_list_tools('second', 'https://second.invalid/mcp'), 120
        )
        release.set()
        await asyncio.wait_for(first, 120)
        assert integration.tool_registry['same_alias']['server'] == 'first'
        assert 'second' not in integration.server_connections
        assert integration.server_errors['second'] == 'tool_identity_collision'
    finally:
        release.set()
        await asyncio.gather(first, return_exceptions=True)
        await integration.shutdown()
