"""A provider fixed in Settings reaches the agent that could not use it (#3353).

The web UI's chat says to fix the provider and send the message again. The
agent read its profiles when it started, so putting it back on the same
profile has to read that one again, and nothing else it runs on may change.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor.state.interface import ProfileActivationError
from kollabor.state.local import LocalStateService
from kollabor_ai.profile_manager import ProfileManager


class _Api:
    """The request side: a provider needs a key."""

    def __init__(self, available: bool) -> None:
        self.available = available
        self.keys: list[str] = []

    def is_provider_available(self) -> bool:
        return self.available

    async def reinitialize_provider(self, profile) -> bool:
        self.keys.append(profile.api_key or "")
        self.available = bool(profile.api_key)
        return self.available


OPUS, SONNET, PICKED = "claude-opus-5-5", "claude-sonnet-5", "claude-opus-4-8"


def _save(home, provider="anthropic", model="saved", effort="", temperature=0.7, max_tokens=4096, **keys):
    """The config file: one provider for each name, with its key, and `other` as the saved choice."""
    settings = {
        "provider": provider, "model": model, "effort": effort, "temperature": temperature, "max_tokens": max_tokens,
    }
    profiles = {name: {**settings, "api_key": key} for name, key in keys.items()}
    llm = {"profiles": profiles, "active_profile": "other"}
    path = home / ".kollab" / "config.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"kollabor": {"llm": llm}}))


@pytest.fixture
def agent(tmp_path, monkeypatch):
    """An agent that runs on `work` with a model of its own, started before anything was fixed."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _save(tmp_path, work="", other="")
    profiles = ProfileManager()
    profiles.set_active_profile("work", persist=False)
    profiles.update_profile("work", model="picked", save_to_config=False)
    api = _Api(available=False)
    llm = SimpleNamespace(api_service=api, profile_manager=profiles, event_bus=None)
    return SimpleNamespace(state=LocalStateService(llm, profiles), profiles=profiles, api=api, home=tmp_path)


def _runs_on(agent):
    active = agent.profiles.get_active_profile()
    return active.name, active.model


@pytest.mark.asyncio
async def test_an_agent_without_a_provider_uses_the_key_saved_since(agent):
    _save(agent.home, work="saved-since", other="")

    snapshot = await agent.state.set_active_profile("work", model="picked")

    assert snapshot.name == "work"
    assert agent.api.keys == ["saved-since"]
    assert _runs_on(agent) == ("work", "picked")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("chosen", "runs"),
    [
        ({}, (SONNET, "low")),
        ({"model": OPUS, "effort": "high"}, (SONNET, "low")),  # a launch that names what is saved
        ({"model": PICKED}, (PICKED, "low")),
        ({"model": PICKED, "effort": ""}, (PICKED, "")),
        ({"model": PICKED, "effort": "max"}, (PICKED, "max")),
        ({"effort": ""}, (SONNET, "")),
    ],
)
async def test_the_model_saved_since_counts_unless_the_session_has_its_own(agent, chosen, runs):
    _save(agent.home, model=OPUS, effort="high", work="", other="")
    agent.profiles.reload()
    agent.profiles.set_active_profile("work", persist=False)
    if chosen:
        agent.profiles.update_profile("work", save_to_config=False, **chosen)
    _save(agent.home, model=SONNET, effort="low", work="key", other="")

    await agent.state.set_active_profile("work", effort="")

    active = agent.profiles.get_active_profile()
    assert (active.model, active.effort) == runs


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("chosen", "runs"),
    [
        ({}, (0.5, 5000, True)),
        ({"temperature": 0.1, "max_tokens": 1234}, (0.1, 1234, True)),  # a Profile the agent was started with
        ({"supports_tools": False}, (0.5, 5000, False)),
    ],
)
async def test_the_other_settings_of_the_session_stay_as_well(agent, chosen, runs):
    if chosen:
        agent.profiles.update_profile("work", save_to_config=False, **chosen)
    _save(agent.home, work="key", other="", temperature=0.5, max_tokens=5000)

    await agent.state.set_active_profile("work")

    active = agent.profiles.get_active_profile()
    assert active.api_key == "key"
    assert (active.temperature, active.max_tokens, active.supports_tools) == runs


@pytest.mark.asyncio
@pytest.mark.parametrize(("chosen", "runs"), [({}, (SONNET, 5000)), ({"model": PICKED}, (PICKED, 60000))])
async def test_a_token_limit_goes_with_the_model_it_was_chosen_for(agent, chosen, runs):
    """Another model may refuse a limit that high, and then the chat still does not answer."""
    _save(agent.home, model=OPUS, work="", other="")
    agent.profiles.reload()
    agent.profiles.set_active_profile("work", persist=False)
    agent.profiles.update_profile("work", max_tokens=60000, save_to_config=False, **chosen)
    _save(agent.home, model=SONNET, max_tokens=5000, work="key", other="")

    await agent.state.set_active_profile("work")

    active = agent.profiles.get_active_profile()
    assert (active.model, active.max_tokens) == runs


