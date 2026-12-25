"""MCP tool results preserve the fields supplied by the server."""

import json
import os
import shlex
import subprocess
import sys

import httpx2
import pytest

from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_agent.mcp_stdio_client import MCPServerConnection


_SERVER = '''
import json,sys
for line in sys.stdin:
    message = json.loads(line)
    if 'id' not in message: continue
    if message['method'] == 'server/discover':
        response = {'error': {'code': -32601, 'message': 'Method not found'}}
    elif message['method'] == 'initialize':
        response = {'result': {'protocolVersion': '2025-11-25', 'capabilities': {'tools': {}},
                               'serverInfo': {'name': 'fixture', 'version': '1'}}}
    elif message['method'] == 'tools/list':
        response = {'result': {'tools': [{'name': 'probe', 'inputSchema': {'type': 'object'}}]}}
    else:
        response = {'result': {'content': [{'type': 'text', 'text': 'fixture-result'}]}}
    print(json.dumps({'jsonrpc': '2.0', 'id': message['id'], **response}), flush=True)
'''


@pytest.mark.asyncio
async def test_local_tool_result_does_not_invent_default_fields(tmp_path):
    script = tmp_path / 'server.py'
    script.write_text(_SERVER)
    args = [sys.executable, '-u', str(script)]
    command = subprocess.list2cmdline(args) if os.name == 'nt' else shlex.join(args)
    client = MCPServerConnection('fixture', command, startup_timeout=120)
    try:
        assert await client.connect() and await client.initialize()
        result = await client.call_tool('probe', {})
        assert result == {'content': [{'type': 'text', 'text': 'fixture-result'}]}
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_http_tool_result_does_not_invent_default_fields():
    async def respond(request):
        if request.method == 'DELETE':
            return httpx2.Response(204)
        message = json.loads(request.content)
        if 'id' not in message:
            return httpx2.Response(202)
        method = message['method']
        if method == 'server/discover':
            body = {'error': {'code': -32601, 'message': 'Method not found'}}
        elif method == 'initialize':
            body = {'result': {'protocolVersion': '2025-11-25', 'capabilities': {'tools': {}},
                               'serverInfo': {'name': 'fixture', 'version': '1'}}}
        elif method == 'tools/call':
            body = {'result': {'content': [{'type': 'text', 'text': 'fixture-result'}], 'isError': False}}
        else:
            body = {'result': {'tools': []}}
        return httpx2.Response(200, json={'jsonrpc': '2.0', 'id': message['id'], **body})

    client = MCPHttpConnection('fixture', 'http://localhost/mcp', http_transport=httpx2.MockTransport(respond))
    try:
        assert await client.connect() and await client.initialize()
        result = await client.call_tool('probe', {})
        assert result == {'content': [{'type': 'text', 'text': 'fixture-result'}], 'isError': False}
    finally:
        await client.close()
