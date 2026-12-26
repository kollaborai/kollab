"""Shutdown closes in-flight authorization before removing session grants."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_shutdown_cancels_sign_in_before_revoking_grants(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    events = []

    async def revoke(_server):
        events.append("revoke")

    service = SimpleNamespace(revoke_disconnected_mcp_grants=revoke)
    bus = SimpleNamespace(get_service=lambda _name: service, emit_with_hooks=AsyncMock())
    integration = MCPIntegration(event_bus=bus, workspace=tmp_path)
    integration.note_dynamic_mcp_grant("fixture")
    task = asyncio.create_task(asyncio.Event().wait())
    authorization = SimpleNamespace(cancel=lambda: events.append("cancel"))
    integration._oauth_attempts["attempt"] = ("fixture", authorization, task)

    await integration.shutdown()

    assert events == ["cancel", "revoke"]
    assert task.cancelled()
