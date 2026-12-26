"""Attach rollback cannot finish while session grant removal is pending."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_failed_grant_removal_keeps_attach_retryable(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["server"] = {"type": "http", "url": "https://fixture.invalid/mcp", "enabled": True}
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    async def connect(name):
        integration.server_connections[name] = Connection()

    attempts = 0

    async def revoke(name):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            integration._pending_mcp_revocations.add(name)
            return False
        integration._pending_mcp_revocations.discard(name)
        return True

    integration._connect_mcp_server_without_reload = connect
    integration._revoke_mcp_session_grants = revoke
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    assert await state.rollback_mcp_attach(operation) == {"conflicts": ["server"]}
    assert "server" in integration._pending_mcp_revocations
    assert await state.rollback_mcp_attach(operation) == {"conflicts": []}
    assert "server" not in integration._pending_mcp_revocations
    assert "server" not in integration.session_servers
