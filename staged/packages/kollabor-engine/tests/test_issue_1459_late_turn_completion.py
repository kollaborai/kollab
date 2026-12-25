"""A late completion must not let an outdated-agent restart interrupt newer work."""

import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine import session as engine_session
from kollabor_engine.session import EngineSession


@pytest.mark.asyncio
async def test_late_completion_keeps_newer_turn_busy_during_restart_wait(monkeypatch, tmp_path):
    events = asyncio.Queue()
    first_complete = asyncio.Event()
    second_complete = asyncio.Event()
    status_checked = asyncio.Event()
    session = EngineSession(
        session_id="s1",
        profile=SimpleNamespace(name="default", provider="custom"),
        workspace=str(tmp_path),
        identity="lapis",
    )
    session.daemon = SimpleNamespace(alive=True, unsubscribe=lambda queue: None)
    session.subscribe = lambda: events

    async def refresh_history(**kwargs):
        if not first_complete.is_set():
            first_complete.set()
        else:
            second_complete.set()

    session.refresh_history = refresh_history
    for event in (
        {"type": "turn_start", "request_id": "older", "turn_id": "1", "generation": 1},
        {"type": "turn_start", "request_id": "newer", "turn_id": "2", "generation": 1},
        {"type": "turn_complete", "request_id": "older", "turn_id": "1"},
    ):
        events.put_nowait(event)

    async def request_idle_status(*args, **kwargs):
        status_checked.set()
        return {"type": "status", "state": "idle"}

    tracker = asyncio.create_task(session._track_events())
    waiter = None
    monkeypatch.setattr(engine_session, "OUTDATED_AGENT_IDLE_POLL_SECONDS", 0)
    try:
        await first_complete.wait()
        waiter = asyncio.create_task(
            session._wait_for_outdated_agent_idle(
                SimpleNamespace(alive=True, socket_path="agent.sock"),
                SimpleNamespace(request_status=request_idle_status),
            )
        )
        await status_checked.wait()
        assert not waiter.done(), "restart wait returned while the newer turn was active"

        events.put_nowait(
            {"type": "turn_complete", "request_id": "newer", "turn_id": "2"}
        )
        await second_complete.wait()
        assert await waiter is True
    finally:
        tracker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tracker
        if waiter is not None and not waiter.done():
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter


@pytest.mark.asyncio
async def test_completion_with_same_turn_id_and_other_request_id_ends_turn(tmp_path):
    # A hub turn opened for a batch can be closed by a completion that names
    # the same turn under another request id of that batch.
    events = asyncio.Queue()
    completed = asyncio.Event()
    session = EngineSession(
        session_id="s1",
        profile=SimpleNamespace(name="default", provider="custom"),
        workspace=str(tmp_path),
        identity="lapis",
    )
    session.daemon = SimpleNamespace(alive=True, unsubscribe=lambda queue: None)
    session.subscribe = lambda: events

    async def refresh_history(**kwargs):
        completed.set()

    session.refresh_history = refresh_history
    events.put_nowait({"type": "turn_start", "request_id": "batch-1", "turn_id": "t1"})
    events.put_nowait({"type": "turn_complete", "request_id": "batch-2", "turn_id": "t1"})

    tracker = asyncio.create_task(session._track_events())
    try:
        await completed.wait()
        assert session._turn_in_progress is False, "the turn stayed active after its completion"
    finally:
        tracker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tracker
