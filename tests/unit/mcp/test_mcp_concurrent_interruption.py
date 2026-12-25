"""Concurrency and shutdown behavior for MCP stdio requests."""

import asyncio
import os

import pytest
from test_issue_3467_stdio_client import _connection, _TriggeredDeadline


@pytest.mark.asyncio
async def test_timeout_interrupts_another_written_call(tmp_path):
    observed, expire = asyncio.Queue(), asyncio.Event()

    async def receive(reader, writer):
        observed.put_nowait(await reader.read())
        writer.close()
        await writer.wait_closed()

    listener = await asyncio.start_server(receive, '127.0.0.1', 0)
    client = _connection(tmp_path, mode='wait', port=listener.sockets[0].getsockname()[1])
    try:
        async with listener:
            assert await client.connect() and await client.initialize()
            client._timeout_factory = lambda value: _TriggeredDeadline(expire) if value == 1 else asyncio.timeout(value)
            first = asyncio.create_task(client.call_tool('probe', {}, timeout=1))
            second = asyncio.create_task(client.call_tool('probe', {}, timeout=120))
            assert await asyncio.wait_for(observed.get(), 120) == b'call'
            assert await asyncio.wait_for(observed.get(), 120) == b'call'
            expire.set()
            timed_out, interrupted = await asyncio.gather(first, second)
            assert 'outcome may be unknown' in timed_out['error']
            assert 'outcome may be unknown' in interrupted['error']
            assert 'interrupted' in interrupted['error']
            assert observed.empty()
    finally:
        await client.close()
    assert client.process.poll() == 0


@pytest.mark.asyncio
async def test_cancelling_one_call_interrupts_a_written_peer_without_replay(tmp_path):
    observed = asyncio.Queue()

    async def receive(reader, writer):
        observed.put_nowait(await reader.read())
        writer.close()
        await writer.wait_closed()

    listener = await asyncio.start_server(receive, '127.0.0.1', 0)
    client = _connection(tmp_path, mode='wait', port=listener.sockets[0].getsockname()[1])
    try:
        async with listener:
            assert await client.connect() and await client.initialize()
            first = asyncio.create_task(client.call_tool('probe', {}))
            peer = asyncio.create_task(client.call_tool('probe', {}))
            assert await asyncio.wait_for(observed.get(), 120) == b'call'
            assert await asyncio.wait_for(observed.get(), 120) == b'call'
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            result = await asyncio.wait_for(peer, 120)
            assert 'interrupted' in result['error']
            assert 'outcome may be unknown' in result['error']
            assert observed.empty()
    finally:
        await client.close()
    assert client.process.poll() == 0


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != 'posix', reason='fixture uses ordinary POSIX termination')
async def test_timeout_reports_a_queued_peer_was_not_written(tmp_path):
    observed, expire = asyncio.Queue(), asyncio.Event()

    async def receive(reader, writer):
        observed.put_nowait(await reader.read())
        writer.close()
        await writer.wait_closed()

    listener = await asyncio.start_server(receive, '127.0.0.1', 0)
    client = _connection(tmp_path, mode='block', port=listener.sockets[0].getsockname()[1])
    try:
        async with listener:
            assert await client.connect() and await client.initialize()
            client._transport.shutdown_timeout = 0.25
            assert await asyncio.wait_for(observed.get(), 120) == b'ready'
            started, second_started = asyncio.Event(), asyncio.Event()
            loop, original = asyncio.get_running_loop(), client.process.stdin

            class ObservedStdin:
                def write(self, data):
                    loop.call_soon_threadsafe(started.set)
                    return original.write(data)

                def flush(self):
                    return original.flush()

                def close(self):
                    return original.close()

            client.process.stdin = ObservedStdin()
            client._timeout_factory = lambda value: _TriggeredDeadline(expire) if value == 1 else asyncio.timeout(value)
            first = asyncio.create_task(client.call_tool('probe', {'payload': 'x' * 2000000}, timeout=1))
            await asyncio.wait_for(started.wait(), 120)

            async def queued():
                second_started.set()
                return await client.call_tool('probe', {}, timeout=120)

            second = asyncio.create_task(queued())
            await asyncio.wait_for(second_started.wait(), 120)
            expire.set()
            timed_out, interrupted = await asyncio.gather(first, second)
            assert 'outcome may be unknown' in timed_out['error']
            assert 'request was not written' in interrupted['error']
    finally:
        await client.close()
    assert client.process.poll() is not None
