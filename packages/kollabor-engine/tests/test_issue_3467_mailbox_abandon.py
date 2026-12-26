"""Cleanup can close a mailbox without retaining its retrieval credential."""

import asyncio
import hashlib
import inspect
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import httpx2
import pytest
from kollabor_engine.mcp_callback_mailbox import create_callback_app
from kollabor_engine.mcp_callback_mailbox_client import CallbackMailboxClient, CallbackMailboxError
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.session_context import SessionReadContext

SERVICE = "T" * 43


GENERATION = "G" * 43


def generation_mock(handler):
    async def handle(request):
        if request.url.path == "/v1/generation":
            return httpx2.Response(200, json={"generation": GENERATION},
                                   headers={"X-Kollab-Mailbox-Generation": GENERATION})
        response = handler(request)
        if inspect.isawaitable(response):
            response = await response
        response.headers["X-Kollab-Mailbox-Generation"] = GENERATION
        return response

    return httpx2.MockTransport(handle)
STATE = "S" * 43
SECRET = "R" * 43
CALLBACK = "https://callback.test/callback"
ATTEMPT = "a" * 32
AUTH = {"Authorization": f"Bearer {SERVICE}"}


async def mailbox_auth(client):
    response = await client.post("/v1/generation", json={}, headers=AUTH)
    assert response.status_code == 200
    return {**AUTH, "X-Kollab-Mailbox-Generation": response.json()["generation"]}


def digest(state):
    return hashlib.sha256(state.encode("ascii")).hexdigest()


@pytest.mark.asyncio
async def test_abandon_closes_callback_and_tombstones_late_arms(caplog):
    now = [1000.0]
    app = create_callback_app(SERVICE, clock=lambda: now[0], ttl=30, limit=2)
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.WARNING, logger="httpx")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        auth = await mailbox_auth(client)
        body = {"state": STATE, "secret": SECRET}
        request = {"state_digest": digest(STATE)}
        assert (await client.post("/v1/abandon", json=request)).status_code == 401
        assert (await client.post("/v1/arm", json=body, headers=auth)).status_code == 201
        await client.get("/callback", params={"state": STATE, "code": "fixture-private-code"})
        result = await client.post("/v1/abandon", json=request, headers=auth)
        assert result.status_code == 200 and result.json() == {"status": "abandoned"}
        assert result.headers["cache-control"] == "no-store"
        assert (await client.post("/v1/poll", json=body, headers=auth)).status_code == 404
        assert (await client.post("/v1/arm", json=body, headers=auth)).status_code == 409
        assert (await client.post("/v1/abandon", json=request, headers=auth)).json() == result.json()
        late = {"state": "A" * 43, "secret": "B" * 43}
        abandoned = await client.post("/v1/abandon", json={"state_digest": digest(late["state"])}, headers=auth)
        assert abandoned.json() == result.json()
        assert (await client.post("/v1/arm", json=late, headers=auth)).status_code == 409
        full = await client.post("/v1/abandon", json={"state_digest": digest("C" * 43)}, headers=auth)
        assert full.status_code == 503
        assert (await client.post("/v1/abandon", json=request, headers=auth)).status_code == 200
        now[0] += 31
        assert (await client.post("/v1/arm", json=late, headers=auth)).status_code == 409
        assert all(
            value not in result.text and value not in caplog.text
            for value in (SERVICE, SECRET, STATE, "fixture-private-code")
        )


@pytest.mark.asyncio
async def test_abandon_retry_preserves_fence_without_touching_another_attempt():
    now = [1000.0]
    app = create_callback_app(SERVICE, clock=lambda: now[0], ttl=30, limit=2)
    first = {"state": STATE, "secret": SECRET}
    second = {"state": "A" * 43, "secret": "B" * 43}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        auth = await mailbox_auth(client)
        assert (await client.post("/v1/arm", json=first, headers=auth)).status_code == 201
        assert (await client.post("/v1/arm", json=second, headers=auth)).status_code == 201
        await client.get("/callback", params={"state": second["state"], "code": "second-code"})
        body = {"state_digest": digest(STATE)}
        assert (await client.post("/v1/abandon", json=body, headers=auth)).status_code == 200
        now[0] += 20
        assert (await client.post("/v1/abandon", json=body, headers=auth)).status_code == 200
        assert (await client.post("/v1/poll", json=second, headers=auth)).json()["code"] == "second-code"
        now[0] += 11
        assert (await client.post("/v1/arm", json=first, headers=auth)).status_code == 409
        now[0] += 20
        assert (await client.post("/v1/arm", json=first, headers=auth)).status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [
    b'{}', b'{"state_digest":"bad"}', b'{"state_digest":"' + b'A' * 64 + b'"}',
    b'{"state_digest":"' + b'a' * 64 + b'","state_digest":"' + b'b' * 64 + b'"}',
    b'{"state_digest":"' + b'a' * 64 + b'","extra":1}',
    b'x' * 32769,
])
async def test_abandon_rejects_bad_bounded_input(payload):
    app = create_callback_app(SERVICE)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        auth = await mailbox_auth(client)
        result = await client.post("/v1/abandon", content=payload, headers=auth)
        assert result.status_code in {400, 413}
        assert payload.decode(errors="ignore") not in result.text


