"""Failed remote callback cleanup cannot retain retrieval credentials indefinitely."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.session_context import SessionReadContext

STATE = "S" * 43
ATTEMPT = "a" * 32
CALLBACK = "https://callback.example/callback"
CHALLENGE = f"https://issuer.example/authorize?state={STATE}&redirect_uri=https%3A%2F%2Fcallback.example%2Fcallback"


def _setup():
    now = [1000.0]
    owner = SessionReadContext(owner_id="local", phone_id="phone-one")
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(return_value={
            "status": "authorization_required", "attempt_id": ATTEMPT,
            "callback_uri": CALLBACK, "authorization_url": CHALLENGE,
        }),
        complete_remote_mcp_authorization=AsyncMock(return_value={"status": "connected"}),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    mailbox = SimpleNamespace(
        arm=AsyncMock(), poll=AsyncMock(), cancel=AsyncMock(side_effect=RuntimeError("unavailable"))
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    broker = RemoteMCPAuthorizationBroker(
        CALLBACK, {"agent": session}.get, clock=lambda: now[0], ttl=300, mailbox=mailbox
    )
    return broker, owner, mailbox, now


@pytest.mark.asyncio
async def test_failed_cleanup_erases_expired_secret_without_claiming_success(monkeypatch):
    broker, owner, mailbox, now = _setup()
    loop = asyncio.get_running_loop()
    call_later = loop.call_later
    scheduled = []

    def observe_timer(delay, callback, *args, **kwargs):
        handle = call_later(delay, callback, *args, **kwargs)
        if callback == broker._scrub_mailbox_secret:
            scheduled.append((delay, callback, args, handle))
        return handle

    monkeypatch.setattr(loop, "call_later", observe_timer)
    try:
        await broker.start("agent", "server", owner)
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.cancel("agent", "server", ATTEMPT, owner)
        pending = broker._mailbox_cleanup[ATTEMPT]
        assert pending.mailbox_secret is not None
        assert len(scheduled) == 1 and scheduled[0][0] == 400
        now[0] = pending.expires + 100
        _, callback, args, handle = scheduled[0]
        handle.cancel()
        callback(*args)
        assert pending.mailbox_secret is None
        assert not pending.mailbox_cleaned
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.cancel("agent", "server", ATTEMPT, owner)
        assert ATTEMPT in broker._mailbox_cleanup
        assert mailbox.cancel.await_count == 1
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_shutdown_erases_failed_cleanup_secret_without_losing_failure_state():
    broker, owner, _mailbox, _now = _setup()
    await broker.start("agent", "server", owner)
    with pytest.raises(ValueError, match="cleanup is incomplete"):
        await broker.cancel("agent", "server", ATTEMPT, owner)
    pending = broker._mailbox_cleanup[ATTEMPT]
    await broker.close()
    assert pending.mailbox_secret is None
    assert not pending.mailbox_cleaned
    assert ATTEMPT in broker._mailbox_cleanup


@pytest.mark.asyncio
async def test_successful_delivery_releases_retrieval_secret_immediately():
    broker, owner, mailbox, _now = _setup()
    mailbox.poll.return_value = {"state": STATE, "code": "fixture-code", "issuer": None, "error": None}
    try:
        await broker.start("agent", "server", owner)
        attempt = broker._attempts[ATTEMPT]
        assert await broker.status("agent", "server", ATTEMPT, owner) == {"status": "connected"}
        assert attempt.mailbox_secret is None
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_successful_mailbox_cancel_erases_secret_even_if_daemon_cleanup_failed():
    broker, owner, mailbox, _now = _setup()
    mailbox.cancel.side_effect = None
    session = broker._get_session("agent")
    session.state.abandon_mcp_authorization_start.side_effect = [RuntimeError("unavailable"), None]
    try:
        await broker.start("agent", "server", owner)
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.cancel("agent", "server", ATTEMPT, owner)
        pending = broker._mailbox_cleanup[ATTEMPT]
        assert pending.mailbox_cleaned and pending.mailbox_secret is None
        assert pending.scrub_timer is None
        await broker.cancel("agent", "server", ATTEMPT, owner)
        mailbox.cancel.assert_awaited_once()
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_interrupted_shutdown_still_erases_broker_copy():
    broker, owner, mailbox, _now = _setup()
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed_cancel(_state, _secret):
        entered.set()
        await release.wait()

    mailbox.cancel.side_effect = delayed_cancel
    await broker.start("agent", "server", owner)
    attempt = broker._attempts[ATTEMPT]
    task = asyncio.create_task(broker.close())
    try:
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert attempt.mailbox_secret is None
    finally:
        release.set()
        await asyncio.gather(*tuple(broker._cleanup_tasks), return_exceptions=True)
