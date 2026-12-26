"""A lost attach acknowledgement must remain distinguishable from an unknown outcome."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.mcp_mutation_tracking import MCPMutationTracker


@pytest.fixture
def agent(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["server"] = {"type": "http", "url": "https://fixture.invalid/mcp", "enabled": True}
    clock = [0.0]
    integration._mcp_mutations._now = lambda: clock[0]
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    async def connect(name):
        integration.server_connections[name] = Connection()

    integration._connect_mcp_server_without_reload = connect
    return state, integration, clock


@pytest.mark.asyncio
async def test_lost_finish_response_can_be_queried_without_touching_later_work(agent):
    state, integration, clock = agent
    operation = await state.begin_mcp_attach(["server"])
    assert await state.get_mcp_attach_status(operation) == {"status": "pending"}
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    await state.finish_mcp_attach(operation)  # Simulate the acknowledgement being lost.
    await state.finish_mcp_attach(operation)
    integration.session_servers["server"] = {"enabled": False}
    assert await state.get_mcp_attach_status(operation) == {"status": "confirmed"}
    assert integration.server_connections["server"] is connection
    connection.close.assert_not_awaited()
    clock[0] = 7200.0
    assert await state.get_mcp_attach_status(operation) == {"status": "unknown"}
    await integration.shutdown()


@pytest.mark.asyncio
async def test_lost_rollback_response_reports_conflicts_and_returns_a_copy(agent):
    state, integration, _clock = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    integration.session_servers["server"] = {"enabled": False}
    assert await state.rollback_mcp_attach(operation) == {"conflicts": ["server"]}
    assert await state.rollback_mcp_attach(operation) == {"conflicts": ["server"]}
    receipt = await state.get_mcp_attach_status(operation)
    assert receipt == {"status": "rolled_back", "conflicts": ["server"]}
    receipt["conflicts"].clear()
    assert await state.get_mcp_attach_status(operation) == {"status": "rolled_back", "conflicts": ["server"]}
    await integration.shutdown()


@pytest.mark.asyncio
async def test_expired_cleanup_has_a_distinct_receipt(agent):
    state, integration, clock = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    clock[0] = 7200.0
    assert await state.get_mcp_attach_status(operation) == {"status": "cleanup_pending"}
    assert await state.reap_expired_mcp_attaches() == {"reaped": 1, "pending": 0, "conflicts": []}
    assert await state.get_mcp_attach_status(operation) == {"status": "expired", "conflicts": []}
    await integration.shutdown()


@pytest.mark.asyncio
async def test_receipts_are_bounded_without_evicting_unexpired_outcomes(agent):
    state, integration, clock = agent
    integration._mcp_mutations._receipt_limit = 2
    first = await state.begin_mcp_attach(["server"])
    assert await state.rollback_mcp_attach(first) == {"conflicts": []}
    second = await state.begin_mcp_attach(["server"])
    assert await state.rollback_mcp_attach(second) == {"conflicts": []}
    with pytest.raises(ValueError, match="Too many"):
        await state.begin_mcp_attach(["server"])
    assert (await state.get_mcp_attach_status(first))["status"] == "rolled_back"
    clock[0] = 7200.0
    third = await state.begin_mcp_attach(["server"])
    assert await state.get_mcp_attach_status(first) == {"status": "unknown"}
    await state.rollback_mcp_attach(third)


@pytest.mark.asyncio
async def test_status_is_available_while_rollback_waits_for_close(agent):
    state, integration, _clock = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    entered, release = asyncio.Event(), asyncio.Event()

    async def close():
        entered.set()
        await release.wait()

    integration.server_connections["server"].close.side_effect = close
    task = asyncio.create_task(state.rollback_mcp_attach(operation))
    try:
        await entered.wait()
        assert await state.get_mcp_attach_status(operation) == {"status": "pending"}
        release.set()
        assert await task == {"conflicts": []}
        assert await state.get_mcp_attach_status(operation) == {"status": "rolled_back", "conflicts": []}
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        await integration.shutdown()


@pytest.mark.asyncio
async def test_failed_cleanup_keeps_pending_status_until_retry_succeeds(agent):
    state, integration, _clock = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    integration.server_connections["server"].close.side_effect = [RuntimeError("fixture"), None]
    assert await state.rollback_mcp_attach(operation) == {"conflicts": ["server"]}
    assert await state.get_mcp_attach_status(operation) == {"status": "pending"}
    assert await state.rollback_mcp_attach(operation) == {"conflicts": []}
    assert await state.get_mcp_attach_status(operation) == {"status": "rolled_back", "conflicts": []}


def test_active_watch_reserves_outcome_capacity_and_tokens_cannot_collide(monkeypatch):
    tracker = MCPMutationTracker()
    tracker._receipt_limit = 1
    monkeypatch.setattr("kollabor_agent.mcp_mutation_tracking.secrets.token_hex", lambda _size: "a" * 64)
    operation = tracker.begin(["server"], lifetime=30, preserve_expired=True)
    with pytest.raises(ValueError, match="Too many"):
        tracker.begin(["other"], lifetime=30, preserve_expired=True)
    tracker.finish(operation, outcome="confirmed")
    tracker._receipt_limit = 2
    with pytest.raises(RuntimeError, match="identifier"):
        tracker.begin(["other"], lifetime=30, preserve_expired=True)
    assert tracker.status(operation) == {"status": "confirmed"}
    assert tracker.status([]) == {"status": "unknown"}


def test_overlarge_lifetime_is_rejected_without_numeric_overflow():
    with pytest.raises(ValueError, match="Invalid"):
        MCPMutationTracker().begin(["server"], lifetime=10**1000)
