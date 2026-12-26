"""A provider fixed in Settings reaches the agent that could not use it (#3353).

The web UI's chat says to fix the provider and send the message again. The
agent read its profiles when it started, so putting it back on the same
profile has to read that one again, and nothing else it runs on may change.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from types import SimpleNamespace

import pytest

from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor.state.interface import ProfileActivationError
from kollabor.state.local import LocalStateService
from kollabor_ai.profile_manager import ProfileManager
from kollabor_config.provisioned_state import default_provisioned_state_path
from kollabor_events.dict_utils import safe_get


class _Api:
    """The request side: a provider needs a key and a model."""

    def __init__(self, available: bool) -> None:
        self.available = available
        self.refused_without_provider = False
        self.started: list[str] = []
        self.keys: list[str] = []
        self.shown = ""

    def is_provider_available(self) -> bool:
        return self.available

    async def reinitialize_provider(self, profile) -> bool:
        self.update_from_profile(profile)
        self.started.append(profile.name)
        self.keys.append(profile.api_key or "")
        self.available = bool(profile.api_key and profile.get_model())
        self.refused_without_provider = self.refused_without_provider and not self.available
        return self.available

    def update_from_profile(self, profile) -> None:
        self.shown = profile.name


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
        ({"model": PICKED, "effort": "high"}, (PICKED, "high")),  # named with that model, so not what is saved
        ({"effort": ""}, (SONNET, "low")),  # a level goes with the model it was chosen for
        ({"effort": "max"}, (SONNET, "low")),
        ({"model": OPUS, "effort": "max"}, (SONNET, "low")),  # a launch names the model that is saved, too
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
@pytest.mark.parametrize(("saved_since", "runs"), [(OPUS, (OPUS, "max")), (SONNET, (SONNET, "low"))])
@pytest.mark.parametrize("named", [{}, {"model": OPUS}])
async def test_a_level_alone_stays_as_long_as_its_model_does(agent, named, saved_since, runs):
    _save(agent.home, model=OPUS, effort="high", work="", other="")
    agent.profiles.reload()
    agent.profiles.set_active_profile("work", persist=False)
    agent.profiles.update_profile("work", effort="max", save_to_config=False, **named)
    _save(agent.home, model=saved_since, effort="low", work="key", other="")

    await agent.state.set_active_profile("work")

    active = agent.profiles.get_active_profile()
    assert (active.model, active.effort) == runs


@pytest.mark.asyncio
async def test_a_level_does_not_go_with_a_model_that_was_chosen_after_it(agent):
    """The later model takes no level: named together they are refused, and the chosen model would be lost as well."""
    _save(agent.home, provider="openai", model="gpt-5.4", effort="high", work="", other="")
    agent.profiles.reload()
    agent.profiles.set_active_profile("work", persist=False)
    agent.profiles.update_profile("work", effort="none", save_to_config=False)
    agent.profiles.update_profile("work", model="gpt-4.1", save_to_config=False)
    _save(agent.home, provider="openai", model="gpt-5.4", effort="high", work="key", other="")

    await agent.state.set_active_profile("work")

    assert _runs_on(agent) == ("work", "gpt-4.1")


@pytest.mark.asyncio
@pytest.mark.parametrize("named", [{}, {"model": "gpt-5.5"}])
async def test_a_level_chosen_again_for_the_new_model_counts(agent, named):
    """It reads like the one that the model before left behind, but this one was chosen for the new model."""
    _save(agent.home, provider="openai", model="gpt-5.4", effort="high", work="", other="")
    agent.profiles.reload()
    agent.profiles.set_active_profile("work", persist=False)
    for pick in ({"effort": "none"}, {"model": "gpt-5.5"}, {"effort": "none", **named}):
        agent.profiles.update_profile("work", save_to_config=False, **pick)
    _save(agent.home, provider="openai", model="gpt-5.4", effort="high", work="key", other="")

    await agent.state.set_active_profile("work")

    active = agent.profiles.get_active_profile()
    assert (active.model, active.effort) == ("gpt-5.5", "none")


@pytest.mark.asyncio
@pytest.mark.parametrize("asked", [
    {"effort": "high"}, {"effort": "wild"},
    {"model": OPUS}, {"model": OPUS, "effort": "high"}, {"model": OPUS, "effort": ""},
])
@pytest.mark.parametrize("chosen", [
    {}, {"model": PICKED}, {"effort": "max"}, {"model": PICKED, "effort": "max"}, {"model": PICKED, "effort": ""},
    {"max_tokens": 1234},
])
async def test_a_pick_goes_on_top_of_what_the_session_chose_as_on_a_provider_that_works(agent, chosen, asked):
    ran = []
    for key in ("key", ""):
        _save(agent.home, model=SONNET, effort="low", work=key, other="")
        agent.profiles.reload()
        agent.profiles.set_active_profile("work", persist=False)
        agent.api.available = bool(key)
        if chosen:
            agent.profiles.update_profile("work", save_to_config=False, **chosen)
        _save(agent.home, model=SONNET, effort="low", work="key", other="")

        await agent.state.set_active_profile("work", **asked)

        active = agent.profiles.get_active_profile()
        ran.append((active.model, active.effort, active.max_tokens, active.session_choice))
    assert ran[0] == ran[1]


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
async def test_a_token_limit_stays_with_a_model_that_the_environment_names(agent, monkeypatch):
    monkeypatch.setenv("KOLLAB_MODEL", PICKED)
    _save(agent.home, model=OPUS, work="", other="")
    agent.profiles.reload()
    agent.profiles.set_active_profile("work", persist=False)
    agent.profiles.update_profile("work", max_tokens=1234, save_to_config=False)
    _save(agent.home, model=SONNET, max_tokens=5000, work="key", other="")

    await agent.state.set_active_profile("work")

    active = agent.profiles.get_active_profile()
    assert (active.model, active.get_model(), active.max_tokens) == (SONNET, PICKED, 1234)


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
@pytest.mark.parametrize(
    "refused", [{"temperature": 3.0}, {"top_p": 1.5}, {"max_tokens": -1}, {"temperature": 3.0, "top_p": -1}]
)
async def test_only_the_setting_that_no_provider_takes_gives_way(agent, refused):
    # Nothing checked it while the agent had no provider.
    agent.profiles.update_profile("work", model=PICKED, supports_tools=False, save_to_config=False, **refused)
    _save(agent.home, model=PICKED, work="key", other="", temperature=0.5)

    await agent.state.set_active_profile("work")

    active = agent.profiles.get_active_profile()
    assert (active.temperature, active.top_p, active.max_tokens) == (0.5, None, 4096)
    assert (active.model, active.supports_tools) == (PICKED, False)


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
@pytest.mark.parametrize("wrong", [{"effort": {"bad": 1}}, {"provider_profile": ["work"]}, {"temperature": "warm"}])
async def test_a_default_profile_with_a_value_of_a_wrong_kind_gives_way(agent, wrong):
    _save(agent.home, work="", other="key")
    _save_default(agent.home, **{"provider_profile": "work", "model": SONNET, **wrong})
    agent.profiles.config = _Config(agent.home)

    await _send(agent)
    with contextlib.suppress(Exception):  # the message goes out all the same
        await _send(agent)

    assert _runs_on(agent)[0] == "other"


@pytest.mark.asyncio
@pytest.mark.parametrize("level", ["none", "minimal"])
async def test_a_level_that_its_provider_never_sends_is_left_out_as_when_a_new_agent_starts(agent, level):
    # loadout_sendable_effort: the Default Profile counts all the same.
    _save(agent.home, effort="high", work="", other="key", third="key")
    _save_default(agent.home, "third", SONNET, effort=level)
    agent.profiles.config = _Config(agent.home)

    await _send(agent)
    await _send(agent)

    assert _runs_on(agent) == ("third", SONNET)
    assert agent.profiles.get_active_profile().effort == "high"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("default", "runs_on"),
    [
        ("broken", ("broken", SONNET)),  # the Profile names a model that is right
        ("other", ("other", SONNET)),
        (None, ("other", "saved")),  # only a model's name, for which every provider is asked
    ],
)
async def test_a_broken_provider_keeps_the_agent_from_no_other_one(agent, default, runs_on):
    _save(agent.home, work="", other="key")
    path = agent.home / ".kollab" / "config.json"
    saved = json.loads(path.read_text())
    saved["kollabor"]["llm"]["profiles"]["broken"] = {"provider": "anthropic", "api_key": "key", "model": {"bad": 1}}
    saved["kollabor"]["llm"]["jobs"] = {"default": {"use": SONNET}}
    path.write_text(json.dumps(saved))
    if default:
        _save_default(agent.home, default, SONNET)
    agent.profiles.config = _Config(agent.home)

    await _send(agent)
    with contextlib.suppress(Exception):  # the message goes out all the same
        await _send(agent)

    assert _runs_on(agent) == runs_on


@pytest.mark.asyncio
@pytest.mark.parametrize(("keys", "runs_on"), [({"other": "key"}, "other"), ({"work": "key"}, "work")])
async def test_a_provider_that_came_with_a_network_is_not_taken_for_a_deleted_one(agent, keys, runs_on):
    # Those are saved in a file of their own. While that one cannot be read, nobody knows which provider is meant.
    _save(agent.home, **keys)
    own_file = default_provisioned_state_path()
    own_file.parent.mkdir(mode=0o700, exist_ok=True)
    own_file.write_text("{")
    own_file.chmod(0o600)

    await _send(agent)
    await _send(agent)
    assert not agent.api.available
    assert _runs_on(agent) == ("work", "picked")

    own_file.unlink()
    await _send(agent)
    assert agent.api.available
    assert _runs_on(agent)[0] == runs_on


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["work", "other"])
async def test_a_saved_value_of_a_wrong_kind_leaves_the_agent_on_what_it_ran(agent, name):
    path = agent.home / ".kollab" / "config.json"
    saved = json.loads(path.read_text())
    saved["kollabor"]["llm"]["profiles"][name]["context_window"] = {"bad": 1}  # somebody's edit of the file
    path.write_text(json.dumps(saved))
    agent.profiles.update_profile(name, temperature=0.1, save_to_config=False)

    with pytest.raises(ProfileActivationError):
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

    async def start(self, profile, **options) -> None:
        self.locked, self.options = self.transition_owned_by_current_task, options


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


# An agent does all of this by itself before a message that waits, so that no page has to.


class _Config:
    """The agent's config service: a copy of the file, read again about once a second."""

    def __init__(self, home) -> None:
        self.path = home / ".kollab" / "config.json"
        self.reload()

    def reload(self) -> bool:
        self.copy = json.loads(self.path.read_text())
        return True

    def get(self, key, default=None):
        return safe_get(self.copy, key, default)


