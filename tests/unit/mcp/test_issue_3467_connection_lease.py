"""Credential removal must exclude all live connections for the same identity."""

import asyncio
import sys

import pytest

from kollabor_agent.mcp_connection_lease import MCPConnectionBusy, MCPConnectionRegistry


@pytest.mark.asyncio
async def test_live_connection_blocks_forget_and_other_identity_is_independent(tmp_path):
    first = MCPConnectionRegistry(tmp_path, "server", "https://one.example/mcp")
    second = MCPConnectionRegistry(tmp_path, "server", "https://two.example/mcp")
    async with first.connection():
        with pytest.raises(MCPConnectionBusy):
            async with first.forget_guard():
                pytest.fail("A live connection must block local credential removal")
        async with second.forget_guard():
            pass
    async with first.forget_guard():
        pass


@pytest.mark.asyncio
async def test_multiple_connections_and_recovery_after_close(tmp_path):
    registry = MCPConnectionRegistry(tmp_path, "server", "https://one.example/mcp")
    async with registry.connection(), registry.connection():
        with pytest.raises(MCPConnectionBusy):
            async with registry.forget_guard():
                pass
    async with registry.forget_guard():
        pass
    async with registry.connection():
        pass


@pytest.mark.asyncio
async def test_separate_process_connection_blocks_forget_until_exit(tmp_path):
    script = """
import asyncio, sys
from pathlib import Path
from kollabor_agent.mcp_connection_lease import MCPConnectionRegistry
async def main():
    registry = MCPConnectionRegistry(Path(sys.argv[1]), 'server', 'https://one.example/mcp')
    async with registry.connection():
        print('ready', flush=True)
        await asyncio.to_thread(sys.stdin.readline)
asyncio.run(main())
"""
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", script, str(tmp_path),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
    )
    assert process.stdout is not None
    assert process.stdin is not None
    try:
        assert (await asyncio.wait_for(process.stdout.readline(), timeout=30)).strip() == b"ready"
        registry = MCPConnectionRegistry(tmp_path, "server", "https://one.example/mcp")
        with pytest.raises(MCPConnectionBusy):
            async with registry.forget_guard():
                pass
    finally:
        process.stdin.write(b"\n")
        await process.stdin.drain()
        process.stdin.close()
        assert await asyncio.wait_for(process.wait(), timeout=30) == 0
    async with registry.forget_guard():
        pass
