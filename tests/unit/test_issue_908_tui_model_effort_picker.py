"""The terminal /llm list offers the web picker's profile/model/effort choices."""

from types import SimpleNamespace

from plugins.altview.loadout_altview import LoadoutListAltView


class _Profile:
    def __init__(self, name, provider, model=""):
        self.name = name
        self.provider = provider
        self.model = model

    def get_provider(self):
        return self.provider

    def get_model(self):
        return self.model


class _Manager:
    def __init__(self):
        self.loadouts = [SimpleNamespace(name="saved", provider_profile="native", model="gpt-5", implicit=False)]

    def list_loadouts(self):
        return self.loadouts

    def provider_profiles(self):
        return [_Profile("native", "openai", "gpt-5"), _Profile("harness", "acp")]

    def list_choices(self, acp_options=None):
        return [
            {"profile": "native", "provider": "openai", "model": "gpt-5", "effort": ""},
            {"profile": "native", "provider": "openai", "model": "gpt-5", "effort": "high"},
            {"profile": "harness", "provider": "acp", "model": "claude-sonnet", "effort": "max"},
        ]


class _ProfileManager:
    def get_profile(self, name):
        return {"native": _Profile("native", "openai", "gpt-5"), "harness": _Profile("harness", "acp")}.get(name)


def test_terminal_list_includes_combined_session_choices_and_keeps_saved_loadouts_separate():
    view = LoadoutListAltView()
    view.set_context(manager=_Manager(), profile_manager=_ProfileManager())

    sections = view._build_sections()

    choices = next(rows for title, rows in sections if title == "Session choices — session only")
    assert [(row.provider_profile, row.model, row.effort) for row in choices] == [
        ("native", "gpt-5", ""),
        ("native", "gpt-5", "high"),
        ("harness", "claude-sonnet", "max"),
    ]
    saved = next(rows for title, rows in sections if title == "Loadouts")
    assert [row.name for row in saved] == ["saved"]
