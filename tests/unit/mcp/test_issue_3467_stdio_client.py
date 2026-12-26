"""SDK stdio client lifecycle, interoperability and interrupted calls."""

import asyncio
import os
import shlex
import signal
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_stdio_client import MCPServerConnection

_LEGACY = '''
import json,signal,socket,sys
version,mode,port=sys.argv[1],sys.argv[2],int(sys.argv[3])
if mode=='stubborn':
    signal.signal(signal.SIGTERM,signal.SIG_IGN)
    signal.signal(signal.SIGUSR1,lambda *_args:sys.exit(0))
for line in sys.stdin:
    request=json.loads(line)
    if 'id' not in request:
        if request.get('method')=='notifications/initialized' and mode in ('block','stubborn'):
            with socket.create_connection(('127.0.0.1',port)) as client:
                client.sendall(b'ready')
            signal.pause()
        continue
    method=request['method']
    if method=='server/discover':
        response={'error':{'code':-32601,'message':'Method not found'}}
    elif method=='initialize':
        response={'result':{'protocolVersion':version,'capabilities':{'tools':{}},'serverInfo':{'name':'fixture','version':'1'}}}
    elif method=='tools/list':
        response={'result':{'tools':[{'name':'probe','inputSchema':{'type':'object'}}]}}
    elif method=='tools/call':
        if port:
            with socket.create_connection(('127.0.0.1',port)) as client:
                client.sendall(b'call')
        if mode=='wait':
            continue
        response={'result':{'content':[{'type':'text','text':'fixture-result'}]}}
    else:
        response={'result':{}}
    print(json.dumps({'jsonrpc':'2.0','id':request['id'],**response}),flush=True)
'''

_MODERN = '''
import asyncio
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import (CallToolResult,GetPromptResult,ListPromptsResult,ListResourcesResult,ListToolsResult,
                       Prompt,PromptMessage,ReadResourceResult,Resource,TextContent,TextResourceContents,Tool)
async def tools(_ctx,params):
    second=bool(params and params.cursor)
    return ListToolsResult(tools=[Tool(name='probe',inputSchema={'type':'object'})],
                           nextCursor=None if second else 'next')
async def call(_ctx,params):
    return CallToolResult(content=[TextContent(type='text',text='fixture-result')])
async def resources(_ctx,_params):
    return ListResourcesResult(resources=[Resource(name='Report',uri='file:///report')])
async def read(_ctx,params):
    return ReadResourceResult(contents=[TextResourceContents(uri=params.uri,text='fixture resource')])
async def prompts(_ctx,_params):
    return ListPromptsResult(prompts=[Prompt(name='explain')])
async def prompt(_ctx,_params):
    return GetPromptResult(messages=[PromptMessage(role='user',content=TextContent(type='text',text='fixture prompt'))])
async def main():
    server=Server('fixture',version='1',on_list_tools=tools,on_call_tool=call,on_list_resources=resources,
                  on_read_resource=read,on_list_prompts=prompts,on_get_prompt=prompt)
    async with stdio_server() as (reader,writer):
        await server.run(reader,writer,server.create_initialization_options())
asyncio.run(main())
'''


def _command(args):
    return subprocess.list2cmdline(args) if os.name == 'nt' else shlex.join(args)


def _connection(tmp_path, version='2025-11-25', mode='respond', port=0):
    script = tmp_path / 'mcp-fixture.py'
    script.write_text(_LEGACY)
    return MCPServerConnection('fixture', _command([sys.executable, '-u', str(script), version, mode, str(port)]), startup_timeout=120)


class _TriggeredDeadline:
    def __init__(self, event):
        self.event = event

    async def __aenter__(self):
        self.owner = asyncio.current_task()

        async def trigger():
            await self.event.wait()
            self.owner.cancel()

        self.watcher = asyncio.create_task(trigger())

    async def __aexit__(self, exc_type, _exc, _traceback):
        self.watcher.cancel()
        await asyncio.gather(self.watcher, return_exceptions=True)
        if self.event.is_set() and exc_type is asyncio.CancelledError:
            self.owner.uncancel()
            raise TimeoutError from None


