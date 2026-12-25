"""Malformed stdio frames cannot be reinterpreted as valid notifications."""

import asyncio
import sys

import pytest
from mcp.shared.message import SessionMessage

from kollabor_agent.mcp_stdio_transport import MCPStdioTransport


@pytest.mark.asyncio
async def test_invalid_utf8_and_invalid_envelopes_do_not_consume_later_frames():
    program = '''
import os, sys
os.write(1, b'\\xff\\n')
os.write(1, b'{"jsonrpc":"2.0","id":true,"method":"bad"}\\n')
os.write(1, b'{"jsonrpc":"2.0","method":"ready"}\\n')
sys.stdin.read()
'''
    transport = MCPStdioTransport([sys.executable, '-u', '-c', program])
    async with transport.streams() as (incoming, _outgoing):
        assert isinstance(await asyncio.wait_for(incoming.receive(), timeout=120), ValueError)
        assert isinstance(await asyncio.wait_for(incoming.receive(), timeout=120), ValueError)
        valid = await asyncio.wait_for(incoming.receive(), timeout=120)
        assert isinstance(valid, SessionMessage)
        assert valid.message.method == 'ready'
    assert transport.process.poll() == 0
