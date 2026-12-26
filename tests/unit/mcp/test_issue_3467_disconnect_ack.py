"""A failed close cannot acknowledge MCP disconnect or authorization cleanup."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


@pytest.fixture
def integration(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    instance = MCPIntegration(workspace=tmp_path)
    instance.mcp_servers["fixture"] = {"type": "http", "url": "https://example.invalid/mcp"}
    instance._refresh_native_tools_after_reload = AsyncMock()
    return instance


class Connection:
    def __init__(self, attempt=None):
        self._mcp_authorization_attempt_id = attempt
        self.allow_close = False
        self.closed = 0

    async def close(self):
        self.closed += 1
        if not self.allow_close:
            raise RuntimeError("private fixture detail")


@pytest.mark.asyncio
async def test_disconnect_reports_failed_stop_and_retries_without_touching_siblings(integration):
    connection = Connection()
    sibling = Connection()
    integration.server_connections.update({"fixture": connection, "sibling": sibling})
    integration._active_connections.update((connection, sibling))
    integration.tool_registry = {"own": {"server": "fixture"}, "other": {"server": "sibling"}}

    with pytest.raises(ValueError, match="MCP server did not stop"):
        await integration.disconnect_mcp_server("fixture")
    assert integration._pending_mcp_cleanup["fixture"] is connection
    assert integration.server_connections["sibling"] is sibling
    assert integration.tool_registry == {"other": {"server": "sibling"}}
    assert sibling.closed == 0

    connection.allow_close = True
    await integration.disconnect_mcp_server("fixture")
    assert "fixture" not in integration._pending_mcp_cleanup
    assert connection.closed == 2
    assert sibling.closed == 0


@pytest.mark.asyncio
async def test_abandon_retries_its_pending_close_without_closing_a_replacement(integration):
    old = Connection("attempt-one")
    integration.server_connections["fixture"] = old
    integration._active_connections.add(old)

    with pytest.raises(ValueError, match="MCP authorization cleanup failed"):
        await integration.abandon_mcp_authorization_start("fixture", "attempt-one")
    assert integration._pending_mcp_cleanup["fixture"] is old

    replacement = Connection("attempt-two")
    integration.server_connections["fixture"] = replacement
    old.allow_close = True
    await integration.abandon_mcp_authorization_start("fixture", "attempt-one")
    assert "fixture" not in integration._pending_mcp_cleanup
    assert integration.server_connections["fixture"] is replacement
    assert old.closed == 2
    assert replacement.closed == 0


@pytest.mark.asyncio
async def test_abandon_does_not_retry_another_attempts_pending_connection(integration):
    pending = Connection("attempt-one")
    integration._pending_mcp_cleanup["fixture"] = pending
    await integration.abandon_mcp_authorization_start("fixture", "attempt-two")
    assert integration._pending_mcp_cleanup["fixture"] is pending
    assert pending.closed == 0


@pytest.mark.asyncio
async def test_failed_cleanup_crosses_real_rpc_and_remains_retryable(integration):
    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.local import LocalStateService
    from kollabor.state.remote import RemoteStateService
    from kollabor.state.snapshots import McpSnapshot
    from kollabor_rpc import RpcCallerContext, RpcServer

    connection = Connection("attempt-one")
    integration.server_connections["fixture"] = connection
    integration._active_connections.add(connection)
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    local.get_mcp_state = AsyncMock(return_value=McpSnapshot())
    rpc = RpcServer()
    register_state_handlers(rpc, local)

    class Bridge:
        async def call(self, method, params, timeout=None):
            response = await rpc.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": method, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert response["error"] is None
            return response["result"]

    remote = RemoteStateService(Bridge())
    with pytest.raises(ValueError, match="MCP authorization cleanup failed"):
        await remote.abandon_mcp_authorization_start("fixture", "attempt-one")
    assert integration._pending_mcp_cleanup["fixture"] is connection
    connection.allow_close = True
    await remote.abandon_mcp_authorization_start("fixture", "attempt-one")
    assert "fixture" not in integration._pending_mcp_cleanup


@pytest.mark.asyncio
@pytest.mark.parametrize("method,reply", [
    ("disconnect", {"servers": []}),
    ("disconnect", {"servers": [], "stop_confirmed": False}),
    ("abandon", {"status": "abandoned"}),
    ("abandon", {"status": "abandoned", "stop_confirmed": False}),
])
async def test_old_daemon_cannot_claim_verified_cleanup(method, reply):
    from kollabor.state.remote import RemoteStateService

    calls = []

    class OldDaemon:
        async def call(self, name, params, timeout=None):
            calls.append(name)
            return reply

    remote = RemoteStateService(OldDaemon())
    with pytest.raises(ValueError, match="could not confirm"):
        if method == "disconnect":
            await remote.disconnect_mcp_server("fixture")
        else:
            await remote.abandon_mcp_authorization_start("fixture", "attempt-one")
    assert calls == ["state.mcp_stop_capabilities"]


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["disconnect", "abandon"])
async def test_confirmed_capability_does_not_replace_the_operation_ack(method):
    from kollabor.state.remote import RemoteStateService

    class ChangedDaemon:
        async def call(self, name, params, timeout=None):
            if name == "state.mcp_stop_capabilities":
                return {"verified_stop": True}
            return {"status": "abandoned"} if method == "abandon" else {"servers": []}

    remote = RemoteStateService(ChangedDaemon())
    with pytest.raises(ValueError, match="could not confirm"):
        if method == "disconnect":
            await remote.disconnect_mcp_server("fixture")
        else:
            await remote.abandon_mcp_authorization_start("fixture", "attempt-one")


@pytest.mark.asyncio
async def test_older_client_still_receives_the_original_rpc_shape():
    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.snapshots import McpSnapshot
    from kollabor_rpc import RpcCallerContext, RpcServer

    rpc = RpcServer()
    state = SimpleNamespace(disconnect_mcp_server=AsyncMock(return_value=McpSnapshot()),
                            abandon_mcp_authorization_start=AsyncMock())
    register_state_handlers(rpc, state)
    caller = RpcCallerContext.from_unix_peer(501)
    for method, params in (
        ("state.disconnect_mcp_server", {"name": "fixture"}),
        ("state.abandon_mcp_authorization_start", {"name": "fixture", "attempt_id": "attempt-one"}),
    ):
        response = await rpc.handle_wire(
            {"action": "rpc_request", "request_id": "fixture", "method": method, "params": params},
            caller_context=caller,
        )
        assert response["error"] is None
        assert "stop_confirmed" not in response["result"]


@pytest.mark.asyncio
async def test_missing_stop_capability_through_real_rpc_does_not_issue_disconnect():
    from kollabor.state.remote import RemoteStateService
    from kollabor_rpc import RpcCallerContext, RpcClient, RpcServer

    server = RpcServer()
    disconnect = AsyncMock(return_value={"servers": []})
    server.register("state.disconnect_mcp_server", disconnect)

    class Writer:
        def write(self, data):
            self.frame = json.loads(data)

        async def drain(self):
            response = await server.handle_wire(self.frame, caller_context=RpcCallerContext.from_unix_peer(501))
            self.client.on_reply(response)

    writer = Writer()
    writer.client = RpcClient(writer)
    try:
        with pytest.raises(ValueError, match="could not confirm"):
            await RemoteStateService(writer.client).disconnect_mcp_server("fixture")
        disconnect.assert_not_awaited()
    finally:
        writer.client.close()


@pytest.mark.asyncio
async def test_verified_disconnect_succeeds_through_rpc():
    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.remote import RemoteStateService
    from kollabor.state.snapshots import McpSnapshot
    from kollabor_rpc import RpcCallerContext, RpcServer

    rpc = RpcServer()
    disconnect = AsyncMock(return_value=McpSnapshot())
    register_state_handlers(rpc, SimpleNamespace(disconnect_mcp_server=disconnect))

    class Bridge:
        async def call(self, method, params, timeout=None):
            response = await rpc.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": method, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert response["error"] is None
            return response["result"]

    assert isinstance(await RemoteStateService(Bridge()).disconnect_mcp_server("fixture"), McpSnapshot)
    disconnect.assert_awaited_once_with("fixture")


@pytest.mark.asyncio
async def test_missing_agent_integration_cannot_acknowledge_cleanup():
    from kollabor.state.local import LocalStateService

    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=None)
    with pytest.raises(ValueError, match="MCP integration is not available"):
        await local.abandon_mcp_authorization_start("fixture", "attempt-one")
