"""A session reload cannot retain a stale connected authorization result."""

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_shutdown_invalidates_connected_authorization_status(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration._oauth_results['done'] = ('fixture', 'connected')

    await integration.shutdown()

    assert integration.mcp_authorization_status('fixture', 'done') == 'disconnected'
