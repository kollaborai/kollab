"""Idle attach expiration must schedule cleanup and retry failed stops."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import kollabor.state.local as local_module
from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


class MissingExpiryTimer(AssertionError):
    """The agent did not schedule cleanup for an unfinished attach."""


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

    monkeypatch.setattr(local_module, "_schedule_mcp_attach_callback", schedule, raising=False)
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    async def connect(name):
        integration.server_connections[name] = Connection()

    integration._connect_mcp_server_without_reload = connect
    return state, integration, clock, scheduled


@pytest.mark.xfail(strict=True, raises=MissingExpiryTimer, reason="Idle expiration is not scheduled")
@pytest.mark.asyncio
async def test_idle_expiry_cleans_without_an_external_reap(agent):
    state, integration, clock, scheduled = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    if not scheduled:
        raise MissingExpiryTimer("No expiry callback was scheduled")
    assert scheduled[0][0] == 7200
    clock[0] = 7200.0
    await scheduled[0][1]()
    assert "server" not in integration.server_connections
    assert "server" not in integration.session_servers
    connection.close.assert_awaited_once()


@pytest.mark.xfail(strict=True, raises=MissingExpiryTimer, reason="Idle expiration is not scheduled")
@pytest.mark.asyncio
async def test_confirmed_attach_cancels_its_expiry_timer(agent):
    state, integration, _clock, scheduled = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    if not scheduled:
        raise MissingExpiryTimer("No expiry callback was scheduled")
    await state.finish_mcp_attach(operation)
    assert scheduled[0][2].cancelled
    await integration.shutdown()


@pytest.mark.xfail(strict=True, raises=MissingExpiryTimer, reason="Idle expiration is not scheduled")
@pytest.mark.asyncio
async def test_failed_expiry_cleanup_is_scheduled_for_retry(agent):
    state, integration, clock, scheduled = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    connection.close.side_effect = [RuntimeError("fixture"), None]
    if not scheduled:
        raise MissingExpiryTimer("No expiry callback was scheduled")
    clock[0] = 7200.0
    await scheduled[0][1]()
    assert integration._pending_mcp_cleanup["server"] is connection
    assert len(scheduled) == 2 and scheduled[1][0] == 30
    await scheduled[1][1]()
    assert "server" not in integration._pending_mcp_cleanup
    assert connection.close.await_count == 2
