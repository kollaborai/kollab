"""Regression for blocking workspace validation during daemon spawn (#2077)."""

import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from kollabor_engine import daemon_pool

from kollabor_config import proc_ctl


@pytest.mark.asyncio
async def test_slow_workspace_stat_does_not_block_spawn_loop(monkeypatch, tmp_path):
    pool = daemon_pool.DaemonPool()
    pool._assign_identity = lambda *_args: "lapis"
    loop = asyncio.get_running_loop()
    tick = threading.Event()
    observed = []
    original_is_dir = Path.is_dir

    def slow_is_dir(path):
        if str(path) == str(tmp_path):
            threading.Event().wait(0.08)
            observed.append(tick.is_set())
            return True
        return original_is_dir(path)

    monkeypatch.setattr(Path, "is_dir", slow_is_dir)
    loop.call_later(0.01, tick.set)
    handle = SimpleNamespace(identity="lapis", connect=AsyncMock())

    async def ready(*_args, **_kwargs):
        return "/tmp/lapis.sock"

    with (
        patch.object(proc_ctl, "start_child", return_value=object()),
        patch.object(daemon_pool, "DaemonHandle", return_value=handle),
        patch.object(pool, "_await_socket", side_effect=ready),
    ):
        await pool.spawn("session", workspace=str(tmp_path))

    assert observed == [True], "workspace stat blocked event-loop callbacks"