@pytest.mark.asyncio
async def test_client_sends_only_digest_and_accepts_exact_ack(caplog):
    captured = []

    async def handle(request):
        captured.append((request.url.path, json.loads(request.content)))
        return httpx2.Response(200, json={"status": "abandoned"})

    caplog.set_level(logging.DEBUG)
    async with CallbackMailboxClient(CALLBACK, SERVICE, transport=generation_mock(handle)) as mailbox:
        await mailbox.abandon_digest(digest(STATE))
    assert captured == [("/v1/abandon", {"state_digest": digest(STATE)})]
    assert all(value not in caplog.text for value in (SERVICE, SECRET, STATE))


@pytest.mark.asyncio
async def test_client_rejects_invalid_digest_before_network():
    captured = []

    def handle(request):
        captured.append(request)
        return httpx2.Response(200, json={"status": "abandoned"})

    async with CallbackMailboxClient(CALLBACK, SERVICE, transport=generation_mock(handle)) as mailbox:
        for value in ("", "A" * 64, "a" * 63, "x" * 64, None):
            with pytest.raises(ValueError):
                await mailbox.abandon_digest(value)
    assert not captured


@pytest.mark.asyncio
async def test_cancel_404_requires_tombstone_before_returning():
    app = create_callback_app(SERVICE)
    async with CallbackMailboxClient(CALLBACK, SERVICE, transport=httpx2.ASGITransport(app=app)) as mailbox:
        await mailbox.cancel(STATE, SECRET)
        with pytest.raises(CallbackMailboxError):
            await mailbox.arm(STATE, SECRET)
        second = "A" * 43
        await mailbox.arm(second, SECRET)
        await mailbox.cancel(second, "W" * 43)
        with pytest.raises(CallbackMailboxError):
            await mailbox.poll(second, SECRET)


@pytest.mark.asyncio
async def test_cancel_404_does_not_succeed_if_tombstone_fails():
    calls = []

    def handle(request):
        calls.append(request.url.path)
        if request.url.path == "/v1/cancel":
            return httpx2.Response(404, json={"error": "Callback mailbox request unavailable"})
        return httpx2.Response(503, json={"error": "Callback mailbox request unavailable"})

    async with CallbackMailboxClient(CALLBACK, SERVICE, transport=generation_mock(handle)) as mailbox:
        with pytest.raises(CallbackMailboxError):
            await mailbox.cancel(STATE, SECRET)
    assert calls == ["/v1/cancel", "/v1/abandon"]


@pytest.mark.asyncio
@pytest.mark.parametrize("response", [
    httpx2.Response(302, headers={"location": "https://other.example/"}),
    httpx2.Response(404, json={"error": "Callback mailbox request unavailable"}),
    httpx2.Response(200, json={"status": "other"}),
    httpx2.Response(200, json={"status": "abandoned", "code": "fixture-private-code"}),
    httpx2.Response(
        200, content=b'{"status":"abandoned","status":"other"}', headers={"Content-Type": "application/json"}
    ),
    httpx2.Response(200, content=b'x' * 40000, headers={"Content-Type": "application/json"}),
])
async def test_client_rejects_unverified_abandon_ack(response):
    async with CallbackMailboxClient(
        CALLBACK, SERVICE, transport=generation_mock(lambda _request: response)
    ) as mailbox:
        with pytest.raises(CallbackMailboxError) as error:
            await mailbox.abandon_digest(digest(STATE))
        assert "fixture-private-code" not in str(error.value)


