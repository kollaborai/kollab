"""Atomic MCP registration rolls back when its lifecycle hook stops."""

import asyncio

import pytest

from kollabor_agent import mcp_integration
from kollabor_events.models import EventType


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', ['error', 'cancel'])
async def test_registration_rolls_back_when_connect_hook_stops(monkeypatch, tmp_path, failure):
    entered = asyncio.Event()

    class Bus:
        async def emit_with_hooks(self, event, _payload, **_kwargs):
            if event == EventType.MCP_SERVER_CONNECTED:
                entered.set()
                if failure == 'error':
                    raise RuntimeError('fixture hook failed')
                await asyncio.Event().wait()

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
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=Bus())
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': 'https://fixture.invalid/mcp'}
    task = asyncio.create_task(integration._connect_and_list_tools('fixture', 'https://fixture.invalid/mcp'))
    await asyncio.wait_for(entered.wait(), 120)
    if failure == 'cancel':
        task.cancel()
    with pytest.raises(RuntimeError if failure == 'error' else asyncio.CancelledError):
        await task
    assert not integration.server_connections
    assert not integration.tool_registry
    assert not integration._active_connections