async def _send(agent) -> None:
    """A message from the queue: the agent looks for a provider, and without one the chat says so."""
    await agent.state.use_ready_provider()
    if not agent.api.available:
        agent.api.refused_without_provider = True


def _save_default(home, provider_profile, model, **settings):
    """The Default Profile, as Add Provider makes one for the first provider."""
    path = home / ".kollab" / "config.json"
    saved = json.loads(path.read_text())
    llm = saved["kollabor"]["llm"]
    llm["loadouts"] = {"First": {"provider_profile": provider_profile, "model": model, **settings}}
    llm["jobs"] = {"default": {"use": "First"}}
    path.write_text(json.dumps(saved))


@pytest.mark.asyncio
async def test_a_waiting_message_finds_the_fixed_provider(agent):
    _save(agent.home, work="saved-since", other="")

    await _send(agent)

    assert agent.api.available
    assert agent.api.keys == ["saved-since"]
    assert _runs_on(agent) == ("work", "picked")


@pytest.mark.asyncio
async def test_an_agent_that_can_answer_is_left_alone(agent):
    agent.api.available = True
    _save(agent.home, work="saved-since", other="saved-since")

    await _send(agent)

    assert agent.api.keys == []


@pytest.mark.asyncio
async def test_another_provider_is_taken_only_after_the_chat_said_that_none_is_ready(agent):
    # The person picked `work`. Nothing moves them to another one before they were told that it cannot answer.
    _save(agent.home, work="", other="", added="key")
    agent.profiles.config = _Config(agent.home)
    _save_default(agent.home, "added", SONNET, temperature=0.1)

    await _send(agent)
    assert not agent.api.available
    assert _runs_on(agent) == ("work", "picked")

    await _send(agent)
    assert agent.api.available
    assert _runs_on(agent) == ("added", SONNET)
    assert agent.profiles.get_active_profile().temperature == 0.1
    assert agent.profiles.active_loadout_name == "First"
    assert json.loads(agent.profiles.config.path.read_text())["kollabor"]["llm"]["active_profile"] == "other"


