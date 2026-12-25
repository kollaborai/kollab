"""Stop Agents also stops the agents the web UI started, except across a restart (#2674)."""

from types import SimpleNamespace

from kollabor_engine import server


def _webui_session():
    return SimpleNamespace(webui_owned=True)


def test_stop_mode_stops_webui_agents_when_kollab_quits():
    assert server.stop_daemon_on_shutdown(_webui_session(), mode="stop", desktop=False) is True


def test_stop_mode_keeps_webui_agents_across_an_orderly_restart():
    assert (
        server.stop_daemon_on_shutdown(_webui_session(), mode="stop", desktop=False, restarting=True)
        is False
    )


def test_ask_and_keep_still_keep_webui_agents():
    assert server.stop_daemon_on_shutdown(_webui_session(), mode="ask", desktop=False) is False
    assert server.stop_daemon_on_shutdown(_webui_session(), mode="keep", desktop=False) is False
