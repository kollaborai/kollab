"""A provider fixed in Settings reaches the agent that could not use it (#3353).

The web UI's chat says to fix the provider and send the message again. The
agent read its profiles when it started, so putting it back on the same
profile has to read them again.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from kollabor.state.local import LocalStateService
from kollabor_ai.profile_manager import LLMProfile


class _Profiles:
    """The agent's registry: ``saved`` is the config file, read by ``reload``."""

    def __init__(self, saved: LLMProfile, held: LLMProfile) -> None:
        self.saved = saved
        self.held = held
        self.reloads = 0

    def reload(self) -> None:
        self.reloads += 1
        self.held = self.saved

    def get_profile(self, name: str):
        return self.held if name == self.held.name else None

    def get_active_profile(self) -> LLMProfile:
        return self.held

    def set_active_profile(self, name: str, persist: bool = True) -> bool:
        return name == self.held.name

    def update_profile(self, name: str, **values) -> bool:
        return True


class _Api:
    """The request side: a provider needs a key."""

    def __init__(self, available: bool) -> None:
        self.available = available
        self.keys: list[str] = []

    def is_provider_available(self) -> bool:
        return self.available

    async def reinitialize_provider(self, profile: LLMProfile) -> bool:
        self.keys.append(profile.api_key or "")
        self.available = bool(profile.api_key)
        return self.available


def _agent(*, available: bool, provider: str = "openai"):
    saved = LLMProfile(name="work", provider=provider, model="m", api_key="saved-since")
    held = LLMProfile(name="work", provider=provider, model="m", api_key="")
    profiles = _Profiles(saved, held)
    api = _Api(available)
    llm = SimpleNamespace(api_service=api, profile_manager=profiles, event_bus=None)
    return LocalStateService(llm, profiles), profiles, api


@pytest.mark.asyncio
async def test_an_agent_without_a_provider_uses_the_key_saved_since():
    state, profiles, api = _agent(available=False)

    snapshot = await state.set_active_profile("work", model="m")

    assert snapshot.name == "work"
    assert api.keys == ["saved-since"]
    assert profiles.reloads == 1


@pytest.mark.asyncio
async def test_an_agent_that_can_answer_keeps_the_profiles_it_holds():
    # A reload drops the model and effort the running agent was given.
    state, profiles, api = _agent(available=True)
    profiles.held.api_key = "in-use"

    await state.set_active_profile("work", model="m")

    assert profiles.reloads == 0
    assert api.keys == ["in-use"]


@pytest.mark.asyncio
async def test_a_harness_agent_keeps_the_profiles_it_holds():
    # A harness answers by itself, so its missing API provider means nothing.
    state, profiles, _api = _agent(available=False, provider="acp")
    profiles.held.command = ["harness"]

    with pytest.raises(ValueError):
        await state.set_active_profile("work", model="m")

    assert profiles.reloads == 0
