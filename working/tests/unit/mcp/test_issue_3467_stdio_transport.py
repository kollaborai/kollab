"""Owned stdio streams negotiate MCP without forced process termination."""

import asyncio
import os
import signal
import sys
import threading

import mcp.types as types
import pytest
from mcp.client import Client
from mcp.shared.message import SessionMessage

from kollabor_agent.mcp_stdio_transport import _STALLED, WRITE_STATE, MCPStdioTransport, MCPWriteState

_MODERN = '''
import asyncio
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import ListToolsResult, Tool
async def list_tools(_context, params):
    return ListToolsResult(tools=[Tool(name='probe', inputSchema={'type': 'object'})])
async def main():
    server = Server('fixture', version='1', on_list_tools=list_tools)
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())
asyncio.run(main())
'''

_LEGACY = '''
import json,sys
for line in sys.stdin:
    message = json.loads(line)
    if 'id' not in message:
        continue
    if message['method'] == 'server/discover':
        result = {'error': {'code': -32601, 'message': 'Method not found'}}
    elif message['method'] == 'initialize':
        result = {'result': {'protocolVersion': sys.argv[1], 'capabilities': {'tools': {}},
                             'serverInfo': {'name':'fixture', 'version':'1'}}}
    elif message['method'] == 'tools/list':
        result = {'result': {'tools': [{'name':'probe', 'inputSchema': {'type':'object'}}]}}
    else:
        result = {'result': {}}
    print(json.dumps({'jsonrpc':'2.0', 'id':message['id'], **result}), flush=True)
'''


async def _joined(transport):
    for thread in transport._threads:
        await asyncio.to_thread(thread.join, 10)
    assert all(not thread.is_alive() for thread in transport._threads)


@pytest.mark.asyncio
@pytest.mark.parametrize('version', ['2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25', '2026-07-28'])
async def test_negotiates_and_reaps_supported_stdio(version):
    command = [sys.executable, '-u', '-c', _MODERN if version == '2026-07-28' else _LEGACY, version]
    transport = MCPStdioTransport(command)
    async with Client(transport.streams(), cache=None, raise_exceptions=True) as client:
        first, second = await asyncio.gather(client.list_tools(), client.list_tools())
        assert client.protocol_version == version
        assert [item.name for item in first.tools] == ['probe']
        assert [item.name for item in second.tools] == ['probe']
    assert transport.process.poll() == 0
    assert not transport.shutdown_incomplete
    await _joined(transport)


@pytest.mark.asyncio
async def test_child_eof_interrupts_pending_request():
    crash = _LEGACY.replace(
        "elif message['method'] == 'tools/list':",
        "elif message['method'] == 'tools/list':\n        sys.exit(1)\n    elif False:",
    )
    transport = MCPStdioTransport([sys.executable, '-u', '-c', crash, '2025-11-25'])
    async with Client(transport.streams(), cache=None, raise_exceptions=True) as client:
        with pytest.raises(Exception) as error:
            await asyncio.wait_for(client.list_tools(), timeout=120)
        assert not isinstance(error.value, TimeoutError)
    assert transport.process.poll() == 1
    await _joined(transport)


@pytest.mark.asyncio
async def test_oversized_message_is_bounded():
    program = "import sys; print('x'*1024, flush=True); sys.stdin.read()"
    transport = MCPStdioTransport([sys.executable, '-u', '-c', program], max_message_bytes=128)
    async with transport.streams() as (incoming, _outgoing):
        message = await asyncio.wait_for(incoming.receive(), timeout=120)
        assert isinstance(message, ValueError)
        assert 'size limit' in str(message)
    await _joined(transport)


@pytest.mark.asyncio
async def test_message_at_the_size_limit_is_accepted():
    prefix = b'{"jsonrpc":"2.0","method":"notice","params":{"text":"'
    suffix = b'"}}\n'
    frame = prefix + b'x' * (128 - len(prefix) - len(suffix)) + suffix
    program = f'import sys; sys.stdout.buffer.write({frame!r}); sys.stdout.buffer.flush(); sys.stdin.read()'
    transport = MCPStdioTransport([sys.executable, '-u', '-c', program], max_message_bytes=128)
    async with transport.streams() as (incoming, _outgoing):
        message = await asyncio.wait_for(incoming.receive(), timeout=120)
        assert isinstance(message, SessionMessage)
    await _joined(transport)


@pytest.mark.asyncio
async def test_utf8_frame_survives_every_write_boundary():
    frame = '{"jsonrpc":"2.0","method":"notice","params":{"text":"café 雪"}}\n'.encode()
    program = f'''
import os, sys
frame = {frame!r}
for index in range(1, len(frame)):
    os.write(sys.stdout.fileno(), frame[:index])
    os.write(sys.stdout.fileno(), frame[index:])
sys.stdin.read()
'''
    transport = MCPStdioTransport([sys.executable, '-u', '-c', program])
    async with transport.streams() as (incoming, _outgoing):
        for _ in range(1, len(frame)):
            message = await asyncio.wait_for(incoming.receive(), timeout=120)
            assert isinstance(message, SessionMessage)
            assert message.message.params['text'] == 'café 雪'
    await _joined(transport)


