"""An unsuccessful stdio connection is not a connected empty server."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['configured', 'manifest'])
@pytest.mark.parametrize('connected', [False, True])
async def test_discovery_distinguishes_failure_from_zero_tools(monkeypatch, tmp_path, kind, connected):
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    if kind == 'configured':
        integration.mcp_servers['fixture'] = {'type': 'stdio', 'command': 'fixture'}

    async def discover(discovered):
        if kind == 'manifest':
            discovered['fixture'] = {'status': 'local', 'manifest': {'command': 'fixture'}}

    async def connect(*_args, **_kwargs):
        if connected:
            integration.server_connections['fixture'] = SimpleNamespace(initialized=True)
        return []

    integration._discover_local_servers = discover
    integration._connect_and_list_tools = connect
    integration._connect_and_list_tools_unlocked = connect
    integration._push_env_mcp_connect = MagicMock()
    integration._auto_grant_mcp_tools = AsyncMock()
    result = await integration.discover_mcp_servers()
    assert result['fixture']['status'] == ('no_tools' if connected else 'error')
    if not connected:
        integration._push_env_mcp_connect.assert_not_called()
        integration._auto_grant_mcp_tools.assert_not_awaited()
