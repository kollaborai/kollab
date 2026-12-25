"""Reload and shutdown reconcile grants even if a connection already vanished."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_shutdown_reconciles_grants_without_live_connection(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    revoke = AsyncMock()
    service = SimpleNamespace(revoke_disconnected_mcp_grants=revoke)
    bus = SimpleNamespace(get_service=lambda name: service if name == 'llm_service' else None)
    integration = MCPIntegration(event_bus=bus, workspace=tmp_path)
    integration.note_dynamic_mcp_grant('fixture')

    await integration.shutdown()

    revoke.assert_awaited_once_with('fixture')
    assert not integration._servers_with_dynamic_grants