@pytest.mark.asyncio
async def test_a_sign_in_that_still_fails_changes_nothing_the_session_runs_on(agent):
    name = "openai-oauth"  # its sign-in is renewed by another process, so a switch to it reads the profiles again
    _save(agent.home, work="", other="", **{name: ""})
    agent.profiles.hold_profile(agent.profiles.as_saved().get_profile(name))
    agent.profiles.set_active_profile(name, persist=False)
    agent.profiles.update_profile(name, model=PICKED, save_to_config=False)

    await _send(agent)

    assert _runs_on(agent) == (name, PICKED)
    assert agent.profiles.get_profile("work").model == "picked"


@pytest.mark.asyncio
async def test_a_model_that_was_saved_is_no_longer_only_the_sessions(agent):
    _save(agent.home, work="key", other="")
    await agent.state.set_active_profile("work", persist=True)  # what `--save` does with the model of the session
    assert _runs_on(agent) == ("work", "picked")

    _save(agent.home, model=SONNET, work="key", other="")  # changed in Settings since
    agent.api.available = False
    await _send(agent)

    assert _runs_on(agent) == ("work", SONNET)


@pytest.mark.asyncio
async def test_the_default_profile_brings_the_model_that_its_provider_lacks(agent):
    _save(agent.home, model="", work="", other="")
    agent.profiles.hold_profile(agent.profiles.as_saved().get_profile("work"))  # nobody picked a model for it either
    agent.profiles.config = _Config(agent.home)
    await _send(agent)

    _save(agent.home, model="", work="key", other="")
    _save_default(agent.home, "work", SONNET)
    await _send(agent)

    assert agent.api.available
    assert _runs_on(agent) == ("work", SONNET)


