"""Session choices update only runtime state and report success only after readback."""

from types import SimpleNamespace

import pytest

from kollabor_tui.key_parser import KeyPress
from plugins.altview.loadout_altview import LoadoutListAltView


class _Profile:
    name = "native"
    provider = "openai"

    def __init__(self):
        self.model = "gpt-5"
        self.effort = "low"

    def get_provider(self):
        return self.provider

    def get_model(self):
        return self.model

    def get_effort(self):
        return self.effort


class _Profiles:
    def __init__(self):
        self.profile = _Profile()
        self.active = self.profile
        self.saved = []

    def get_profile(self, name):
        return self.profile if name == self.profile.name else None

    def get_active_profile(self):
        return self.active

    def set_active_profile(self, name):
        self.active = self.profile
        return True

    def update_profile(self, name, *, model, effort, save_to_config):
        self.saved.append(save_to_config)
        self.profile.model, self.profile.effort = model, effort
        return True


class _Choices:
    def list_choices(self, _acp_options):
        return [{"profile": "native", "provider": "openai", "model": "gpt-5.6", "effort": "high"}]


class _Runtime:
    """The API service: the profile object the next request is built from."""

    def __init__(self, profile):
        self._profile = profile
        self.model = profile.get_model()

    async def reinitialize_provider(self, profile):
        self._profile = profile
        self.model = profile.get_model()
        return True


class _LLM:
    def __init__(self, profiles, result=True):
        self.profiles = profiles
        self.result = result
        self.persist_args = []
        self.api_service = _Runtime(profiles.profile)

    async def switch_profile(self, name, *, persist, session_profile=None):
        self.persist_args.append(persist)
        if self.result:
            self.profiles.active = self.profiles.profile
            await self.api_service.reinitialize_provider(
                session_profile or self.profiles.profile
            )
        return self.result


class _Bus:
    def __init__(self, llm, state=None):
        self.llm = llm
        self.state = state

    def get_service(self, name):
        return {"llm_service": self.llm, "state_service": self.state}.get(name)


@pytest.mark.asyncio
async def test_native_session_choice_is_not_persisted_and_is_verified():
    profiles = _Profiles()
    llm = _LLM(profiles)
    view = LoadoutListAltView()
    view.set_context(manager=_Choices(), profile_manager=profiles, event_bus=_Bus(llm))
    choice = SimpleNamespace(
        provider_profile="native", provider="openai", model="gpt-5.6", effort="high"
    )

    applied = await view._apply_session_choice(choice)

    assert applied is choice
    # The saved profile keeps its settings and is never written, even in memory.
    assert (profiles.profile.model, profiles.profile.effort) == ("gpt-5", "low")
    assert profiles.saved == []
    assert llm.persist_args == [False]
    # The session's runtime holds the choice.
    assert (llm.api_service.model, llm.api_service._profile.get_effort()) == ("gpt-5.6", "high")


@pytest.mark.asyncio
async def test_failed_profile_switch_does_not_report_a_session_choice_as_applied():
    profiles = _Profiles()
    llm = _LLM(profiles, result=False)
    view = LoadoutListAltView()
    view.set_context(manager=_Choices(), profile_manager=profiles, event_bus=_Bus(llm))
    choice = SimpleNamespace(
        provider_profile="native", provider="openai", model="gpt-5.6", effort="high"
    )

    applied = await view._apply_session_choice(choice)

    assert applied is None
    assert profiles.profile.model == "gpt-5"
    assert profiles.profile.effort == "low"


def test_terminal_filter_matches_words_across_profile_model_and_effort():
    view = LoadoutListAltView()
    view._sections = [
        (
            "Session choices — session only",
            [
                SimpleNamespace(
                    name="gpt-6-luna · max",
                    model="gpt-6-luna",
                    effort="max",
                    provider_profile="codex-cli",
                ),
                SimpleNamespace(
                    name="gpt-6-luna · low",
                    model="gpt-6-luna",
                    effort="low",
                    provider_profile="codex-cli",
                ),
            ],
        )
    ]
    view._query = "codex luna max"

    view._apply_filter()

    assert len(view._items) == 1
    assert view._items[0].effort == "max"