@pytest.mark.asyncio
@pytest.mark.parametrize('version', ['2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25'])
async def test_legacy_client_negotiates_and_calls_tools(tmp_path, version):
    client = _connection(tmp_path, version)
    try:
        assert await client.connect()
        assert await client.initialize()
        assert client.protocol_version == version
        assert [item['name'] for item in await client.list_tools()] == ['probe']
        result = await client.call_tool('probe', {})
        assert result['content'][0]['text'] == 'fixture-result'
    finally:
        await client.close()
    assert client.process.poll() == 0


@pytest.mark.asyncio
async def test_current_client_negotiates_paginates_and_calls_tools(tmp_path):
    script = tmp_path / 'current-fixture.py'
    script.write_text(_MODERN)
    # The child imports the SDK under the shared host's load; this is a watchdog,
    # not the startup-timeout behavior exercised separately below.
    client = MCPServerConnection('fixture', _command([sys.executable, '-u', str(script)]), startup_timeout=120)
    try:
        assert await client.connect() and await client.initialize()
        assert client.protocol_version == '2026-07-28'
        assert [item['name'] for item in await client.list_tools()] == ['probe', 'probe']
        assert (await client.call_tool('probe', {}))['content'][0]['text'] == 'fixture-result'
    finally:
        await client.close()
    assert client.process.poll() == 0


@pytest.mark.asyncio
async def test_start_failure_is_reported_without_a_process(tmp_path):
    client = MCPServerConnection('missing', str(tmp_path / 'not-a-program'))
    assert not await client.connect()
    await client.close()
    assert client.process is None


@pytest.mark.asyncio
async def test_initialization_timeout_has_an_actionable_cause():
    client = MCPServerConnection('fixture', 'unused', startup_timeout=0)
    client._ready = asyncio.get_running_loop().create_future()
    assert not await client.initialize()
    assert client.error_kind == 'initialization_timeout'


