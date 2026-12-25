"""The normal sign-in UI reaches mailbox authorization only for an approved phone."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.routes import sessions
from kollabor_engine.session_context import SESSION_READ_CONTEXT_SCOPE_KEY, SessionReadContext

STATE = "S" * 43
ATTEMPT = "a" * 32
CALLBACK = "https://callback.example/callback"
BASE = "/sessions/agent/mcp/fixture/authorization"


@pytest.fixture
def setup(monkeypatch):
    challenge = f"https://issuer.example/authorize?state={STATE}&redirect_uri=https%3A%2F%2Fcallback.example%2Fcallback"
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(
            return_value={
                "status": "authorization_required",
                "attempt_id": ATTEMPT,
                "callback_uri": CALLBACK,
                "authorization_url": challenge,
            }
        ),
        begin_mcp_authorization=AsyncMock(
            return_value={
                "status": "authorization_required",
                "attempt_id": "b" * 32,
                "authorization_url": "https://issuer.example/local",
            }
        ),
        complete_remote_mcp_authorization=AsyncMock(return_value={"status": "connected"}),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    mailbox = SimpleNamespace(arm=AsyncMock(), poll=AsyncMock(return_value=None), cancel=AsyncMock())
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock(), device=None)
    registry = {"agent": session}
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    broker = RemoteMCPAuthorizationBroker(CALLBACK, registry.get, mailbox=mailbox)
    app = FastAPI()
    app.include_router(sessions.router)
    app.state.mcp_remote_authorization = broker
    owner = SessionReadContext(owner_id="local", phone_id="phone-one")
    other = SessionReadContext(owner_id="local", phone_id="phone-two")

    def scoped(context):
        async def dispatch(scope, receive, send):
            if context is not None:
                scope.setdefault("state", {})[SESSION_READ_CONTEXT_SCOPE_KEY] = context
            await app(scope, receive, send)

        return dispatch

    return broker, state, mailbox, owner, other, scoped, app


@pytest.mark.asyncio
async def test_normal_ui_route_uses_phone_mailbox_and_returns_only_status(setup):
    broker, state, mailbox, owner, other, scoped, _app = setup
    remote = {"x-kollab-plugin-remote": "1"}
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=scoped(owner)), base_url="http://test") as phone:
            started = await phone.post(BASE, headers=remote)
            assert started.status_code == 200 and started.json()["transport"] == "remote"
            secret = mailbox.arm.await_args.args[1]
            assert secret not in started.text
            path = f"{BASE}/remote/{ATTEMPT}"
            assert (await phone.get(f"{path}/poll")).status_code == 405
            mailbox.poll.assert_not_awaited()
            assert (await phone.post(f"{path}/poll")).json() == {"status": "pending"}
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=scoped(other)), base_url="http://test"
            ) as other_phone:
                assert (await other_phone.post(f"{path}/poll")).status_code == 409
            mailbox.poll.return_value = {"state": STATE, "issuer": None, "code": "synthetic-code", "error": None}
            result = await phone.post(f"{path}/poll")
            assert result.status_code == 200 and result.json() == {"status": "connected"}
            assert result.headers["cache-control"] == "no-store"
            assert all(value not in json.dumps(result.json()) for value in (STATE, secret, "synthetic-code"))
            state.complete_remote_mcp_authorization.assert_awaited_once()
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_local_browser_still_uses_loopback_and_unowned_remote_is_rejected(setup):
    broker, state, _mailbox, _owner, _other, scoped, _app = setup
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=scoped(None)), base_url="http://test") as client:
            remote = await client.post(BASE, headers={"x-kollab-plugin-remote": "1"})
            assert remote.status_code == 403
            local = await client.post(BASE)
            assert local.status_code == 200 and local.json()["attempt_id"] == "b" * 32
            assert "transport" not in local.json()
            state.begin_mcp_authorization.assert_awaited_once()
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_phone_gets_existing_local_sign_in_guidance_when_mailbox_is_unavailable(setup):
    broker, _state, _mailbox, owner, _other, scoped, app = setup
    app.state.mcp_remote_authorization = None
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=scoped(owner)), base_url="http://test") as phone:
            result = await phone.post(BASE, headers={"x-kollab-plugin-remote": "1"})
            assert result.status_code == 403
            assert "computer running the agent" in result.json()["detail"]
    finally:
        await broker.close()
