"""Server registration cannot overwrite an existing provider wire alias."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_manual_registration_rejects_an_existing_alias(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, '_mcp_tool_id', lambda *_args: 'same_alias')
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    assert await integration.register_mcp_tool('one', 'first')
    assert not await integration.register_mcp_tool('two', 'second')
    assert integration.tool_registry['same_alias']['server'] == 'first'


@pytest.mark.asyncio
async def test_discovery_rejects_an_existing_alias(monkeypatch, tmp_path):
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
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers = {
        'first': {'type': 'http', 'url': 'https://first.invalid/mcp'},
        'second': {'type': 'http', 'url': 'https://second.invalid/mcp'},
    }
    try:
        await integration.connect_mcp_server('first')
        await integration.connect_mcp_server('second')
        assert integration.tool_registry['same_alias']['server'] == 'first'
        assert integration.server_errors['second'] == 'tool_identity_collision'
    finally:
        await integration.shutdown()
