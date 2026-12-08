"""Terminal provider/profile command behavior for #2338."""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import pytest

from kollabor.commands.system_commands.handlers.loadout import LoadoutCommandHandler
from kollabor.commands.system_commands.handlers.providers import ProvidersCommandHandler
from kollabor.commands.system_commands.handlers.setup import SetupCommandHandler
from kollabor.panels import get_panel
from kollabor.panels import profiles as profiles_panel
from kollabor.panels import providers as providers_panel
from kollabor.panels.setup import create_and_activate_profile
from kollabor_ai.jobs import get_jobs, resolve


class Config:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def get(self, key, default=None):
        value = self.values
        for part in key.split("."):
            if not isinstance(value, dict) or part not in value:
                return default
            value = value[part]
        return value

    def save_keys(self, values, save_target=None):
        for key, value in values.items():
            node = self.values
            parts = key.split(".")
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = value
        return True


def test_commands_expose_providers_and_profiles_without_old_aliases():
    registered = {}

    class Registry:
        def register_command(self, command):
            registered[command.name] = command

    LoadoutCommandHandler(Registry(), SimpleNamespace()).register_commands()
    ProvidersCommandHandler(Registry(), SimpleNamespace()).register_commands()
    SetupCommandHandler(Registry(), SimpleNamespace()).register_commands()

    assert registered["profiles"].aliases == ["llm"]
    assert "loadout" not in registered
    assert "ld" not in registered
    assert "providers" in registered
    assert "setup" in registered
    assert get_panel("providers").kind == "picker"
    assert get_panel("profiles").kind == "picker"
    assert get_panel("setup").kind == "wizard"


def test_job_cell_steps_use_fallback_then_off_and_only_writes_jobs():
    config = Config({"kollabor": {"llm": {"jobs": {"default": {"use": "Alpha"}}}}})

    assert profiles_panel.cycle_job(config, "default", "Alpha") == "fallback"
    assert get_jobs(config)["default"].fallback == "Alpha"
    assert profiles_panel.cycle_job(config, "default", "Alpha") == "off"
    assert get_jobs(config)["default"].fallback == ""
    assert profiles_panel.cycle_job(config, "default", "Alpha") == "use"
    assert get_jobs(config)["default"].use == "Alpha"
    assert set(config.values) == {"kollabor"}


def test_voice_job_refuses_harness_profile():
    config = Config(
        {
            "kollabor": {
                "llm": {
                    "loadouts": {
                        "Harness Model": {
                            "provider_profile": "Claude Code",
                            "model": "claude-agent-acp",
                        }
                    }
                }
            }
        }
    )
    harness = SimpleNamespace(
        name="Claude Code",
        provider="acp",
        command=("claude-agent-acp",),
        get_provider=lambda: "acp",
        get_api_key=lambda: "",
        get_endpoint=lambda: "",
        get_model=lambda: "",
    )
    manager = SimpleNamespace(
        config=config,
        list_profiles=lambda: [harness],
        get_profile=lambda name: harness if name == "Claude Code" else None,
    )

    with pytest.raises(ValueError, match="Voice needs a direct connection"):
        profiles_panel.cycle_job(config, "voice", "Harness Model", manager)


def test_removing_provider_clears_profiles_and_all_job_cells_together():
    config = Config(
        {
            "kollabor": {
                "llm": {
                    "jobs": {
                        "default": {"use": "Alpha"},
                        "voice": {"fallback": "Beta"},
                    },
                    "loadouts": {
                        "Alpha": {"provider_profile": "conn", "model": "a"},
                        "Beta": {"provider_profile": "conn", "model": "b"},
                    },
                }
            },
        }
    )
    provider = SimpleNamespace(
        name="conn",
        provider="anthropic",
        get_provider=lambda: "anthropic",
        get_api_key=lambda: "secret",
        get_endpoint=lambda: "https://api.example",
        get_model=lambda: "a",
        command=(),
    )
    profiles = SimpleNamespace(
        list_profiles=lambda: [provider],
        get_profile=lambda name: provider if name == "conn" else None,
        delete_profile=lambda name: True,
        remove_profile=lambda name: True,
        add_profile=lambda profile, save_to_config=False: True,
    )

    removed = providers_panel.remove_provider(config, profiles, "conn", confirm=True)

    assert removed == ["Alpha", "Beta"]
    assert get_jobs(config)["default"].use == ""
    assert get_jobs(config)["voice"].fallback == ""


