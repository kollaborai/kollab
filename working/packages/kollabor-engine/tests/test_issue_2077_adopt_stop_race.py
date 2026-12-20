"""Regression for stopping a daemon while its handle is being adopted."""

import asyncio
from typing import Any

import pytest
from kollabor_engine import daemon_pool


@pytest.mark.asyncio
async def test_stop_waits_for_same_session_adoption(monkeypatch):
    pool = daemon_pool.DaemonPool()
    connecting = asyncio.Event()
    release = asyncio.Event()
    closed = asyncio.Event()

    class Handle:
        def __init__(self, *_args: Any):
            pass

        async def connect(self, _path: str) -> None:
            connecting.set()
            await release.wait()

        async def close(self, **_kwargs: Any) -> None:
            closed.set()

    monkeypatch.setattr(daemon_pool, "DaemonHandle", Handle)
    adopting = asyncio.create_task(pool.adopt("session", {"socket_path": "/tmp/s.sock"}))
    await connecting.wait()

    stop_scheduled = asyncio.Event()
    asyncio.get_running_loop().call_soon(stop_scheduled.set)
    stopping = asyncio.create_task(pool.stop("session"))
    try:
        await stop_scheduled.wait()
        assert not stopping.done(), "stop returned before the same-session adoption completed"
    finally:
        release.set()

    await adopting
    assert await stopping is True
    assert closed.is_set()
    assert "session" not in pool._daemons
