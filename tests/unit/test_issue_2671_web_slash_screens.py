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


def _web_subcommands(registry: SlashCommandRegistry, name: str) -> list[str]:
    bus = MagicMock()
    bus.get_service.return_value = registry
    service = LocalStateService.__new__(LocalStateService)
    service._event_bus = bus
    entry = next(item for item in asyncio.run(service.list_commands()) if item["name"] == name)
    return [sub["name"] for sub in entry["subcommands"]]


def test_a_subcommand_that_opens_a_terminal_view_is_not_offered_on_the_web():
    from kollabor_events.models import CommandDefinition, SubcommandInfo

    registry = SlashCommandRegistry()
    registry.register_command(
        CommandDefinition(
            name="probe",
            description="probe",
            handler=lambda *a, **k: None,
            plugin_name="test",
            subcommands=[
                SubcommandInfo("chat", "", "runs in chat"),
                SubcommandInfo("view", "", "a fullscreen terminal view", terminal_only=True),
            ],
        )
    )
    assert _web_subcommands(registry, "probe") == ["chat"]


def test_hub_feed_and_console_are_not_offered_on_the_web():
    from types import SimpleNamespace

    from plugins.hub.plugin import HubPlugin

    registry = SlashCommandRegistry()
    stub = SimpleNamespace(
        name="hub",
        command_registry=registry,
        _handle_hub_command=lambda *a, **k: None,
        _handle_connect_command=lambda *a, **k: None,
    )
    HubPlugin._register_commands(stub)
    offered = _web_subcommands(registry, "hub")
    assert "status" in offered
    assert "feed" not in offered and "console" not in offered


def test_skills_modal_subcommands_are_not_offered_on_the_web():
    by_name = {entry["name"]: entry for entry in _palette()}
    offered = [sub["name"] for sub in by_name["skills"]["subcommands"]]
    assert offered == ["load", "unload"]


@pytest.mark.parametrize(
    ("command", "hidden"),
    [
        ("agent", {"list", "create"}),
        ("model", {"list", "search"}),
        ("profiles", {"new"}),
        ("login", {"openai"}),
    ],
)
def test_modal_subcommands_of_web_commands_are_not_offered_on_the_web(command, hidden):
    by_name = {entry["name"]: entry for entry in _palette()}
    offered = {sub["name"] for sub in by_name[command]["subcommands"]}
    assert not offered & hidden
    assert offered, f"/{command} lost every subcommand"


def test_web_screen_subcommands_stay_offered():
    by_name = {entry["name"]: entry for entry in _palette()}
    assert "config" in {sub["name"] for sub in by_name["voice"]["subcommands"]}


def test_hub_org_and_terminal_views_are_not_offered_on_the_web():
    from types import SimpleNamespace

    from plugins.hub.plugin import HubPlugin
    from plugins.terminal_plugin import TmuxPlugin

    registry = SlashCommandRegistry()
    hub = SimpleNamespace(
        name="hub",
        command_registry=registry,
        _handle_hub_command=lambda *a, **k: None,
        _handle_connect_command=lambda *a, **k: None,
    )
    HubPlugin._register_commands(hub)
    terminal = SimpleNamespace(
        name="terminal",
        command_registry=registry,
        logger=MagicMock(),
        _handle_tmux_command=lambda *a, **k: None,
    )
    TmuxPlugin._register_commands(terminal)
    assert "org" not in _web_subcommands(registry, "hub")
    assert {"code", "knocks"} <= set(_web_subcommands(registry, "connect"))
    offered = set(_web_subcommands(registry, "terminal"))
    assert "list" in offered and not offered & {"view", "attach"}


def _web_names(registry: SlashCommandRegistry) -> set[str]:
    bus = MagicMock()
    bus.get_service.return_value = registry
    service = LocalStateService.__new__(LocalStateService)
    service._event_bus = bus
    return {item["name"] for item in asyncio.run(service.list_commands())}


def test_a_command_marked_terminal_only_is_not_offered_on_the_web():
    from kollabor_events.models import CommandDefinition

    registry = SlashCommandRegistry()
    for name, terminal_only in (("probe-chat", False), ("probe-view", True)):
        registry.register_command(
            CommandDefinition(
                name=name,
                description=name,
                handler=lambda *a, **k: None,
                plugin_name="test",
                terminal_only=terminal_only,
            )
        )
    assert {"probe-chat", "probe-view"} & _web_names(registry) == {"probe-chat"}


def test_fullscreen_plugins_and_conversation_pickers_are_not_offered_on_the_web():
    from types import SimpleNamespace

    from kollabor.fullscreen.command_integration import FullScreenCommandIntegrator
    from plugins.resume_conversation_plugin import ResumeConversationPlugin

    registry = SlashCommandRegistry()
    found = FullScreenCommandIntegrator(registry, MagicMock()).discover_and_register_plugins(PLUGINS)
    assert found >= 2, "the fullscreen plugins were not discovered"
    resume = SimpleNamespace(
        name="resume_conversation",
        logger=MagicMock(),
        handle_resume=lambda *a, **k: None,
        handle_sessions=lambda *a, **k: None,
        handle_branch=lambda *a, **k: None,
    )
    ResumeConversationPlugin._register_resume_commands(resume, registry)
    offered = _web_names(registry)
    assert {"resume", "sessions", "branch", "example"} <= set(registry._commands)
    assert not offered & {"resume", "sessions", "branch", "example", "space"}


def test_mcp_setup_is_not_offered_on_the_web():
    from kollabor.commands.mcp_command import MCPCommandHandler

    registry = SlashCommandRegistry()
    MCPCommandHandler(registry, MagicMock()).register_commands()
    offered = _web_subcommands(registry, "mcp")
    assert "list" in offered and "setup" not in offered
