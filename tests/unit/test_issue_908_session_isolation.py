"""A session-only native choice reaches the runtime and leaves the saved profile alone (#908)."""

from types import SimpleNamespace

import pytest

from plugins.altview.loadout_altview import LoadoutListAltView


class _Profile:
    name = "shared"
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
    """One ProfileManager, shared by every session that uses it."""

    def __init__(self):
        self.profile = _Profile()
        self.active = self.profile
        self.writes = []

    def get_profile(self, name):
        return self.profile if name == self.profile.name else None

    def get_active_profile(self):
        return self.active

    def list_choices(self, _acp_options):
        return [{"profile": "shared", "provider": "openai", "model": "gpt-5.6", "effort": "high"}]

    def update_profile(self, name, *, model, effort, save_to_config):
        self.writes.append((name, save_to_config))
        self.profile.model, self.profile.effort = model, effort
        return True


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
    def __init__(self, profiles):
        self.profiles = profiles
        self.api_service = _Runtime(profiles.profile)

    async def switch_profile(self, name, *, persist, session_profile=None):
        self.profiles.active = self.profiles.profile
        return await self.api_service.reinitialize_provider(
            session_profile or self.profiles.profile
        )


class _Bus:
    def __init__(self, llm):
        self.llm = llm

    def get_service(self, name):
        return {"llm_service": self.llm}.get(name)


@pytest.mark.asyncio
async def test_session_choice_leaves_saved_profile_and_other_sessions_unchanged():
    profiles = _Profiles()
    llm = _LLM(profiles)
    view = LoadoutListAltView()
    view.set_context(manager=profiles, profile_manager=profiles, event_bus=_Bus(llm))
    choice = SimpleNamespace(
        provider_profile="shared", provider="openai", model="gpt-5.6", effort="high"
    )

    applied = await view._apply_session_choice(choice)

    assert applied is choice
    assert (profiles.profile.model, profiles.profile.effort) == ("gpt-5", "low")
    assert profiles.writes == []
    assert (llm.api_service.model, llm.api_service._profile.get_effort()) == ("gpt-5.6", "high")


class _SilentRuntime:
    """Takes the profile object it is given but keeps the model it already had."""

    def __init__(self, profile):
        self._profile = profile
        self.model = profile.get_model()

    async def reinitialize_provider(self, profile):
        self._profile = profile
        return True


class _SilentLLM:
    def __init__(self, profiles):
        self.profiles = profiles
        self.api_service = _SilentRuntime(profiles.profile)

    async def switch_profile(self, name, *, persist, session_profile=None):
        return await self.api_service.reinitialize_provider(
            session_profile or self.profiles.profile
        )


@pytest.mark.asyncio
async def test_unverified_session_choice_is_not_reported_and_restores_the_runtime():
    profiles = _Profiles()
    llm = _SilentLLM(profiles)
    view = LoadoutListAltView()
    view.set_context(manager=profiles, profile_manager=profiles, event_bus=_Bus(llm))
    choice = SimpleNamespace(
        provider_profile="shared", provider="openai", model="gpt-5.6", effort="high"
    )

    applied = await view._apply_session_choice(choice)

    assert applied is None
    assert llm.api_service._profile is profiles.profile
    assert (profiles.profile.model, profiles.profile.effort) == ("gpt-5", "low")
    assert profiles.writes == []


@pytest.mark.asyncio
async def test_picker_marks_the_session_choice_the_runtime_holds():
    profiles = _Profiles()
    llm = _LLM(profiles)
    view = LoadoutListAltView()
    view.set_context(manager=profiles, profile_manager=profiles, event_bus=_Bus(llm))
    session_row = SimpleNamespace(
        provider_profile="shared", provider="openai", model="gpt-5.6", effort="high",
        session_only=True,
    )
    saved_row = SimpleNamespace(
        provider_profile="shared", provider="openai", model="gpt-5", effort="low",
        session_only=True,
    )
    assert view._is_active(saved_row) is True
    assert view._is_active(session_row) is False

    await view._apply_session_choice(session_row)

    assert view._is_active(session_row) is True
    assert view._is_active(saved_row) is False
