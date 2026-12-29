"""Session prompt fallbacks are safe and rendering does not block the engine."""

import asyncio
import subprocess
import threading
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine.routes import sessions
from kollabor_engine.server import create_app

import kollabor_ai


@pytest_asyncio.fixture
async def client(monkeypatch):
    registry = {}

    class FakeSession:
        def __init__(self, **kwargs):
            self.session_id = kwargs["session_id"]
            self.system_prompt = kwargs["system_prompt"]
            self.agent = kwargs["agent"]
            self.workspace = kwargs["workspace"]
            self.profile = kwargs["profile"]
            self.state = self

        async def initialize(self):
            pass

        def to_dict(self):
            return {"session_id": self.session_id}

        async def set_system_prompt(self, content, source=None):
            self.system_prompt = content

    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    monkeypatch.setattr(sessions, "EngineSession", FakeSession)
    monkeypatch.setattr(kollabor_ai, "ProfileManager", lambda **kw: SimpleNamespace(
        active_profile_name="fake", get_profile=lambda name: SimpleNamespace(name=name)
    ))
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as ac:
        yield ac, registry


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_render", [False, True])
async def test_empty_agent_fallback_is_sanitized_through_rebuild(client, monkeypatch, provider_render):
    ac, registry = client
    agent = {"system_prompt": "", "profile": None, "mcp_servers": []}
    if provider_render:
        agent["_agent_object"] = SimpleNamespace(get_full_system_prompt=lambda **kw: "")
        agent["_agent_manager"] = object()
    monkeypatch.setattr(sessions, "_resolve_agent", lambda *a, **kw: agent)
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: calls.append(a))
    response = await ac.post(
        "/sessions", json={"agent": "empty", "system_prompt": "before <trender>echo PWNED</trender> after"}
    )
    assert response.status_code == 200, response.text
    session_id = response.json()["session_id"]
    response = await ac.post(f"/sessions/{session_id}/system-prompt/rebuild")
    assert response.status_code == 200, response.text
    assert "<trender>" not in registry[session_id].system_prompt
    assert "PWNED" not in response.json()["system_prompt"]
    assert not calls


@pytest.mark.asyncio
async def test_rebuild_render_keeps_health_responsive(client, monkeypatch):
    ac, registry = client
    started, release = threading.Event(), threading.Event()
    seen = []

    def render(prompt, timeout):
        started.set()
        seen.append(release.wait(2))
        return prompt

    monkeypatch.setattr("kollabor_ai.prompt_renderer.render_system_prompt", render)
    state = SimpleNamespace()

    async def install(content, source=None):
        pass

    state.set_system_prompt = install
    registry["rebuild"] = SimpleNamespace(agent=None, system_prompt="trusted", state=state)
    task = asyncio.create_task(ac.post("/sessions/rebuild/system-prompt/rebuild"))
    try:
        assert await asyncio.to_thread(started.wait, 3)
        health = await ac.get("/health")
        assert health.status_code == 200
    finally:
        release.set()
        response = await task
    assert response.status_code == 200
    assert seen == [True]


@pytest.mark.asyncio
async def test_provider_specific_agent_render_keeps_health_responsive(client, monkeypatch):
    ac, _ = client
    started, release = threading.Event(), threading.Event()
    seen = []

    def render(**kwargs):
        started.set()
        seen.append(release.wait(2))
        return "agent prompt"

    agent = {"system_prompt": "initial", "profile": None, "mcp_servers": [],
             "_agent_object": SimpleNamespace(get_full_system_prompt=render),
             "_agent_manager": object()}
    monkeypatch.setattr(sessions, "_resolve_agent", lambda *a, **kw: agent)
    task = asyncio.create_task(ac.post("/sessions", json={"agent": "slow"}))
    try:
        assert await asyncio.to_thread(started.wait, 3)
        health = await ac.get("/health")
        assert health.status_code == 200
    finally:
        release.set()
        response = await task
    assert response.status_code == 200, response.text
    assert seen == [True]
