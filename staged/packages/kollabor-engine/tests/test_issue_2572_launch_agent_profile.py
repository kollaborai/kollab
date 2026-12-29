"""Launching one agent by Profile name resolves its provider and overrides."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import sessions


def _request():
    from starlette.requests import Request

    return Request({"type": "http", "method": "POST", "path": "/sessions", "headers": [], "query_string": b""})


@pytest.fixture
def launch_services(monkeypatch):
    from kollabor_engine import server

    import kollabor_ai
    from kollabor_ai import loadout_manager

    calls = []
    registry = {}

    class ProfileManager:
        active_profile_name = "provider-default"

        def __init__(self, local_folder=None):
            pass

        def get_profile(self, name):
            if name in {"provider-default", "provider"}:
                return SimpleNamespace(name=name, provider="openai", model="base-model")
            return None

    class LoadoutManager:
        def __init__(self, profile_manager, config=None):
            pass

        def get(self, name):
            if name == "Luna Max":
                return SimpleNamespace(name=name, provider_profile="provider", model="gpt-test", effort="high")
            return None

    class State:
        async def set_active_profile(self, name, *, model=None, effort=None):
            calls.append((name, model, effort))
            return SimpleNamespace(name=name, model=model, effort=effort, provider="openai")

    class Session:
        def __init__(self, **kwargs):
            self.session_id = kwargs["session_id"]
            self.profile = kwargs["profile"]
            self.state = State()
            registry[self.session_id] = self

        async def initialize(self):
            pass

        def to_dict(self):
            return {"session_id": self.session_id, "profile": self.profile.name}

    monkeypatch.setattr(kollabor_ai, "ProfileManager", ProfileManager)
    monkeypatch.setattr(loadout_manager, "LoadoutManager", LoadoutManager)
    from kollabor_engine.routes import loadouts as loadout_routes
    monkeypatch.setattr(loadout_routes, "_get_config", lambda: object())
    monkeypatch.setattr(sessions, "EngineSession", Session)
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    monkeypatch.setattr(server, "get_session_registry", lambda: registry)
    return calls, registry


@pytest.mark.asyncio
async def test_post_sessions_profile_name_applies_provider_model_and_effort(launch_services):
    calls, _registry = launch_services

    result = await sessions.create_session(sessions.CreateSessionRequest(profile="Luna Max"), _request())

    assert result["profile"] == "provider"
    assert calls == [("provider", "gpt-test", "high")]


@pytest.mark.asyncio
async def test_post_sessions_still_accepts_provider_connection_name(launch_services):
    calls, _registry = launch_services

    result = await sessions.create_session(sessions.CreateSessionRequest(profile="provider"), _request())

    assert result["profile"] == "provider"
    assert calls == []


@pytest.mark.asyncio
async def test_post_sessions_unknown_profile_stays_not_found(launch_services):
    with pytest.raises(HTTPException) as raised:
        await sessions.create_session(sessions.CreateSessionRequest(profile="missing"), _request())

    assert raised.value.status_code == 404
    assert raised.value.detail == "Profile 'missing' not found"


class _JobsConfig:
    def __init__(self, default_use):
        self.default_use = default_use

    def get(self, key, default=None):
        if key == "kollabor.llm.jobs":
            return {"default": {"use": self.default_use, "fallback": ""}}
        return default


@pytest.mark.asyncio
async def test_post_sessions_without_profile_starts_on_the_default_job_profile(launch_services, monkeypatch):
    """The Launch sheet's Default sends no profile; the Profile marked Default must apply."""
    calls, _registry = launch_services
    from kollabor_engine.routes import loadouts as loadout_routes

    monkeypatch.setattr(loadout_routes, "_get_config", lambda: _JobsConfig("Luna Max"))

    result = await sessions.create_session(sessions.CreateSessionRequest(), _request())

    assert result["profile"] == "provider"
    assert calls == [("provider", "gpt-test", "high")]


@pytest.mark.asyncio
async def test_profile_default_marker_still_uses_agent_declared_profile(launch_services, monkeypatch):
    calls, _registry = launch_services
    from kollabor_engine.routes import loadouts as loadout_routes

    monkeypatch.setattr(
        sessions,
        "_resolve_agent",
        lambda *_: {"profile": "provider", "system_prompt": ""},
    )
    monkeypatch.setattr(loadout_routes, "_get_config", lambda: _JobsConfig("Luna Max"))

    result = await sessions.create_session(
        sessions.CreateSessionRequest(agent="coder", profile="default"), _request()
    )

    assert result["profile"] == "provider"
    assert calls == []


@pytest.mark.asyncio
async def test_default_selection_flag_overrides_agent_declared_profile(launch_services, monkeypatch):
    calls, _registry = launch_services
    from kollabor_engine.routes import loadouts as loadout_routes

    monkeypatch.setattr(
        sessions,
        "_resolve_agent",
        lambda *_: {"profile": "provider", "system_prompt": ""},
    )
    monkeypatch.setattr(loadout_routes, "_get_config", lambda: _JobsConfig("Luna Max"))

    result = await sessions.create_session(
        sessions.CreateSessionRequest(agent="coder", use_default_profile=True), _request()
    )

    assert result["profile"] == "provider"
    assert calls == [("provider", "gpt-test", "high")]


@pytest.mark.asyncio
async def test_a_chosen_profile_named_default_beats_the_agent_declared_profile(launch_services, monkeypatch):
    """The launch sheet sends use_default_profile=False for a saved Profile it picked by name."""
    _calls, _registry = launch_services
    from kollabor_engine.routes import loadouts as loadout_routes

    import kollabor_ai

    manager = kollabor_ai.ProfileManager
    known = manager.get_profile
    monkeypatch.setattr(
        manager,
        "get_profile",
        lambda self, name: (
            SimpleNamespace(name=name, provider="openai", model="auto-model")
            if name == "default"
            else known(self, name)
        ),
    )
    monkeypatch.setattr(
        sessions,
        "_resolve_agent",
        lambda *_: {"profile": "provider", "system_prompt": ""},
    )
    monkeypatch.setattr(loadout_routes, "_get_config", lambda: _JobsConfig("Luna Max"))

    result = await sessions.create_session(
        sessions.CreateSessionRequest(agent="coder", profile="default", use_default_profile=False),
        _request(),
    )

    assert result["profile"] == "default"


@pytest.mark.asyncio
async def test_post_sessions_without_profile_or_default_job_uses_the_active_connection(launch_services, monkeypatch):
    calls, _registry = launch_services
    from kollabor_engine.routes import loadouts as loadout_routes

    monkeypatch.setattr(loadout_routes, "_get_config", lambda: _JobsConfig(""))

    result = await sessions.create_session(sessions.CreateSessionRequest(), _request())

    assert result["profile"] == "provider-default"
    assert calls == []
