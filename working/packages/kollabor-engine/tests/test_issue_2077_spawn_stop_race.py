"""Regression for stopping a daemon while its handle is being spawned."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from kollabor_engine import daemon_pool

from kollabor_config import proc_ctl


@pytest.mark.asyncio
async def test_stop_waits_for_same_session_spawn(tmp_path):
    pool = daemon_pool.DaemonPool()
    pool._assign_identity = lambda *_args: "agent"
    waiting = asyncio.Event()
    release = asyncio.Event()
    handle = SimpleNamespace(
        connect=AsyncMock(), identity="agent", close=AsyncMock()
    )

    async def await_socket(*_args, **_kwargs):
        waiting.set()
        await release.wait()
        return "/tmp/agent.sock"

    with (
        patch.object(proc_ctl, "start_child", return_value=object()),
        patch.object(daemon_pool, "DaemonHandle", return_value=handle),
        patch.object(pool, "_await_socket", side_effect=await_socket),
    ):
        spawning = asyncio.create_task(
            pool.spawn("session", workspace=str(tmp_path))
        )
        await waiting.wait()
        stop_scheduled = asyncio.Event()
        asyncio.get_running_loop().call_soon(stop_scheduled.set)
        stopping = asyncio.create_task(pool.stop("session"))
        await stop_scheduled.wait()
        assert not stopping.done(), "stop returned during same-session spawn"
        release.set()
        await spawning
        assert await stopping is True

    assert pool.get("session") is None
    handle.close.assert_awaited_once()
