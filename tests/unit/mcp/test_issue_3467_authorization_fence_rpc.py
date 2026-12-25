"""Fenced authorization requires an acknowledged, local operator RPC."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import kollabor_agent.mcp_integration as integration_module
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_rpc import RpcCallerContext, RpcMethodNotFound, RpcServer

OPERATION = "a" * 32
ENDPOINT = "e" * 64
IMAGE = "d" * 12
CALLBACK = "https://callback.example/mcp/return"


@pytest.fixture(autouse=True)
def isolated_fences(monkeypatch):
    monkeypatch.setattr(MCPIntegration, "fenced_mcp_recovery_scope", lambda _self: "1:2")
    monkeypatch.setattr(integration_module, "_REMOTE_AUTH_FENCES", {})
    monkeypatch.setattr(MCPIntegration, "fenced_mcp_server_identity", lambda _self, _name: ENDPOINT)


@pytest.mark.asyncio
async def test_local_rpc_fences_late_start_and_confirms_identifier(tmp_path):
    integration = MCPIntegration(workspace=tmp_path)
    integration.begin_mcp_authorization = AsyncMock(return_value={"status": "connected", "attempt_id": OPERATION})
    integration.abandon_mcp_authorization_start = AsyncMock()
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    rpc = RpcServer()
    register_state_handlers(rpc, local, daemon_image=IMAGE)

    class Bridge:
        async def call(self, method, params, timeout=None):
            response = await rpc.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": method, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert response["error"] is None
            return response["result"]

    remote = RemoteStateService(Bridge(), daemon_image=IMAGE)
    result = await remote.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    assert result["operation_id_confirmed"] == OPERATION
    await remote.abandon_fenced_remote_mcp_authorization("one", OPERATION)
    with pytest.raises(ValueError):
        await remote.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    integration.abandon_mcp_authorization_start.assert_awaited_once_with("one", OPERATION)


@pytest.mark.asyncio
async def test_older_agent_cannot_start_before_capability_check():
    rpc = SimpleNamespace(call=AsyncMock(side_effect=RpcMethodNotFound("missing")))
    remote = RemoteStateService(rpc, daemon_image=IMAGE)
    with pytest.raises(ValueError, match="restart the agent"):
        await remote.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    assert rpc.call.await_count == 1


@pytest.mark.asyncio
async def test_mismatched_acknowledgements_are_rejected():
    rpc = SimpleNamespace(call=AsyncMock(side_effect=[
        {"fenced_authorization": True, "daemon_image_confirmed": IMAGE},
        {"status": "connected", "attempt_id": OPERATION, "operation_id_confirmed": "b" * 32},
        {"fenced_authorization": True, "daemon_image_confirmed": IMAGE},
        {"status": "abandoned", "operation_id_confirmed": "b" * 32},
    ]))
    remote = RemoteStateService(rpc, daemon_image=IMAGE)
    with pytest.raises(ValueError):
        await remote.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    with pytest.raises(ValueError):
        await remote.abandon_fenced_remote_mcp_authorization("one", OPERATION)


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["begin", "abandon"])
async def test_untrusted_rpc_cannot_start_or_fence(method):
    state = SimpleNamespace(
        begin_fenced_remote_mcp_authorization=AsyncMock(),
        abandon_fenced_remote_mcp_authorization=AsyncMock(),
    )
    rpc = RpcServer()
    register_state_handlers(rpc, state, daemon_image=IMAGE)
    reply = await rpc.handle_wire({
        "action": "rpc_request", "request_id": "fixture",
        "method": f"state.{method}_fenced_remote_mcp_authorization",
        "params": {"name": "one", "operation_id": OPERATION, "callback_uri": CALLBACK},
    })
    assert reply["result"]["error"]
    state.begin_fenced_remote_mcp_authorization.assert_not_awaited()
    state.abandon_fenced_remote_mcp_authorization.assert_not_awaited()
