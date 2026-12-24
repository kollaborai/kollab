"""A slow live terminal subscriber must be told when queued output was dropped (#2088)."""

from kollabor_engine.daemon_pool import DaemonHandle


def test_slow_subscriber_gets_gap_before_latest_terminal_frame():
    handle = object.__new__(DaemonHandle)
    handle.session_id = "probe"
    handle._terminal_subscribers = {}
    link = "slow-terminal-link"
    queue = handle.subscribe_terminal(link)

    for seq in range(1100):
        handle._fan_out_terminal(
            link,
            {
                "type": "terminal_output",
                "link": link,
                "ack": seq + 1,
                "messages": [{"type": "output", "seq": seq}],
            },
        )

    events = [queue.get_nowait() for _ in range(queue.qsize())]
    assert events[0]["messages"] == [{"type": "gap", "nextSeq": 1001}]
    assert [event["messages"][0]["seq"] for event in events[1:]] == list(range(1001, 1100))
