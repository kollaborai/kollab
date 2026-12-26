"""Attach expiry timers must preserve work on early and failed scheduling."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import kollabor.state.local as local_module
from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.fixture
def agent(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["server"] = {"type": "http", "url": "https://fixture.invalid/mcp", "enabled": True}
    clock = [0.0]
    integration._mcp_mutations._now = lambda: clock[0]
    scheduled = []

    class Handle:
        cancelled = False

        def cancel(self):
            self.cancelled = True

    def schedule(delay, callback):
        handle = Handle()
        scheduled.append((delay, callback, handle))
        return handle

    monkeypatch.setattr(local_module, "_schedule_mcp_attach_callback", schedule)
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    async def connect(name):
        integration.server_connections[name] = Connection()

    integration._connect_mcp_server_without_reload = connect
    return state, integration, clock, scheduled


@pytest.mark.asyncio
async def test_early_timer_reschedules_and_stale_callback_does_nothing(agent):
    state, integration, clock, scheduled = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    clock[0] = 5.0
    await scheduled[0][1]()
    assert len(scheduled) == 2 and scheduled[1][0] == 7195
    connection.close.assert_not_awaited()
    await state.finish_mcp_attach(operation)
    assert scheduled[1][2].cancelled
    clock[0] = 7200.0
    await scheduled[1][1]()
    assert integration.server_connections["server"] is connection
    connection.close.assert_not_awaited()
    await integration.shutdown()


@pytest.mark.asyncio
async def test_failed_initial_schedule_does_not_leave_a_watch(agent, monkeypatch):
    state, integration, _clock, _scheduled = agent

    def unavailable(_delay, _callback):
        raise OSError("fixture")

    monkeypatch.setattr(local_module, "_schedule_mcp_attach_callback", unavailable)
    with pytest.raises(ValueError, match="could not be scheduled"):
        await state.begin_mcp_attach(["server"])
    assert not integration._mcp_mutations._watches
    assert "server" not in integration.session_servers


@pytest.mark.xfail(strict=True, raises=OSError, reason="Retry scheduling failure escapes the cleanup callback")
@pytest.mark.asyncio
async def test_retry_scheduling_failure_keeps_cleanup_record(agent, monkeypatch, caplog):
    state, integration, clock, scheduled = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    connection.close.side_effect = RuntimeError("fixture")

    def unavailable(_delay, _callback):
        raise OSError("fixture")

    monkeypatch.setattr(local_module, "_schedule_mcp_attach_callback", unavailable)
    clock[0] = 7200.0
    await scheduled[0][1]()
    assert integration._pending_mcp_cleanup["server"] is connection
    assert integration._mcp_mutations.expired_data(operation)
    assert "could not schedule" in caplog.text
