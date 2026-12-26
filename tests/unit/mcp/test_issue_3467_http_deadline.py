"""HTTP MCP calls have an overall deadline and do not hide uncertain outcomes."""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_agent.mcp_integration import MCPIntegration


class _TriggeredDeadline:
    def __init__(self, expire):
        self.expire = expire

    async def __aenter__(self):
        owner = asyncio.current_task()

        async def trigger():
            await self.expire.wait()
            owner.cancel()

        self.watcher = asyncio.create_task(trigger())

    async def __aexit__(self, exc_type, _exc, _tb):
        self.watcher.cancel()
        await asyncio.gather(self.watcher, return_exceptions=True)
        if exc_type is asyncio.CancelledError and self.expire.is_set():
            asyncio.current_task().uncancel()
            raise TimeoutError from None


@pytest.mark.asyncio
@pytest.mark.parametrize('method,args', [
    ('call_tool', ('write', {})), ('read_resource', ('file:///one',)), ('get_prompt', ('one', {})),
])
async def test_http_request_has_an_overall_deadline(method, args):
    started, deadline_started, expire = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def slow(*_args, **_kwargs):
        started.set()
        await asyncio.Event().wait()

    def deadline(_seconds):
        deadline_started.set()
        return _TriggeredDeadline(expire)

    conn = MCPHttpConnection('fixture', 'https://example.invalid/mcp')
    conn._client = SimpleNamespace(**{method: slow})
    conn.initialized = True
    conn._timeout_factory = deadline
    task = asyncio.create_task(getattr(conn, method)(*args))
    try:
        await asyncio.wait_for(started.wait(), 120)
        assert deadline_started.is_set()
        expire.set()
        with pytest.raises(TimeoutError):
            await task
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_http_tool_interruption_preserves_unknown_outcome(monkeypatch, tmp_path):
    async def interrupted(*_args, **_kwargs):
        raise TimeoutError('private transport diagnostic')

    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': 'https://example.invalid/mcp'}
    integration.server_connections['fixture'] = SimpleNamespace(initialized=True, call_tool=interrupted)
    integration.tool_registry['wire'] = {
        'server': 'fixture', 'remote_name': 'write', 'enabled': True, 'definition': {},
    }
    result = await integration.call_mcp_tool('wire', {})
    assert 'outcome may be unknown' in result['error']
    assert 'private transport diagnostic' not in result['error']
