"""Regression for stale daemon handles during identity reservation (#2077)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from kollabor_engine import daemon_pool

from kollabor_config import proc_ctl


@pytest.mark.asyncio
async def test_dead_handle_does_not_reserve_explicit_identity(tmp_path):
    pool = daemon_pool.DaemonPool()
    pool._daemons["dead-session"] = SimpleNamespace(
        identity="lapis", project=str(tmp_path), pid=10, alive=False
    )
    pool._assign_identity = lambda *_args: "lapis"
    handle = SimpleNamespace(identity="lapis", connect=AsyncMock())

    async def ready(*_args, **_kwargs):
        return "/tmp/lapis.sock"

    with (
        patch.object(proc_ctl, "start_child", return_value=object()),
        patch.object(daemon_pool, "DaemonHandle", return_value=handle),
        patch.object(pool, "_await_socket", side_effect=ready),
    ):
        spawned = await pool.spawn(
            "new-session", workspace=str(tmp_path), identity="lapis"
        )

    assert spawned is handle
    assert pool.get("new-session") is handle
