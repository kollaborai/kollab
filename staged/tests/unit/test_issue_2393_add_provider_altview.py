"""Terminal Add Provider environment key toggle (#2393)."""

import asyncio
from types import SimpleNamespace

import plugins.altview.add_provider_altview as add_provider_module
from plugins.altview.add_provider_altview import AddProviderAltView


def test_api_key_provider_includes_env_toggle_and_space_toggles_it():
    view = AddProviderAltView()
    view._provider = SimpleNamespace(
        provider="anthropic", needs_key=True, base_url_required=False,
        key="anthropic", default_base_url="", default_model="claude",
        oauth=False,
    )
    view._name = "Work Claude"
    view._configure_fields()
    assert view._fields[0][0] == "api_key_env"
    view._field_index = 0
    asyncio.run(view._connect_input("Space", " "))
    assert view._api_key_env_enabled
    assert view._env_key_name() == "KOLLAB_WORK_CLAUDE_API_KEY"
    asyncio.run(view._connect_input("Space", " "))
    assert not view._api_key_env_enabled


def _anthropic():
    return SimpleNamespace(
        provider="anthropic", needs_key=True, base_url_required=False,
        key="anthropic", default_base_url="", default_model="claude",
        oauth=False,
    )


def test_editing_keeps_the_saved_variable_name():
    view = AddProviderAltView()
    view._provider = _anthropic()
    view._name = "Renamed Claude"
    view._existing_profile = SimpleNamespace(name="Work Claude", api_key_env="TEAM_CLAUDE_KEY")
    assert view._env_key_name() == "TEAM_CLAUDE_KEY"


def test_unticking_the_variable_on_edit_needs_a_key():
    calls = []
    view = AddProviderAltView()
    view._provider = _anthropic()
    view._name = "Work Claude"
    view._existing_profile = SimpleNamespace(name="Work Claude", api_key_env="TEAM_CLAUDE_KEY")
    view._profile_manager = SimpleNamespace(update_profile=lambda *a, **k: calls.append(k) or True)
    view._api_key_env_enabled = False
    view._values = {"model": "claude", "api_key": ""}
    asyncio.run(view._save())
    assert view._error == "Enter an API key."
    assert calls == []


def test_missing_environment_key_shows_setup_message(monkeypatch):
    async def save_profile(*_args, **_kwargs):
        return "Work Claude"

    monkeypatch.setattr(add_provider_module, "create_and_activate_profile", save_profile)
    monkeypatch.delenv("KOLLAB_WORK_CLAUDE_API_KEY", raising=False)

    view = AddProviderAltView()
    view._provider = _anthropic()
    view._name = "Work Claude"
    view._api_key_env_enabled = True
    view._values = {"model": "claude", "api_key": ""}

    asyncio.run(view._save())

    assert view._error == (
        "KOLLAB_WORK_CLAUDE_API_KEY is not set on this computer. "
        "Set it and restart Kollab, or paste the key instead."
    )


def test_editing_displays_the_saved_environment_variable(monkeypatch):
    class Renderer:
        def __init__(self):
            self.rows = []

        def get_terminal_size(self):
            return (100, 30)

        def clear_screen(self):
            pass

        def write_at(self, _x, _y, value, _style):
            self.rows.append(str(value))

    theme = SimpleNamespace(
        primary=(1,), dark=(1, 1), text=1, text_dark=1, text_dim=1, error=(1,)
    )
    monkeypatch.setattr(add_provider_module, "T", lambda: theme)
    monkeypatch.setattr(add_provider_module, "C", {"half_bottom": "─"})
    monkeypatch.setattr(add_provider_module, "solid", lambda text, *_args: text)
    monkeypatch.setattr(add_provider_module, "solid_fg", lambda text, *_args: text)

    profile = SimpleNamespace(
        name="Work Claude",
        api_key_env="TEAM_CLAUDE_KEY",
        get_model=lambda: "claude",
        get_endpoint=lambda: "",
    )
    provider = _anthropic()
    provider.label = "Anthropic"
    view = AddProviderAltView(profile)
    view._provider = provider
    view._configure_fields()
    view._stage = "connect"
    view._api_key_env_enabled = True
    view._renderer = Renderer()

    asyncio.run(view.render_frame(0))

    assert any("TEAM_CLAUDE_KEY" in row for row in view._renderer.rows)