@pytest.mark.asyncio
async def test_a_message_that_was_removed_while_the_agent_looked_does_not_count(agent):
    _save(agent.home, work="", other="key")

    await agent.state.use_ready_provider()  # it never went out, so the chat has said nothing yet
    await _send(agent)
    assert _runs_on(agent) == ("work", "picked")

    await _send(agent)
    assert _runs_on(agent)[0] == "other"


@pytest.mark.asyncio
async def test_without_a_default_profile_the_saved_provider_is_taken(agent):
    _save(agent.home, model=SONNET, work="", other="key")

    await _send(agent)
    await _send(agent)

    assert _runs_on(agent) == ("other", SONNET)


@pytest.mark.asyncio
async def test_a_default_profile_that_cannot_be_applied_gives_way_to_the_saved_provider(agent):
    # As at the start of a new agent: this model takes no level.
    _save(agent.home, provider="openai", model="gpt-5.4", work="", other="key", added="key")
    agent.profiles.config = _Config(agent.home)
    _save_default(agent.home, "added", "gpt-4.1", effort="high")

    await _send(agent)
    await _send(agent)

    assert _runs_on(agent) == ("other", "gpt-5.4")
    assert agent.profiles.active_loadout_name != "First"


@pytest.mark.asyncio
async def test_settings_that_cannot_be_read_move_the_agent_nowhere(agent):
    config = agent.profiles.config = _Config(agent.home)
    _save(agent.home, work="", other="key")
    read_again, config.reload = config.reload, lambda: False  # what the config service answers then

    for _message in range(2):
        await _send(agent)
        assert _runs_on(agent) == ("work", "picked")

    config.reload = read_again
    await _send(agent)
    assert _runs_on(agent)[0] == "other"


