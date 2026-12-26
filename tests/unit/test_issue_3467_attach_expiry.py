"""An expired attach must not leave behind a newly opened connection."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


class ExpiredAttachLeftConnection(AssertionError):
    """A connection outlived the operation that created it."""


@pytest.mark.xfail(strict=True, raises=ExpiredAttachLeftConnection, reason="In-flight expiry is not fenced")
@pytest.mark.asyncio
async def test_connect_finishing_after_expiry_does_not_remain_attached(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["server"] = {"type": "http", "url": "https://fixture.invalid/mcp", "enabled": True}
    clock = [0.0]
    integration._mcp_mutations._now = lambda: clock[0]
    entered, release = asyncio.Event(), asyncio.Event()

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    async def connect(name):
        entered.set()
        await release.wait()
        integration.server_connections[name] = Connection()

    integration._connect_mcp_server_without_reload = connect
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    operation = await state.begin_mcp_attach(["server"])
    task = asyncio.create_task(state.attach_mcp_server(operation, "server"))
    try:
        await entered.wait()
        clock[0] = 7200.0
        release.set()
        with pytest.raises(ValueError, match="no longer"):
            await task
        if "server" in integration.server_connections:
            raise ExpiredAttachLeftConnection("Expired attach left a live connection")
        assert "server" not in integration.session_servers
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        await integration.shutdown()
