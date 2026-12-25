"""Cancellation remains observable while a failed MCP startup cleans up."""

import asyncio
import sys

import pytest
from test_issue_3467_stdio_client import _command

from kollabor_agent.mcp_integration import MCPServerConnection
from kollabor_agent.mcp_stdio_transport import MCPStdioTransport


@pytest.mark.asyncio
async def test_initialize_cancellation_propagates_during_failed_startup_cleanup(tmp_path, monkeypatch):
    script = tmp_path / 'exit.py'
    script.write_text('import sys\nsys.stdin.readline()\nsys.exit(1)\n')
    entered, release = asyncio.Event(), asyncio.Event()
    original = MCPStdioTransport._shutdown

    async def blocked_shutdown(self, *args):
        entered.set()
        await release.wait()
        await original(self, *args)

    monkeypatch.setattr(MCPStdioTransport, '_shutdown', blocked_shutdown)
    client = MCPServerConnection('fixture', _command([sys.executable, '-u', str(script)]), startup_timeout=120)
    task = None
    try:
        assert await client.connect()
        task = asyncio.create_task(client.initialize())
        await asyncio.wait_for(entered.wait(), 120)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 120)
    finally:
        release.set()
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await client.close()
    assert client.process.poll() is not None
