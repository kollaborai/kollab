import asyncio
import threading

import pytest
from kollabor_engine import daemon_pool


@pytest.mark.asyncio
async def test_spawn_reservation_realpath_does_not_block_loop(monkeypatch, tmp_path):
    loop = asyncio.get_running_loop()
    canary = threading.Event()
    observed = []
    pool = daemon_pool.DaemonPool()
    pool._starting["other"] = ("new-agent", str(tmp_path))

    original_realpath = daemon_pool.os.path.realpath

    def slow_reserved(path, *args, **kwargs):
        if str(path) == str(tmp_path):
            threading.Event().wait(0.08)
            observed.append((canary.is_set(), threading.current_thread() is threading.main_thread()))
        return original_realpath(path, *args, **kwargs)

    monkeypatch.setattr(daemon_pool.os.path, "realpath", slow_reserved)
    monkeypatch.setattr(pool, "_assign_identity", lambda *_args, **_kwargs: "new-agent")

    async def ready(*_args, **_kwargs):
        return "/unused-socket"

    async def no_connect(*_args, **_kwargs):
        return None

    monkeypatch.setattr(pool, "_await_socket", ready)
    monkeypatch.setattr(daemon_pool.DaemonHandle, "connect", no_connect)
    monkeypatch.setattr(pool, "_reap_launcher", no_connect)
    loop.call_later(0.01, canary.set)
    with pytest.raises(ValueError):
        await pool.spawn("new-session", identity="new-agent", workspace=str(tmp_path))
    assert observed and all(
        responsive and not main_thread for responsive, main_thread in observed
    ), f"spawn blocked event-loop callbacks: {observed}"