@pytest.mark.asyncio
async def test_attached_terminal_applies_choice_through_daemon_without_persisting():
    profiles = _Profiles()

    class _RemoteState:
        _rpc = object()

        async def set_active_profile(self, name, **kwargs):
            self.args = (name, kwargs)
            return SimpleNamespace(name=name, model=kwargs["model"], effort=kwargs["effort"])

    state = _RemoteState()
    view = LoadoutListAltView()
    view.set_context(manager=_Choices(), profile_manager=profiles, event_bus=_Bus(_LLM(profiles), state))
    choice = SimpleNamespace(
        provider_profile="native", provider="openai", model="gpt-5.6", effort="high"
    )

    applied = await view._apply_session_choice(choice)

    assert applied is choice
    assert state.args == (
        "native",
        {"persist": False, "model": "gpt-5.6", "effort": "high"},
    )
    assert profiles.saved == []


@pytest.mark.asyncio
async def test_acp_choice_with_stale_effort_does_not_partially_change_model():
    class _ACPProfile:
        name = "harness"
        provider = "acp"

        def get_provider(self):
            return self.provider

    class _ACPProfiles:
        def __init__(self):
            self.profile = _ACPProfile()

        def get_profile(self, name):
            return self.profile if name == self.profile.name else None

        def get_active_profile(self):
            return self.profile

    class _ACPService:
        def __init__(self):
            self.options = [
                {
                    "id": "model",
                    "category": "model",
                    "options": [{"value": "new"}, {"value": "old"}],
                    "currentValue": "old",
                },
                {
                    "id": "effort",
                    "category": "effort",
                    "options": [{"value": "low"}],
                    "currentValue": "low",
                },
            ]

        def advertised_config_options(self):
            return self.options

        async def set_config_option(self, key, value, persist=False):
            for item in self.options:
                if item["id"] == key:
                    item["currentValue"] = value
            return self.options

    class _ACPBus:
        def __init__(self, service):
            self.service = service

        def get_service(self, name):
            return self.service if name == "acp_orchestrator" else None

    profiles = _ACPProfiles()
    service = _ACPService()
    view = LoadoutListAltView()
    view.set_context(manager=object(), profile_manager=profiles, event_bus=_ACPBus(service))
    choice = SimpleNamespace(
        provider_profile="harness", provider="acp", model="new", effort="stale"
    )

    applied = await view._apply_session_choice(choice)

    assert applied is None
    assert service.options[0]["currentValue"] == "old"


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(42, 12), (100, 28)])
async def test_fullscreen_picker_renders_and_navigates_at_terminal_sizes(size):
    class _Renderer:
        def __init__(self, dimensions):
            self.dimensions = dimensions
            self.rows = []

        def get_terminal_size(self):
            return self.dimensions

        def clear_screen(self):
            self.rows.clear()

        def write_at(self, _x, y, content, _style):
            self.rows.append((y, str(content)))

    view = LoadoutListAltView()
    view._renderer = _Renderer(size)
    view._view_sections = [
        (
            "Session choices — session only",
            [
                SimpleNamespace(
                    name="gpt-6-luna · max",
                    model="gpt-6-luna",
                    effort="max",
                    provider_profile="codex-cli",
                    provider="openai_responses",
                    implicit=True,
                    session_only=True,
                )
            ],
            False,
        )
    ]
    view._items = view._view_sections[0][1]
    view._unfiltered_rows = view._total_rows = 1

    assert await view.render_frame(0)
    await view.handle_input(KeyPress(name="ArrowDown", code="\x1b[B"))
    assert view._selected == 0
    assert len(view._renderer.rows) > 5
    assert all(0 <= y < size[1] for y, _row in view._renderer.rows)
