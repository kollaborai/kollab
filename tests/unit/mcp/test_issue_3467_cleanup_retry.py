"""A server that did not stop must be reconciled before reconnecting."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_reconnect_waits_for_rejected_server_cleanup(monkeypatch, tmp_path):
    starts, allow_stop = [], {'value': False}

    class Connection:
        initialized = False

        def __init__(self, name, _url):
            self.name = name
            starts.append(name)

        async def connect(self):
            return True

        async def initialize(self):
            self.initialized = True
            return True

        async def list_tools(self):
            return [{'name': 'probe', 'inputSchema': {'type': 'object'}}]

        async def close(self):
            if self.name == 'second' and not allow_stop['value']:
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
        assert integration.server_errors['second'] == 'server_stop_failed'
        await integration.connect_mcp_server('second')
        assert starts.count('second') == 1
        assert integration.server_errors['second'] == 'server_stop_failed'
        allow_stop['value'] = True
        await integration.connect_mcp_server('second')
        assert starts.count('second') == 2
        assert integration.server_errors['second'] == 'tool_identity_collision'
    finally:
        allow_stop['value'] = True
        await integration.shutdown()
