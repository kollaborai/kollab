"""Regression coverage for engine event handover on cancellation (#2084)."""

import asyncio

import pytest
from kollabor_engine.routes import messages
from kollabor_engine.session import EngineSession
from test_assistant_route import _FakeSession, _state_ops


@pytest.mark.asyncio
@pytest.mark.parametrize("event_type", ["permission_request", "turn_complete"])
async def test_cancelled_event_wait_preserves_popped_event_in_fifo_order(event_type):
    queue = asyncio.Queue()
    event = {"type": event_type, "request_id": "active"}
    following = {"type": "token", "text": "next"}
    controller = type("Controller", (), {})()
    controller.cancelled_event = asyncio.Event()

    waiting = asyncio.create_task(messages._assistant_next_event(queue, controller))
    await asyncio.sleep(0)
    queue.put_nowait(event)
    queue.put_nowait(following)
    asyncio.get_running_loop().call_soon(waiting.cancel)

    with pytest.raises(asyncio.CancelledError):
        await waiting

    assert queue.get_nowait() == event
    assert queue.get_nowait() == following


@pytest.mark.asyncio
async def test_session_shutdown_cancels_handover_expiry_handles_and_clears_ledger():
    session = object.__new__(EngineSession)
    session._facts_task = None
    session._event_task = None
    session._history_refresh_task = None
    session._active_turn_task = None
    session._cancel_tasks = set()
    session._turn_completion_tasks = set()
    session._borrowed_daemon = True
    session.daemon = None

    class Handle:
        cancelled = False

        def cancel(self):
            self.cancelled = True

    handles = [Handle(), Handle()]
    setattr(
        session,
        messages._ASSISTANT_HANDOVER_LEDGER_ATTR,
        {
            f"token-{index}": {"expiry_handle": handle}
            for index, handle in enumerate(handles)
        },
    )

    await session.shutdown()

    assert all(handle.cancelled for handle in handles)
    assert getattr(session, messages._ASSISTANT_HANDOVER_LEDGER_ATTR) == {}


def test_handover_update_stores_the_fresh_snapshot_without_copying():
    session = type("Session", (), {})()
    record = {"request_ids": ["active"], "messages": []}
    entry = {"claim_id": "claim"}
    setattr(session, messages._ASSISTANT_HANDOVER_LEDGER_ATTR, {"token": entry})

    messages._assistant_update_handover(session, "token", "claim", record)

    assert entry["record"] is record


@pytest.mark.asyncio
async def test_token_progress_does_not_rebuild_completed_turn_rows(monkeypatch):
    session = _FakeSession([])
    request_ids = []

    async def send_message(content, *, request_id=None, **kwargs):
        request_ids.append(request_id)
        session._events.put_nowait(
            {"type": "token", "text": "first", "request_ids": [request_id]}
        )
        if len(request_ids) == 1:
            session._events.put_nowait(
                {"type": "turn_complete", "request_ids": [request_id]}
            )
        else:
            session._events.put_nowait(
                {"type": "token", "text": "second", "request_ids": [request_id]}
            )
            session._events.put_nowait(
                {"type": "turn_complete", "request_ids": [request_id]}
            )
        return {"accepted": True, "request_id": request_id}

    session.send_message = send_message
    monkeypatch.setattr(messages, "STREAM_PUBLISH_INTERVAL", 0)
    original_turn_message = messages._assistant_turn_message
    completed_row_builds = 0

    def count_completed_row_builds(session_id, current_messages, turn):
        nonlocal completed_row_builds
        if request_ids and request_ids[0] in (turn.get("request_ids") or ()):
            completed_row_builds += 1
        return original_turn_message(session_id, current_messages, turn)

    monkeypatch.setattr(
        messages, "_assistant_turn_message", count_completed_row_builds
    )
    await _state_ops(
        monkeypatch,
        session,
        [
            {"type": "add-message", "content": "first"},
            {"type": "add-message", "content": "second"},
        ],
        {"messages": []},
    )

    assert completed_row_builds <= 3