@pytest.mark.asyncio
@pytest.mark.parametrize('method,args', [('read_resource', ('file:///one',)), ('get_prompt', ('one', {}))])
async def test_primitives_have_a_deadline_and_close_on_timeout(method, args):
    started, deadline_started, expire = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def slow(*_args):
        started.set()
        await asyncio.Event().wait()

    def deadline(_seconds):
        deadline_started.set()
        return _TriggeredDeadline(expire)

    client = MCPServerConnection('fixture', 'unused')
    client._client = SimpleNamespace(**{method: slow})
    client.initialized = True
    client._timeout_factory = deadline
    client.close = AsyncMock()
    task = asyncio.create_task(getattr(client, method)(*args))
    try:
        await asyncio.wait_for(started.wait(), 120)
        assert deadline_started.is_set()
        expire.set()
        with pytest.raises(TimeoutError):
            await task
        client.close.assert_awaited_once()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_server_exit_during_call_reports_unknown_outcome(tmp_path):
    script = tmp_path / 'exit-fixture.py'
    script.write_text(_LEGACY.replace("if mode=='wait':", "if mode=='exit': sys.exit(0)\n        if mode=='wait':"))
    client = MCPServerConnection(
        'fixture', _command([sys.executable, '-u', str(script), '2025-11-25', 'exit', '0']),
        startup_timeout=120,
    )
    try:
        assert await client.connect() and await client.initialize()
        result = await asyncio.wait_for(client.call_tool('probe', {}), 120)
        assert 'outcome may be unknown' in result['error']
        assert not client.initialized
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_server_exit_interrupts_each_written_call(tmp_path):
    script = tmp_path / 'exit-two-fixture.py'
    script.write_text(
        _LEGACY.replace('for line in sys.stdin:', 'count=0\nfor line in sys.stdin:').replace(
            "if mode=='wait':",
            "if mode=='exit-two':\n            count+=1\n            if count==2: sys.exit(0)\n"
            "            continue\n        if mode=='wait':",
        )
    )
    client = MCPServerConnection(
        'fixture', _command([sys.executable, '-u', str(script), '2025-11-25', 'exit-two', '0']),
        startup_timeout=120,
    )
    try:
        assert await client.connect() and await client.initialize()
        results = await asyncio.wait_for(asyncio.gather(
            client.call_tool('probe', {'request': 1}), client.call_tool('probe', {'request': 2})
        ), 120)
        assert all('outcome may be unknown' in result['error'] for result in results)
        assert not client.initialized
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_closed_stdout_marks_an_idle_connection_inactive(tmp_path):
    release = asyncio.Event()

    async def receive(reader, writer):
        try:
            await reader.readexactly(1)
            await release.wait()
            writer.write(b'x')
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(receive, '127.0.0.1', 0)
    port = server.sockets[0].getsockname()[1]
    script = tmp_path / 'closed-output-fixture.py'
    script.write_text(_LEGACY.replace(
        "version,mode,port=sys.argv[1],sys.argv[2],int(sys.argv[3])\n",
        "version,mode,port=sys.argv[1],sys.argv[2],int(sys.argv[3])\n"
        "import os,threading\n"
        "def close_output():\n"
        "    with socket.create_connection(('127.0.0.1',port)) as s:\n"
        "        s.sendall(b'x'); s.recv(1)\n"
        "    os.close(1)\n"
        "threading.Thread(target=close_output,daemon=True).start()\n",
    ))
    client = MCPServerConnection(
        'fixture', _command([sys.executable, '-u', str(script), '2025-11-25', 'respond', str(port)]),
        startup_timeout=120,
    )
    try:
        assert await client.connect() and await client.initialize()
        release.set()
        await asyncio.wait_for(asyncio.shield(client._task), 120)
        assert not client.initialized
        assert client.process.poll() is not None
    finally:
        release.set()
        await client.close()
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_repeated_stdio_pagination_cursor_is_rejected(tmp_path):
    script = tmp_path / 'looping-fixture.py'
    script.write_text(_MODERN.replace("nextCursor=None if second else 'next'", "nextCursor='next'"))
    client = MCPServerConnection('fixture', _command([sys.executable, '-u', str(script)]), startup_timeout=120)
    try:
        assert await client.connect() and await client.initialize()
        with pytest.raises(ValueError, match='pagination'):
            await client.list_tools()
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_cancel_during_initialization_reaps_the_child(tmp_path):
    reached = asyncio.Event()

    async def receive(reader, writer):
        await reader.read()
        reached.set()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(receive, '127.0.0.1', 0)
    port = server.sockets[0].getsockname()[1]
    script = tmp_path / 'starting-fixture.py'
    script.write_text('''
import json,socket,sys
for line in sys.stdin:
    request=json.loads(line)
    if request.get('method') == 'server/discover':
        print(json.dumps({'jsonrpc':'2.0','id':request['id'],
                          'error':{'code':-32601,'message':'Method not found'}}),flush=True)
    elif request.get('method') == 'initialize':
        with socket.create_connection(('127.0.0.1',int(sys.argv[1]))) as connection:
            connection.sendall(b'started')
''')
    client = MCPServerConnection(
        'fixture', _command([sys.executable, '-u', str(script), str(port)]), startup_timeout=120
    )
    task = None
    try:
        assert await client.connect()
        task = asyncio.create_task(client.initialize())
        await asyncio.wait_for(reached.wait(), 120)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert client.process.poll() is not None
    finally:
        await client.close()
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_noisy_startup_is_drained_without_logging_diagnostics(tmp_path, caplog):
    script = tmp_path / 'noisy-fixture.py'
    script.write_text(
        "import sys\nsys.stderr.write('fixture-private-diagnostic' * 50000)\nsys.stderr.flush()\n" + _LEGACY
    )
    client = MCPServerConnection(
        'fixture', _command([sys.executable, '-u', str(script), '2025-11-25', 'respond', '0'])
    )
    try:
        assert await client.connect() and await client.initialize()
        assert [item['name'] for item in await client.list_tools()] == ['probe']
    finally:
        await client.close()
    assert client._transport.diagnostic_bytes > 100000
    assert 'fixture-private-diagnostic' not in caplog.text


