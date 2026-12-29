from __future__ import annotations

import gc
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from kollabor.application import TerminalLLMChat
from kollabor.state.goal_store import GoalStore


def _leave_socket_for_collection():
    leaked, peer = socket.socketpair()
    peer.close()
    cycle = [leaked]
    cycle.append(cycle)


def test_1_unopted_test_leaves_socket_for_collection():
    gc.disable()
    _leave_socket_for_collection()


@pytest.mark.usefixtures("no_unclosed_resources")
def test_2_opted_in_test_is_not_blamed_for_prior_socket():
    gc.enable()


def test_close_waits_for_store_lock(tmp_path):
    store = GoalStore(tmp_path / "goals.db")
    inner_lock = threading.RLock()
    acquire_attempted = threading.Event()

    class ObservedLock:
        def __enter__(self):
            acquire_attempted.set()
            inner_lock.acquire()
            return self

        def __exit__(self, *_args):
            inner_lock.release()

    store._lock = ObservedLock()
    inner_lock.acquire()
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            close = pool.submit(store.close)
            assert acquire_attempted.wait(timeout=1)
            assert not close.done()
            inner_lock.release()
            close.result(timeout=1)
    finally:
        if inner_lock._is_owned():
            inner_lock.release()


@pytest.mark.asyncio
async def test_cleanup_logs_goal_store_close_failure_and_continues(caplog, monkeypatch):
    app = TerminalLLMChat.__new__(TerminalLLMChat)
    app.event_bus = SimpleNamespace(get_service=lambda _name: None)
    app._background_tasks = []
    app.shutdown = AsyncMock(return_value=True)
    app._goal_service = SimpleNamespace(
        store=SimpleNamespace(close=Mock(side_effect=OSError("close failed")))
    )
    monkeypatch.setitem(
        __import__("sys").modules,
        "kollabor.code_service",
        SimpleNamespace(shutdown=AsyncMock()),
    )

    with caplog.at_level("WARNING"):
        result = await app._cleanup_impl()

    assert result is True
    assert "goal store close failed" in caplog.text.lower()
