"""A missing built-in adapter remains actionable across the profile switch boundary."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from kollabor.llm.acp_bridge import ACPError, ACPProfile
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "adapter", "command"), [
    ("Codex", "codex-cli", "codex-acp"),
    ("Claude Code", "claude-code", "claude-agent-acp"),
])
async def test_missing_adapter_profile_switch_reaches_session_route(monkeypatch, tmp_path, name, adapter, command):
    from kollabor_engine.routes import sessions

    from kollabor.state import interface

    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(ACPProfile, "_find_program", lambda self, cache: None)
    old = SimpleNamespace(name="old", provider="acp")
    target = SimpleNamespace(name=name, provider="acp")
    active = {"profile": old}
    runner = SimpleNamespace(binding=None)
    harness = SimpleNamespace(active=True, runner=runner, close=AsyncMock(), _loadout_override=None)

    async def start(profile, **kwargs):
        if profile is target:
            ACPProfile(name=name, command=(command,)).resolve(persist_cache=False)
        harness.active = True

    harness.start = AsyncMock(side_effect=start)
    state = LocalStateService.__new__(LocalStateService)
    state._event_bus = SimpleNamespace(get_service=lambda key: harness)
    state._llm_service = None
    state._profile_activation_generation = 0
    state._profile_manager = SimpleNamespace(
        get_profile=lambda key: target if key == name else old,
        get_active_profile=lambda: active["profile"],
        set_active_profile=lambda key: active.update(profile=target if key == name else old),
    )
    handlers = {}
    register_state_handlers(SimpleNamespace(register=lambda key, fn: handlers.setdefault(key, fn)), state)

    async def call(method, params, timeout=None):
        return await handlers[method](params)

    remote = RemoteStateService.__new__(RemoteStateService)
    remote._rpc, remote._timeout = SimpleNamespace(call=call), 1
    session = SimpleNamespace(alive=True, device="", state=remote)
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"s": session})
    app = FastAPI()
    app.include_router(sessions.router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/sessions/s/profile", json={"name": name})
    message = (f"{name} needs one download before an agent can use it. Open Settings > Providers, "
               f"choose {name}, and press Check Connection, then Install.")
    assert response.status_code == 400
    assert response.json() == {"detail": message, "code": "adapter_not_found", "adapter": adapter}
    assert active["profile"] is old
    assert harness.start.await_args_list[-1].args == (old,)
    with pytest.raises(interface.AdapterNotFoundError) as caught:
        await remote.set_active_profile(name)
    assert (caught.value.adapter, caught.value.profile, str(caught.value)) == (adapter, name, message)


def test_custom_missing_command_keeps_terminal_guidance(monkeypatch, tmp_path):
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(ACPProfile, "_find_program", lambda self, cache: None)
    with pytest.raises(ACPError) as caught:
        ACPProfile(name="custom", command=("my-adapter",)).resolve(persist_cache=False)
    assert caught.value.error_class is None
    assert "my-adapter" in str(caught.value)
    assert "Install the ACP adapter" in str(caught.value)
