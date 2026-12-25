"""Disconnect can cancel a sign-in that owns the real per-server lock."""

import asyncio

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_disconnect_releases_pending_authorization_lock(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': 'https://example.invalid/mcp'}
    started = asyncio.Event()

    class Authorization:
        def __init__(self, *_args, **_kwargs):
            self.provider = object()

        async def challenge(self):
            await started.wait()
            return 'https://auth.example/authorize?state=fixture'

        def cancel(self):
            pass

    async def connect(server, _url, connection_override=None):
        async with integration._server_connection_lock(server):
            started.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(mcp_integration, 'MCPAuthorization', Authorization)
    monkeypatch.setattr(integration, '_connect_and_list_tools', connect)
    try:
        attempt = await asyncio.wait_for(
            integration.begin_mcp_authorization('fixture', 'http://127.0.0.1:12345/callback'), 120
        )
        await asyncio.wait_for(integration.disconnect_mcp_server('fixture'), 120)
        assert integration.mcp_authorization_status('fixture', attempt['attempt_id']) == 'cancelled'
        assert not integration._server_connection_lock('fixture').locked()
        assert not integration.server_connections
        assert integration.session_servers['fixture']['enabled'] is False
    finally:
        await integration.shutdown()
