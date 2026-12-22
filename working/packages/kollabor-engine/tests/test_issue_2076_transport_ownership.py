"""Issue #2076: socket ownership covers every attach and teardown exit."""

import asyncio
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from kollabor_engine.daemon_pool import DaemonHandle, DaemonPool


def _writer():
    return SimpleNamespace(
        write=Mock(), drain=AsyncMock(), close=Mock(), wait_closed=AsyncMock()
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("constructor", ["rpc", "state"])
async def test_setup_failure_releases_unpublished_socket(monkeypatch, constructor):
    writer = _writer()
    reader = SimpleNamespace(readline=AsyncMock(return_value=b'{"type":"attach_ack"}\n'))
    monkeypatch.setattr(
        "kollabor_rpc.open_unix_connection_with_large_buffer",
        AsyncMock(return_value=(reader, writer)),
    )
    target = "kollabor_rpc.RpcClient" if constructor == "rpc" else "kollabor.state.RemoteStateService"
    monkeypatch.setattr(target, Mock(side_effect=RuntimeError("setup failed")))
    handle = DaemonHandle("issue-2076", "setup", None)

    with pytest.raises(RuntimeError, match="setup failed"):
        await handle.connect("unused.sock")

    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()
    assert handle._writer is None
    assert handle._read_task is None


@pytest.mark.asyncio
async def test_close_during_attach_cannot_publish_a_new_transport(monkeypatch):
    writer = _writer()
    entered = asyncio.Event()
    release = asyncio.Event()

    async def handshake():
        entered.set()
        await release.wait()
        return b'{"type":"attach_ack"}\n'

    reader = SimpleNamespace(readline=handshake, readuntil=AsyncMock(return_value=b""))
    monkeypatch.setattr(
        "kollabor_rpc.open_unix_connection_with_large_buffer",
        AsyncMock(return_value=(reader, writer)),
    )
    handle = DaemonHandle("issue-2076", "closing", None)
    attach = asyncio.create_task(handle.connect("unused.sock"))
    try:
        await entered.wait()
        unpublished = handle._writer is None
        await handle.close(stop_process=False)
        release.set()
        with pytest.raises(RuntimeError, match="closed"):
            await attach
        assert unpublished
        assert handle._writer is None
        assert handle._read_task is None
        writer.close.assert_called_once()
        writer.wait_closed.assert_awaited_once()
    finally:
        release.set()
        await asyncio.gather(attach, return_exceptions=True)
        if handle._read_task is not None:
            await asyncio.gather(handle._read_task, return_exceptions=True)


@pytest.mark.asyncio
async def test_overlapping_attach_cannot_replace_an_attempts_socket(monkeypatch):
    entered = asyncio.Event()
    release = asyncio.Event()
    writer = _writer()

    async def handshake():
        entered.set()
        await release.wait()
        return b'{"type":"attach_ack"}\n'

    reader = SimpleNamespace(readline=handshake, readuntil=AsyncMock(return_value=b""))
    opener = AsyncMock(side_effect=[(reader, writer), AssertionError("second socket opened")])
    monkeypatch.setattr("kollabor_rpc.open_unix_connection_with_large_buffer", opener)
    handle = DaemonHandle("issue-2076", "overlap", None)
    attach = asyncio.create_task(handle.connect("unused.sock"))
    try:
        await entered.wait()
        with pytest.raises(RuntimeError, match="attach"):
            await handle.connect("unused.sock")
        assert opener.await_count == 1
    finally:
        release.set()
        await asyncio.gather(attach, return_exceptions=True)
        if handle._read_task is not None:
            await asyncio.gather(handle._read_task, return_exceptions=True)


@pytest.mark.asyncio
async def test_closed_handle_never_opens_another_socket(monkeypatch):
    opener = AsyncMock(side_effect=AssertionError("must not open a socket"))
    monkeypatch.setattr("kollabor_rpc.open_unix_connection_with_large_buffer", opener)
    handle = DaemonHandle("issue-2076", "closed", None)
    await handle.close(stop_process=False)

    with pytest.raises(RuntimeError, match="closed"):
        await handle.connect("unused.sock")

    opener.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [RuntimeError("detach failed"), asyncio.CancelledError()])
