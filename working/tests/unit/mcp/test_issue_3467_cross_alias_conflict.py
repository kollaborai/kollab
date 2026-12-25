"""A server cannot make another server's wire alias ambiguous."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_raw_name_cannot_shadow_an_existing_wire_alias(monkeypatch, tmp_path):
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
            name = 'probe' if self.name == 'first' else 'first_alias'
            return [{'name': name, 'inputSchema': {'type': 'object'}}]

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, 'MCPHttpConnection', Connection)
    monkeypatch.setattr(mcp_integration, '_mcp_tool_id', lambda server, _endpoint, _name: f'{server}_alias')
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration._get_registry_tools = lambda: []
    integration.mcp_servers = {
        'first': {'type': 'http', 'url': 'https://first.invalid/mcp'},
        'second': {'type': 'http', 'url': 'https://second.invalid/mcp'},
    }
    try:
        await integration.connect_mcp_server('first')
        await integration.connect_mcp_server('second')
        assert 'second' not in integration.server_connections
        assert integration.server_errors['second'] == 'tool_identity_collision'
        assert [tool['name'] for tool in integration.get_tool_definitions_for_api()] == ['first_alias']
    finally:
        await integration.shutdown()