@pytest.mark.asyncio
async def test_the_chat_says_it_again_when_no_provider_is_ready_yet(agent):
    agent.profiles.config = _Config(agent.home)
    _save_default(agent.home, "other", SONNET)

    for _message in range(3):
        await _send(agent)

        assert not agent.api.available
        assert _runs_on(agent) == ("work", "picked")


@pytest.mark.asyncio
async def test_each_time_a_provider_is_lost_the_chat_says_so_first(agent):
    _save(agent.home, work="", other="key")
    await _send(agent)
    await _send(agent)
    assert _runs_on(agent)[0] == "other"
    await _send(agent)  # a message in between that was answered

    _save(agent.home, work="key", other="")
    path = agent.home / ".kollab" / "config.json"
    path.write_text(path.read_text().replace('"active_profile": "other"', '"active_profile": "work"'))
    agent.profiles.update_profile("other", api_key="", save_to_config=False)
    agent.api.available = False
    await _send(agent)
    assert _runs_on(agent)[0] == "other"
    await _send(agent)
    assert _runs_on(agent)[0] == "work"


@pytest.mark.asyncio
@pytest.mark.parametrize("pick", [None, "work", "other"])
@pytest.mark.parametrize("since", [{}, {"provider": "openai"}])
async def test_an_old_provider_that_ran_nothing_is_not_started_by_a_try_that_fails(agent, pick, since):
    # The person took its key away or changed it to another provider since. The agent still holds what it was.
    agent.profiles.update_profile("work", api_key="held", save_to_config=False)
    _save(agent.home, work="", other="", **since)

    for _ in range(3):
        if pick is None:
            await _send(agent)
        else:
            with pytest.raises(ProfileActivationError):
                await agent.state.set_active_profile(pick)

    assert "held" not in agent.api.keys
    assert not agent.api.available
    assert _runs_on(agent) == ("work", "picked")
    assert agent.api.shown == "work"


@pytest.mark.asyncio
@pytest.mark.parametrize(("other", "runs_on"), [("key", "other"), ("", "work")])
async def test_a_provider_that_was_deleted_is_not_started_again(agent, other, runs_on):
    # A new agent would not have it. The key that this one still holds does not change that.
    agent.profiles.update_profile("work", api_key="held", save_to_config=False)
    _save(agent.home, other=other)

    await _send(agent)
    assert not agent.api.available

    await _send(agent)
    assert "work" not in agent.api.started
    assert agent.api.available == bool(other)
    assert _runs_on(agent)[0] == agent.api.shown == runs_on


@pytest.mark.asyncio
async def test_a_pick_that_fails_does_not_start_a_deleted_provider_either(agent):
    agent.profiles.update_profile("work", api_key="held", save_to_config=False)
    _save(agent.home, other="")

    with pytest.raises(ProfileActivationError):
        await agent.state.set_active_profile("other")

    assert agent.api.started == ["other"]
    assert _runs_on(agent) == ("work", "picked")
    assert agent.api.shown == "work"


@pytest.mark.asyncio
async def test_a_deleted_provider_that_still_worked_comes_back_when_a_pick_fails(agent):
    agent.api.available = True
    agent.profiles.update_profile("work", api_key="in-use", save_to_config=False)
    _save(agent.home, other="")

    with pytest.raises(ProfileActivationError):
        await agent.state.set_active_profile("other")

    assert agent.api.available
    assert _runs_on(agent) == ("work", "picked")