@pytest.mark.asyncio
async def test_candidate_works_through_existing_mcp_integration(tmp_path, monkeypatch):
    from kollabor.state.local import LocalStateService
    from kollabor_agent import mcp_integration

    script = tmp_path / 'integration-fixture.py'
    script.write_text(
        _MODERN.replace('import asyncio', 'import asyncio,os').replace(
            "text='fixture-result'", "text=os.environ.get('MENTIKO_SESSION_TOKEN','missing')"
        )
    )
    monkeypatch.setenv('MENTIKO_SESSION_TOKEN', 'fixture-session-token')
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda self: None)
    monkeypatch.setattr(
        mcp_integration, 'MCPServerConnection',
        lambda *args, **kwargs: MCPServerConnection(*args, **kwargs, startup_timeout=120),
    )
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers['fixture'] = {'type': 'stdio', 'command': sys.executable, 'args': [str(script)]}
    try:
        await integration.connect_mcp_server('fixture')
        state = LocalStateService(type('LLM', (), {'config': {}, 'mcp_integration': integration})(), None)
        snapshot = await state.get_mcp_state()
        assert snapshot.servers[0].connected
        assert snapshot.servers[0].protocol_version == '2026-07-28'
        tool_name = next(iter(integration.tool_registry))
        result = await integration.call_mcp_tool(tool_name, {})
        assert result['content'][0]['text'] == 'fixture-session-token'
        assert (await state.access_mcp_primitive('fixture', 'list_resources', {}))['items'][0]['name'] == 'Report'
        resource = await state.access_mcp_primitive('fixture', 'read_resource', {'uri': 'file:///report'})
        assert resource['contents'][0]['text'] == 'fixture resource'
        assert (await state.access_mcp_primitive('fixture', 'list_prompts', {}))['items'][0]['name'] == 'explain'
        prompt = await state.access_mcp_primitive('fixture', 'get_prompt', {'name': 'explain'})
        assert prompt['messages'][0]['content']['text'] == 'fixture prompt'
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_two_local_servers_with_same_tool_name_stay_distinct(tmp_path, monkeypatch):
    from kollabor_agent import mcp_integration

    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda self: None)
    monkeypatch.setattr(
        mcp_integration, 'MCPServerConnection',
        lambda *args, **kwargs: MCPServerConnection(*args, **kwargs, startup_timeout=120),
    )
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    for name in ('first', 'second'):
        script = tmp_path / f'{name}.py'
        script.write_text(_MODERN.replace('fixture-result', f'{name}-result'))
        integration.mcp_servers[name] = {'type': 'stdio', 'command': sys.executable, 'args': [str(script)]}
    try:
        await integration.connect_mcp_server('first')
        await integration.connect_mcp_server('second')
        assert len(integration.tool_registry) == 2
        results = {
            item['server']: await integration.call_mcp_tool(name, {})
            for name, item in integration.tool_registry.items()
        }
        assert results['first']['content'][0]['text'] == 'first-result'
        assert results['second']['content'][0]['text'] == 'second-result'
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_out_of_order_responses_and_invalid_frames_do_not_cross_calls(tmp_path, caplog):
    fixture = '''
import json,os,sys
requests=[]
for line in sys.stdin:
    request=json.loads(line)
    if 'id' not in request: continue
    method=request['method']
    if method=='server/discover':
        response={'error':{'code':-32601,'message':'Method not found'}}
    elif method=='initialize':
        response={'result':{'protocolVersion':'2025-11-25','capabilities':{'tools':{}},
                            'serverInfo':{'name':'fixture','version':'1'}}}
    elif method=='tools/call':
        requests.append(request)
        if len(requests)<2: continue
        os.write(1,b'fixture-private-invalid\\n')
        os.write(1,b'{"jsonrpc":"2.0","method":"notifications/message"}\\n')
        for pending in reversed(requests):
            sys.stderr.buffer.write(b'x'*1048576); sys.stderr.buffer.flush()
            text=pending['params']['arguments']['value']+'-café'
            result={'jsonrpc':'2.0','id':pending['id'],'result':{'content':[{'type':'text','text':text}]}}
            frame=(json.dumps(result,ensure_ascii=False)+'\\n').encode()
            split=frame.index(bytes([195]))+1
            os.write(1,frame[:split]); os.write(1,frame[split:])
        continue
    else:
        response={'result':{'tools':[{'name':'probe','inputSchema':{'type':'object'}}]}}
    print(json.dumps({'jsonrpc':'2.0','id':request['id'],**response}),flush=True)
'''
    script = tmp_path / 'framed-fixture.py'
    script.write_text(fixture)
    client = MCPServerConnection('fixture', _command([sys.executable, '-u', str(script)]), startup_timeout=120)
    try:
        assert await client.connect() and await client.initialize()
        results = await asyncio.gather(
            client.call_tool('probe', {'value': 'first'}), client.call_tool('probe', {'value': 'second'})
        )
        assert [item['content'][0]['text'] for item in results] == ['first-café', 'second-café']
        assert 'fixture-private-invalid' not in caplog.text
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_concurrent_close_reaps_the_owned_child(tmp_path):
    client = _connection(tmp_path)
    assert await client.connect() and await client.initialize()
    await asyncio.gather(client.close(), client.close())
    assert not client.initialized
    assert client.process.poll() == 0
    assert not client._pending_requests


