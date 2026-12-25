import asyncio
import threading

import pytest

from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
async def test_system_info_does_not_block_event_loop_during_git_lookup():
    service = LocalStateService(None, None)
    canary = threading.Event()
    observed = []

    def resolve(_cwd):
        observed.append(canary.wait(timeout=1))
        return "main"

    service._resolve_git_branch = resolve
    task = asyncio.create_task(service.get_system_info())
    await asyncio.sleep(0)
    canary.set()
    result = await task
    assert observed == [True]
    assert result.git_branch == "main"