@pytest.mark.asyncio
async def test_broker_recovers_after_secret_erasure_with_verified_tombstone():
    now = [1000.0]
    app = create_callback_app(SERVICE, clock=lambda: now[0], ttl=300)
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(return_value={
            "status": "authorization_required", "attempt_id": ATTEMPT, "callback_uri": CALLBACK,
            "authorization_url": f"https://issuer.example/authorize?state={STATE}&"
                                 "redirect_uri=https%3A%2F%2Fcallback.test%2Fcallback",
        }),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    owner = SessionReadContext(owner_id="local", phone_id="phone-one")
    async with CallbackMailboxClient(CALLBACK, SERVICE, transport=httpx2.ASGITransport(app=app)) as client:
        mailbox = SimpleNamespace(
            arm=client.arm, cancel=AsyncMock(side_effect=RuntimeError("fixture outage")),
            abandon_digest=client.abandon_digest,
        )
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"agent": session}.get, clock=lambda: now[0], mailbox=mailbox)
        try:
            await broker.start("agent", "fixture", owner)
            pending = broker._attempts[ATTEMPT]
            retrieval = pending.mailbox_secret
            with pytest.raises(ValueError, match="cleanup is incomplete"):
                await broker.cancel("agent", "fixture", ATTEMPT, owner)
            assert pending.scrub_timer is not None
            pending.scrub_timer.cancel()
            now[0] = pending.expires + 100
            broker._scrub_mailbox_secret(pending)
            assert pending.mailbox_secret is None
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
            assert ATTEMPT not in broker._mailbox_cleanup
            with pytest.raises(CallbackMailboxError):
                await client.poll(STATE, retrieval)
        finally:
            await broker.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [CallbackMailboxError("unavailable"), asyncio.CancelledError(), TimeoutError()])
async def test_unavailable_abandon_stays_blocked_and_can_be_retried(failure):
    now = [1000.0]
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(return_value={
            "status": "authorization_required", "attempt_id": ATTEMPT, "callback_uri": CALLBACK,
            "authorization_url": f"https://issuer.example/authorize?state={STATE}&"
                                 "redirect_uri=https%3A%2F%2Fcallback.test%2Fcallback",
        }),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    mailbox = SimpleNamespace(
        arm=AsyncMock(), cancel=AsyncMock(side_effect=RuntimeError("fixture outage")),
        abandon_digest=AsyncMock(side_effect=[failure, None]),
    )
    broker = RemoteMCPAuthorizationBroker(CALLBACK, {"agent": session}.get, clock=lambda: now[0], mailbox=mailbox)
    try:
        owner = SessionReadContext(owner_id="local", phone_id="phone-one")
        await broker.start("agent", "fixture", owner)
        pending = broker._attempts[ATTEMPT]
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
        pending.scrub_timer.cancel()
        now[0] = pending.expires + 100
        broker._scrub_mailbox_secret(pending)
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
        assert ATTEMPT in broker._mailbox_cleanup and not pending.mailbox_cleaned
        await broker.cancel("agent", "fixture", ATTEMPT, owner)
        assert ATTEMPT not in broker._mailbox_cleanup
        state.abandon_mcp_authorization_start.assert_awaited_once()
        assert mailbox.abandon_digest.await_args_list[0].args == (digest(STATE),)
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_caller_cancellation_does_not_interrupt_digest_cleanup():
    now = [1000.0]
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(return_value={
            "status": "authorization_required", "attempt_id": ATTEMPT, "callback_uri": CALLBACK,
            "authorization_url": f"https://issuer.example/authorize?state={STATE}&"
                                 "redirect_uri=https%3A%2F%2Fcallback.test%2Fcallback",
        }),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    entered, release = asyncio.Event(), asyncio.Event()

    async def abandon(_digest):
        entered.set()
        await release.wait()

    mailbox = SimpleNamespace(
        arm=AsyncMock(), cancel=AsyncMock(side_effect=RuntimeError("fixture outage")), abandon_digest=abandon,
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    broker = RemoteMCPAuthorizationBroker(CALLBACK, {"agent": session}.get, clock=lambda: now[0], mailbox=mailbox)
    try:
        owner = SessionReadContext(owner_id="local", phone_id="phone-one")
        await broker.start("agent", "fixture", owner)
        pending = broker._attempts[ATTEMPT]
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
        pending.scrub_timer.cancel()
        now[0] = pending.expires + 100
        broker._scrub_mailbox_secret(pending)
        task = asyncio.create_task(broker.cancel("agent", "fixture", ATTEMPT, owner))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        await asyncio.gather(*tuple(broker._cleanup_tasks), return_exceptions=True)
        assert ATTEMPT not in broker._mailbox_cleanup
        state.abandon_mcp_authorization_start.assert_awaited_once()
    finally:
        release.set()
        await broker.close()
