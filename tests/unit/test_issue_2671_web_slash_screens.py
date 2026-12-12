"""#2671: a web slash command with a web screen opens it; none says "needs the terminal UI"."""

import asyncio
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from kollabor.altview.command_integration import AltViewCommandIntegrator
from kollabor.commands.registry import SlashCommandRegistry
from kollabor.commands.system_commands import SystemCommandsPlugin
from kollabor.panels import PANEL_LOCATIONS, panel_for_command
from kollabor.state.local import LocalStateService, _needs_terminal_reply

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"


def _palette() -> list[dict]:
    """The command catalog the web palette is built from (a real registry)."""
    registry = SlashCommandRegistry()
    bus = MagicMock()
    bus.get_service.return_value = registry
    SystemCommandsPlugin(
        command_registry=registry,
        event_bus=bus,
        config_manager=MagicMock(),
        llm_service=None,
        profile_manager=None,
        agent_manager=None,
    ).register_commands()
    found = AltViewCommandIntegrator(registry, bus, MagicMock()).discover_and_register_plugins(PLUGINS)
    assert found > 10, "the altview plugins were not discovered"
    service = LocalStateService.__new__(LocalStateService)
    service._event_bus = bus
    return asyncio.run(service.list_commands())


@pytest.mark.parametrize("typed", ["add-provider", "agent", "agents"])
def test_command_resolves_to_a_screen_not_the_terminal_line(typed):
    panel = panel_for_command(typed)
    assert panel in PANEL_LOCATIONS
    reply = _needs_terminal_reply(typed)
    assert "needs the terminal UI" not in reply
    assert reply == f"/{typed} opens in {PANEL_LOCATIONS[panel]} in the web UI"


def test_add_provider_and_agent_are_in_the_palette_with_their_screen():
    by_name = {entry["name"]: entry for entry in _palette()}
    assert by_name["add-provider"]["panel"] == panel_for_command("add-provider")
    assert by_name["agent"]["panel"] == panel_for_command("agent")


def test_no_palette_command_answers_needs_the_terminal_ui():
    palette = _palette()
    assert palette, "the palette is empty"
    for entry in palette:
        name = entry["name"]
        if entry["mode"] == "altview":
            # a fullscreen command is offered only when it has a web screen
            assert entry.get("panel"), f"/{name} is fullscreen with no web screen"
            assert "needs the terminal UI" not in _needs_terminal_reply(name)
        if entry.get("panel"):
            assert entry["panel"] in PANEL_LOCATIONS.values() or entry["panel"] in PANEL_LOCATIONS


def test_commands_with_no_web_screen_leave_the_palette():
    names = {entry["name"] for entry in _palette()}
    assert "matrix" not in names
    assert "altview-example" not in names


@pytest.mark.parametrize("typed", ["skills", "skill"])
def test_skills_opens_apps_where_the_web_ui_lists_skills(typed):
    assert panel_for_command(typed) == "apps"
    assert "needs the terminal UI" not in _needs_terminal_reply(typed)
    by_name = {entry["name"]: entry for entry in _palette()}
    assert by_name["skills"]["panel"] == "apps"
