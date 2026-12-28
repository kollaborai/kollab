"""Issue #2076: daemon attach failures release their Unix socket."""

import asyncio
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from kollabor_engine.daemon_pool import DaemonHandle, DaemonPool


@pytest.mark.asyncio
async def test_failed_attach_closes_and_awaits_its_socket_writer(monkeypatch):
    from kollabor_rpc import open_unix_connection_with_large_buffer

    writers = []

    async def capture_writer(path):
        reader, writer = await open_unix_connection_with_large_buffer(path)
        writers.append(writer)
        return reader, writer

    monkeypatch.setattr("kollabor_rpc.open_unix_connection_with_large_buffer", capture_writer)
    async def daemon(reader, writer):
        await reader.readline()
        writer.write(b'{"type":"refuse","msg":"not ready"}\n')
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    socket_path = str(Path(tempfile.mkdtemp(dir="/tmp")) / "refused.sock")
    server = await asyncio.start_unix_server(daemon, socket_path)
    handle = DaemonHandle("issue-2076", "refused", launcher=None)
    try:
        with pytest.raises(RuntimeError, match="refused attach"):
            await handle.connect(socket_path)

        assert handle._writer is None
        assert len(writers) == 1
        assert writers[0].is_closing()
        await writers[0].wait_closed()
    finally:
        for writer in writers:
            writer.close()
            await writer.wait_closed()
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_immediate_attach_drops_back_off_between_sessions(monkeypatch):
    handle = DaemonHandle("issue-2076", "dropper", launcher=None)
    handle.pid = os.getpid()
    delays = []
    original_sleep = asyncio.sleep

    async def record_sleep(delay):
        delays.append(delay)
        await original_sleep(0)

    monkeypatch.setattr("kollabor_engine.daemon_pool.asyncio.sleep", record_sleep)
    attaches = 0

    async def daemon(reader, writer):
        nonlocal attaches
        await reader.readline()
        attaches += 1
        writer.write(b'{"type":"attach_ack"}\n')
        await writer.drain()
        if attaches == 3:
            handle._closed = True
        writer.close()
        await writer.wait_closed()

    socket_path = str(Path(tempfile.mkdtemp(dir="/tmp")) / "dropper.sock")
    server = await asyncio.start_unix_server(daemon, socket_path)
    try:
        await handle.connect(socket_path)
        for _ in range(100):
            if attaches == 3 and handle._read_task.done():
                break
            await original_sleep(0)

        assert attaches == 3
        assert len(delays) >= 2
        assert delays[1] > delays[0]
    finally:
        handle._closed = True
        if handle._read_task is not None and not handle._read_task.done():
            handle._read_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await handle._read_task
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_stable_connection_resets_consecutive_drop_backoff(monkeypatch):
    handle = DaemonHandle("issue-2076", "stable", launcher=None)
    handle._closed = True
    handle._connected_at = 10.0
    handle._consecutive_short_sessions = 4
    handle._reader = SimpleNamespace(readuntil=AsyncMock(return_value=b""))
    monkeypatch.setattr("kollabor_engine.daemon_pool.time.monotonic", lambda: 15.1)

    await handle._read_loop()

    assert handle._consecutive_short_sessions == 0


@pytest.mark.asyncio
async def test_stop_failure_does_not_make_closed_handle_live_again():
    pool = DaemonPool()
    handle = DaemonHandle("issue-2076", "closed", launcher=None)
    handle.pid = os.getpid()
    pool._daemons[handle.session_id] = handle

    async def close_then_fail():
        handle._closed = True
        handle._transport_closed = True
        raise PermissionError("SIGTERM denied")

    handle.close = close_then_fail
    with pytest.raises(PermissionError, match="SIGTERM denied"):
        await pool.stop(handle.session_id)

    assert await pool._live_handle(handle.session_id) is None
    assert handle.session_id not in pool._daemons


@pytest.mark.asyncio
async def test_spawn_reaps_detached_launcher_after_attach(tmp_path):
    pool = DaemonPool()
    pool._assign_identity = lambda *_args: "launcher-proof"
    process = SimpleNamespace(poll=lambda: 0, wait=Mock(return_value=0))
    with (
        patch("kollabor_config.proc_ctl.start_child", return_value=process),
        patch.object(pool, "_await_socket", AsyncMock(return_value="unused.sock")),
        patch.object(DaemonHandle, "connect", AsyncMock(return_value=None)),
    ):
        await pool.spawn("issue-2076", workspace=str(tmp_path))

    process.wait.assert_called_once()
    assert process.wait.call_args.kwargs["timeout"] > 0
