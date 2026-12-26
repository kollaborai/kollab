"""Late removal stops must not affect a later MCP connection."""

import asyncio
import sys

import pytest

from kollabor_agent.mcp_connection_lease import MCPConnectionBusy, MCPConnectionRegistry


@pytest.mark.asyncio
async def test_expired_stop_cannot_run_after_a_new_connection(tmp_path):
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", "https://fixture.invalid/mcp")
    operations = []

    async def drain(operation_id):
        operations.append(operation_id)
        async with registry.stop_guard(operation_id):
            pass

    async with registry.forget_guard(drain=drain):
        pass
    async with registry.connection():
        with pytest.raises(ValueError, match="expired"):
            async with registry.stop_guard(operations[0]):
                pytest.fail("A late stop entered after its owner exited")

    async def new_drain(operation_id):
        assert operation_id != operations[0]
        with pytest.raises(ValueError, match="expired"):
            async with registry.stop_guard(operations[0]):
                pytest.fail("A previous stop entered under a new owner")
        async with registry.stop_guard(operation_id):
            pass

    async with registry.forget_guard(drain=new_drain):
        pass


@pytest.mark.asyncio
async def test_inflight_stop_blocks_connections_and_edits_after_owner_exit(tmp_path):
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", "https://fixture.invalid/mcp")
    other = MCPConnectionRegistry(tmp_path / "oauth", "other", "https://fixture.invalid/mcp")
    started, release = asyncio.Event(), asyncio.Event()
    pending = None
    operations = []

    async def stop(operation_id):
        async with registry.stop_guard(operation_id):
            started.set()
            await release.wait()

    async def drain(operation_id):
        nonlocal pending
        operations.append(operation_id)
        pending = asyncio.create_task(stop(operation_id))
        await asyncio.wait_for(started.wait(), 30)
        raise TimeoutError("fixture RPC timed out")

    try:
        with pytest.raises(TimeoutError, match="fixture RPC timed out"):
            async with registry.forget_guard(drain=drain):
                pytest.fail("Timed-out removal must not enter deletion")
        with pytest.raises(MCPConnectionBusy):
            await registry.acquire()
        with pytest.raises(MCPConnectionBusy):
            with registry.try_definition_change():
                pass
        with pytest.raises(MCPConnectionBusy):
            async with registry.forget_guard():
                pass
        async def next_drain(_operation_id):
            pytest.fail("A new owner must not replace an active stop")

        with pytest.raises(MCPConnectionBusy):
            async with registry.forget_guard(drain=next_drain):
                pass
        async with other.connection():
            pass
    finally:
        release.set()
        if pending is not None:
            await asyncio.gather(pending)
    with pytest.raises(ValueError, match="expired"):
        async with registry.stop_guard(operations[0]):
            pytest.fail("The old owner must not authorize another stop")
    async with registry.connection():
        pass


@pytest.mark.asyncio
async def test_stop_lock_in_another_process_survives_owner_exit(tmp_path):
    root = tmp_path / "oauth"
    registry = MCPConnectionRegistry(root, "fixture", "https://fixture.invalid/mcp")
    program = """
import asyncio, sys
from pathlib import Path
from kollabor_agent.mcp_connection_lease import MCPConnectionRegistry
async def main():
    registry = MCPConnectionRegistry(Path(sys.argv[1]), 'fixture', 'https://fixture.invalid/mcp')
    operation = (await asyncio.to_thread(sys.stdin.readline)).strip()
    async with registry.stop_guard(operation):
        print('stopping', flush=True)
        await asyncio.to_thread(sys.stdin.readline)
asyncio.run(main())
"""
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", program, str(root), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
    )
    assert process.stdin is not None and process.stdout is not None

    async def drain(operation_id):
        process.stdin.write((operation_id + "\n").encode())
        await process.stdin.drain()
        assert await asyncio.wait_for(process.stdout.readline(), 30) == b"stopping\n"
        raise TimeoutError("fixture RPC timed out")

    try:
        with pytest.raises(TimeoutError):
            async with registry.forget_guard(drain=drain):
                pytest.fail("Timed-out removal must not enter deletion")
        with pytest.raises(MCPConnectionBusy):
            await registry.acquire()
    finally:
        if process.returncode is None:
            process.stdin.write(b"finish\n")
            await process.stdin.drain()
            assert await asyncio.wait_for(process.wait(), 30) == 0
    async with registry.connection():
        pass
