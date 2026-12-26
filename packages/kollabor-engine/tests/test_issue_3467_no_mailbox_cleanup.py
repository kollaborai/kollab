"""Remote authorization cleanup must remain retryable without a mailbox."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

import pytest
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.session_context import SessionReadContext

ATTEMPT = "a" * 32
CALLBACK = "https://callback.example/callback"


@pytest.fixture
def setup():
    url = "https://issuer.example/authorize?" + urlencode({"state": "fixture-state", "redirect_uri": CALLBACK})
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(return_value={
            "status": "authorization_required", "attempt_id": ATTEMPT,
            "authorization_url": url, "callback_uri": CALLBACK,
        }),
        abandon_mcp_authorization_start=AsyncMock(),
        complete_remote_mcp_authorization=AsyncMock(return_value={"status": "connected"}),
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    broker = RemoteMCPAuthorizationBroker(CALLBACK, {"agent": session}.get)
    owner = SessionReadContext(owner_id="local", phone_id="phone-one")
    return broker, owner, state


@pytest.mark.asyncio
async def test_failed_cleanup_can_be_retried_only_by_its_owner(setup):
    broker, owner, state = setup
    state.abandon_mcp_authorization_start.side_effect = [RuntimeError("private detail"), None]
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError, match="cleanup is incomplete") as error:
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
        assert "private detail" not in str(error.value)
        assert broker._mailbox_cleanup[ATTEMPT].state == ""
        other = SessionReadContext(owner_id="local", phone_id="phone-two")
        with pytest.raises(ValueError):
            await broker.cancel("agent", "fixture", ATTEMPT, other)
        with pytest.raises(ValueError):
            await broker.complete("agent", "fixture", ATTEMPT, owner, "fixture-state", None, "code", None)
        await broker.cancel("agent", "fixture", ATTEMPT, owner)
        assert state.abandon_mcp_authorization_start.await_count == 2
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_new_start_waits_for_failed_cleanup_to_succeed(setup):
    broker, owner, state = setup
    state.abandon_mcp_authorization_start.side_effect = [RuntimeError(), RuntimeError(), None]
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.start("agent", "fixture", owner)
        assert state.begin_remote_mcp_authorization.await_count == 1
        await broker.start("agent", "fixture", owner)
        assert state.begin_remote_mcp_authorization.await_count == 2
    finally:
        state.abandon_mcp_authorization_start.side_effect = None
        await broker.close()


@pytest.mark.asyncio
async def test_broker_shutdown_retries_failed_cleanup(setup):
    broker, owner, state = setup
    state.abandon_mcp_authorization_start.side_effect = [RuntimeError(), None]
    await broker.start("agent", "fixture", owner)
    with pytest.raises(ValueError):
        await broker.cancel("agent", "fixture", ATTEMPT, owner)
    await broker.close()
    assert state.abandon_mcp_authorization_start.await_count == 2


@pytest.mark.asyncio
async def test_concurrent_start_does_not_wait_on_cleanup_already_in_progress(setup):
    broker, owner, state = setup
    entered, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def abandon(*_args):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("unavailable")
        entered.set()
        await release.wait()

    state.abandon_mcp_authorization_start.side_effect = abandon
    first = None
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
        first = asyncio.create_task(broker.start("agent", "fixture", owner))
        await asyncio.wait_for(entered.wait(), timeout=30)
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await asyncio.wait_for(broker.start("agent", "fixture", owner), timeout=30)
        assert state.begin_remote_mcp_authorization.await_count == 1
        release.set()
        await asyncio.wait_for(first, timeout=30)
        assert state.begin_remote_mcp_authorization.await_count == 2
    finally:
        release.set()
        if first is not None and not first.done():
            await first
        state.abandon_mcp_authorization_start.side_effect = None
        await broker.close()


@pytest.mark.asyncio
async def test_cancelled_caller_does_not_release_cleanup_reservation(setup):
    broker, owner, state = setup
    entered, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def abandon(*_args):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("unavailable")
        entered.set()
        await release.wait()

    state.abandon_mcp_authorization_start.side_effect = abandon
    first = None
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
        first = asyncio.create_task(broker.start("agent", "fixture", owner))
        await asyncio.wait_for(entered.wait(), timeout=30)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.start("agent", "fixture", owner)
        assert state.begin_remote_mcp_authorization.await_count == 1
        release.set()
        await asyncio.gather(*tuple(broker._cleanup_tasks))
        await broker.start("agent", "fixture", owner)
        assert state.begin_remote_mcp_authorization.await_count == 2
    finally:
        release.set()
        if first is not None and not first.done():
            first.cancel()
            await asyncio.gather(first, return_exceptions=True)
        state.abandon_mcp_authorization_start.side_effect = None
        await broker.close()


@pytest.mark.asyncio
async def test_replaced_session_cannot_skip_old_session_cleanup(setup):
    broker, owner, state = setup
    state.abandon_mcp_authorization_start.side_effect = RuntimeError("unavailable")
    replacement_state = SimpleNamespace(begin_remote_mcp_authorization=AsyncMock())
    replacement = SimpleNamespace(state=replacement_state, _mcp_lock=asyncio.Lock())
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
        broker._get_session = lambda session_id: replacement if session_id == "agent" else None
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.start("agent", "fixture", owner)
        replacement_state.begin_remote_mcp_authorization.assert_not_awaited()
    finally:
        state.abandon_mcp_authorization_start.side_effect = None
        await broker.close()
