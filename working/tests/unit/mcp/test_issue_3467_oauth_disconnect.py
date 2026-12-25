"""Disconnect cancels pending authorization and invalidates stale status."""

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_disconnect_cancels_authorization_before_waiting_for_server_lock(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': 'https://example.invalid/mcp'}
    authorization = SimpleNamespace(cancel=MagicMock())
    task = asyncio.create_task(asyncio.Event().wait())
    integration._oauth_attempts['attempt'] = ('fixture', authorization, task)

    class CheckingLock:
        async def __aenter__(self):
            authorization.cancel.assert_called_once()

        async def __aexit__(self, *_args):
            pass

    integration._server_connection_locks['fixture'] = CheckingLock()
    try:
        await integration.disconnect_mcp_server('fixture')
        assert task.cancelled()
        assert integration.mcp_authorization_status('fixture', 'attempt') == 'cancelled'
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_disconnected_server_does_not_keep_connected_authorization_status(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': 'https://example.invalid/mcp'}
    integration._oauth_results['done'] = ('fixture', 'connected')
    await integration.disconnect_mcp_server('fixture')
    assert integration.mcp_authorization_status('fixture', 'done') == 'disconnected'
