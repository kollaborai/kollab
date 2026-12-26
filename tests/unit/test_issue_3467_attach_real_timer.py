"""The event-loop timer actually dispatches idle attach cleanup."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import kollabor.state.local as local_module
from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_event_loop_dispatches_expired_attach_cleanup(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["server"] = {"type": "http", "url": "https://fixture.invalid/mcp", "enabled": True}
    clock = [0.0]
    integration._mcp_mutations._now = lambda: clock[0]
    finished = asyncio.Event()
    real_schedule = local_module._schedule_mcp_attach_callback

    def schedule_immediately(_delay, callback):
        async def observed():
            try:
                await callback()
            finally:
                finished.set()

        return real_schedule(0, observed)

    monkeypatch.setattr(local_module, "_schedule_mcp_attach_callback", schedule_immediately)
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    async def connect(name):
        integration.server_connections[name] = Connection()

    integration._connect_mcp_server_without_reload = connect
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    clock[0] = 7200.0
    await asyncio.wait_for(finished.wait(), 30)
    assert "server" not in integration.server_connections
    assert "server" not in integration.session_servers
    connection.close.assert_awaited_once()
