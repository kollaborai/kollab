"""The current ACP queue gate puts forced inputs before older work once."""

import asyncio
import sys

import pytest

from kollabor.llm.acp_bridge import ACPProfile, ACPResult, ACPRunner


class _ACPDaemon:
    async def cancel(self, *, session_id):
        assert session_id == "session-A"

    async def close(self):
        return None


@pytest.mark.asyncio
async def test_forced_b_and_c_run_once_before_older_d():
    runner = ACPRunner(ACPProfile("issue-1371-order", (sys.executable,)))
    runner.session_id = "session-A"
    runner.generation = 7
    runner._connection = _ACPDaemon()
    started = []

    async def run_prompt(admission, generation):
        started.append(admission.request_id)
        return ACPResult(
            generation=generation,
            session_id="session-A",
            text=admission.request_id,
            stop_reason="end_turn",
            updates=(),
            end_frame={"stopReason": "end_turn"},
            turn_id=admission.turn_id,
            request_id=admission.request_id,
            source=admission.source,
            thread_id=admission.thread_id,
        )

    runner._run_prompt = run_prompt
    older_d = runner.admit("older D", request_id="older-D", source="web")
    batch = await runner.begin_queue_handoff_batch(("client-B", "client-C"))
    assert batch is not None
    forced_b = runner.admit(
        "message B",
        request_id="client-B",
        source="web",
        queue_handoff_batch=batch,
    )
    forced_c = runner.admit(
        "message C",
        request_id="client-C",
        source="web",
        queue_handoff_batch=batch,
    )

    assert [item.request_id for item in runner._queue._queue] == [
        "client-B",
        "client-C",
        "older-D",
    ]
    assert runner.finish_queue_handoff_batch(
        batch, accepted_count=2, uncertain=False
    ) is True
    worker = asyncio.create_task(runner._drain_queue())
    try:
        results = await asyncio.wait_for(
            asyncio.gather(forced_b.future, forced_c.future, older_d.future),
            timeout=1,
        )

        assert [result.request_id for result in results] == [
            "client-B",
            "client-C",
            "older-D",
        ]
        assert started == ["client-B", "client-C", "older-D"]
    finally:
        runner._closing = True
        runner._queue_release.set()
        runner._queue_changed.set()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
