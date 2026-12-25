"""A failed cleanup during identity rejection stays visible to the user."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_conflict_reports_when_the_rejected_server_does_not_stop(monkeypatch, tmp_path):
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
            return [{'name': 'probe', 'inputSchema': {'type': 'object'}}]

        async def close(self):
            if self.name == 'second':
                raise RuntimeError('fixture server still running')
            self.initialized = False

    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, 'MCPHttpConnection', Connection)
    monkeypatch.setattr(mcp_integration, '_mcp_tool_id', lambda *_args: 'same_alias')
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers = {
        'first': {'type': 'http', 'url': 'https://first.invalid/mcp'},
        'second': {'type': 'http', 'url': 'https://second.invalid/mcp'},
    }
    try:
        await integration.connect_mcp_server('first')
        await integration.connect_mcp_server('second')
        assert 'second' not in integration.server_connections
        assert integration.server_errors['second'] == 'server_stop_failed'
        assert integration.tool_registry['same_alias']['server'] == 'first'
    finally:
        await integration.shutdown()
