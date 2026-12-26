"""MCP tools stay unavailable until their connection hooks complete."""

import asyncio

import pytest

from kollabor_agent import mcp_integration
from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_pending_connection_is_not_exposed_to_tools_or_callers(monkeypatch, tmp_path):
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
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=Bus())
    integration._get_registry_tools = lambda: []
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': 'https://fixture.invalid/mcp'}
    task = asyncio.create_task(integration._connect_and_list_tools('fixture', 'https://fixture.invalid/mcp'))
    try:
        await asyncio.wait_for(entered.wait(), 120)
        assert 'fixture' not in integration.server_connections
        assert not integration.tool_registry
        assert not integration.get_tool_definitions_for_api()
        release.set()
        assert len(await asyncio.wait_for(task, 120)) == 1
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        await integration.shutdown()
