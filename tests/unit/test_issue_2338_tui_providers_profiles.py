"""Terminal provider/profile command behavior for #2338."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from kollabor.commands.system_commands.handlers.loadout import LoadoutCommandHandler
from kollabor.panels import get_panel
from kollabor.panels import profiles as profiles_panel
from kollabor.panels import providers as providers_panel
from kollabor.panels.setup import create_and_activate_profile
from kollabor_ai.jobs import get_jobs


class Config:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def get(self, key, default=None):
        return self.values.get(key, default)

    def save_keys(self, values, save_target=None):
        self.values.update(values)
        return True


def test_commands_expose_providers_and_profiles_without_old_aliases():
    registered = {}

    class Registry:
        def register_command(self, command):
            registered[command.name] = command

    LoadoutCommandHandler(Registry(), SimpleNamespace()).register_commands()

    assert registered["profiles"].aliases == ["llm"]
    assert "loadout" not in registered
    assert "ld" not in registered
    assert get_panel("providers").kind == "picker"
    assert get_panel("profiles").kind == "picker"
    assert get_panel("setup").kind == "wizard"


def test_job_cell_steps_use_fallback_then_off_and_only_writes_jobs():
    config = Config({"kollabor.llm.jobs.default.use": "Alpha"})

    assert profiles_panel.cycle_job(config, "default", "Alpha") == "fallback"
    assert get_jobs(config)["default"].fallback == "Alpha"
    assert profiles_panel.cycle_job(config, "default", "Alpha") == "off"
    assert get_jobs(config)["default"].fallback == ""
    assert profiles_panel.cycle_job(config, "default", "Alpha") == "use"
    assert get_jobs(config)["default"].use == "Alpha"
    assert set(config.values) == {
        "kollabor.llm.jobs.default.use",
        "kollabor.llm.jobs.default.fallback",
    }


def test_voice_job_refuses_harness_profile():
    config = Config()
    manager = SimpleNamespace(
        get_profile=lambda name: SimpleNamespace(provider="acp")
    )

    with pytest.raises(ValueError, match="Voice needs a direct connection"):
        profiles_panel.cycle_job(config, "voice", "Claude Code", manager)


def test_removing_provider_clears_profiles_and_all_job_cells_together():
    config = Config(
        {
            "kollabor.llm.jobs.default.use": "Alpha",
            "kollabor.llm.jobs.voice.fallback": "Beta",
        }
    )
    profiles = SimpleNamespace(
        list_profiles=lambda: [
            SimpleNamespace(name="Alpha", provider="anthropic"),
            SimpleNamespace(name="Beta", provider="anthropic"),
            SimpleNamespace(name="Other", provider="openai"),
        ],
        remove_profile=lambda name: True,
    )

    removed = providers_panel.remove_provider(config, profiles, "anthropic", confirm=True)

    assert removed == ["Alpha", "Beta"]
    assert get_jobs(config)["default"].use == ""
    assert get_jobs(config)["voice"].fallback == ""


def test_first_added_provider_creates_default_profile_pick():
    config = Config()
    pm = SimpleNamespace(
        config=config,
        get_profile=lambda _name: None,
        create_profile=lambda **_kwargs: True,
        set_active_profile=lambda *_args, **_kwargs: None,
    )

    create_and_activate_profile(
        pm,
        SimpleNamespace(key="anthropic", label="Anthropic", provider="anthropic"),
        base_url="https://api.anthropic.com",
        model="claude-sonnet-5",
        api_key="test-key",
    )

    assert get_jobs(config)["default"].use == "claude-sonnet-5"


@pytest.mark.parametrize("panel_name", ["providers", "profiles", "setup"])
def test_terminal_panels_never_render_the_retired_term(panel_name):
    panel = {
        "providers": providers_panel,
        "profiles": profiles_panel,
        "setup": __import__("kollabor.panels.setup", fromlist=["setup"]),
    }[panel_name]

    rendered = str(panel)
    assert "loadout" not in rendered.lower()
