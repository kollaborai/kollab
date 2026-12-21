"""#2296: an engine on another computer asks the agent's daemon for its own model picker rows."""

import asyncio
from types import SimpleNamespace

import kollabor_ai.loadout_manager as loadout_manager_module
from kollabor.llm import acp_discovery
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService


class _Rpc:
    """The socket between the engine and the daemon, without the socket."""

    def __init__(self, handlers):
        self.handlers = handlers

    async def call(self, method, params, timeout=None):
        result = self.handlers[method](params)
        return await result if asyncio.iscoroutine(result) else result


class _Manager:
    """The daemon's LoadoutManager over its own profiles."""

    def __init__(self, profile_manager, **_):
        self.profile_manager = profile_manager

    def provider_profiles(self):
        return [SimpleNamespace(name="far", provider="openai"), SimpleNamespace(name="harness", provider="acp")]

    async def refresh_catalogs(self):
        return {"far": 2}

    def list_choices(self, acp_options):
        rows = [{"profile": "far", "provider": "openai", "model": m, "effort": ""} for m in self.profile_manager.models]
        for name, options in acp_options.items():
            rows += [{"profile": name, "provider": "acp", "model": m, "effort": ""} for m in options["models"]]
        return rows


def test_the_engine_gets_the_daemons_own_rows(monkeypatch):
    warmed = []
    outcome = SimpleNamespace(options={"models": ["h1"]}, status="partial", more=True, message="still starting")
    monkeypatch.setattr(loadout_manager_module, "LoadoutManager", _Manager)
    monkeypatch.setattr(acp_discovery, "warm_in_background", lambda profiles, **kw: warmed.append(kw))
    monkeypatch.setattr(acp_discovery, "known_outcomes", lambda profiles, **kw: {"harness": outcome})
    service = LocalStateService(None, SimpleNamespace(models=["far-a", "far-b"]))
    handlers = {}
    server = SimpleNamespace(register=lambda name, handler: handlers.__setitem__(name, handler))
    register_state_handlers(server, service)

    answer = asyncio.run(RemoteStateService(_Rpc(handlers)).list_model_choices(refresh=True))

    assert [row["model"] for row in answer["choices"]] == ["far-a", "far-b", "h1"]
    assert answer["discovery"] == {"harness": {"status": "partial", "more": True, "message": "still starting"}}
    assert warmed == [{"force": True}]  # Retry probes the harness again on that computer
