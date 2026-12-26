"""Agent-owned attach operations preserve later changes and bound rollback."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.fixture
def agent(monkeypatch, tmp_path):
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

    integration._connect_mcp_server_without_reload = connect
    return state, integration


@pytest.mark.asyncio
async def test_clean_rollback_closes_only_the_owned_connection(agent):
    state, integration = agent
    unrelated = object()
    integration.server_connections["other"] = unrelated
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    assert await state.rollback_mcp_attach(operation) == {"conflicts": []}
    connection.close.assert_awaited_once()
    assert "server" not in integration.server_connections
    assert "server" not in integration.session_servers
    assert integration.server_connections["other"] is unrelated
    with pytest.raises(ValueError, match="no longer"):
        await state.rollback_mcp_attach(operation)


@pytest.mark.asyncio
async def test_change_before_attach_is_reported_without_overwriting_it(agent):
    state, integration = agent
    operation = await state.begin_mcp_attach(["server"])
    integration.session_servers["server"] = {"enabled": False}
    with pytest.raises(ValueError, match="changed"):
        await state.attach_mcp_server(operation, "server")
    assert await state.rollback_mcp_attach(operation) == {"conflicts": ["server"]}
    assert integration.session_servers["server"]["enabled"] is False


@pytest.mark.asyncio
async def test_competing_attaches_cannot_claim_each_others_connection(agent):
    state, integration = agent
    first = await state.begin_mcp_attach(["server"])
    second = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(first, "server")
    connection = integration.server_connections["server"]
    with pytest.raises(ValueError, match="changed"):
        await state.attach_mcp_server(second, "server")
    assert await state.rollback_mcp_attach(second) == {"conflicts": ["server"]}
    assert integration.server_connections["server"] is connection
    assert await state.rollback_mcp_attach(first) == {"conflicts": []}
    connection.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_unattempted_attach_does_not_rewrite_existing_settings(agent):
    state, integration = agent
    integration.session_servers["server"] = {"enabled": False, "env": {"EXAMPLE": "one"}}
    original = integration.session_servers["server"]
    operation = await state.begin_mcp_attach(["server"])
    assert await state.rollback_mcp_attach(operation) == {"conflicts": []}
    assert integration.session_servers["server"] is original


@pytest.mark.asyncio
async def test_unknown_mutable_settings_are_not_accepted(agent):
    state, integration = agent
    integration.session_servers["server"] = {"enabled": True, "extra": {"unsupported"}}
    with pytest.raises(ValueError, match="safely tracked"):
        await state.begin_mcp_attach(["server"])


@pytest.mark.asyncio
async def test_confirmed_attach_retires_its_operation(agent):
    state, integration = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    await state.finish_mcp_attach(operation)
    with pytest.raises(ValueError, match="no longer"):
        await state.rollback_mcp_attach(operation)
    assert integration.server_connections["server"] is connection
    await integration.shutdown()


@pytest.mark.asyncio
async def test_child_task_change_during_connect_prevents_rollback(agent):
    state, integration = agent
    connect = integration._connect_mcp_server_without_reload

    async def connect_with_direct_change(name):
        await connect(name)

        async def change():
            integration.session_servers[name]["enabled"] = False

        await asyncio.create_task(change())

    integration._connect_mcp_server_without_reload = connect_with_direct_change
    operation = await state.begin_mcp_attach(["server"])
    with pytest.raises(ValueError, match="changed"):
        await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    assert await state.rollback_mcp_attach(operation) == {"conflicts": ["server"]}
    assert integration.session_servers["server"]["enabled"] is False
    assert integration.server_connections["server"] is connection
    await integration.shutdown()


@pytest.mark.asyncio
async def test_cancelled_connect_can_be_rolled_back(agent):
    state, integration = agent
    entered = asyncio.Event()

    async def pending(_name):
        entered.set()
        await asyncio.Event().wait()

    integration._connect_mcp_server_without_reload = pending
    operation = await state.begin_mcp_attach(["server"])
    task = asyncio.create_task(state.attach_mcp_server(operation, "server"))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await state.rollback_mcp_attach(operation) == {"conflicts": []}
    assert "server" not in integration.session_servers


@pytest.mark.asyncio
async def test_expired_operation_cannot_modify_or_report_success(agent):
    state, integration = agent
    clock = [0.0]
    integration._mcp_mutations._now = lambda: clock[0]
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    clock[0] = 7200.0
    with pytest.raises(ValueError, match="no longer"):
        await state.rollback_mcp_attach(operation)
    assert integration.server_connections["server"] is connection
    connection.close.assert_not_awaited()
    await integration.shutdown()


@pytest.mark.asyncio
async def test_unattempted_attach_cannot_be_confirmed(agent):
    state, integration = agent
    operation = await state.begin_mcp_attach(["server"])
    with pytest.raises(ValueError, match="not confirmed"):
        await state.finish_mcp_attach(operation)
    assert await state.rollback_mcp_attach(operation) == {"conflicts": []}
    assert "server" not in integration.session_servers
