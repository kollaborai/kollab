"""Alias failures leave status listeners with an accurate lifecycle."""

import pytest

from kollabor_agent import mcp_integration
from kollabor_events.models import EventType


class _Connection:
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


@pytest.mark.asyncio
async def test_conflicting_identity_emits_server_error(monkeypatch, tmp_path):
    events = []

    class Bus:
        def get_service(self, _name):
            return None

        async def emit_with_hooks(self, event, payload, **_kwargs):
            events.append((event, payload))

    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, 'MCPHttpConnection', _Connection)
    monkeypatch.setattr(mcp_integration, '_mcp_tool_id', lambda *_args: 'same_alias')
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=Bus())
    integration.mcp_servers = {
        'first': {'type': 'http', 'url': 'https://first.invalid/mcp'},
        'second': {'type': 'http', 'url': 'https://second.invalid/mcp'},
    }
    try:
        await integration.connect_mcp_server('first')
        await integration.connect_mcp_server('second')
        assert any(event == EventType.MCP_SERVER_ERROR and payload['server_name'] == 'second'
                   for event, payload in events)
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_failed_registration_hook_emits_disconnect(monkeypatch, tmp_path):
    events = []

    class Bus:
        async def emit_with_hooks(self, event, payload, **_kwargs):
            events.append((event, payload))
            if event == EventType.MCP_TOOL_REGISTER:
                raise RuntimeError('fixture hook failed')

    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, 'MCPHttpConnection', _Connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=Bus())
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': 'https://fixture.invalid/mcp'}
    with pytest.raises(RuntimeError, match='fixture hook'):
        await integration._connect_and_list_tools('fixture', 'https://fixture.invalid/mcp')
    assert not integration.server_connections and not integration.tool_registry
    assert any(event == EventType.MCP_SERVER_DISCONNECT and payload['server_name'] == 'fixture'
               for event, payload in events)
