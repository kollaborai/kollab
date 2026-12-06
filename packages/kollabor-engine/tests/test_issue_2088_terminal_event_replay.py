"""Push frames that land between HTTP long-poll requests remain available."""

import pytest
from kollabor_engine.daemon_pool import DaemonHandle


@pytest.mark.asyncio
async def test_terminal_frame_between_polls_is_replayed_to_next_subscription():
    handle = object.__new__(DaemonHandle)
    handle.session_id = "probe"
    handle._terminal_subscribers = {}
    link = "terminal-link-2088"

    current_poll = handle.subscribe_terminal(link)
    handle.unsubscribe_terminal(link, current_poll)
    event = {
        "type": "terminal_output",
        "link": link,
        "ack": 2,
        "messages": [{"type": "output", "data": "between polls", "seq": 1}],
    }
    handle._fan_out_terminal(link, event)

    next_poll = handle.subscribe_terminal(link)
    assert await next_poll.get() == event
