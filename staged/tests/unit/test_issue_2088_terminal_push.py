"""Terminal links are never recreated by a poll after the engine has closed them (#2088)."""

import asyncio

from kollabor.code_service import terminal


def test_polling_an_unknown_link_does_not_create_daemon_state(tmp_path):
    link = "closed-terminal-link"
    terminal._LINKS.clear()

    reply = asyncio.run(terminal.serve("poll", str(tmp_path), {"link": link, "wait": 0}))

    assert reply.status_code == 400
    assert link not in terminal._LINKS
