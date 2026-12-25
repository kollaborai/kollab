"""An authenticated engine selects the callback for an existing local daemon."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.session_context import SessionReadContext

from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_rpc import RpcCallerContext, RpcServer

CALLBACK = "https://callback.example/callback"


@pytest.mark.asyncio
async def test_running_daemon_uses_broker_callback_without_environment(monkeypatch):
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", "https://stale.example/callback")
    integration = MCPIntegration.__new__(MCPIntegration)
    integration.begin_mcp_authorization = AsyncMock(return_value={"status": "connected"})
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    rpc = RpcServer()
    register_state_handlers(rpc, local)
    requests = []

    class Bridge:
        async def call(self, method, params, timeout=None):
            requests.append((method, params))
            response = await rpc.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": method, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert response["error"] is None
            return response["result"]

    session = SimpleNamespace(state=RemoteStateService(Bridge()), _mcp_lock=asyncio.Lock())
    broker = RemoteMCPAuthorizationBroker(CALLBACK, {"agent": session}.get)
    try:
        owner = SessionReadContext(owner_id="local", phone_id="phone-one")
        assert await broker.start("agent", "fixture", owner) == {"status": "connected"}
        integration.begin_mcp_authorization.assert_awaited_once_with("fixture", CALLBACK)
        assert requests == [("state.begin_remote_mcp_authorization", {"name": "fixture", "callback_uri": CALLBACK})]
    finally:
        await broker.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("callback", ["http://callback.example/callback", "https://user:secret@callback.example/callback",
                                     "https://callback.example/callback?secret=fixture"])
async def test_local_rpc_rejects_unsafe_callback_without_echoing_it(callback):
    begin = AsyncMock()
    rpc = RpcServer()
    register_state_handlers(rpc, SimpleNamespace(begin_remote_mcp_authorization=begin))
    reply = await rpc.handle_wire(
        {"action": "rpc_request", "request_id": "fixture", "method": "state.begin_remote_mcp_authorization",
         "params": {"name": "fixture", "callback_uri": callback}},
        caller_context=RpcCallerContext.from_unix_peer(501),
    )
    assert reply["result"]["error"]
    assert "secret" not in str(reply)
    begin.assert_not_awaited()


@pytest.mark.asyncio
async def test_untrusted_rpc_cannot_select_a_callback():
    begin = AsyncMock()
    rpc = RpcServer()
    register_state_handlers(rpc, SimpleNamespace(begin_remote_mcp_authorization=begin))
    reply = await rpc.handle_wire({
        "action": "rpc_request", "request_id": "fixture", "method": "state.begin_remote_mcp_authorization",
        "params": {"name": "fixture", "callback_uri": CALLBACK, "principal_id": "uid:501"},
    })
    assert reply["result"]["error"]
    begin.assert_not_awaited()


@pytest.mark.asyncio
async def test_daemon_that_does_not_confirm_callback_is_abandoned():
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(return_value={"status": "connected", "attempt_id": "a" * 32}),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    broker = RemoteMCPAuthorizationBroker(CALLBACK, {"agent": session}.get)
    try:
        owner = SessionReadContext(owner_id="local", phone_id="phone-one")
        with pytest.raises(ValueError, match="Invalid remote MCP authorization"):
            await broker.start("agent", "fixture", owner)
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", "a" * 32)
    finally:
        await broker.close()
