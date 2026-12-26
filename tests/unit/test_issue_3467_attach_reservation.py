"""A begin request can be retried without creating a second attach."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import kollabor.state.local as local_module
from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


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
async def test_retry_after_lost_begin_preserves_the_original_snapshot(agent):
    state, integration, _clock = agent
    operation = await state.reserve_mcp_attach(["server"])
    assert await state.get_mcp_attach_status(operation) == {"status": "reserved"}
    assert "server" not in integration.session_servers
    assert await state.begin_reserved_mcp_attach(operation, ["server"]) == operation
    integration.session_servers["server"] = {"enabled": False, "env": {"SOURCE": "later"}}
    assert await state.begin_reserved_mcp_attach(operation, ["server"]) == operation
    assert await state.rollback_mcp_attach(operation) == {"conflicts": ["server"]}
    assert integration.session_servers["server"]["env"]["SOURCE"] == "later"


@pytest.mark.asyncio
async def test_delayed_begin_cannot_recreate_a_confirmed_or_expired_operation(agent):
    state, integration, clock = agent
    operation = await state.reserve_mcp_attach(["server"])
    await state.begin_reserved_mcp_attach(operation, ["server"])
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    await state.finish_mcp_attach(operation)
    assert await state.begin_reserved_mcp_attach(operation, ["server"]) == operation
    assert await state.get_mcp_attach_status(operation) == {"status": "confirmed"}
    assert integration.server_connections["server"] is connection
    clock[0] = 7200.0
    with pytest.raises(ValueError, match="no longer"):
        await state.begin_reserved_mcp_attach(operation, ["server"])
    assert integration.server_connections["server"] is connection
    await integration.shutdown()


@pytest.mark.asyncio
async def test_reservation_is_bound_to_names_and_expires_without_mutation(agent):
    state, integration, clock = agent
    operation = await state.reserve_mcp_attach(["server"])
    with pytest.raises(ValueError, match="names"):
        await state.begin_reserved_mcp_attach(operation, ["different"])
    clock[0] = 120.0
    assert await state.get_mcp_attach_status(operation) == {"status": "unknown"}
    with pytest.raises(ValueError, match="no longer"):
        await state.begin_reserved_mcp_attach(operation, ["server"])
    assert not integration.session_servers
    assert not integration.server_connections


@pytest.mark.asyncio
async def test_lost_reservations_are_bounded_and_expire(agent):
    state, integration, clock = agent
    integration._mcp_mutations._limit = 1
    first = await state.reserve_mcp_attach(["server"])
    with pytest.raises(ValueError, match="Too many"):
        await state.reserve_mcp_attach(["server"])
    clock[0] = 120.0
    second = await state.reserve_mcp_attach(["server"])
    assert first != second
    assert await state.get_mcp_attach_status(first) == {"status": "unknown"}


@pytest.mark.asyncio
async def test_failed_cleanup_scheduling_does_not_allow_a_late_begin(agent, monkeypatch):
    state, integration, _clock = agent
    operation = await state.reserve_mcp_attach(["server"])

    def unavailable(_delay, _callback):
        raise OSError("fixture")

    monkeypatch.setattr(local_module, "_schedule_mcp_attach_callback", unavailable)
    with pytest.raises(ValueError, match="could not be scheduled"):
        await state.begin_reserved_mcp_attach(operation, ["server"])
    assert await state.get_mcp_attach_status(operation) == {"status": "unknown"}
    with pytest.raises(ValueError, match="no longer"):
        await state.begin_reserved_mcp_attach(operation, ["server"])
    assert not integration.session_servers
    assert not integration.server_connections


@pytest.mark.asyncio
async def test_concurrent_begin_retries_capture_only_once(agent, monkeypatch):
    state, integration, _clock = agent
    integration.session_servers["server"] = {"enabled": False}
    operation = await state.reserve_mcp_attach(["server"])
    capture = state._capture_mcp_attach_records
    calls = []

    def counted_capture(*args):
        calls.append(True)
        return capture(*args)

    monkeypatch.setattr(state, "_capture_mcp_attach_records", counted_capture)
    assert await asyncio.gather(
        state.begin_reserved_mcp_attach(operation, ["server"]),
        state.begin_reserved_mcp_attach(operation, ["server"]),
    ) == [operation, operation]
    assert calls == [True]
    assert await state.rollback_mcp_attach(operation) == {"conflicts": []}


@pytest.mark.asyncio
async def test_completed_token_rejects_different_or_reordered_names(agent):
    state, _integration, _clock = agent
    operation = await state.reserve_mcp_attach(["server", "other"])
    await state.begin_reserved_mcp_attach(operation, ["server", "other"])
    await state.rollback_mcp_attach(operation)
    for names in (["other", "server"], ["server"], ["server", "other", "third"]):
        with pytest.raises(ValueError, match="names"):
            await state.begin_reserved_mcp_attach(operation, names)
    assert await state.get_mcp_attach_status(operation) == {"status": "rolled_back", "conflicts": []}


@pytest.mark.asyncio
async def test_invalid_operation_ids_never_start_a_reservation(agent):
    state, integration, _clock = agent
    for operation in ("x" * 64, "0" * 63, "0" * 65, "", None, []):
        assert await state.get_mcp_attach_status(operation) == {"status": "unknown"}
        with pytest.raises(ValueError, match="identifier"):
            await state.begin_reserved_mcp_attach(operation, ["server"])
    assert not integration.session_servers
    assert not integration.server_connections


@pytest.mark.asyncio
async def test_rollback_of_reservation_fences_a_late_begin(agent):
    state, integration, _clock = agent
    operation = await state.reserve_mcp_attach(["server"])
    assert await state.rollback_mcp_attach(operation) == {"conflicts": []}
    assert await state.rollback_mcp_attach(operation) == {"conflicts": []}
    assert await state.begin_reserved_mcp_attach(operation, ["server"]) == operation
    assert await state.get_mcp_attach_status(operation) == {"status": "rolled_back", "conflicts": []}
    with pytest.raises(ValueError, match="no longer"):
        await state.attach_mcp_server(operation, "server")
    assert not integration.session_servers
    assert not integration.server_connections
