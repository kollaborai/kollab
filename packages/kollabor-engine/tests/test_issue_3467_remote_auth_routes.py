"""Remote MCP callbacks use only the authenticated PhoneLink request context."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.routes.sessions import router
from kollabor_engine.session_context import SESSION_READ_CONTEXT_SCOPE_KEY, SessionReadContext

BASE = "/sessions/agent/mcp/fixture/authorization/remote"


def scoped(app, owner):
    async def dispatch(scope, receive, send):
        if owner is not None:
            scope.setdefault("state", {})[SESSION_READ_CONTEXT_SCOPE_KEY] = owner
        await app(scope, receive, send)

    return dispatch


@pytest.fixture
def setup():
    attempt = "a" * 32
    callback = "https://callback.example/mcp/return"
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(
            return_value={
                "status": "authorization_required",
                "attempt_id": attempt,
                "callback_uri": callback,
                "authorization_url": "https://issuer.example/authorize?state=fixture-state&"
                "redirect_uri=https%3A%2F%2Fcallback.example%2Fmcp%2Freturn",
            }
        ),
        complete_remote_mcp_authorization=AsyncMock(return_value={"status": "connected"}),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    broker = RemoteMCPAuthorizationBroker(callback, {"agent": session}.get)
    app = FastAPI()
    app.include_router(router)
    app.state.mcp_remote_authorization = broker
    return app, broker, state, attempt


@pytest.mark.asyncio
async def test_route_uses_context_not_client_supplied_headers(setup):
    app, broker, state, _attempt = setup
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=scoped(app, None)), base_url="http://test"
        ) as client:
            response = await client.post(BASE, headers={"x-kollab-plugin-remote": "1", "x-phone-id": "phone-one"})
        assert response.status_code == 403
        state.begin_remote_mcp_authorization.assert_not_awaited()
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_callback_only_accepts_the_initiating_phone(setup):
    app, broker, state, attempt = setup
    owner = SessionReadContext(owner_id="local", phone_id="one")
    other = SessionReadContext(owner_id="local", phone_id="two")
    payload = {"state": "fixture-state", "issuer": None, "code": "fixture-code", "error": None}
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=scoped(app, owner)), base_url="http://test"
        ) as first:
            started = await first.post(BASE)
            assert started.status_code == 200 and started.json()["attempt_id"] == attempt
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=scoped(app, other)), base_url="http://test"
            ) as second:
                wrong = await second.post(f"{BASE}/{attempt}/complete", json=payload)
            assert wrong.status_code == 409
            assert wrong.headers["cache-control"] == "no-store"
            state.complete_remote_mcp_authorization.assert_not_awaited()
            complete = await first.post(f"{BASE}/{attempt}/complete", json=payload)
            assert complete.status_code == 200 and complete.json() == {"status": "connected"}
            assert "fixture-code" not in complete.text and "fixture-state" not in complete.text
            assert complete.headers["cache-control"] == "no-store"
            assert (await first.post(f"{BASE}/{attempt}/complete", json=payload)).status_code == 409
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_duplicate_or_oversized_body_does_not_reach_daemon(setup):
    app, broker, state, attempt = setup
    owner = SessionReadContext(owner_id="local", phone_id="one")
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=scoped(app, owner)), base_url="http://test"
        ) as client:
            assert (await client.post(BASE)).status_code == 200
            duplicate = b'{"state":"fixture-state","state":"other","code":"fixture-code"}'
            response = await client.post(f"{BASE}/{attempt}/complete", content=duplicate)
            assert response.status_code == 400 and "fixture-code" not in response.text
            assert response.headers["cache-control"] == "no-store"
            large = json.dumps({"state": "fixture-state", "code": "x" * 40000})
            assert (await client.post(f"{BASE}/{attempt}/complete", content=large)).status_code == 413
            state.complete_remote_mcp_authorization.assert_not_awaited()
    finally:
        await broker.close()
