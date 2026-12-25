"""A request for an old daemon image cannot start or clean a replacement."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.handlers import register_state_handlers
from kollabor.state.remote import RemoteStateService
from kollabor_rpc import RpcCallerContext, RpcServer

OLD_IMAGE = "a" * 12
NEW_IMAGE = "b" * 12
OPERATION = "c" * 32
ENDPOINT = "e" * 64
CALLBACK = "https://callback.example/mcp/return"


def state_service():
    return SimpleNamespace(
        begin_fenced_remote_mcp_authorization=AsyncMock(return_value={
            "status": "connected", "attempt_id": OPERATION,
        }),
        abandon_fenced_remote_mcp_authorization=AsyncMock(),
        fenced_mcp_server_identity=AsyncMock(return_value=ENDPOINT),
        fenced_mcp_recovery_scope=AsyncMock(return_value="1:2"),
        complete_fenced_remote_mcp_authorization=AsyncMock(return_value={"status": "connected"}),
    )


async def invoke(rpc, method, params):
    result = await rpc.handle_wire(
        {"action": "rpc_request", "request_id": "fixture", "method": method, "params": params},
        caller_context=RpcCallerContext.from_unix_peer(501),
    )
    assert result["error"] is None
    return result["result"]


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["begin", "abandon"])
@pytest.mark.parametrize("image", [None, OLD_IMAGE])
async def test_replacement_daemon_rejects_missing_or_old_image(method, image):
    state = state_service()
    rpc = RpcServer()
    register_state_handlers(rpc, state, daemon_image=NEW_IMAGE)
    result = await invoke(rpc, f"state.{method}_fenced_remote_mcp_authorization", {
        "name": "fixture", "operation_id": OPERATION, "callback_uri": CALLBACK, "daemon_image": image,
        "endpoint_identity": ENDPOINT, "recovery_scope": "1:2",
    })
    assert result["error"]
    state.begin_fenced_remote_mcp_authorization.assert_not_awaited()
    state.abandon_fenced_remote_mcp_authorization.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["begin", "abandon"])
async def test_replacement_between_capability_check_and_action_cannot_run(method):
    old, new = RpcServer(), RpcServer()
    old_state, new_state = state_service(), state_service()
    register_state_handlers(old, old_state, daemon_image=OLD_IMAGE)
    register_state_handlers(new, new_state, daemon_image=NEW_IMAGE)

    class SwitchingBridge:
        async def call(self, rpc_method, params, timeout=None):
            server = old if rpc_method == "state.mcp_fenced_authorization_capabilities" else new
            return await invoke(server, rpc_method, params)

    remote = RemoteStateService(SwitchingBridge(), daemon_image=OLD_IMAGE)
    with pytest.raises(ValueError):
        if method == "begin":
            await remote.begin_fenced_remote_mcp_authorization("fixture", CALLBACK, OPERATION, ENDPOINT, "1:2")
        else:
            await remote.abandon_fenced_remote_mcp_authorization("fixture", OPERATION)
    new_state.begin_fenced_remote_mcp_authorization.assert_not_awaited()
    new_state.abandon_fenced_remote_mcp_authorization.assert_not_awaited()


@pytest.mark.asyncio
async def test_handler_without_image_never_advertises_recovery():
    rpc = RpcServer()
    register_state_handlers(rpc, state_service())
    result = await invoke(rpc, "state.mcp_fenced_authorization_capabilities", {})
    assert result["fenced_authorization"] is False


@pytest.mark.asyncio
async def test_completion_cannot_cross_daemon_image():
    state = state_service()
    rpc = RpcServer()
    register_state_handlers(rpc, state, daemon_image=NEW_IMAGE)
    result = await invoke(rpc, "state.complete_fenced_remote_mcp_authorization", {
        "name": "fixture", "operation_id": OPERATION, "endpoint_identity": ENDPOINT, "recovery_scope": "1:2",
        "state": "state", "issuer": None, "code": "code", "error": None, "daemon_image": OLD_IMAGE,
    })
    assert result["error"]
    state.complete_fenced_remote_mcp_authorization.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["operation_id_confirmed", "daemon_image_confirmed", "endpoint_identity_confirmed"])
async def test_completion_requires_exact_acknowledgement(field):
    async def call(rpc_method, params, timeout=None):
        if rpc_method == "state.mcp_fenced_authorization_capabilities":
            return {"fenced_authorization": True, "daemon_image_confirmed": OLD_IMAGE}
        result = {"status": "connected", "operation_id_confirmed": OPERATION,
                  "daemon_image_confirmed": OLD_IMAGE, "endpoint_identity_confirmed": ENDPOINT}
        result[field] = "wrong"
        return result

    remote = RemoteStateService(SimpleNamespace(call=call), daemon_image=OLD_IMAGE)
    with pytest.raises(ValueError):
        await remote.complete_fenced_remote_mcp_authorization(
            "fixture", OPERATION, ENDPOINT, "state", None, "code", None
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["begin", "abandon"])
async def test_client_rejects_acknowledgement_from_different_image(method):
    async def call(rpc_method, params, timeout=None):
        if rpc_method == "state.mcp_fenced_authorization_capabilities":
            return {"fenced_authorization": True, "daemon_image_confirmed": OLD_IMAGE}
        return {
            "status": "connected" if method == "begin" else "abandoned",
            "attempt_id": OPERATION, "operation_id_confirmed": OPERATION, "daemon_image_confirmed": NEW_IMAGE,
            "endpoint_identity_confirmed": ENDPOINT, "recovery_scope_confirmed": "1:2",
        }

    remote = RemoteStateService(SimpleNamespace(call=call), daemon_image=OLD_IMAGE)
    with pytest.raises(ValueError):
        if method == "begin":
            await remote.begin_fenced_remote_mcp_authorization("fixture", CALLBACK, OPERATION, ENDPOINT, "1:2")
        else:
            await remote.abandon_fenced_remote_mcp_authorization("fixture", OPERATION)
