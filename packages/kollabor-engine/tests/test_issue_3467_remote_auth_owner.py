"""Remote MCP authorization belongs to one live session and phone context."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.session_context import SessionReadContext

from kollabor_agent.mcp_oauth import InvalidRemoteMCPCallback


@pytest.fixture
def setup():
    attempt = "a" * 32
    callback = "https://callback.example/mcp/return"
    challenge = (
        "https://issuer.example/authorize?state=fixture-state&"
        "redirect_uri=https%3A%2F%2Fcallback.example%2Fmcp%2Freturn"
    )
    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(
            return_value={
                "status": "authorization_required",
                "attempt_id": attempt,
                "callback_uri": callback,
                "authorization_url": challenge,
            }
        ),
        complete_remote_mcp_authorization=AsyncMock(return_value={"status": "connected"}),
        mcp_authorization_status=AsyncMock(return_value="pending"),
        abandon_mcp_authorization_start=AsyncMock(),
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    registry = {"agent": session}
    now = [1000.0]
    broker = RemoteMCPAuthorizationBroker(callback, registry.get, clock=lambda: now[0], ttl=300)
    owner = SessionReadContext(owner_id="local", phone_id="phone-one")
    return broker, owner, state, registry, session, now, attempt


@pytest.mark.asyncio
async def test_callback_belongs_to_initiating_phone_and_is_single_use(setup):
    broker, owner, state, _registry, _session, _now, attempt = setup
    other = SessionReadContext(owner_id="local", phone_id="phone-two")
    try:
        result = await broker.start("agent", "fixture", owner)
        assert result["attempt_id"] == attempt
        for caller, callback_state in ((other, "fixture-state"), (owner, "wrong-state")):
            with pytest.raises(ValueError):
                await broker.complete("agent", "fixture", attempt, caller, callback_state, None, "code", None)
        state.complete_remote_mcp_authorization.assert_not_awaited()
        with pytest.raises(ValueError):
            await broker.complete("other-agent", "fixture", attempt, owner, "fixture-state", None, "code", None)
        with pytest.raises(ValueError):
            await broker.complete("agent", "other-server", attempt, owner, "fixture-state", None, "code", None)
        assert (await broker.complete("agent", "fixture", attempt, owner, "fixture-state", None, "code", None)) == {
            "status": "connected",
        }
        state.complete_remote_mcp_authorization.assert_awaited_once_with(
            "fixture",
            attempt,
            "fixture-state",
            None,
            "code",
            None,
        )
        with pytest.raises(ValueError):
            await broker.complete("agent", "fixture", attempt, owner, "fixture-state", None, "code", None)
    finally:
        await broker.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "error", "issuer"),
    [
        (None, None, None),
        ("code", "access_denied", None),
        ("x" * 8193, None, None),
        ("code\n", None, None),
        (None, "x" * 257, None),
        ("code", None, "x" * 8193),
    ],
)
async def test_invalid_callback_values_do_not_reach_daemon(setup, code, error, issuer):
    broker, owner, state, _registry, _session, _now, attempt = setup
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.complete("agent", "fixture", attempt, owner, "fixture-state", issuer, code, error)
        state.complete_remote_mcp_authorization.assert_not_awaited()
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_rejected_issuer_keeps_a_pending_attempt_available(setup):
    broker, owner, state, _registry, _session, _now, attempt = setup
    state.complete_remote_mcp_authorization.side_effect = [InvalidRemoteMCPCallback("invalid"), {"status": "connected"}]
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.complete(
                "agent", "fixture", attempt, owner, "fixture-state", "https://wrong.example", "code", None
            )
        state.abandon_mcp_authorization_start.assert_not_awaited()
        result = await broker.complete(
            "agent", "fixture", attempt, owner, "fixture-state", "https://issuer.example", "code", None
        )
        assert result == {"status": "connected"}
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_ambiguous_exchange_failure_abandons_even_if_daemon_reports_pending(setup):
    broker, owner, state, _registry, _session, _now, attempt = setup
    state.complete_remote_mcp_authorization.side_effect = RuntimeError("response unavailable")
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.complete("agent", "fixture", attempt, owner, "fixture-state", None, "code", None)
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", attempt)
        with pytest.raises(ValueError):
            await broker.complete("agent", "fixture", attempt, owner, "fixture-state", None, "code", None)
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_duplicate_attempt_id_does_not_cancel_existing_owner(setup):
    broker, owner, state, _registry, _session, _now, attempt = setup
    other = SessionReadContext(owner_id="local", phone_id="phone-two")
    try:
        await broker.start("agent", "fixture", owner)
        with pytest.raises(ValueError):
            await broker.start("agent", "fixture", other)
        state.abandon_mcp_authorization_start.assert_not_awaited()
        assert (await broker.complete("agent", "fixture", attempt, owner, "fixture-state", None, "code", None)) == {
            "status": "connected",
        }
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_attempt_id_cannot_be_reused_while_cleanup_is_in_flight(setup):
    broker, owner, state, _registry, _session, _now, attempt = setup
    cleaning, release = asyncio.Event(), asyncio.Event()

    async def abandon(_server, _attempt):
        cleaning.set()
        await release.wait()

    state.abandon_mcp_authorization_start = AsyncMock(side_effect=abandon)
    try:
        await broker.start("agent", "fixture", owner)
        task = asyncio.create_task(broker.cancel("agent", "fixture", attempt, owner))
        await asyncio.wait_for(cleaning.wait(), 30)
        with pytest.raises(ValueError):
            await broker.start("agent", "fixture", owner)
        release.set()
        await asyncio.wait_for(task, 30)
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", attempt)
    finally:
        release.set()
        await broker.close()


@pytest.mark.asyncio
async def test_concurrent_callback_cannot_replay_during_exchange(setup):
    broker, owner, state, _registry, _session, _now, attempt = setup
    started, release = asyncio.Event(), asyncio.Event()

    async def completing(*_args):
        started.set()
        await release.wait()
        return {"status": "connected"}

    state.complete_remote_mcp_authorization = completing
    try:
        await broker.start("agent", "fixture", owner)
        args = ("agent", "fixture", attempt, owner, "fixture-state", None, "code", None)
        task = asyncio.create_task(broker.complete(*args))
        await asyncio.wait_for(started.wait(), 30)
        with pytest.raises(ValueError):
            await broker.complete(*args)
        release.set()
        assert (await asyncio.wait_for(task, 30))["status"] == "connected"
    finally:
        release.set()
        await broker.close()


@pytest.mark.asyncio
async def test_revocation_during_start_never_delivers_challenge(setup):
    broker, owner, state, _registry, _session, _now, attempt = setup
    started, release = asyncio.Event(), asyncio.Event()
    result = state.begin_remote_mcp_authorization.return_value

    async def beginning(_server, _callback_uri):
        started.set()
        await release.wait()
        return result

    state.begin_remote_mcp_authorization = beginning
    try:
        task = asyncio.create_task(broker.start("agent", "fixture", owner))
        await asyncio.wait_for(started.wait(), 30)
        owner.revoked = True
        await broker.revoke_context(owner)
        release.set()
        with pytest.raises(ValueError):
            await task
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", attempt)
    finally:
        release.set()
        await broker.close()


@pytest.mark.asyncio
async def test_request_cancellation_does_not_interrupt_stale_start_cleanup(setup):
    broker, owner, state, _registry, _session, _now, _attempt = setup
    starting, release_start, cleaning, release_cleanup, cleaned, stopped = (asyncio.Event() for _ in range(6))
    result = state.begin_remote_mcp_authorization.return_value

    async def beginning(_server, _callback_uri):
        starting.set()
        await release_start.wait()
        return result

    async def abandoning(_server, _attempt_id):
        cleaning.set()
        try:
            await release_cleanup.wait()
        except asyncio.CancelledError:
            stopped.set()
            raise
        cleaned.set()

    state.begin_remote_mcp_authorization = beginning
    state.abandon_mcp_authorization_start = abandoning
    task = asyncio.create_task(broker.start("agent", "fixture", owner))
    try:
        await asyncio.wait_for(starting.wait(), 30)
        owner.revoked = True
        release_start.set()
        await asyncio.wait_for(cleaning.wait(), 30)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        release_cleanup.set()
        done_wait, stopped_wait = asyncio.create_task(cleaned.wait()), asyncio.create_task(stopped.wait())
        try:
            completed, _ = await asyncio.wait(
                {done_wait, stopped_wait}, timeout=30, return_when=asyncio.FIRST_COMPLETED
            )
            assert done_wait in completed
        finally:
            done_wait.cancel()
            stopped_wait.cancel()
            await asyncio.gather(done_wait, stopped_wait, return_exceptions=True)
    finally:
        release_start.set()
        release_cleanup.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await broker.close()


@pytest.mark.asyncio
async def test_cancelled_start_cleans_up_a_late_challenge(setup):
    broker, owner, state, _registry, _session, _now, attempt = setup
    starting, release, cleaned = asyncio.Event(), asyncio.Event(), asyncio.Event()
    result = state.begin_remote_mcp_authorization.return_value

    async def beginning(_server, _callback_uri):
        starting.set()
        await release.wait()
        return result

    async def abandoning(name, attempt_id):
        assert (name, attempt_id) == ("fixture", attempt)
        cleaned.set()

    state.begin_remote_mcp_authorization = beginning
    state.abandon_mcp_authorization_start = abandoning
    task = asyncio.create_task(broker.start("agent", "fixture", owner))
    try:
        await asyncio.wait_for(starting.wait(), 30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        await asyncio.wait_for(cleaned.wait(), 30)
        await broker.close()
        assert broker._starting == 0
    finally:
        release.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await broker.close()


@pytest.mark.asyncio
async def test_shutdown_waits_for_inflight_start_cleanup(setup):
    broker, owner, state, _registry, _session, _now, attempt = setup
    starting, release, closed, tick = (asyncio.Event() for _ in range(4))
    result = state.begin_remote_mcp_authorization.return_value

    async def beginning(_server, _callback_uri):
        starting.set()
        await release.wait()
        return result

    async def shutdown():
        await broker.close()
        closed.set()

    state.begin_remote_mcp_authorization = beginning
    start = asyncio.create_task(broker.start("agent", "fixture", owner))
    closing = None
    try:
        await asyncio.wait_for(starting.wait(), 30)
        closing = asyncio.create_task(shutdown())
        asyncio.get_running_loop().call_soon(tick.set)
        await asyncio.wait_for(tick.wait(), 30)
        assert not closed.is_set()
        release.set()
        with pytest.raises(ValueError):
            await start
        await asyncio.wait_for(closing, 30)
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", attempt)
    finally:
        release.set()
        await asyncio.gather(start, *(tuple([closing]) if closing else ()), return_exceptions=True)
        await broker.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("cause", ["revoked", "replaced", "expired"])
async def test_stale_attempt_is_abandoned_before_delivery(setup, cause):
    broker, owner, state, registry, _session, now, attempt = setup
    try:
        await broker.start("agent", "fixture", owner)
        if cause == "revoked":
            owner.revoked = True
        elif cause == "replaced":
            registry["agent"] = object()
        else:
            now[0] += 301
        with pytest.raises(ValueError):
            await broker.complete("agent", "fixture", attempt, owner, "fixture-state", None, "code", None)
        state.complete_remote_mcp_authorization.assert_not_awaited()
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", attempt)
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_revocation_during_exchange_abandons_the_attempt(setup):
    broker, owner, state, _registry, _session, _now, attempt = setup
    started = asyncio.Event()

    async def completing(*_args):
        started.set()
        await asyncio.Event().wait()

    state.complete_remote_mcp_authorization = completing
    try:
        await broker.start("agent", "fixture", owner)
        task = asyncio.create_task(
            broker.complete("agent", "fixture", attempt, owner, "fixture-state", None, "code", None)
        )
        await asyncio.wait_for(started.wait(), 30)
        owner.revoked = True
        await broker.revoke_context(owner)
        result = await asyncio.gather(task, return_exceptions=True)
        assert isinstance(result[0], (ValueError, asyncio.CancelledError))
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", attempt)
    finally:
        await broker.close()


@pytest.mark.asyncio
async def test_cancelled_exchange_abandons_the_attempt(setup):
    broker, owner, state, _registry, _session, _now, attempt = setup
    started = asyncio.Event()

    async def completing(*_args):
        started.set()
        await asyncio.Event().wait()

    state.complete_remote_mcp_authorization = completing
    try:
        await broker.start("agent", "fixture", owner)
        task = asyncio.create_task(
            broker.complete("agent", "fixture", attempt, owner, "fixture-state", None, "code", None)
        )
        await asyncio.wait_for(started.wait(), 30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await broker.close()
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", attempt)
    finally:
        await broker.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "https://issuer.example/authorize?state=fixture-state&redirect_uri=https%3A%2F%2Fwrong.example%2Freturn",
        "https://issuer.example/authorize?state=fixture-state&state=other&redirect_uri=https%3A%2F%2Fcallback.example%2Fmcp%2Freturn",
        "http://issuer.example/authorize?state=fixture-state&redirect_uri=https%3A%2F%2Fcallback.example%2Fmcp%2Freturn",
    ],
)
async def test_untrusted_challenge_is_abandoned(setup, url):
    broker, owner, state, _registry, _session, _now, attempt = setup
    state.begin_remote_mcp_authorization.return_value["authorization_url"] = url
    try:
        with pytest.raises(ValueError):
            await broker.start("agent", "fixture", owner)
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", attempt)
    finally:
        await broker.close()
