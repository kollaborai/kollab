"""Credential removal blocks new connections while existing ones stop."""

import asyncio
import sys

import pytest

from kollabor_agent.mcp_connection_lease import MCPConnectionBusy, MCPConnectionRegistry


@pytest.mark.asyncio
async def test_forget_gate_blocks_new_connections_while_drain_releases_old_ones(tmp_path):
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", "https://fixture.invalid/mcp")
    other = MCPConnectionRegistry(tmp_path / "oauth", "other", "https://fixture.invalid/mcp")
    old = await registry.acquire()
    called = []

    async def drain(_operation_id):
        called.append(True)
        with pytest.raises(MCPConnectionBusy):
            await registry.acquire()
        async with other.connection():
            pass
        old.close()

    async with registry.forget_guard(drain=drain):
        assert called == [True]
        with pytest.raises(MCPConnectionBusy):
            await registry.acquire()
    async with registry.connection():
        pass


@pytest.mark.asyncio
async def test_forget_refuses_removal_when_drain_leaves_a_connection(tmp_path):
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", "https://fixture.invalid/mcp")
    old = await registry.acquire()
    try:
        async def drain(_operation_id):
            pass

        with pytest.raises(MCPConnectionBusy):
            async with registry.forget_guard(drain=drain):
                pytest.fail("Removal entered while an old connection was still active")
    finally:
        old.close()
    async with registry.forget_guard():
        pass


@pytest.mark.asyncio
async def test_failed_drain_does_not_enter_removal_and_releases_gate(tmp_path):
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", "https://fixture.invalid/mcp")

    async def drain(_operation_id):
        raise ValueError("fixture stop failed")

    with pytest.raises(ValueError, match="fixture stop failed"):
        async with registry.forget_guard(drain=drain):
            pytest.fail("A failed drain must not reach removal")
    async with registry.connection():
        pass


@pytest.mark.asyncio
async def test_drain_waits_for_a_separate_process_connection(tmp_path):
    root = tmp_path / "oauth"
    registry = MCPConnectionRegistry(root, "fixture", "https://fixture.invalid/mcp")
    program = """
import asyncio, sys
from pathlib import Path
from kollabor_agent.mcp_connection_lease import MCPConnectionRegistry
async def main():
    registry = MCPConnectionRegistry(Path(sys.argv[1]), 'fixture', 'https://fixture.invalid/mcp')
    async with registry.connection():
        print('connected', flush=True)
        await asyncio.to_thread(sys.stdin.readline)
asyncio.run(main())
"""
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", program, str(root), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
    )
    assert process.stdin is not None and process.stdout is not None
    try:
        assert await asyncio.wait_for(process.stdout.readline(), 30) == b"connected\n"

        async def drain(_operation_id):
            with pytest.raises(MCPConnectionBusy):
                await registry.acquire()
            process.stdin.write(b"stop\n")
            await process.stdin.drain()
            assert await asyncio.wait_for(process.wait(), 30) == 0

        async with registry.forget_guard(drain=drain):
            with pytest.raises(MCPConnectionBusy):
                await registry.acquire()
    finally:
        if process.returncode is None:
            process.stdin.write(b"stop\n")
            await process.stdin.drain()
            await asyncio.wait_for(process.wait(), 30)


@pytest.mark.asyncio
async def test_cancelled_drain_releases_gate_without_removing_credentials(tmp_path):
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", "https://fixture.invalid/mcp")
    entered = asyncio.Event()
    finish = asyncio.Event()
    finished = asyncio.Event()

    async def drain(_operation_id):
        entered.set()
        await finish.wait()
        finished.set()

    async def remove():
        async with registry.forget_guard(drain=drain):
            pytest.fail("A cancelled drain must not reach removal")

    task = asyncio.create_task(remove())
    try:
        await asyncio.wait_for(entered.wait(), 30)
        with pytest.raises(MCPConnectionBusy):
            await registry.acquire()
        task.cancel()
        with pytest.raises(MCPConnectionBusy):
            await registry.acquire()
        assert not task.done()
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert finished.is_set()
    finally:
        finish.set()
        await asyncio.gather(task, return_exceptions=True)
    async with registry.connection():
        pass
