"""An ambiguous ACP cancel leaves Send Now held and cannot resend its input."""

import asyncio
import sys
from types import SimpleNamespace

import pytest

from kollabor.llm.acp_bridge import ACPError, ACPProfile, ACPRunner


class _ACPDaemon:
    def __init__(self):
        self.cancel_calls = 0

    async def cancel(self, *, session_id):
        assert session_id == "session-A"
        self.cancel_calls += 1
        raise ConnectionError("cancel response was lost")

    async def close(self):
        return None


@pytest.mark.asyncio
async def test_ambiguous_cancel_does_not_admit_or_resend_send_now_input():
    runner = ACPRunner(ACPProfile("issue-1371-ambiguous", (sys.executable,)))
    runner.session_id = "session-A"
    runner.generation = 7
    daemon = _ACPDaemon()
    runner._connection = daemon
    runner.admit("older D", request_id="older-D", source="web")
    owner_started = asyncio.Event()

    async def active_owner():
        owner_started.set()
        await asyncio.Event().wait()

    owner_task = asyncio.create_task(active_owner())
    await owner_started.wait()
    runner._active_context = SimpleNamespace(request_id="active-A", turn_id=12)
    runner._active_rpc_task = owner_task
    runner._active_done.clear()

    try:
        with pytest.raises(ACPError, match="outcome is uncertain"):
            await runner.begin_queue_handoff_batch(("client-B",))

        held = runner._queue_handoff_batch
        assert held is not None
        assert held.in_doubt is True
        assert daemon.cancel_calls == 1
        assert [item.request_id for item in runner._queue._queue] == ["older-D"]
        assert runner._queue_release.is_set() is False
        assert await runner.begin_queue_handoff_batch(("client-B",)) is None
        with pytest.raises(ACPError, match="held for a forced batch"):
            runner.admit("message B", request_id="client-B", source="web")
        assert [item.request_id for item in runner._queue._queue] == ["older-D"]
        assert daemon.cancel_calls == 1
    finally:
        owner_task.cancel()
        await asyncio.gather(owner_task, return_exceptions=True)