def test_rejected_provider_removal_does_not_partially_delete_profiles(monkeypatch):
    class SaveFailConfig(Config):
        def save_keys(self, values, save_target=None):
            return False

    entries = [
        SimpleNamespace(name=name, implicit=False, provider_profile="conn")
        for name in ("Alpha", "Beta")
    ]

    class Manager:
        def __init__(self, profile_manager, config=None):
            pass

        def list_loadouts(self):
            return list(entries)

        def get(self, name):
            return next((entry for entry in entries if entry.name == name), None)

        def delete(self, name):
            if name == "Beta":
                return False
            entries[:] = [entry for entry in entries if entry.name != name]
            return True

    config = SaveFailConfig(
        {
            "kollabor": {
                "llm": {
                    "jobs": {"default": {"use": "Alpha"}},
                    "loadouts": {
                        "Alpha": {"provider_profile": "conn", "model": "a"},
                        "Beta": {"provider_profile": "conn", "model": "b"},
                    },
                }
            }
        }
    )
    provider = SimpleNamespace(name="conn", provider="anthropic")
    profiles = SimpleNamespace(get_profile=lambda name: provider)
    monkeypatch.setattr(providers_panel, "LoadoutManager", Manager)

    assert providers_panel.remove_provider(
        config, profiles, "conn", confirm=True
    ) == []
    assert [entry.name for entry in entries] == ["Alpha", "Beta"]


def test_first_added_provider_creates_default_profile_pick(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    from kollabor_ai.profile_manager import ProfileManager
    from kollabor_config.service import ConfigService

    config = ConfigService(tmp_path / ".kollab" / "config.json", None, fast_mode=True)
    pm = ProfileManager(config)

    asyncio.run(
        create_and_activate_profile(
            pm,
            SimpleNamespace(
                key="anthropic",
                label="Anthropic",
                provider="anthropic",
                default_base_url="https://api.anthropic.com",
            ),
            base_url="https://api.anthropic.com",
            model="claude-sonnet-5",
            api_key="test-key",
        )
    )

    assert get_jobs(config)["default"].use == "claude-sonnet-5"


def test_first_model_pick_does_not_resolve_to_existing_profile_with_same_name(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    from kollabor_ai.profile_manager import ProfileManager
    from kollabor_config.service import ConfigService

    config = ConfigService(tmp_path / ".kollab" / "config.json", None, fast_mode=True)
    manager = ProfileManager(config)
    manager.create_profile(
        name="Existing",
        base_url="https://old.example",
        model="gpt-5.6-luna",
        api_key="old-key",
        provider="openai",
        supports_tools=True,
        save_to_config=True,
    )
    asyncio.run(
        create_and_activate_profile(
            manager,
            SimpleNamespace(
                key="new", label="New", provider="openai"
            ),
            base_url="https://new.example",
            model="gpt-5.6-luna",
            api_key="new-key",
        )
    )

    default = resolve(config, manager, "default")
    assert default is not None
    assert default.provider_profile == "new"


@pytest.mark.parametrize("panel_name", ["providers", "profiles", "setup"])
def test_terminal_panels_never_render_the_retired_term(panel_name):
    from plugins.altview.add_provider_altview import AddProviderAltView
    from plugins.altview.profiles_altview import ProfilesAltView
    from plugins.altview.providers_altview import ProvidersAltView

    class Renderer:
        def __init__(self):
            self.writes = []

        def get_terminal_size(self):
            return (120, 35)

        def clear_screen(self):
            self.writes = []

        def write_at(self, x, y, text, attr=""):
            self.writes.append(text)

        def text(self):
            return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", "\n".join(self.writes))

    view_cls = {
        "providers": ProvidersAltView,
        "profiles": ProfilesAltView,
        "setup": AddProviderAltView,
    }[panel_name]
    view = view_cls()
    renderer = Renderer()
    asyncio.run(view.on_enter(renderer))
    asyncio.run(view.render_frame(0.1))
    rendered = renderer.text()
    assert "loadout" not in rendered.lower()


def test_profiles_panel_says_the_utility_job_is_not_built_yet():
    from plugins.altview.profiles_altview import ProfilesAltView

    class Renderer:
        def __init__(self):
            self.writes = []

        def get_terminal_size(self):
            return (120, 35)

        def clear_screen(self):
            self.writes = []

        def write_at(self, x, y, text, attr=""):
            self.writes.append(text)

    view = ProfilesAltView()
    renderer = Renderer()
    asyncio.run(view.on_enter(renderer))
    asyncio.run(view.render_frame(0.1))
    rendered = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", "\n".join(renderer.writes))
    assert "Utility job: Not built yet. Nothing uses it today." in rendered
