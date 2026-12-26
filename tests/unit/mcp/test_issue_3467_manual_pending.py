"""Manual registration cannot take an alias reserved by a connection."""

import asyncio

import pytest

from kollabor_agent import mcp_integration
from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_manual_registration_cannot_take_pending_alias(monkeypatch, tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    class Bus:
        async def emit_with_hooks(self, event, _payload, **_kwargs):
            if event == EventType.MCP_SERVER_CONNECTED:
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
    integration.mcp_servers['first'] = {'type': 'http', 'url': 'https://first.invalid/mcp'}
    task = asyncio.create_task(integration._connect_and_list_tools('first', 'https://first.invalid/mcp'))
    try:
        await asyncio.wait_for(entered.wait(), 120)
        assert not await integration.register_mcp_tool('other', 'second')
        release.set()
        await asyncio.wait_for(task, 120)
        assert integration.tool_registry['same_alias']['server'] == 'first'
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        await integration.shutdown()
