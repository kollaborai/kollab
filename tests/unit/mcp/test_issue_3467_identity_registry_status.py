"""Unavailable identity checks produce an actionable connection state."""

import pytest

from kollabor_agent import mcp_integration, tool_registry


@pytest.mark.asyncio
async def test_connection_reports_missing_identity_registry(monkeypatch, tmp_path):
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

    def unavailable():
        raise RuntimeError('fixture registry unavailable')

    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, 'MCPHttpConnection', Connection)
    monkeypatch.setattr(tool_registry, 'get_registry', unavailable)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': 'https://fixture.invalid/mcp'}
    await integration.connect_mcp_server('fixture')
    assert 'fixture' not in integration.server_connections
    assert integration.server_errors['fixture'] == 'identity_check_unavailable'
    assert not integration.tool_registry