@pytest.mark.asyncio
async def test_unterminated_message_is_rejected():
    program = "import sys; sys.stdout.write('{\"jsonrpc\":\"2.0\",\"method\":\"ready\"}'); sys.stdout.flush()"
    transport = MCPStdioTransport([sys.executable, '-u', '-c', program])
    async with transport.streams() as (incoming, _outgoing):
        message = await asyncio.wait_for(incoming.receive(), timeout=120)
        assert isinstance(message, ValueError)
        assert 'truncated' in str(message)
    await _joined(transport)


@pytest.mark.asyncio
async def test_cancellation_waits_for_owned_child_cleanup():
    program = '''
import sys
print('{"jsonrpc":"2.0","method":"ready"}', flush=True)
sys.stdin.read()
'''
    transport = MCPStdioTransport([sys.executable, '-u', '-c', program])
    started = asyncio.Event()

    async def run():
        async with transport.streams() as (incoming, _outgoing):
            await incoming.receive()
            started.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(run())
    await asyncio.wait_for(started.wait(), timeout=120)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert transport.process.poll() == 0
    await _joined(transport)


@pytest.mark.asyncio
@pytest.mark.parametrize('fail_at', [1, 2, 3, 4])
async def test_thread_start_failure_cleans_up_owned_process(monkeypatch, fail_at):
    original_start = threading.Thread.start
    count = 0

    def start(thread):
        nonlocal count
        count += 1
        if count == fail_at:
            raise RuntimeError('simulated thread exhaustion')
        original_start(thread)

    monkeypatch.setattr(threading.Thread, 'start', start)
    transport = MCPStdioTransport([sys.executable, '-u', '-c', 'import sys; sys.stdin.read()'])
    with pytest.raises(RuntimeError, match='thread exhaustion'):
        async with transport.streams():
            pytest.fail('transport unexpectedly started')
    await asyncio.wait_for(asyncio.shield(transport._done), timeout=120)
    for thread in transport._threads:
        thread.join(timeout=10)
    assert all(not thread.is_alive() for thread in transport._threads)
    assert transport.process.poll() is not None
    assert transport.process not in _STALLED


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != 'posix', reason='signal fixture requires POSIX')
async def test_blocked_writer_and_unresponsive_child_do_not_force_shutdown():
    program = '''
import signal,sys
signal.signal(signal.SIGTERM, signal.SIG_IGN)
signal.signal(signal.SIGUSR1, lambda *args: sys.exit(0))
print('{"jsonrpc":"2.0","method":"ready"}', flush=True)
signal.pause()
'''
    transport = MCPStdioTransport([sys.executable, '-u', '-c', program], shutdown_timeout=0.25)
    try:
        async with transport.streams() as (incoming, outgoing):
            await asyncio.wait_for(incoming.receive(), timeout=120)
            started = asyncio.Event()
            loop = asyncio.get_running_loop()
            original = transport.process.stdin

            class ObservedStdin:
                def write(self, data):
                    loop.call_soon_threadsafe(started.set)
                    return original.write(data)

                def flush(self):
                    return original.flush()

                def close(self):
                    return original.close()

            transport.process.stdin = ObservedStdin()
            raw = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'payload': 'x' * 2000000}}
            first_state = MCPWriteState()
            token = WRITE_STATE.set(first_state)
            sending = asyncio.create_task(
                outgoing.send(SessionMessage(types.jsonrpc_message_adapter.validate_python(raw)))
            )
            WRITE_STATE.reset(token)
            await asyncio.wait_for(started.wait(), timeout=120)
            # The writer entered a large pipe write while the child is not reading.
            second_state = MCPWriteState()
            second_started = asyncio.Event()

            async def send_second():
                second_started.set()
                await outgoing.send(SessionMessage(types.jsonrpc_message_adapter.validate_python(raw)))

            token = WRITE_STATE.set(second_state)
            second = asyncio.create_task(send_second())
            WRITE_STATE.reset(token)
            await asyncio.wait_for(second_started.wait(), timeout=120)
            second.cancel()
            with pytest.raises(asyncio.CancelledError):
                await second
            assert not second_state.started.is_set()
            sending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await sending
            assert first_state.started.is_set()
        assert transport.shutdown_incomplete
        assert transport.process.poll() is None
        assert transport.process in _STALLED
    finally:
        if transport.process and transport.process.poll() is None:
            transport.process.send_signal(signal.SIGUSR1)
        if transport.process:
            await asyncio.wait_for(asyncio.shield(transport._done), timeout=120)
            await _joined(transport)
    assert transport.process.poll() == 0
    assert transport.process not in _STALLED
