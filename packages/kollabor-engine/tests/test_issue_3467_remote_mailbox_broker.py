"""Remote authorization keeps mailbox retrieval bound to its initiating phone."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.session_context import SessionReadContext

STATE = "S" * 43
ATTEMPT = "a" * 32
CALLBACK = "https://callback.example/callback"
CHALLENGE = f"https://issuer.example/authorize?state={STATE}&redirect_uri=https%3A%2F%2Fcallback.example%2Fcallback"


@pytest.fixture
def setup():
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(
            return_value={
                "status": "authorization_required",
                "attempt_id": ATTEMPT,
                "callback_uri": CALLBACK,
                "authorization_url": CHALLENGE,
            }
        ),
        complete_remote_mcp_authorization=AsyncMock(return_value={"status": "connected"}),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    mailbox = SimpleNamespace(arm=AsyncMock(), poll=AsyncMock(return_value=None), cancel=AsyncMock())
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    registry = {"agent": session}
    owner = SessionReadContext(owner_id="local", phone_id="phone-one")
    other = SessionReadContext(owner_id="local", phone_id="phone-two")
    now = [1000.0]
    broker = RemoteMCPAuthorizationBroker(CALLBACK, registry.get, clock=lambda: now[0], ttl=300, mailbox=mailbox)
    return broker, owner, other, state, mailbox, registry, now


@pytest.mark.asyncio
async def test_mailbox_is_armed_before_challenge_and_delivers_only_status(setup):
    broker, owner, other, state, mailbox, _registry, _now = setup
    try:
        started = await broker.start("agent", "fixture", owner)
        mailbox.arm.assert_awaited_once()
        armed_state, retrieval = mailbox.arm.await_args.args
        assert armed_state == STATE and retrieval != STATE
        assert retrieval not in json.dumps(started)
        assert await broker.status("agent", "fixture", ATTEMPT, owner) == {"status": "pending"}
        with pytest.raises(ValueError):
            await broker.status("agent", "fixture", ATTEMPT, other)
        with pytest.raises(ValueError):
            await broker.complete("agent", "fixture", ATTEMPT, owner, STATE, None, "synthetic-code", None)
        state.complete_remote_mcp_authorization.assert_not_awaited()
        mailbox.poll.return_value = {
            "state": STATE,
            "issuer": "https://issuer.example",
            "code": "synthetic-code",
            "error": None,
        }
        assert await broker.status("agent", "fixture", ATTEMPT, owner) == {"status": "connected"}
        state.complete_remote_mcp_authorization.assert_awaited_once_with(
            "fixture",
            ATTEMPT,
            STATE,
            "https://issuer.example",
            "synthetic-code",
            None,
        )
        with pytest.raises(ValueError):
            await broker.status("agent", "fixture", ATTEMPT, owner)
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_failed_arm_abandons_daemon_without_exposing_challenge(setup):
    broker, owner, _other, state, mailbox, _registry, _now = setup
    mailbox.arm.side_effect = RuntimeError("synthetic-sensitive-error")
    try:
        with pytest.raises(ValueError) as error:
            await broker.start("agent", "fixture", owner)
        assert "synthetic-sensitive-error" not in str(error.value)
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", ATTEMPT)
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_revoking_phone_during_poll_never_delivers_the_code(setup):
    broker, owner, _other, state, mailbox, _registry, _now = setup
    entered, release = asyncio.Event(), asyncio.Event()

    async def poll(_state, _secret):
        entered.set()
        await release.wait()
        return {"state": STATE, "issuer": None, "code": "synthetic-code", "error": None}

    mailbox.poll.side_effect = poll
    try:
        await broker.start("agent", "fixture", owner)
        task = asyncio.create_task(broker.status("agent", "fixture", ATTEMPT, owner))
        await entered.wait()
        owner.revoked = True
        await broker.revoke_context(owner)
        release.set()
        with pytest.raises(ValueError):
            await task
        state.complete_remote_mcp_authorization.assert_not_awaited()
        mailbox.cancel.assert_awaited_once()
    finally:
        release.set()
        await broker.close()


@pytest.mark.asyncio
async def test_cancelled_start_waits_for_arm_and_cleans_the_mailbox(setup):
    broker, owner, _other, state, mailbox, _registry, _now = setup
    entered, release = asyncio.Event(), asyncio.Event()

    async def arm(_state, _secret):
        entered.set()
        await release.wait()

    mailbox.arm.side_effect = arm
    try:
        task = asyncio.create_task(broker.start("agent", "fixture", owner))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        await broker.close()
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", ATTEMPT)
        mailbox.cancel.assert_awaited_once()
    finally:
        release.set()
        await broker.close()


@pytest.mark.asyncio
async def test_mailbox_error_and_expiry_abandon_the_attempt(setup):
    broker, owner, _other, state, mailbox, _registry, now = setup
    try:
        await broker.start("agent", "fixture", owner)
        now[0] += 301
        with pytest.raises(ValueError):
            await broker.status("agent", "fixture", ATTEMPT, owner)
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", ATTEMPT)
        mailbox.cancel.assert_awaited_once()
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_poll_failure_abandons_both_attempt_and_mailbox(setup):
    broker, owner, _other, state, mailbox, _registry, _now = setup
    mailbox.poll.side_effect = RuntimeError("synthetic-private-error")
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError) as error:
            await broker.status("agent", "fixture", ATTEMPT, owner)
        assert "synthetic-private-error" not in str(error.value)
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", ATTEMPT)
        mailbox.cancel.assert_awaited_once()
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_session_replacement_during_arm_never_returns_challenge(setup):
    broker, owner, _other, state, mailbox, registry, _now = setup
    entered, release = asyncio.Event(), asyncio.Event()

    async def arm(_state, _secret):
        entered.set()
        await release.wait()

    mailbox.arm.side_effect = arm
    try:
        task = asyncio.create_task(broker.start("agent", "fixture", owner))
        await entered.wait()
        registry["agent"] = object()
        release.set()
        with pytest.raises(ValueError):
            await task
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", ATTEMPT)
        mailbox.cancel.assert_awaited_once()
    finally:
        release.set()
        await broker.close()


@pytest.mark.asyncio
async def test_cancelled_arm_task_does_not_leave_a_stuck_cleanup(setup):
    broker, owner, _other, state, mailbox, _registry, _now = setup
    mailbox.arm.side_effect = asyncio.CancelledError
    try:
        with pytest.raises(asyncio.CancelledError):
            await broker.start("agent", "fixture", owner)
        await broker.close()
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", ATTEMPT)
        mailbox.cancel.assert_awaited_once()
        assert not broker._discarding
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_mailbox_cleanup_failure_is_reported_and_retryable(setup):
    broker, owner, other, state, mailbox, _registry, _now = setup
    mailbox.cancel.side_effect = [RuntimeError("synthetic-private-error"), RuntimeError("still-unavailable"), None]
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError) as error:
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
        assert "synthetic-private-error" not in str(error.value)
        assert ATTEMPT in broker._discarding
        with pytest.raises(ValueError):
            await broker.start("agent", "fixture", owner)
        state.begin_remote_mcp_authorization.assert_awaited_once()
        with pytest.raises(ValueError):
            await broker.cancel("agent", "fixture", ATTEMPT, other)
        await broker.cancel("agent", "fixture", ATTEMPT, owner)
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", ATTEMPT)
        assert mailbox.cancel.await_count == 3
        assert ATTEMPT not in broker._discarding
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_retry_start_cleans_an_unexposed_failed_attempt_first(setup):
    broker, owner, _other, state, mailbox, _registry, _now = setup
    mailbox.arm.side_effect = [RuntimeError("arm failed"), None]
    mailbox.cancel.side_effect = [RuntimeError("cancel failed"), None]
    try:
        with pytest.raises(ValueError):
            await broker.start("agent", "fixture", owner)
        assert ATTEMPT in broker._discarding
        started = await broker.start("agent", "fixture", owner)
        assert started["attempt_id"] == ATTEMPT
        assert state.begin_remote_mcp_authorization.await_count == 2
        state.abandon_mcp_authorization_start.assert_awaited_once()
        assert mailbox.cancel.await_count == 2
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_daemon_cleanup_failure_does_not_repeat_completed_mailbox_cleanup(setup):
    broker, owner, _other, state, mailbox, _registry, _now = setup
    state.abandon_mcp_authorization_start.side_effect = [RuntimeError("synthetic-private-error"), None]
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
        mailbox.cancel.assert_awaited_once()
        await broker.cancel("agent", "fixture", ATTEMPT, owner)
        assert state.abandon_mcp_authorization_start.await_count == 2
        mailbox.cancel.assert_awaited_once()
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_daemon_cancelled_error_still_cleans_mailbox_and_can_retry(setup):
    broker, owner, _other, state, mailbox, _registry, _now = setup
    state.abandon_mcp_authorization_start.side_effect = [asyncio.CancelledError(), None]
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
        mailbox.cancel.assert_awaited_once()
        await broker.cancel("agent", "fixture", ATTEMPT, owner)
        assert state.abandon_mcp_authorization_start.await_count == 2
        mailbox.cancel.assert_awaited_once()
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_mailbox_cancelled_error_remains_retryable(setup):
    broker, owner, _other, state, mailbox, _registry, _now = setup
    mailbox.cancel.side_effect = [asyncio.CancelledError(), None]
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.cancel("agent", "fixture", ATTEMPT, owner)
        state.abandon_mcp_authorization_start.assert_awaited_once()
        await broker.cancel("agent", "fixture", ATTEMPT, owner)
        assert mailbox.cancel.await_count == 2
        state.abandon_mcp_authorization_start.assert_awaited_once()
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_caller_cancellation_does_not_interrupt_mailbox_cleanup(setup):
    broker, owner, _other, state, mailbox, _registry, _now = setup
    entered, release = asyncio.Event(), asyncio.Event()

    async def cancel(_state, _secret):
        entered.set()
        await release.wait()

    mailbox.cancel.side_effect = cancel
    try:
        await broker.start("agent", "fixture", owner)
        task = asyncio.create_task(broker.cancel("agent", "fixture", ATTEMPT, owner))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        await broker.close()
        state.abandon_mcp_authorization_start.assert_awaited_once()
        mailbox.cancel.assert_awaited_once()
        assert not broker._discarding
    finally:
        release.set()
        await broker.close()
