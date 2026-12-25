"""The phone receives actionable, non-sensitive callback mismatch guidance."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker, RemoteMCPCallbackMismatch
from kollabor_engine.routes import sessions
from kollabor_engine.session_context import SESSION_READ_CONTEXT_SCOPE_KEY, SessionReadContext

from kollabor.state.remote import RemoteStateService
from kollabor_rpc import RpcCallerContext, RpcClient, RpcHandlerError, RpcMethodNotFound, RpcServer

CALLBACK = "https://callback.example/callback"
ATTEMPT = "a" * 32


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["connected", "authorization_required"])
async def test_phone_can_identify_an_agent_with_a_stale_callback(monkeypatch, status):
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(return_value={
            "status": status, "attempt_id": ATTEMPT, "callback_uri": "https://old.example/callback",
            "authorization_url": "https://issuer.example/authorize?state=fixture",
        }),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock(), device=None)
    registry = {"agent": session}
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    mailbox = SimpleNamespace(arm=AsyncMock(), cancel=AsyncMock())
    broker = RemoteMCPAuthorizationBroker(CALLBACK, registry.get, mailbox=mailbox)
    app = FastAPI()
    app.include_router(sessions.router)
    app.state.mcp_remote_authorization = broker
    owner = SessionReadContext(owner_id="local", phone_id="phone-one")

    async def scoped(scope, receive, send):
        scope.setdefault("state", {})[SESSION_READ_CONTEXT_SCOPE_KEY] = owner
        await app(scope, receive, send)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=scoped), base_url="http://test") as client:
            response = await client.post("/sessions/agent/mcp/fixture/authorization")
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "mcp_callback_mismatch"
        assert response.headers["cache-control"] == "no-store"
        assert "old.example" not in response.text and "fixture" not in response.text
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", ATTEMPT)
        mailbox.arm.assert_not_awaited()
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_malformed_daemon_status_is_abandoned():
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(return_value={"status": [], "attempt_id": ATTEMPT}),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    broker = RemoteMCPAuthorizationBroker(CALLBACK, {"agent": session}.get)
    try:
        owner = SessionReadContext(owner_id="local", phone_id="phone-one")
        with pytest.raises(ValueError):
            await broker.start("agent", "fixture", owner)
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", ATTEMPT)
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_malformed_exchange_status_is_abandoned():
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(return_value={
            "status": "authorization_required", "attempt_id": ATTEMPT, "callback_uri": CALLBACK,
            "authorization_url": "https://issuer.example/authorize?state=fixture-state&"
                                 "redirect_uri=https%3A%2F%2Fcallback.example%2Fcallback",
        }),
        complete_remote_mcp_authorization=AsyncMock(return_value={"status": []}),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    broker = RemoteMCPAuthorizationBroker(CALLBACK, {"agent": session}.get)
    try:
        owner = SessionReadContext(owner_id="local", phone_id="phone-one")
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.complete("agent", "fixture", ATTEMPT, owner, "fixture-state", None, "fixture-code", None)
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", ATTEMPT)
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_phone_gets_restart_guidance_when_agent_lacks_remote_authorization(monkeypatch):
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(side_effect=RpcMethodNotFound("fixture-private-detail")),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock(), device=None)
    registry = {"agent": session}
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    mailbox = SimpleNamespace(arm=AsyncMock(), cancel=AsyncMock())
    broker = RemoteMCPAuthorizationBroker(CALLBACK, registry.get, mailbox=mailbox)
    app = FastAPI()
    app.include_router(sessions.router)
    app.state.mcp_remote_authorization = broker
    owner = SessionReadContext(owner_id="local", phone_id="phone-one")

    async def scoped(scope, receive, send):
        scope.setdefault("state", {})[SESSION_READ_CONTEXT_SCOPE_KEY] = owner
        await app(scope, receive, send)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=scoped), base_url="http://test") as client:
            response = await client.post("/sessions/agent/mcp/fixture/authorization")
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "mcp_callback_mismatch"
        assert "fixture-private-detail" not in response.text
        state.abandon_mcp_authorization_start.assert_not_awaited()
        mailbox.arm.assert_not_awaited()
    finally:
        await broker.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [RuntimeError("fixture-provider-failure"), RpcHandlerError("fixture-rpc-failure")])
async def test_other_start_failures_do_not_claim_agent_needs_restart(error):
    state = SimpleNamespace(begin_remote_mcp_authorization=AsyncMock(side_effect=error))
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    broker = RemoteMCPAuthorizationBroker(CALLBACK, {"agent": session}.get)
    try:
        owner = SessionReadContext(owner_id="local", phone_id="phone-one")
        with pytest.raises(type(error)) as caught:
            await broker.start("agent", "fixture", owner)
        assert not isinstance(caught.value, RemoteMCPCallbackMismatch)
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_missing_method_error_crosses_the_real_rpc_client():
    server = RpcServer()

    class LoopbackWriter:
        def write(self, data):
            self.frame = json.loads(data)

        async def drain(self):
            reply = await server.handle_wire(self.frame, caller_context=RpcCallerContext.from_unix_peer(501))
            self.client.on_reply(reply)

    writer = LoopbackWriter()
    writer.client = RpcClient(writer)
    session = SimpleNamespace(state=RemoteStateService(writer.client), _mcp_lock=asyncio.Lock())
    broker = RemoteMCPAuthorizationBroker(CALLBACK, {"agent": session}.get)
    try:
        owner = SessionReadContext(owner_id="local", phone_id="phone-one")
        with pytest.raises(RemoteMCPCallbackMismatch):
            await broker.start("agent", "fixture", owner)
    finally:
        writer.client.close()
        await broker.close()
