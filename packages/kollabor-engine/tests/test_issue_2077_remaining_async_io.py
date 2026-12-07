"""Regressions for remaining synchronous I/O in async engine paths (#2077)."""

import asyncio
import threading
from types import SimpleNamespace

import pytest
from kollabor_engine import daemon_pool, hub_bridge
from kollabor_engine.routes import agents
from kollabor_engine.session import EngineSession


@pytest.mark.asyncio
async def test_network_daemon_discovery_does_not_block_event_loop(monkeypatch):
    loop = asyncio.get_running_loop()
    canary = threading.Event()
    observed = []

    def slow_discovery(*_args, **_kwargs):
        threading.Event().wait(0.08)
        observed.append(canary.is_set())
        return []

    monkeypatch.setattr(hub_bridge.HubBridge, "discover_sessions", slow_discovery)
    loop.call_later(0.01, canary.set)
    async for _row in hub_bridge.network_daemons():
        pytest.fail("unexpected daemon")

    assert observed == [True], "network discovery blocked event-loop callbacks"


@pytest.mark.asyncio
async def test_agent_pool_folder_validation_does_not_block_event_loop(
    monkeypatch, tmp_path
):
    loop = asyncio.get_running_loop()
    canary = threading.Event()
    observed = []

    def slow_lookup(*_args, **_kwargs):
        threading.Event().wait(0.08)
        observed.append((threading.current_thread() is threading.main_thread(), canary.is_set()))
        return [{"project": str(tmp_path)}]

    monkeypatch.setattr(hub_bridge.HubBridge, "get_agents", slow_lookup)
    monkeypatch.setattr(agents, "pool_identities", lambda _folder: [])
    loop.call_later(0.01, canary.set)
    await agents.list_agent_pool(workspace=str(tmp_path))

    assert len(observed) >= 2, "expected validation and route presence lookups"
    assert all(not main_thread and responsive for main_thread, responsive in observed), (
        "folder validation blocked event-loop callbacks"
    )


@pytest.mark.asyncio
async def test_outdated_agent_wait_does_not_block_event_loop(monkeypatch):
    loop = asyncio.get_running_loop()
    canary = threading.Event()
    observed = []

    def slow_liveness(*_args):
        threading.Event().wait(0.08)
        observed.append(canary.is_set())
        return True

    monkeypatch.setattr(daemon_pool, "_pid_matches_start_time", slow_liveness)
    handle = daemon_pool.DaemonHandle("session", "agent", None)
    handle.pid = 123
    handle.process_started_at = 1.0
    session = object.__new__(EngineSession)
    session._turn_in_progress = False

    async def status(*_args, **_kwargs):
        return {"state": "idle"}

    loop.call_later(0.01, canary.set)
    assert await session._wait_for_outdated_agent_idle(
        handle, SimpleNamespace(request_status=status)
    ) is False
    assert observed and all(observed), "process liveness blocked event-loop callbacks"


@pytest.mark.asyncio
async def test_workspace_browse_folder_validation_does_not_block_event_loop(
    monkeypatch, tmp_path
):
    from kollabor_engine.routes import workspaces

    loop = asyncio.get_running_loop()
    canary = threading.Event()
    observed = []

    def slow_lookup(*_args, **_kwargs):
        threading.Event().wait(0.08)
        observed.append((threading.current_thread() is threading.main_thread(), canary.is_set()))
        return [{"project": str(tmp_path)}]

    monkeypatch.setattr(hub_bridge.HubBridge, "get_agents", slow_lookup)
    loop.call_later(0.01, canary.set)
    result = await workspaces.browse(path=str(tmp_path))

    assert result["path"] == str(tmp_path)
    assert observed and all(not main_thread and responsive for main_thread, responsive in observed), (
        "workspace browse blocked event-loop callbacks"
    )
