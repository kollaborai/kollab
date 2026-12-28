"""Regressions for concurrent daemon identity reservations (#2077)."""

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from kollabor_engine.daemon_pool import DaemonPool

from kollabor_config import proc_ctl


@pytest.mark.asyncio
async def test_completed_spawn_identity_is_checked_before_second_reservation(tmp_path):
    pool = DaemonPool()
    first_entered, second_entered = threading.Event(), threading.Event()
    release_first, release_second = threading.Event(), threading.Event()
    calls = 0

    pool._bridge.get_agents = lambda **_kwargs: []

    class Roster:
        def __init__(self, **_kwargs):
            pass

        def assign(self, taken, preferred=""):
            if preferred and preferred not in taken:
                return preferred
            return next(name for name in ("same-agent", "other-agent") if name not in taken)

    def assign(*args):
        nonlocal calls
        identity = DaemonPool._assign_identity(pool, *args)
        calls += 1
        (first_entered if calls == 1 else second_entered).set()
        (release_first if calls == 1 else release_second).wait()
        return identity

    async def ready(*_args, **_kwargs):
        return "/tmp/fake.sock"

    def handle(*args):
        return SimpleNamespace(identity=args[1], connect=AsyncMock(), close=AsyncMock())

    pool._assign_identity = assign
    with patch.object(proc_ctl, "start_child", return_value=object()), patch(
        "kollabor_engine.daemon_pool.DaemonHandle", side_effect=handle
    ), patch.object(pool, "_await_socket", side_effect=ready), patch(
        "plugins.hub.presence.live_agents_on_machine", return_value=[]
    ), patch("plugins.hub.coordinator.IdentityAssigner", Roster):
        first = asyncio.create_task(pool.spawn("one", workspace=str(tmp_path)))
        assert await asyncio.to_thread(first_entered.wait, 1)
        second = asyncio.create_task(pool.spawn("two", workspace=str(tmp_path)))
        assert await asyncio.to_thread(second_entered.wait, 1)
        release_first.set()
        await first
        release_second.set()
        await second

    assert pool.get("one").identity != pool.get("two").identity
