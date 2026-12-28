import asyncio
import threading
from types import SimpleNamespace

import pytest

from kollabor.code_service import _terminal_darwin, terminal


@pytest.mark.asyncio
async def test_idle_monitor_scans_at_most_twice_in_two_seconds(monkeypatch):
    elapsed = 0.0
    calls = []
    session = SimpleNamespace(closed=False)

    async def capture(timeout):
        calls.append(elapsed)

    async def sleep(delay):
        nonlocal elapsed
        elapsed += delay
        if elapsed >= 2:
            session.closed = True

    session._capture_async = capture
    monkeypatch.setattr(terminal.asyncio, "sleep", sleep)
    await terminal._Session._monitor_processes(session)
    assert len(calls) <= 2


@pytest.mark.asyncio
async def test_scan_reuses_worker_after_warmup(monkeypatch):
    session = object.__new__(terminal._Session)
    session._loop = asyncio.get_running_loop()
    session._scan_future = None
    session._owned_processes = set()
    session._inspection_warnings = set()
    session._pty_name = None
    session._collect_processes = lambda known: known
    await session._capture_async(1)
    starts = []
    original = threading.Thread.start

    def start(thread):
        starts.append(thread)
        return original(thread)

    monkeypatch.setattr(threading.Thread, "start", start)
    for _ in range(3):
        await session._capture_async(1)
    assert starts == []


def test_owned_processes_skip_darwin_fd_inspection(monkeypatch):
    process = SimpleNamespace(pid=123)
    calls = []
    lib = SimpleNamespace(proc_pidinfo=lambda *args: calls.append(args))
    monkeypatch.setattr(_terminal_darwin, "_LIBPROC", lib, raising=False)
    assert list(_terminal_darwin.pty_holders("/dev/ttyX", (1, 2), 0, [process], {123})) == []
    assert calls == []
