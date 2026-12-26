"""A turn that took in another message ends once: the agent is not busy for ever (#3506)."""

import asyncio

from test_turn_errors import session  # noqa: F401
from test_voice_livekit_runtime import wait_for


async def test_a_turn_joined_by_a_second_message_ends_with_one_event(session):  # noqa: F811
    """Kollab's own agent starts such a turn again, with the second message's request id."""

    def happens(kind, request_id, turn_id):
        session.events.put_nowait({"type": kind, "request_id": request_id, "turn_id": turn_id})

    tracker = asyncio.create_task(session._track_events())
    happens("turn_start", "typed", "native-1")
    happens("turn_start", "spoken", "native-1")
    happens("turn_start", "other", "native-2")
    happens("turn_complete", "spoken", "native-1")
    await wait_for(lambda: session.total_turns == 1)
    assert session.running_turns() == {"native-2"}
    happens("turn_complete", "other", "native-2")
    await wait_for(lambda: session.total_turns == 2)
    assert session.running_turns() == set() and session._turn_in_progress is False
    session.events.put_nowait({"type": "daemon_closed"})
    await asyncio.wait_for(tracker, 3)
