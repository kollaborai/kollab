"""Regression for filesystem stalls during daemon socket startup (#2077)."""

import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from kollabor_engine import daemon_pool


@pytest.mark.asyncio
async def test_socket_path_stat_does_not_block_event_loop(monkeypatch):
    pool = daemon_pool.DaemonPool()
    loop = asyncio.get_running_loop()
    tick = threading.Event()
    observed = []
    original_exists = Path.exists

    def slow_exists(path):
        if str(path) == "/tmp/probe.sock":
            threading.Event().wait(0.08)
            observed.append(tick.is_set())
            return True
        return original_exists(path)

    monkeypatch.setattr(Path, "exists", slow_exists)
    monkeypatch.setattr(
        pool._bridge,
        "get_agent_by_identity",
        lambda *_args, **_kwargs: {"pid": 0, "socket_path": "/tmp/probe.sock"},
    )
    monkeypatch.setattr(daemon_pool, "_pid_start_time", lambda _pid: 1.0)
    loop.call_later(0.01, tick.set)
    handle = SimpleNamespace(
        launcher=SimpleNamespace(poll=lambda: None),
        identity="test-agent",
        project="/tmp",
        pid=0,
    )

    result = await pool._await_socket(handle, deadline=loop.time() + 1)

    assert result == "/tmp/probe.sock"
    assert observed == [True], "socket stat blocked event-loop callbacks"
