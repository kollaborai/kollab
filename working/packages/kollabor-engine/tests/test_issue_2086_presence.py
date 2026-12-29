"""Presence I/O, roster writes, and duplicate adoption stay safe (#2086)."""

import asyncio
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from kollabor_engine import server
from kollabor_engine.hub_bridge import HubBridge
from kollabor_engine.routes import sessions as sessions_route
from kollabor_engine.session import EngineSession


@pytest.fixture
def registry():
    sessions = server.get_session_registry()
    before = dict(sessions)
    sessions.clear()
    yield sessions
    sessions.clear()
    sessions.update(before)


@pytest.mark.asyncio
async def test_list_sessions_reuses_presence_discovery_off_the_event_loop(
    monkeypatch, registry
):
    calls = []
    presence_calls = []
    main_thread = threading.current_thread()

    def discover(self, use_cache=False):
        calls.append(threading.current_thread())
        return []

    monkeypatch.setattr(HubBridge, "discover_sessions", discover)
    monkeypatch.setattr(
        "plugins.hub.presence.live_agents_on_machine",
        lambda: presence_calls.append(threading.current_thread()) or [],
    )
    result = await sessions_route.list_sessions()

    assert result["sessions"] == []
    assert len(calls) == 1
    assert calls[0] is not main_thread
    assert len(presence_calls) == 1
    assert presence_calls[0] is not main_thread


@pytest.mark.asyncio
async def test_open_named_session_discovers_off_the_event_loop(monkeypatch):
    calls = []
    main_thread = threading.current_thread()

    def discover(self, use_cache=False):
        calls.append(threading.current_thread())
        return []

    monkeypatch.setattr(HubBridge, "discover_sessions", discover)
    result = await server.open_named_session(
        SimpleNamespace(path_params={"session_id": "unknown-session"})
    )

    assert result is None
    assert len(calls) == 1
    assert calls[0] is not main_thread


@pytest.mark.asyncio
async def test_concurrent_named_opens_share_one_discovery_and_adoption(
    monkeypatch, registry
):
    session_id = "issue-2086-concurrent-open"
    release_discovery = asyncio.Event()
    discovery_calls = []
    adopted_sessions = []
    shutdown_calls = []

    def discover(self, use_cache=False):
        discovery_calls.append(threading.current_thread())
        return [{"session_id": session_id}]

    async def controlled_to_thread(function, *args, **kwargs):
        if len(discovery_calls) == 0:
            asyncio.get_running_loop().call_soon(release_discovery.set)
            await release_discovery.wait()
        return function(*args, **kwargs)

    async def adopt(*_args, **_kwargs):
        async def shutdown(*, stop_daemon=True):
            shutdown_calls.append(stop_daemon)

        session = SimpleNamespace(session_id=session_id, shutdown=shutdown)
        adopted_sessions.append(session)
        return session

    monkeypatch.setattr(HubBridge, "discover_sessions", discover)
    monkeypatch.setattr(server.asyncio, "to_thread", controlled_to_thread)
    monkeypatch.setattr(EngineSession, "adopt", staticmethod(adopt))

    requests = [
        SimpleNamespace(path_params={"session_id": session_id}) for _ in range(2)
    ]
    results = await asyncio.gather(
        *(server.open_named_session(request) for request in requests)
    )

    assert results[0] is results[1]
    assert len(adopted_sessions) == 1
    assert len(discovery_calls) == 1
    assert shutdown_calls == []


def test_network_roster_write_uses_atomic_replacement(monkeypatch, tmp_path):
    path = tmp_path / "engine-network.json"
    monkeypatch.setattr(sessions_route, "_network_cache_path", lambda: path)
    direct_writes = []
    original_write_text = Path.write_text

    def observe_write_text(target, *args, **kwargs):
        if target == path:
            direct_writes.append(target)
        return original_write_text(target, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", observe_write_text)
    sessions_route._network_view(
        {
            "device": "box",
            "remote": [],
            "networks": [
                {
                    "network": "mesh",
                    "device": "box",
                    "trust": "open",
                    "folder": str(tmp_path),
                    "remote": [
                        {"handle": "agent@box", "name": "agent", "device": "box"}
                    ],
                }
            ],
        },
        now=1000,
    )

    assert direct_writes == []
    assert json.loads(path.read_text())["networks"]["mesh"]["agents"]


@pytest.mark.asyncio
async def test_adopt_shuts_down_duplicate_when_create_session_wins(monkeypatch):
    session_id = "issue-2086-race"
    registry = server.get_session_registry()
    prior = registry.pop(session_id, None)
    started = asyncio.Event()
    release = asyncio.Event()
    shutdown_calls = []
    loser = SimpleNamespace(session_id=session_id)
    winner = SimpleNamespace(session_id=session_id)

    async def adopt(*_args, **_kwargs):
        started.set()
        await release.wait()
        return loser

    async def shutdown(*, stop_daemon=True):
        shutdown_calls.append(stop_daemon)

    loser.shutdown = shutdown
    monkeypatch.setattr(EngineSession, "adopt", staticmethod(adopt))
    try:
        opening = asyncio.create_task(server._adopt({"session_id": session_id}))
        await started.wait()
        registry[session_id] = winner
        release.set()

        result = await opening

        assert result is winner
        assert shutdown_calls == [False]
    finally:
        registry.pop(session_id, None)
        if prior is not None:
            registry[session_id] = prior


@pytest.mark.asyncio
async def test_cancelled_open_waiter_consumes_later_adopt_failure(monkeypatch):
    session_id = "issue-2086-failing-adopt"
    started = asyncio.Event()
    release = asyncio.Event()
    monkeypatch.setattr(
        HubBridge,
        "discover_sessions",
        lambda self, use_cache=False: [{"session_id": session_id}],
    )

    async def fail_adopt(*_args, **_kwargs):
        started.set()
        await release.wait()
        raise RuntimeError("adopt failed")

    async def cancelled_shield(_opening):
        raise asyncio.CancelledError

    monkeypatch.setattr(EngineSession, "adopt", staticmethod(fail_adopt))
    monkeypatch.setattr(server.asyncio, "shield", cancelled_shield)
    waiter = asyncio.create_task(
        server.open_named_session(SimpleNamespace(path_params={"session_id": session_id}))
    )
    opening = None
    try:
        await started.wait()
        opening = server._adopting[session_id]
        finished = asyncio.Event()
        opening.add_done_callback(lambda _task: finished.set())
        with pytest.raises(asyncio.CancelledError):
            await waiter
        release.set()
        await finished.wait()

        assert opening.done()
        assert opening._log_traceback is False
    finally:
        release.set()
        server._adopting.pop(session_id, None)
        if opening is not None and not opening.done():
            opening.cancel()
            await asyncio.gather(opening, return_exceptions=True)
