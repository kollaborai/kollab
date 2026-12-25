"""Discarded starts retain only the information needed to retry daemon cleanup."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

import pytest
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.session_context import SessionReadContext

ATTEMPT = "a" * 32
CALLBACK = "https://callback.example/callback"


def challenge():
    url = "https://issuer.example/authorize?" + urlencode({"state": "s" * 43, "redirect_uri": CALLBACK})
    return {"status": "authorization_required", "attempt_id": ATTEMPT, "authorization_url": url,
            "callback_uri": CALLBACK}


@pytest.fixture(params=[False, True], ids=["without-mailbox", "with-mailbox"])
def setup(request):
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    mailbox = SimpleNamespace(arm=AsyncMock(), cancel=AsyncMock()) if request.param else None
    broker = RemoteMCPAuthorizationBroker(CALLBACK, {"agent": session}.get, mailbox=mailbox)
    owner = SessionReadContext(owner_id="local", phone_id="phone-one")
    return broker, owner, state, mailbox


@pytest.mark.asyncio
async def test_rejected_start_cleanup_is_retained_without_callback_data(setup, caplog):
    broker, owner, state, mailbox = setup
    rejected = {**challenge(), "callback_uri": "https://wrong.example/callback"}
    state.begin_remote_mcp_authorization.side_effect = [rejected, challenge()]
    state.abandon_mcp_authorization_start.side_effect = [RuntimeError("private detail"), RuntimeError(), None]
    try:
        with pytest.raises(ValueError) as error:
            await broker.start("agent", "fixture", owner)
        assert "private detail" not in str(error.value)
        assert "private detail" not in caplog.text
        assert "wrong.example" not in caplog.text
        assert "s" * 43 not in caplog.text
        pending = broker._mailbox_cleanup[ATTEMPT]
        assert pending.state == "" and pending.mailbox_secret is None
        assert pending.mailbox_cleaned
        if mailbox is not None:
            mailbox.arm.assert_not_awaited()
            mailbox.cancel.assert_not_awaited()
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.start("agent", "fixture", owner)
        assert state.begin_remote_mcp_authorization.await_count == 1
        await broker.start("agent", "fixture", owner)
        assert state.begin_remote_mcp_authorization.await_count == 2
        assert state.abandon_mcp_authorization_start.await_count == 3
    finally:
        state.abandon_mcp_authorization_start.side_effect = None
        await broker.close()


@pytest.mark.asyncio
async def test_duplicate_marker_does_not_abandon_an_existing_attempt(setup):
    broker, owner, state, mailbox = setup
    state.begin_remote_mcp_authorization.side_effect = [
        challenge(), {**challenge(), "callback_uri": "https://wrong.example/callback"},
    ]
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.start("agent", "fixture", owner)
        state.abandon_mcp_authorization_start.assert_not_awaited()
        assert ATTEMPT in broker._attempts
        if mailbox is not None:
            mailbox.arm.assert_awaited_once()
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_cancelled_start_retains_a_late_failed_cleanup(setup):
    broker, owner, state, mailbox = setup
    entered, release, cleaned = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def begin(*_args):
        entered.set()
        await release.wait()
        return challenge()

    async def fail_cleanup(*_args):
        cleaned.set()
        raise RuntimeError("private detail")

    state.begin_remote_mcp_authorization.side_effect = begin
    state.abandon_mcp_authorization_start.side_effect = fail_cleanup
    task = asyncio.create_task(broker.start("agent", "fixture", owner))
    try:
        await asyncio.wait_for(entered.wait(), timeout=30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        await asyncio.wait_for(cleaned.wait(), timeout=30)
        await asyncio.gather(*tuple(broker._cleanup_tasks), return_exceptions=True)
        assert ATTEMPT in broker._mailbox_cleanup
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.start("agent", "fixture", owner)
        assert state.begin_remote_mcp_authorization.await_count == 1
        if mailbox is not None:
            mailbox.arm.assert_not_awaited()
    finally:
        release.set()
        state.abandon_mcp_authorization_start.side_effect = None
        await broker.close()


@pytest.mark.asyncio
async def test_revoked_owner_does_not_free_failed_cleanup_for_a_new_phone(setup):
    broker, owner, state, _mailbox = setup
    entered, release = asyncio.Event(), asyncio.Event()

    async def begin(*_args):
        entered.set()
        await release.wait()
        return challenge()

    state.begin_remote_mcp_authorization.side_effect = begin
    state.abandon_mcp_authorization_start.side_effect = RuntimeError("unavailable")
    task = asyncio.create_task(broker.start("agent", "fixture", owner))
    try:
        await asyncio.wait_for(entered.wait(), timeout=30)
        owner.revoked = True
        release.set()
        with pytest.raises(ValueError):
            await task
        other = SessionReadContext(owner_id="local", phone_id="phone-two")
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.start("agent", "fixture", other)
        assert state.begin_remote_mcp_authorization.await_count == 1
    finally:
        release.set()
        state.abandon_mcp_authorization_start.side_effect = None
        await broker.close()


@pytest.mark.asyncio
async def test_rejected_start_does_not_block_an_unrelated_server(setup):
    broker, owner, state, mailbox = setup
    rejected = {**challenge(), "callback_uri": "https://wrong.example/callback"}
    other = {**challenge(), "attempt_id": "b" * 32}
    state.begin_remote_mcp_authorization.side_effect = [rejected, other]
    state.abandon_mcp_authorization_start.side_effect = RuntimeError("unavailable")
    try:
        with pytest.raises(ValueError):
            await broker.start("agent", "fixture", owner)
        result = await broker.start("agent", "other", owner)
        assert result["attempt_id"] == "b" * 32
        assert ATTEMPT in broker._mailbox_cleanup
        assert state.begin_remote_mcp_authorization.await_count == 2
        if mailbox is not None:
            mailbox.arm.assert_awaited_once()
    finally:
        state.abandon_mcp_authorization_start.side_effect = None
        await broker.close()


@pytest.mark.asyncio
async def test_rejected_start_retry_does_not_wait_on_an_inflight_retry(setup):
    broker, owner, state, _mailbox = setup
    entered, release = asyncio.Event(), asyncio.Event()
    attempts = 0

    async def abandon(*_args):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("unavailable")
        entered.set()
        await release.wait()

    state.begin_remote_mcp_authorization.side_effect = [
        {**challenge(), "callback_uri": "https://wrong.example/callback"}, challenge(),
    ]
    state.abandon_mcp_authorization_start.side_effect = abandon
    retry = None
    try:
        with pytest.raises(ValueError):
            await broker.start("agent", "fixture", owner)
        retry = asyncio.create_task(broker.start("agent", "fixture", owner))
        await asyncio.wait_for(entered.wait(), timeout=30)
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await asyncio.wait_for(broker.start("agent", "fixture", owner), timeout=30)
        assert state.begin_remote_mcp_authorization.await_count == 1
        release.set()
        await asyncio.wait_for(retry, timeout=30)
    finally:
        release.set()
        if retry is not None and not retry.done():
            await retry
        state.abandon_mcp_authorization_start.side_effect = None
        await broker.close()
