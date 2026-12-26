"""Credential removal must exclude all live connections for the same identity."""

import asyncio
import os
import sys

import pytest

import kollabor_agent.mcp_connection_lease as lease_module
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
async def test_forget_guard_blocks_and_cancellation_releases_waiter(tmp_path, monkeypatch):
    registry = MCPConnectionRegistry(tmp_path, "server", "https://one.example/mcp")
    blocked = asyncio.Event()
    original = lease_module.try_lock

    def observe_lock(fd):
        result = original(fd)
        if not result:
            blocked.set()
        return result

    monkeypatch.setattr(lease_module, "try_lock", observe_lock)

    async def remove_again():
        async with registry.forget_guard():
            pytest.fail("A second removal entered while the guard was held")

    async with registry.forget_guard():
        with pytest.raises(MCPConnectionBusy):
            async with registry.connection():
                pass
        blocked.clear()
        task = asyncio.create_task(remove_again())
        await asyncio.wait_for(blocked.wait(), timeout=30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    async with registry.connection():
        pass


@pytest.mark.asyncio
async def test_busy_removal_releases_slots_it_already_checked(tmp_path):
    registry = MCPConnectionRegistry(tmp_path, "server", "https://one.example/mcp")
    first = registry.connection()
    second = registry.connection()
    await first.__aenter__()
    await second.__aenter__()
    try:
        await first.__aexit__(None, None, None)
        with pytest.raises(MCPConnectionBusy):
            async with registry.forget_guard():
                pass
        async with registry.connection():
            pass
    finally:
        await second.__aexit__(None, None, None)


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="requires POSIX symbolic links")
async def test_coordination_refuses_symlinked_slot(tmp_path):
    registry = MCPConnectionRegistry(tmp_path, "server", "https://one.example/mcp")
    async with registry.connection():
        pass
    slot = next(tmp_path.glob("mcp-connections-*/slot-00.lock"))
    slot.unlink()
    target = tmp_path / "unrelated"
    target.write_text("unchanged")
    slot.symlink_to(target)
    with pytest.raises(OSError):
        async with registry.connection():
            pass
    assert target.read_text() == "unchanged"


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
