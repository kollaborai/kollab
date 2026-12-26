"""Owned attach RPCs are image-bound, operator-only, and recoverable."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_rpc import RpcCallerContext, RpcServer
from kollabor_rpc.errors import RpcMethodNotFound, RpcTimeoutError

IMAGE = "fixture-image"
CALLER = RpcCallerContext.from_unix_peer(501)


class Bridge:
    def __init__(self, server):
        self.server = server
        self.drop = None

    async def call(self, method, params, timeout=None):
        reply = await self.server.handle_wire({
            "action": "rpc_request", "request_id": "fixture", "method": method, "params": params,
        }, caller_context=CALLER)
        if self.drop == method:
            self.drop = None
            raise RpcTimeoutError("fixture")
        return reply["result"]


@pytest.fixture
def agent(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["server"] = {"type": "http", "url": "https://fixture.invalid/mcp", "enabled": True}
    local = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    async def connect(name):
        integration.server_connections[name] = Connection()

    integration._connect_mcp_server_without_reload = connect
    rpc = RpcServer()
    register_state_handlers(rpc, local, daemon_image=IMAGE)
    bridge = Bridge(rpc)
    return RemoteStateService(bridge, daemon_image=IMAGE), bridge, integration, rpc


@pytest.mark.asyncio
async def test_lost_begin_and_finish_responses_are_recoverable(agent):
    remote, bridge, integration, _rpc = agent
    assert await remote.mcp_attach_capabilities() is True
    operation = await remote.reserve_mcp_attach(["server"])
    bridge.drop = "state.begin_reserved_mcp_attach"
    with pytest.raises(RpcTimeoutError):
        await remote.begin_reserved_mcp_attach(operation, ["server"])
    assert await remote.get_mcp_attach_status(operation) == {"status": "pending"}
    assert await remote.begin_reserved_mcp_attach(operation, ["server"]) == operation
    await remote.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    bridge.drop = "state.finish_mcp_attach"
    with pytest.raises(RpcTimeoutError):
        await remote.finish_mcp_attach(operation)
    assert await remote.get_mcp_attach_status(operation) == {"status": "confirmed"}
    await remote.finish_mcp_attach(operation)
    assert integration.server_connections["server"] is connection
    connection.close.assert_not_awaited()
    await integration.shutdown()


@pytest.mark.asyncio
async def test_lost_rollback_response_is_idempotent(agent):
    remote, bridge, integration, _rpc = agent
    operation = await remote.reserve_mcp_attach(["server"])
    await remote.begin_reserved_mcp_attach(operation, ["server"])
    await remote.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    bridge.drop = "state.rollback_mcp_attach"
    with pytest.raises(RpcTimeoutError):
        await remote.rollback_mcp_attach(operation)
    assert await remote.get_mcp_attach_status(operation) == {"status": "rolled_back", "conflicts": []}
    assert await remote.rollback_mcp_attach(operation) == {"conflicts": []}
    connection.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_lost_connect_response_can_be_rolled_back(agent):
    remote, bridge, integration, _rpc = agent
    operation = await remote.reserve_mcp_attach(["server"])
    await remote.begin_reserved_mcp_attach(operation, ["server"])
    bridge.drop = "state.attach_mcp_server"
    with pytest.raises(RpcTimeoutError):
        await remote.attach_mcp_server(operation, "server")
    assert await remote.get_mcp_attach_status(operation) == {"status": "pending"}
    connection = integration.server_connections["server"]
    assert await remote.rollback_mcp_attach(operation) == {"conflicts": []}
    connection.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_lost_reservation_response_has_no_server_side_effects(agent):
    remote, bridge, integration, _rpc = agent
    clock = [0.0]
    integration._mcp_mutations._now = lambda: clock[0]
    bridge.drop = "state.reserve_mcp_attach"
    with pytest.raises(RpcTimeoutError):
        await remote.reserve_mcp_attach(["server"])
    lost = next(iter(integration._mcp_mutations._reservations))
    second = await remote.reserve_mcp_attach(["server"])
    assert second != lost
    assert not integration.session_servers
    assert not integration.server_connections
    clock[0] = 120.0
    assert await remote.get_mcp_attach_status(lost) == {"status": "unknown"}
    with pytest.raises(ValueError):
        await remote.begin_reserved_mcp_attach(lost, ["server"])


@pytest.mark.asyncio
async def test_rollback_of_reserved_token_fences_delayed_begin_over_rpc(agent):
    remote, _bridge, integration, _rpc = agent
    operation = await remote.reserve_mcp_attach(["server"])
    assert await remote.rollback_mcp_attach(operation) == {"conflicts": []}
    assert await remote.begin_reserved_mcp_attach(operation, ["server"]) == operation
    assert await remote.get_mcp_attach_status(operation) == {"status": "rolled_back", "conflicts": []}
    with pytest.raises(ValueError):
        await remote.attach_mcp_server(operation, "server")
    assert not integration.server_connections
    assert not integration.session_servers


@pytest.mark.asyncio
async def test_replacement_agent_cannot_acknowledge_an_old_image(agent):
    remote, bridge, integration, _rpc = agent
    operation = await remote.reserve_mcp_attach(["server"])
    new_rpc = RpcServer()
    local = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    register_state_handlers(new_rpc, local, daemon_image="replacement-image")
    bridge.server = new_rpc
    with pytest.raises(ValueError, match="confirm"):
        await remote.begin_reserved_mcp_attach(operation, ["server"])
    assert not integration.session_servers
    assert not integration.server_connections


@pytest.mark.asyncio
@pytest.mark.parametrize("method", [
    "reserve_mcp_attach", "begin_reserved_mcp_attach", "attach_mcp_server",
    "finish_mcp_attach", "rollback_mcp_attach", "get_mcp_attach_status",
])
async def test_unauthenticated_or_wrong_image_calls_cannot_change_state(agent, method):
    _remote, _bridge, integration, rpc = agent
    params = {"names": ["server"], "name": "server", "operation_id": "a" * 64, "daemon_image": IMAGE}

    async def call(data, caller=None):
        return await rpc.handle_wire({"action": "rpc_request", "request_id": "fixture",
                                      "method": f"state.{method}", "params": data}, caller_context=caller)

    assert (await call(params))["result"]["error"]
    assert (await call({**params, "daemon_image": "another-image"}, CALLER))["result"]["error"]
    assert not integration.session_servers
    assert not integration.server_connections
    assert not integration._mcp_mutations._reservations


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["daemon_image_confirmed", "operation_id_confirmed"])
async def test_remote_rejects_mismatched_status_acknowledgement(field):
    operation = "a" * 64
    result = {"status": "confirmed", "operation_id_confirmed": operation, "daemon_image_confirmed": IMAGE}
    result[field] = "wrong"
    rpc = SimpleNamespace(call=AsyncMock(return_value=result))
    remote = RemoteStateService(rpc, daemon_image=IMAGE)
    with pytest.raises(ValueError):
        await remote.get_mcp_attach_status(operation)


@pytest.mark.asyncio
@pytest.mark.parametrize("method,result,args", [
    ("reserve_mcp_attach", {"operation_id": "a" * 64, "names_confirmed": ["different"]}, (["server"],)),
    ("reserve_mcp_attach", {"operation_id": "bad", "names_confirmed": ["server"]}, (["server"],)),
    ("begin_reserved_mcp_attach", {"operation_id_confirmed": "a" * 64, "names_confirmed": ["different"]},
     ("a" * 64, ["server"])),
    ("attach_mcp_server", {"operation_id_confirmed": "a" * 64, "status": "connected", "name_confirmed": "other"},
     ("a" * 64, "server")),
    ("finish_mcp_attach", {"operation_id_confirmed": "a" * 64, "status": "pending"}, ("a" * 64,)),
    ("rollback_mcp_attach", {"operation_id_confirmed": "a" * 64, "conflicts": ["server", "server"]},
     ("a" * 64,)),
    ("get_mcp_attach_status", {"operation_id_confirmed": "a" * 64, "status": []}, ("a" * 64,)),
    ("get_mcp_attach_status", {"operation_id_confirmed": "a" * 64, "status": "expired", "conflicts": [None]},
     ("a" * 64,)),
])
async def test_remote_rejects_malformed_or_mismatched_acknowledgements(method, result, args):
    result["daemon_image_confirmed"] = IMAGE
    remote = RemoteStateService(SimpleNamespace(call=AsyncMock(return_value=result)), daemon_image=IMAGE)
    with pytest.raises(ValueError):
        await getattr(remote, method)(*args)


@pytest.mark.asyncio
async def test_missing_daemon_image_fails_before_sending():
    rpc = SimpleNamespace(call=AsyncMock())
    remote = RemoteStateService(rpc)
    with pytest.raises(ValueError, match="confirm"):
        await remote.reserve_mcp_attach(["server"])
    rpc.call.assert_not_awaited()


@pytest.mark.asyncio
async def test_capabilities_fail_closed_for_old_or_mismatched_daemons():
    old = RemoteStateService(SimpleNamespace(call=AsyncMock(side_effect=RpcMethodNotFound("fixture"))),
                             daemon_image=IMAGE)
    assert await old.mcp_attach_capabilities() is False
    wrong = RemoteStateService(SimpleNamespace(call=AsyncMock(return_value={
        "owned_attach": True, "daemon_image_confirmed": "different-image",
    })), daemon_image=IMAGE)
    with pytest.raises(ValueError, match="confirm"):
        await wrong.mcp_attach_capabilities()
