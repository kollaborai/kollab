"""Regressions for event-loop and daemon-pool stalls (#2077)."""

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from kollabor_engine import daemon_pool


@pytest.mark.asyncio
async def test_socket_presence_poll_does_not_block_event_loop(monkeypatch):
    pool = daemon_pool.DaemonPool()
    loop = asyncio.get_running_loop()
    canary = asyncio.Event()
    lookup_state = {"canary_ran": False}
    handle = type(
        "Handle",
        (),
        {
            "launcher": type("Launcher", (), {"poll": lambda self: None})(),
            "identity": "test-agent",
            "project": "/tmp",
            "pid": 0,
        },
    )()

    def slow_presence_lookup(*_args, **_kwargs):
        loop.call_soon_threadsafe(canary.set)
        threading.Event().wait(0.08)
        lookup_state["canary_ran"] = canary.is_set()
        return None

    monkeypatch.setattr(pool._bridge, "get_agent_by_identity", slow_presence_lookup)
    monkeypatch.setattr(daemon_pool, "SPAWN_TIMEOUT_SECONDS", 0.01)

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(pool._await_socket(handle), timeout=0.5)

    assert lookup_state["canary_ran"], "presence lookup held up event-loop callbacks"


def test_identity_reservation_includes_sessions_starting_in_same_folder(tmp_path):
    pool = daemon_pool.DaemonPool()
    pool._bridge.get_agents = lambda **_kwargs: []
    pool._starting["starting-session"] = ("lapis", str(tmp_path))

    with pytest.raises(ValueError, match="lapis.*already in use"):
        pool._assign_identity("lapis", str(tmp_path))


@pytest.mark.asyncio
async def test_adopt_in_another_folder_progresses_during_spawn_socket_wait(tmp_path):
    from kollabor_config import proc_ctl

    pool = daemon_pool.DaemonPool()
    pool._assign_identity = lambda *_args: "starting-agent"
    waiting = asyncio.Event()
    release = asyncio.Event()
    spawn_handle = SimpleNamespace(
        connect=AsyncMock(), identity="starting-agent", close=AsyncMock()
    )
    adopted_handle = SimpleNamespace(connect=AsyncMock())

    async def await_socket(*_args, **_kwargs):
        waiting.set()
        await release.wait()
        return "/tmp/starting.sock"

    with (
        patch.object(proc_ctl, "start_child", return_value=object()),
        patch.object(
            daemon_pool, "DaemonHandle", side_effect=[spawn_handle, adopted_handle]
        ),
        patch.object(pool, "_await_socket", side_effect=await_socket),
    ):
        spawning = asyncio.create_task(
            pool.spawn("starting", workspace=str(tmp_path))
        )
        await waiting.wait()
        try:
            result, reused = await asyncio.wait_for(
                pool.adopt("other", {"socket_path": "/tmp/other.sock"}),
                timeout=0.2,
            )
            assert result is adopted_handle
            assert reused is False
        finally:
            release.set()
        await spawning


@pytest.mark.asyncio
async def test_socket_wait_uses_the_spawn_deadline(monkeypatch):
    pool = daemon_pool.DaemonPool()
    pool._bridge.get_agent_by_identity = lambda **_kwargs: pytest.fail(
        "expired spawn deadline still polled presence"
    )
    handle = SimpleNamespace(
        launcher=SimpleNamespace(poll=lambda: None),
        identity="test-agent",
        project="/tmp",
        pid=0,
    )

    with pytest.raises(TimeoutError):
        await pool._await_socket(handle, deadline=0.0)


@pytest.mark.asyncio
async def test_stop_all_stops_daemons_concurrently():
    pool = daemon_pool.DaemonPool()
    pool._daemons.update({"first": object(), "second": object()})
    both_started = asyncio.Event()
    release = asyncio.Event()
    started = set()

    async def stop(session_id):
        started.add(session_id)
        if len(started) == 2:
            both_started.set()
        await release.wait()

    pool.stop = stop
    stopping = asyncio.create_task(pool.stop_all())
    try:
        await asyncio.wait_for(both_started.wait(), timeout=0.2)
    finally:
        release.set()
    await stopping
    assert started == {"first", "second"}