@pytest.mark.asyncio
async def test_failed_noisy_startup_does_not_expose_diagnostics(tmp_path, caplog):
    script = tmp_path / 'noisy-failure.py'
    script.write_text(
        "import sys\nsys.stdin.readline()\nsys.stderr.write('private-startup-marker'*50000)\n"
        "sys.stderr.flush()\n"
    )
    client = MCPServerConnection(
        'fixture', _command([sys.executable, '-u', str(script)]), startup_timeout=120
    )
    try:
        assert await client.connect()
        assert not await client.initialize()
    finally:
        await client.close()
    assert client.process.poll() is not None
    assert 'private-startup-marker' not in caplog.text


@pytest.mark.asyncio
async def test_cancelling_one_written_call_interrupts_a_peer(tmp_path):
    events = asyncio.Queue()

    async def receive(reader, writer):
        events.put_nowait(await reader.read())
        writer.close()
        await writer.wait_closed()

    listener = await asyncio.start_server(receive, '127.0.0.1', 0)
    port = listener.sockets[0].getsockname()[1]
    client = _connection(tmp_path, mode='wait', port=port)
    first = second = None
    try:
        async with listener:
            assert await client.connect() and await client.initialize()
            first = asyncio.create_task(client.call_tool('probe', {}))
            second = asyncio.create_task(client.call_tool('probe', {}))
            assert await asyncio.wait_for(events.get(), timeout=120) == b'call'
            assert await asyncio.wait_for(events.get(), timeout=120) == b'call'
            assert len(client._pending_requests) == 2
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            result = await asyncio.wait_for(second, timeout=120)
            assert 'interrupted' in result['error'] and 'outcome may be unknown' in result['error']
            assert not client._pending_requests
            assert events.empty()
    finally:
        for task in (first, second):
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        await client.close()
    assert client.process.poll() == 0


@pytest.mark.asyncio
async def test_timeout_reports_written_request_may_have_completed(tmp_path):
    events, expire = asyncio.Queue(), asyncio.Event()

    async def receive(reader, writer):
        events.put_nowait(await reader.read())
        writer.close()
        await writer.wait_closed()

    listener = await asyncio.start_server(receive, '127.0.0.1', 0)
    port = listener.sockets[0].getsockname()[1]
    client = _connection(tmp_path, mode='wait', port=port)
    try:
        async with listener:
            assert await client.connect() and await client.initialize()
            client._timeout_factory = lambda _seconds: _TriggeredDeadline(expire)
            call = asyncio.create_task(client.call_tool('probe', {}))
            assert await asyncio.wait_for(events.get(), timeout=120) == b'call'
            expire.set()
            result = await asyncio.wait_for(call, timeout=120)
            assert 'timed out' in result['error'] and 'outcome may be unknown' in result['error']
            assert events.empty()
    finally:
        await client.close()
    assert client.process.poll() == 0


