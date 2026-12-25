"""A completed OAuth attempt cannot grant tools removed by a replacement."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
@pytest.mark.parametrize('connected', [False, True])
async def test_stale_authorization_does_not_grant_old_tools(monkeypatch, tmp_path, connected):
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration._auto_grant_mcp_tools = AsyncMock()
    integration._push_env_mcp_connect = MagicMock()
    integration._refresh_native_tools_after_reload = AsyncMock()
    if connected:
        integration.server_connections['fixture'] = SimpleNamespace(initialized=True)
        integration.tool_registry['new-wire'] = {'server': 'fixture'}

    await integration._finish_authorized_server('fixture', [{'name': 'old-wire'}])

    integration._auto_grant_mcp_tools.assert_not_awaited()
    integration._push_env_mcp_connect.assert_not_called()
