"""An alias conflict cannot expose a partially registered server."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_alias_conflict_leaves_no_partial_connection(monkeypatch, tmp_path):
    class Connection:
        initialized = False

        def __init__(self, name, _url):
            self.name = name

        async def connect(self):
            return True

        async def initialize(self):
            self.initialized = True
            return True

        async def list_tools(self):
            names = ['probe'] if self.name == 'first' else ['safe', 'probe']
            return [{'name': name, 'inputSchema': {'type': 'object'}} for name in names]

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, 'MCPHttpConnection', Connection)
    monkeypatch.setattr(mcp_integration, '_mcp_tool_id', lambda _server, _endpoint, name: f'{name}_alias')
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers = {
        'first': {'type': 'http', 'url': 'https://first.invalid/mcp'},
        'second': {'type': 'http', 'url': 'https://second.invalid/mcp'},
    }
    try:
        await integration.connect_mcp_server('first')
        await integration.connect_mcp_server('second')
        assert 'second' not in integration.server_connections
        assert set(integration.tool_registry) == {'probe_alias'}
        assert integration.tool_registry['probe_alias']['server'] == 'first'
        assert integration.server_errors['second'] == 'tool_identity_collision'
    finally:
        await integration.shutdown()
