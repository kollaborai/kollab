"""Real-pipe regression tests for MCP server diagnostics."""

import asyncio
import logging
import sys

import pytest
from test_issue_3467_stdio_client import _LEGACY, _command

from kollabor_agent.mcp_integration import MCPServerConnection


@pytest.mark.asyncio
async def test_noisy_server_drains_diagnostics_during_concurrent_calls(tmp_path, caplog):
    script = tmp_path / 'noisy.py'
    script.write_text(_LEGACY.replace(
        "elif method=='tools/call':",
        "elif method=='tools/call':\n        sys.stderr.write('private-marker'*100000); sys.stderr.flush()",
    ))
    client = MCPServerConnection(
        'fixture', _command([sys.executable, '-u', str(script), '2025-11-25', 'respond', '0']),
        startup_timeout=120,
    )
    try:
        assert await client.connect() and await client.initialize()
        with caplog.at_level(logging.DEBUG):
            first, second = await asyncio.gather(client.call_tool('probe', {}), client.call_tool('probe', {}))
        assert first['content'][0]['text'] == second['content'][0]['text'] == 'fixture-result'
        assert client._transport.diagnostic_bytes >= 1000000
        assert 'private-marker' not in caplog.text
    finally:
        await client.close()
    assert client.process.poll() == 0


@pytest.mark.asyncio
async def test_noisy_startup_failure_does_not_log_diagnostics(tmp_path, caplog):
    script = tmp_path / 'failed.py'
    script.write_text(
        "import sys\nsys.stdin.readline()\nsys.stderr.write('private-marker'*100000)\n"
        "sys.stderr.flush()\n"
    )
    client = MCPServerConnection('fixture', _command([sys.executable, '-u', str(script)]), startup_timeout=120)
    with caplog.at_level(logging.DEBUG):
        try:
            assert await client.connect()
            assert not await client.initialize()
        finally:
            await client.close()
    assert client.process.poll() is not None
    assert 'private-marker' not in caplog.text
