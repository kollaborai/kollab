"""Explicit cancellation remains safe while run cleanup races a detached child."""

import asyncio
from pathlib import Path

import pytest

from kollabor_agent.shell_executor import ShellExecutor


@pytest.mark.asyncio
async def test_explicit_cancel_survives_run_cleanup_with_detached_child(tmp_path: Path):
    pidfile = tmp_path / "child.pid"
    executor = ShellExecutor()
    run_task = asyncio.create_task(
        executor.run(f"sleep 30 & echo $! > {pidfile}; exit 0", timeout=60)
    )

    try:
        while executor._current_process is None:
            await asyncio.sleep(0.01)
        process = executor._current_process
        await process.wait()
        assert pidfile.exists()

        await executor.cancel()
        result = await run_task

        assert result.cancelled
    finally:
        if not run_task.done():
            await executor.cancel()
            await run_task
