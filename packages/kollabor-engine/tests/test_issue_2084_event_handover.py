"""Regression coverage for engine event handover on cancellation (#2084)."""

import asyncio

import pytest
from kollabor_engine.routes import messages
from kollabor_engine.session import EngineSession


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