@pytest.mark.asyncio
async def test_what_the_session_chose_gives_way_when_the_fixed_provider_does_not_take_it(agent):
    _save(agent.home, provider="openai", model="gpt-5.4", work="", other="")
    agent.profiles.reload()
    agent.profiles.set_active_profile("work", persist=False)
    agent.profiles.update_profile("work", model="gpt-5.5", effort="none", temperature=0.1, save_to_config=False)
    _save(agent.home, model=OPUS, work="key", other="")  # a provider without that level

    await agent.state.set_active_profile("work")

    active = agent.profiles.get_active_profile()
    assert (active.provider, active.model, active.effort) == ("anthropic", OPUS, "")
    assert active.temperature == 0.1  # which every provider takes


@pytest.mark.asyncio
async def test_a_choice_that_was_saved_is_the_sessions_own_no_more(agent):
    agent.profiles.update_profile("work", model="picked-and-saved", save_to_config=True)
    _save(agent.home, model="saved-since", work="key", other="")

    await agent.state.set_active_profile("work")

    assert _runs_on(agent) == ("work", "saved-since")


@pytest.mark.asyncio
async def test_a_reload_that_was_asked_for_takes_everything_as_it_is_saved(agent):
    _save(agent.home, model="saved-since", work="key", other="")

    await agent.state.set_active_profile("work", reload_profile=True)

    assert _runs_on(agent) == ("work", "saved-since")


@pytest.mark.asyncio
async def test_an_agent_that_can_answer_keeps_the_profiles_it_holds(agent):
    # Reading them again drops the model and effort the running agent was given.
    agent.api.available = True
    agent.profiles.update_profile("work", api_key="in-use", save_to_config=False)
    _save(agent.home, work="saved-since", other="")

    await agent.state.set_active_profile("work")

    assert agent.api.keys == ["in-use"]
    assert _runs_on(agent) == ("work", "picked")


@pytest.mark.asyncio
async def test_a_harness_agent_keeps_the_profiles_it_holds(agent):
    # A harness answers by itself, so its missing API provider means nothing.
    agent.profiles.update_profile("work", api_key="held", save_to_config=False)
    agent.profiles.get_active_profile().provider = "acp"
    _save(agent.home, work="saved-since", other="")

    with pytest.raises(ValueError):
        await agent.state.set_active_profile("work", model="m")

    assert agent.profiles.get_profile("work").api_key == "held"


@pytest.mark.asyncio
async def test_a_harness_named_by_the_environment_keeps_the_profiles_it_holds(agent, monkeypatch):
    agent.profiles.update_profile("other", api_key="held", save_to_config=False)
    monkeypatch.setenv("KOLLAB_WORK_PROVIDER", "acp")
    _save(agent.home, work="", other="saved-since")

    await agent.state.set_active_profile("other")

    assert agent.api.keys == ["held"]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["work", "other"])
async def test_a_refused_switch_leaves_the_agent_on_what_it_ran(agent, name):
    _save(agent.home, work="saved-since", other="saved-since")

    with pytest.raises(ValueError):  # a level this provider does not have
        await agent.state.set_active_profile(name, effort="none")

    assert agent.api.keys == []
    assert _runs_on(agent) == ("work", "picked")


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["work", "other"])
async def test_a_switch_that_fails_leaves_the_agent_on_what_it_ran(agent, name):
    with pytest.raises(ProfileActivationError):  # still no key
        await agent.state.set_active_profile(name)

    assert _runs_on(agent) == ("work", "picked")


@pytest.mark.asyncio
async def test_a_provider_saved_as_a_harness_since_does_not_replace_a_refused_one(agent):
    path = agent.home / ".kollab" / "config.json"
    saved = json.loads(path.read_text())
    saved["kollabor"]["llm"]["profiles"]["work"] = {"provider": "acp", "command": ["harness"]}
    path.write_text(json.dumps(saved))

    with pytest.raises(ValueError):  # a harness owns its model
        await agent.state.set_active_profile("work", model="picked")

    assert _runs_on(agent) == ("work", "picked")
    assert agent.profiles.get_active_profile().provider == "anthropic"


class _Harness(ACPOrchestrator):
    """The real lock around a harness, without a process."""

    async def close(self) -> None:
        pass

    async def start(self, profile, **_options) -> None:
        self.locked = self.transition_owned_by_current_task


@pytest.mark.asyncio
async def test_a_provider_saved_as_a_harness_since_starts_under_its_lock(agent):
    # Nothing else may close or change the harness until this switch is through.
    path = agent.home / ".kollab" / "config.json"
    saved = json.loads(path.read_text())
    saved["kollabor"]["llm"]["profiles"]["work"] = {"provider": "acp", "command": ["harness"]}
    path.write_text(json.dumps(saved))
    harness = _Harness(None)
    agent.state._event_bus = SimpleNamespace(get_service={"acp_orchestrator": harness}.get)

    await agent.state.set_active_profile("work")

    assert agent.profiles.get_active_profile().provider == "acp"
    assert harness.locked
