"""Push frames that land between HTTP long-poll requests remain available."""

from kollabor_engine.daemon_pool import DaemonHandle


def test_terminal_frame_between_polls_is_replayed_to_next_subscription():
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
    assert next_poll.get_nowait() == event


def test_terminal_exit_is_replayed_when_its_ack_matches_the_last_output():
    handle = object.__new__(DaemonHandle)
    handle.session_id = "probe"
    handle._terminal_subscribers = {}
    link = "terminal-link-2088"
    event = {"type": "terminal_exit", "link": link, "code": 0, "ack": 7}
    handle._fan_out_terminal(link, event)

    next_poll = handle.subscribe_terminal(link, after_seq=7)

    assert next_poll.get_nowait() == event