@pytest.mark.asyncio
async def test_integration_reconnects_on_a_later_call_after_timeout(tmp_path, monkeypatch):
    from kollabor_agent import mcp_integration

    observed, expire = asyncio.Queue(), asyncio.Event()

    async def receive(reader, writer):
        observed.put_nowait(await reader.read())
        writer.close()
        await writer.wait_closed()

    listener = await asyncio.start_server(receive, '127.0.0.1', 0)
    port = listener.sockets[0].getsockname()[1]
    instances = []

    def make_connection(*_args, **_kwargs):
        client = _connection(tmp_path, mode='wait' if not instances else 'respond', port=port)
        instances.append(client)
        return client

    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, 'MCPServerConnection', make_connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers['fixture'] = {'type': 'stdio', 'command': 'fixture'}
    try:
        async with listener:
            await integration.connect_mcp_server('fixture')
            alias = next(iter(integration.tool_registry))
            instances[0]._timeout_factory = lambda _seconds: _TriggeredDeadline(expire)
            first = asyncio.create_task(integration.call_mcp_tool(alias, {}))
            assert await asyncio.wait_for(observed.get(), timeout=120) == b'call'
            expire.set()
            assert 'outcome may be unknown' in (await first)['error']
            assert not instances[0].initialized
            second = await integration.call_mcp_tool(alias, {})
            assert second['content'][0]['text'] == 'fixture-result'
            assert len(instances) == 2
    finally:
        await integration.shutdown()
    assert all(client.process.poll() == 0 for client in instances)


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != 'posix', reason='fixture uses ordinary POSIX process termination')
async def test_cancellation_reports_a_queued_peer_was_not_written(tmp_path):
    events = asyncio.Queue()

    async def receive(reader, writer):
        events.put_nowait(await reader.read())
        writer.close()
        await writer.wait_closed()

    listener = await asyncio.start_server(receive, '127.0.0.1', 0)
    port = listener.sockets[0].getsockname()[1]
    client = _connection(tmp_path, mode='block', port=port)
    first = second = None
    try:
        async with listener:
            assert await client.connect() and await client.initialize()
            client._transport.shutdown_timeout = 0.25
            assert await asyncio.wait_for(events.get(), timeout=120) == b'ready'
            started, second_started = asyncio.Event(), asyncio.Event()
            loop = asyncio.get_running_loop()
            original = client.process.stdin

            class ObservedStdin:
                def write(self, data):
                    loop.call_soon_threadsafe(started.set)
                    return original.write(data)

                def flush(self):
                    return original.flush()

                def close(self):
                    return original.close()

            client.process.stdin = ObservedStdin()
            first = asyncio.create_task(client.call_tool('probe', {'payload': 'x' * 2000000}))
            await asyncio.wait_for(started.wait(), timeout=120)

            async def send_second():
                second_started.set()
                return await client.call_tool('probe', {})

            second = asyncio.create_task(send_second())
            await asyncio.wait_for(second_started.wait(), timeout=120)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            result = await asyncio.wait_for(second, timeout=120)
            assert 'interrupted' in result['error'] and 'request was not written' in result['error']
    finally:
        for task in (first, second):
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        await client.close()
    assert client.process.poll() is not None


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != 'posix', reason='signal fixture requires POSIX')
async def test_unresponsive_server_remains_reported_until_it_exits(tmp_path):
    events = asyncio.Queue()

    async def receive(reader, writer):
        events.put_nowait(await reader.read())
        writer.close()
        await writer.wait_closed()

    listener = await asyncio.start_server(receive, '127.0.0.1', 0)
    port = listener.sockets[0].getsockname()[1]
    client = _connection(tmp_path, mode='stubborn', port=port)
    try:
        async with listener:
            assert await client.connect() and await client.initialize()
            client._transport.shutdown_timeout = 0.25
            assert await asyncio.wait_for(events.get(), timeout=120) == b'ready'
            with pytest.raises(RuntimeError, match='still running'):
                await client.close()
            assert client.process.poll() is None
            with pytest.raises(RuntimeError, match='still running'):
                await client.close()
    finally:
        if client.process and client.process.poll() is None:
            client.process.send_signal(signal.SIGUSR1)
        if client._transport and client.process:
            await asyncio.wait_for(asyncio.shield(client._transport._done), timeout=120)
    await client.close()
    assert client.process.poll() == 0


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != 'posix', reason='signal fixture requires POSIX')
async def test_timeout_reports_unknown_outcome_and_unresponsive_process(tmp_path):
    events, expire = asyncio.Queue(), asyncio.Event()

    async def receive(reader, writer):
        events.put_nowait(await reader.read())
        writer.close()
        await writer.wait_closed()

    listener = await asyncio.start_server(receive, '127.0.0.1', 0)
    port = listener.sockets[0].getsockname()[1]
    client = _connection(tmp_path, mode='stubborn', port=port)
    try:
        async with listener:
            assert await client.connect() and await client.initialize()
            client._transport.shutdown_timeout = 0.25
            client._timeout_factory = lambda _seconds: _TriggeredDeadline(expire)
            assert await asyncio.wait_for(events.get(), timeout=120) == b'ready'
            started = asyncio.Event()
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
            call = asyncio.create_task(client.call_tool('probe', {'payload': 'x' * 2000000}))
            await asyncio.wait_for(started.wait(), timeout=120)
            expire.set()
            result = await asyncio.wait_for(call, timeout=120)
            assert 'timed out' in result['error']
            assert 'outcome may be unknown' in result['error']
            assert 'server process is still running' in result['error']
    finally:
        if client.process and client.process.poll() is None:
            client.process.send_signal(signal.SIGUSR1)
        if client._transport and client.process:
            await asyncio.wait_for(asyncio.shield(client._transport._done), timeout=120)
        await client.close()
    assert client.process.poll() == 0
