"""Expired agent attaches clean up only state they still own."""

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


@pytest.mark.xfail(strict=True, raises=AttributeError, reason="Expired attach cleanup is not implemented")
@pytest.mark.asyncio
async def test_expired_attach_closes_its_connection(agent):
    state, integration, clock = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    clock[0] = 7200.0
    assert await state.reap_expired_mcp_attaches() == {"reaped": 1, "pending": 0, "conflicts": []}
    connection.close.assert_awaited_once()
    assert "server" not in integration.server_connections
    assert "server" not in integration.session_servers
    with pytest.raises(ValueError, match="no longer"):
        await state.attach_mcp_server(operation, "server")


@pytest.mark.xfail(strict=True, raises=AttributeError, reason="Expired attach cleanup is not implemented")
@pytest.mark.asyncio
async def test_expired_attach_preserves_a_later_reconnection(agent):
    state, integration, clock = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    await state.disconnect_mcp_server("server")
    await state.connect_mcp_server("server")
    later = integration.server_connections["server"]
    clock[0] = 7200.0
    try:
        assert await state.reap_expired_mcp_attaches() == {"reaped": 1, "pending": 0, "conflicts": ["server"]}
        assert integration.server_connections["server"] is later
        later.close.assert_not_awaited()
    finally:
        await integration.shutdown()


@pytest.mark.xfail(strict=True, raises=AttributeError, reason="Expired attach cleanup is not implemented")
@pytest.mark.asyncio
async def test_expired_attach_keeps_failed_close_for_retry(agent):
    state, integration, clock = agent
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    connection.close.side_effect = [RuntimeError("fixture"), None]
    clock[0] = 7200.0
    assert await state.reap_expired_mcp_attaches() == {"reaped": 0, "pending": 1, "conflicts": ["server"]}
    assert integration._pending_mcp_cleanup["server"] is connection
    assert await state.reap_expired_mcp_attaches() == {"reaped": 1, "pending": 0, "conflicts": []}
    assert "server" not in integration._pending_mcp_cleanup
    assert connection.close.await_count == 2
