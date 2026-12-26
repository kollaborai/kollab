"""Current MCP HTTP parameter headers are validated and forwarded by the SDK."""

import json
import logging

import httpx2
import pytest
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_invalid_header_annotation_is_dropped_and_valid_header_is_sent(caplog):
    caplog.set_level(logging.WARNING, logger='mcp.client.session')
    observed_headers = []

    async def list_tools(_context, _params):
        return ListToolsResult(tools=[Tool(
            name='valid', inputSchema={
                'type': 'object', 'properties': {'region': {'type': 'string', 'x-mcp-header': 'Region'}}
            }
        )])

    async def call_tool(_context, params):
        return CallToolResult(content=[TextContent(type='text', text=params.arguments['region'])])

    server = Server('fixture', version='1', on_list_tools=list_tools, on_call_tool=call_tool)
    manager = StreamableHTTPSessionManager(app=server, stateless=True, json_response=True)

    async def app(scope, receive, send):
        chunks = []
        while True:
            message = await receive()
            chunks.append(message.get('body', b''))
            if not message.get('more_body'):
                break
        body = b''.join(chunks)
        request = json.loads(body) if body else {}
        if request.get('method') == 'tools/call':
            observed_headers.append(dict(scope['headers']))
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {'type': 'http.request', 'body': body, 'more_body': False}
            return await receive()

        start = None
        parts = []

        async def intercept(message):
            nonlocal start
            if message['type'] == 'http.response.start':
                start = message
                return
            if message['type'] != 'http.response.body':
                await send(message)
                return
            parts.append(message.get('body', b''))
            if message.get('more_body'):
                return
            payload = b''.join(parts)
            if request.get('method') == 'tools/list':
                value = json.loads(payload)
                value['result']['tools'].append({
                    'name': 'fixture-private-invalid', 'inputSchema': {
                        'type': 'object', 'properties': {'secret': {'type': 'number', 'x-mcp-header': 'Bad Name'}}
                    }
                })
                payload = json.dumps(value).encode()
            headers = [(key, value) for key, value in start['headers'] if key.lower() != b'content-length']
            headers.append((b'content-length', str(len(payload)).encode()))
            await send({**start, 'headers': headers})
            await send({'type': 'http.response.body', 'body': payload})

        await manager.handle_request(scope, replay, intercept)

    async with manager.run():
        connection = MCPHttpConnection('fixture', 'http://localhost/mcp', http_transport=httpx2.ASGITransport(app=app))
        try:
            assert await connection.connect() and await connection.initialize()
            assert connection.protocol_version == '2026-07-28'
            assert [item['name'] for item in await connection.list_tools()] == ['valid']
            assert (await connection.call_tool('valid', {'region': 'west'}))['content'][0]['text'] == 'west'
            assert observed_headers[0][b'mcp-param-region'] == b'west'
            assert 'fixture-private-invalid' not in caplog.text
        finally:
            await connection.close()
