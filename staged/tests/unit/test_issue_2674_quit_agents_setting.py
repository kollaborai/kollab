"""Quitting Kollab asks what to do with running agents; keep is the default (#2674)."""

from types import SimpleNamespace
from unittest.mock import Mock

from kollabor_engine import server

from kollabor_config.loader import ConfigLoader
from kollabor_tui.config_widgets import ConfigWidgetDefinitions


def _application_widgets():
    definition = ConfigWidgetDefinitions.get_config_modal_definition()
    for section in definition["sections"]:
        if section["title"] == "Application Settings":
            return section["widgets"]
    raise AssertionError("no Application Settings section")


def test_quit_agents_defaults_to_ask():
    base = ConfigLoader(Mock(), fast_mode=True).get_base_config()
    assert base["application"]["quit_agents"] == "ask"


def test_when_kollab_quits_is_a_dropdown_in_application_settings():
    widget = next(w for w in _application_widgets() if w["label"] == "When Kollab Quits")
    assert widget["type"] == "dropdown"
    assert widget["config_path"] == "application.quit_agents"
    assert widget["options"] == ["ask", "keep", "stop"]
    assert widget["option_labels"] == {
        "ask": "Ask",
        "keep": "Keep Agents Running",
        "stop": "Stop Agents",
    }
    assert widget["help"] == "Agents can keep working after the Kollab app is closed."


def test_agents_are_spawned_in_their_own_session(monkeypatch):
    seen = {}

    def fake_popen(argv, **kwargs):
        seen.update(kwargs)
        return SimpleNamespace(pid=1, stdout=iter(()), poll=lambda: None)

    monkeypatch.setattr("kollabor_config.proc_ctl.subprocess.Popen", fake_popen)
    from kollabor_config import proc_ctl

    proc_ctl.start_child(["true"], detached=True)
    assert seen["start_new_session"] is True


def _session(webui_owned):
    return SimpleNamespace(webui_owned=webui_owned)


def test_engine_shutdown_keeps_agents_when_the_setting_is_keep():
    assert server.stop_daemon_on_shutdown(_session(False), mode="keep", desktop=False) is False


def test_engine_shutdown_inside_the_desktop_app_leaves_agents_to_the_app():
    # The app stops agents itself, through the engine, before it quits (Stop Agents).
    assert server.stop_daemon_on_shutdown(_session(False), mode="ask", desktop=True) is False


def test_engine_shutdown_outside_the_desktop_app_is_unchanged():
    assert server.stop_daemon_on_shutdown(_session(False), mode="ask", desktop=False) is True
    assert server.stop_daemon_on_shutdown(_session(True), mode="ask", desktop=False) is False
    assert server.stop_daemon_on_shutdown(_session(False), mode="stop", desktop=False) is True
