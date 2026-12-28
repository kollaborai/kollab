"""Replay history overflow must report the lost terminal sequence range (#2088)."""

from kollabor_engine.daemon_pool import DaemonHandle


def test_reconnect_after_history_overflow_reports_gap():
    handle = object.__new__(DaemonHandle)
    handle.session_id = "probe"
    handle._terminal_subscribers = {}
    link = "terminal-history-overflow"
    for seq in range(1001):
        handle._fan_out_terminal(
            link,
            {
                "type": "terminal_output",
                "link": link,
                "ack": seq + 1,
                "messages": [{"type": "output", "seq": seq}],
            },
        )

    replay = handle.subscribe_terminal(link, after_seq=0)

    first = replay.get_nowait()
    assert first["messages"][0] == {"type": "gap", "nextSeq": 1}
