"""Expiry cleanup handles all servers without closing later user connections."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.parametrize("reconnect_first", [False, True])
@pytest.mark.asyncio
async def test_expiry_cleans_owned_servers_and_preserves_later_reconnect(monkeypatch, tmp_path, reconnect_first):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    for name in ("first", "second"):
        integration.mcp_servers[name] = {"type": "http", "url": f"https://{name}.invalid/mcp", "enabled": True}
    clock = [0.0]
    integration._mcp_mutations._now = lambda: clock[0]
    entered, release = asyncio.Event(), asyncio.Event()
    connections = []

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    async def connect(name):
        if name == "second":
            entered.set()
            await release.wait()
        connection = Connection()
        connections.append(connection)
        integration.server_connections[name] = connection

    integration._connect_mcp_server_without_reload = connect
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    operation = await state.begin_mcp_attach(["first", "second"])
    await state.attach_mcp_server(operation, "first")
    original = integration.server_connections["first"]
    later = None
    if reconnect_first:
        await state.disconnect_mcp_server("first")
        await state.connect_mcp_server("first")
        later = integration.server_connections["first"]
    task = asyncio.create_task(state.attach_mcp_server(operation, "second"))
    try:
        await entered.wait()
        clock[0] = 7200.0
        release.set()
        with pytest.raises(ValueError, match="no longer"):
            await task
        assert "second" not in integration.server_connections
        connections[-1].close.assert_awaited_once()
        original.close.assert_awaited_once()
        if reconnect_first:
            assert integration.server_connections["first"] is later
            later.close.assert_not_awaited()
        else:
            assert "first" not in integration.server_connections
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        await integration.shutdown()
