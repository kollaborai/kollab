"""Native Darwin acceptance coverage for terminal scan overhead and teardown."""

import asyncio
import ctypes
import importlib.util
import os
import subprocess
import sys
import threading
import time

import pytest

from kollabor.code_service import _terminal_darwin, terminal
from kollabor.code_service.settings import CodeSettings

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="requires Darwin PTY and libproc")


async def _wait_until(predicate, timeout: float, message: str) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise AssertionError(message)
        await asyncio.sleep(min(0.01, remaining))


async def _wait_for_scan(session: terminal._Session, scans: list[float], count: int, timeout: float = 5.0) -> None:
    await _wait_until(
        lambda: len(scans) >= count and session._scan_future is None,
        timeout,
        f"terminal scan {count} did not finish within {timeout:.1f}s",
    )


def test_darwin_loads_libproc_once_and_reuses_it(monkeypatch):
    real_cdll = ctypes.CDLL
    loads = []

    def counted_cdll(path, *args, **kwargs):
        loads.append(path)
        return real_cdll(path, *args, **kwargs)

    monkeypatch.setattr(ctypes, "CDLL", counted_cdll)
    spec = importlib.util.spec_from_file_location(
        "kollabor.code_service._terminal_darwin_issue_2089_probe", _terminal_darwin.__file__
    )
    assert spec is not None and spec.loader is not None
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)

    assert probe._LIBPROC is not None
    assert loads == ["/usr/lib/libproc.dylib"]
    for _ in range(3):
        assert list(probe.pty_holders("/dev/tty.issue-2089", (0, 0), 0, processes=[])) == []
    assert loads == ["/usr/lib/libproc.dylib"]


@pytest.mark.host_process_enumeration
@pytest.mark.asyncio
async def test_real_session_scans_sparsely_and_reaps_detached_pty_holder(tmp_path, monkeypatch):
    scans: list[float] = []
    original_collect = terminal._Session._collect_processes

    def collect(session, known):
        scans.append(time.monotonic())
        return original_collect(session, known)

    monkeypatch.setattr(terminal._Session, "_collect_processes", collect)
    session = None
    child = None
    slave = None
    try:
        session = terminal._spawn(
            str(tmp_path), 80, 24, CodeSettings(shell="/bin/sh", login=False, idle_reap_minutes=0)
        )
        await _wait_for_scan(session, scans, 1)

        scan_count_after_warmup = len(scans)
        worker_starts = []
        original_start = threading.Thread.start

        def count_scan_worker_starts(thread):
            if thread.name == "kollab-terminal-scan":
                worker_starts.append(thread.name)
            return original_start(thread)

        monkeypatch.setattr(threading.Thread, "start", count_scan_worker_starts)
        await asyncio.wait_for(asyncio.sleep(2.0), timeout=2.5)

        idle_scans = len(scans) - scan_count_after_warmup
        assert idle_scans <= 2, f"idle terminal ran {idle_scans} process scans in two seconds"
        assert worker_starts == [], f"terminal scans started {len(worker_starts)} new worker threads after warm-up"

        next_scan = len(scans) + 1
        await _wait_for_scan(session, scans, next_scan)
        if session._capture_task is not None:
            session._capture_task.cancel()
            try:
                await asyncio.wait_for(session._capture_task, timeout=1.0)
            except asyncio.CancelledError:
                pass
        assert session._pty_name is not None
        slave = os.open(session._pty_name, os.O_RDWR | os.O_NOCTTY)
        ready = tmp_path / "detached-pty-holder-ready"
        child_code = (
            "import signal,sys,time; "
            "signal.signal(signal.SIGHUP, signal.SIG_IGN); "
            "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "open(sys.argv[1], 'w').write('ready'); time.sleep(30)"
        )
        child = subprocess.Popen(
            [sys.executable, "-I", "-c", child_code, str(ready)],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            close_fds=True,
            start_new_session=True,
        )
        os.close(slave)
        slave = None
        await _wait_until(ready.exists, 2.0, "detached PTY holder did not become ready")

        owned_pids = {process.pid for process in session._owned_processes}
        assert child.pid not in owned_pids, "background monitor saw the holder before teardown began"
        teardown = session.destroy()
        assert teardown is not None
        await asyncio.wait_for(asyncio.shield(teardown), timeout=5.0)
        await asyncio.wait_for(asyncio.to_thread(child.wait, 2.0), timeout=3.0)
        assert child.returncode is not None
        assert child.returncode < 0, f"teardown did not signal the PTY holder: {child.returncode}"
        assert worker_starts == [], f"teardown scans started {len(worker_starts)} new worker threads after warm-up"
    finally:
        if slave is not None:
            os.close(slave)
        if session is not None:
            teardown = session.destroy()
            if teardown is not None and not teardown.done():
                try:
                    await asyncio.wait_for(asyncio.shield(teardown), timeout=5.0)
                except Exception:
                    pass
        if child is not None and child.poll() is None:
            child.kill()
            try:
                await asyncio.wait_for(asyncio.to_thread(child.wait, 2.0), timeout=3.0)
            except (asyncio.TimeoutError, subprocess.TimeoutExpired):
                pass
