"""Authorization does not claim connection after a concurrent disconnect."""

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_disconnect_during_finalization_does_not_report_connected(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.server_connections['fixture'] = SimpleNamespace(initialized=True)

    async def finish(_server, _tools):
        integration.server_connections.clear()

    async def connected():
        return []

    integration._finish_authorized_server = finish
    integration._oauth_attempts['attempt'] = (
        'fixture', SimpleNamespace(complete=MagicMock()), asyncio.create_task(connected())
    )
    with pytest.raises(ValueError, match='authorization failed'):
        await integration.complete_mcp_authorization('attempt', 'fixture-code', 'fixture-state')