@pytest.mark.asyncio
async def test_what_the_session_chose_stays_its_own_when_the_same_was_saved_since(agent):
    agent.profiles.update_profile("work", temperature=0.1, save_to_config=False)  # beside the model it picked
    _save(agent.home, model="picked", temperature=0.1, work="key", other="")
    await _send(agent)
    assert _runs_on(agent) == ("work", "picked")

    _save(agent.home, model="saved-later", temperature=0.9, work="key", other="")
    agent.api.available = False
    await _send(agent)

    assert _runs_on(agent) == ("work", "picked")
    assert agent.profiles.get_active_profile().temperature == 0.1


def _add_harness(agent, settings, runs=("fast", "high")):
    """A harness added since, whose Default Profile asks for the model `fast`; it answers what it then runs."""
    path = agent.home / ".kollab" / "config.json"
    saved = json.loads(path.read_text())
    saved["kollabor"]["llm"]["profiles"]["added"] = {"provider": "acp", "command": ["harness"]}
    path.write_text(json.dumps(saved))
    agent.profiles.config = _Config(agent.home)
    _save_default(agent.home, "added", "fast", **settings)
    harness = _Harness(None)
    options = [{"id": "model", "currentValue": runs[0]}, {"id": "effort", "currentValue": runs[1]}]
    harness.advertised_config_options = lambda: options
    agent.state._event_bus = SimpleNamespace(get_service={"acp_orchestrator": harness}.get)
    return harness


@pytest.mark.asyncio
async def test_a_harness_that_was_added_starts_with_the_model_of_its_profile(agent):
    harness = _add_harness(agent, {"effort": "high"})

    await _send(agent)
    await _send(agent)

    assert agent.profiles.get_active_profile().name == "added"
    assert harness.options == {"loadout": ("fast", "high")}
    assert harness.locked


@pytest.mark.asyncio
@pytest.mark.parametrize("setting", [{"temperature": 0.5}, {"max_tokens": 100}])
async def test_a_default_profile_with_a_setting_no_harness_takes_gives_way_to_the_saved_provider(agent, setting):
    _save(agent.home, model=SONNET, work="", other="key")
    harness = _add_harness(agent, setting)

    await _send(agent)
    await _send(agent)

    assert _runs_on(agent) == ("other", SONNET)
    assert not hasattr(harness, "options")  # it was not even started


@pytest.mark.asyncio
@pytest.mark.parametrize("runs", [("slow", "high"), ("fast", "low")])
async def test_a_default_profile_that_its_harness_refuses_gives_way_to_the_saved_provider(agent, runs):
    _save(agent.home, model=SONNET, work="", other="key")
    _add_harness(agent, {"effort": "high"}, runs)

    await _send(agent)
    assert _runs_on(agent) == ("work", "picked")
    await _send(agent)

    assert _runs_on(agent) == ("other", SONNET)
    assert agent.api.available
    assert agent.profiles.active_loadout_name != "First"


class _Lock(asyncio.Lock):
    """Tells when somebody has to wait for it."""

    def __init__(self) -> None:
        super().__init__()
        self.wanted = asyncio.Event()

    async def acquire(self) -> bool:
        if self.locked():
            self.wanted.set()
        return await super().acquire()


@pytest.mark.asyncio
async def test_a_provider_picked_while_the_message_waited_stays(agent):
    """The pick and the message want the same lock; whoever comes second finds a provider that can answer."""
    lock = _Lock()
    agent.state._llm_service.provider_transition = lambda: lock
    _save(agent.home, work="key", other="key")

    async with lock:
        message = asyncio.create_task(_send(agent))
        wanted = asyncio.create_task(lock.wanted.wait())
        await asyncio.wait({message, wanted}, return_when=asyncio.FIRST_COMPLETED)
        assert wanted.done() and not message.done()
        await agent.state._set_active_profile_serialized("other")
    await message

    assert _runs_on(agent)[0] == "other"
    assert agent.api.keys == ["key"]  # only the pick started a provider
