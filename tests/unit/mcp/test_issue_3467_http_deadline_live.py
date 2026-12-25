"""A timed-out HTTP tool call does not replay or block a sibling request."""

import asyncio

import httpx2
import pytest
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

from kollabor_agent.mcp_http import MCPHttpConnection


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
async def test_timed_out_call_is_not_replayed_and_other_call_completes():
    entered, release, expire = asyncio.Event(), asyncio.Event(), asyncio.Event()
    writes = []

    async def list_tools(_context, _params):
        return ListToolsResult(tools=[
            Tool(name='slow', inputSchema={'type': 'object'}),
            Tool(name='fast', inputSchema={'type': 'object'}),
        ])

    async def call_tool(_context, params):
        if params.name == 'slow':
            writes.append('slow')
            entered.set()
            await release.wait()
        return CallToolResult(content=[TextContent(type='text', text=params.name)])

    server = Server('fixture', version='1', on_list_tools=list_tools, on_call_tool=call_tool)
    manager = StreamableHTTPSessionManager(app=server, stateless=True, json_response=True)
    async with manager.run():
        conn = MCPHttpConnection('fixture', 'http://localhost/mcp', http_transport=httpx2.ASGITransport(
            app=manager.handle_request
        ))
        slow = None
        try:
            assert await conn.connect()
            await conn.list_tools()
            conn._timeout_factory = lambda _seconds: _TriggeredDeadline(expire)
            slow = asyncio.create_task(conn.call_tool('slow', {}))
            await asyncio.wait_for(entered.wait(), 120)
            conn._timeout_factory = asyncio.timeout
            assert (await conn.call_tool('fast', {}))['content'][0]['text'] == 'fast'
            expire.set()
            with pytest.raises(TimeoutError):
                await slow
            assert writes == ['slow']
            assert conn.initialized
            assert not conn._pending_requests
        finally:
            release.set()
            if slow is not None:
                await asyncio.gather(slow, return_exceptions=True)
            await conn.close()
