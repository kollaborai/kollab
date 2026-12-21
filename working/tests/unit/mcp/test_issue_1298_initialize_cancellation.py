"""Regression tests for cancellation during failed MCP startup cleanup."""

import asyncio
import subprocess
import sys

import pytest

from kollabor_agent.mcp_integration import MCPRequestInterruptedError, MCPServerConnection


def test_initialize_cancellation_propagates_while_waiting_for_stderr(tmp_path, monkeypatch):
    server = tmp_path / "exit.py"
    server.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
    draining = asyncio.Event()
    connection = None

    async def blocked_drain(_stream):
        draining.set()
        await asyncio.Event().wait()

    async def failed_request(_request, *, timeout):
        assert connection is not None and connection.process is not None
        await connection.process.wait()
        raise MCPRequestInterruptedError("server exited")

    async def run():
        nonlocal connection
        connection = MCPServerConnection(
            "cancel",
            subprocess.list2cmdline([sys.executable, str(server)]),
        )
        monkeypatch.setattr(connection, "_drain_stderr", blocked_drain)
        monkeypatch.setattr(connection, "_send_request", failed_request)
        assert await connection.connect()
        await draining.wait()
        initializing = asyncio.create_task(connection.initialize())
        assert connection.process is not None
        await connection.process.wait()
        await asyncio.sleep(0)
        initializing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await initializing
        await connection.close()

    asyncio.run(run())