async def test_detach_failure_still_releases_transport(failure):
    handle = DaemonHandle("issue-2076", "detach", None)
    writer = _writer()
    writer.drain.side_effect = failure
    handle._writer = writer
    handle.rpc = Mock()

    with pytest.raises(type(failure)):
        await handle.close(stop_process=False)

    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()
    assert handle._closed
    assert handle._transport_closed
    handle.rpc.close.assert_called_once()


@pytest.mark.asyncio
async def test_close_sends_detach_before_the_reader_releases_its_socket():
    handle = DaemonHandle("issue-2076", "handover", None)
    writer = _writer()
    handle._writer = writer
    handle.rpc = Mock()
    entered = asyncio.Event()

    async def read_line(_separator):
        entered.set()
        await asyncio.Event().wait()

    handle._reader = SimpleNamespace(readuntil=read_line)
    handle._read_task = asyncio.create_task(handle._read_loop())
    await entered.wait()

    await handle.close(stop_process=False)

    writer.write.assert_called_once_with(b'{"type": "detach"}\n')
    writer.drain.assert_awaited_once()
    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()
    assert handle._read_task.done()


@pytest.mark.asyncio
@pytest.mark.parametrize("cancelled", [False, True])
async def test_terminal_reader_exit_releases_socket_and_rpc(cancelled):
    handle = DaemonHandle("issue-2076", "reader", None)
    writer = _writer()
    handle._writer = writer
    handle.rpc = Mock()
    handle._reader = SimpleNamespace(
        readuntil=AsyncMock(side_effect=asyncio.CancelledError() if cancelled else None, return_value=b"")
    )
    if cancelled:
        with pytest.raises(asyncio.CancelledError):
            await handle._read_loop()
    else:
        await handle._read_loop()

    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()
    handle.rpc.close.assert_called_once()
    assert handle._closed
    assert handle._transport_closed


@pytest.mark.asyncio
@pytest.mark.parametrize("short_sessions", [0, 2048])
async def test_reconnect_arithmetic_stays_bounded_forever(monkeypatch, short_sessions):
    handle = DaemonHandle("issue-2076", "backoff", None)
    handle._consecutive_short_sessions = short_sessions
    monkeypatch.setattr(DaemonHandle, "alive", property(lambda _self: True))
    monkeypatch.setattr("kollabor_engine.daemon_pool.random.uniform", lambda low, high: high)
    waits = []

    async def retry_sleep(delay):
        waits.append(delay)
        if len(waits) == 2050:
            handle._closed = True

    monkeypatch.setattr("kollabor_engine.daemon_pool.asyncio.sleep", retry_sleep)
    handle.connect = AsyncMock(side_effect=ConnectionRefusedError())

    assert not await handle._reattach()
    assert len(waits) == 2050
    assert all(0 < delay <= 5 for delay in waits)
    assert waits[-1] == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("needs_kill", [False, True])
async def test_launcher_reaping_has_no_unbounded_wait(needs_kill):
    calls = []

    def wait(*, timeout=None):
        assert timeout is not None and timeout > 0, "launcher wait must be bounded"
        calls.append(timeout)
        if len(calls) <= (2 if needs_kill else 1):
            raise subprocess.TimeoutExpired("launcher", timeout)
        return 0

    launcher = SimpleNamespace(wait=Mock(side_effect=wait), terminate=Mock(), kill=Mock())
    handle = DaemonHandle("issue-2076", "launcher", launcher)

    await DaemonPool()._reap_launcher(handle)

    launcher.terminate.assert_called_once()
    assert launcher.kill.call_count == int(needs_kill)
    assert len(calls) == (3 if needs_kill else 2)
    assert handle.launcher is None
