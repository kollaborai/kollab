"""A model and effort picked for an agent survive a restart and a sidebar Start, and a pick that cannot be
restored says so (#2312). The store is ``agent_models`` (the conftest points HOME at a temp dir);
``POST /sessions`` with ``restore_pick`` reads it."""

from types import SimpleNamespace

import pytest
from kollabor_engine import agent_models  # type: ignore[import-not-found]
from kollabor_engine.routes import sessions as sessions_route  # type: ignore[import-not-found]


class FakeState:
    def __init__(self, profiles, kept_model=None):
        self.profiles = profiles  # name -> default model
        self.kept_model = kept_model
        self.calls = []

    async def set_active_profile(self, name, model=None, effort=None):
        self.calls.append((name, model, effort))
        if name not in self.profiles:
            raise ValueError(f"Profile '{name}' not found")
        shown = self.kept_model or model or self.profiles[name]
        return SimpleNamespace(name=name, model=shown, effort=effort, provider="x")


def session(state, workspace="/w/one", identity="lapis"):
    profile = SimpleNamespace(name="openai-oauth", model="gpt-5.6-luna", effort="")
    return SimpleNamespace(
        session_id="s1", state=state, profile=profile, workspace=workspace, requested_identity=identity,
        daemon=None, _profile_revision=0,
    )


def test_pick_survives_a_new_process():
    agent_models.remember("lapis", "/w/one", "openai-oauth", "gpt-6-luna", "high")
    # a fresh read, as after an app restart: nothing but the file carries it
    picked = {"profile": "openai-oauth", "model": "gpt-6-luna", "effort": "high"}
    assert agent_models.recall("lapis", "/w/one") == picked
    assert agent_models.recall("lapis", "/w/two") is None
    assert agent_models.recall("other", "/w/one") is None


def test_explicit_pick_is_recorded_and_later_one_wins():
    s = session(FakeState({"openai-oauth": "m"}))
    s.profile.model, s.profile.effort = "gpt-6-luna", "high"
    sessions_route.remember_pick(s)
    s.profile.model, s.profile.effort = "gpt-6-sol", ""
    sessions_route.remember_pick(s)
    assert agent_models.recall("lapis", "/w/one")["model"] == "gpt-6-sol"


@pytest.mark.asyncio
async def test_start_restores_model_and_effort():
    agent_models.remember("lapis", "/w/one", "openai-oauth", "gpt-6-luna", "high")
    state = FakeState({"openai-oauth": "gpt-5.6-luna"})
    result = await sessions_route._restore_pick(session(state))
    assert state.calls == [("openai-oauth", "gpt-6-luna", "high")]
    assert result == {"profile": "openai-oauth", "model": "gpt-6-luna", "effort": "high"}


@pytest.mark.asyncio
async def test_no_record_changes_nothing():
    state = FakeState({"openai-oauth": "m"})
    assert await sessions_route._restore_pick(session(state)) is None
    assert state.calls == []


@pytest.mark.asyncio
async def test_missing_profile_is_an_explicit_failure_not_a_fallback():
    agent_models.remember("lapis", "/w/one", "gone-profile", "gpt-6-luna", "high")
    result = await sessions_route._restore_pick(session(FakeState({"openai-oauth": "m"})))
    assert result["profile"] == "gone-profile"
    assert "not found" in result["error"]


@pytest.mark.asyncio
async def test_model_the_daemon_will_not_run_is_reported():
    agent_models.remember("lapis", "/w/one", "openai-oauth", "gpt-6-luna", "high")
    result = await sessions_route._restore_pick(session(FakeState({"openai-oauth": "m"}, kept_model="gpt-5.6-luna")))
    assert "kept" in result["error"] and "gpt-5.6-luna" in result["error"]


def test_store_keeps_only_the_pick_never_endpoints_or_credentials():
    import json

    s = session(FakeState({"openai-oauth": "m"}))
    s.profile.api_key, s.profile.base_url = "sk-secret", "https://example.invalid/v1"
    sessions_route.remember_pick(s)
    text = agent_models.store_path().read_text()
    assert "sk-secret" not in text and "example.invalid" not in text
    assert set(next(iter(json.loads(text).values()))) == {"profile", "model", "effort"}


@pytest.mark.asyncio
async def test_restore_never_saves_a_global_default():
    agent_models.remember("lapis", "/w/one", "openai-oauth", "gpt-6-luna", "high")
    state = FakeState({"openai-oauth": "m"})
    await sessions_route._restore_pick(session(state))
    # only the session's own switch: no persist flags, so config.json defaults stay as they were
    assert all(len(call) == 3 for call in state.calls)


def test_damaged_store_is_not_a_missing_record():
    path = agent_models.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json")
    with pytest.raises(agent_models.StoreUnreadable):
        agent_models.recall("lapis", "/w/one")
    # a fresh install has no file at all: that is the normal first start
    path.unlink()
    assert agent_models.recall("lapis", "/w/one") is None


@pytest.mark.asyncio
async def test_start_reports_a_damaged_store_instead_of_a_silent_default():
    path = agent_models.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[]")
    state = FakeState({"openai-oauth": "m"})
    result = await sessions_route._restore_pick(session(state))
    assert "could not be read" in result["error"]
    assert state.calls == []


def test_failed_save_is_reported_and_a_damaged_store_is_left_alone():
    path = agent_models.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json")
    warning = agent_models.remember("lapis", "/w/one", "openai-oauth", "gpt-6-luna", "high")
    assert warning and "could not be saved" in warning
    assert path.read_text() == "{not json"
    path.unlink()
    assert agent_models.remember("lapis", "/w/one", "openai-oauth", "gpt-6-luna", "high") is None
