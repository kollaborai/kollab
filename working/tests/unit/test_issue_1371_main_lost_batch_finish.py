"""A lost Send Now batch finish pins the worker and does not replay inputs."""

from __future__ import annotations

import asyncio
import json
import sys

import pytest

from kollabor.llm.acp_bridge import ACPProfile, ACPResult, ACPRunner
from kollabor.state.web_message_queue import WebMessage, WebMessageQueue
from kollabor.state.web_message_queue_worker import (
    AdmissionAccepted,
    ConversationIdentity,
    RecordingStatus,
    WebMessageQueueWorker,
    WorkerStatus,
)


class _ACPDaemon:
    async def cancel(self, *, session_id):
        assert session_id == "session-A"

    async def close(self):
        return None


@pytest.mark.asyncio
async def test_lost_batch_finish_keeps_acp_gate_and_never_dispatches_twice():
    queue = WebMessageQueue(scope_id="issue-1371-queue")
    batch_id = queue.new_batch_id()
    request_ids = ("client-B", "client-C")
    payloads = (
        json.dumps({"text": "message B"}).encode(),
        json.dumps({"text": "message C"}).encode(),
    )
    await queue.enqueue_batch(
        queue.new_operation_id(),
        batch_id,
        tuple(WebMessage(request_id, payload) for request_id, payload in zip(request_ids, payloads)),
    )
    identity = ConversationIdentity("conversation-a", 7)
    runner = ACPRunner(ACPProfile("issue-1371-finish", (sys.executable,)))
    runner.session_id = "session-A"
    runner.generation = 7
    runner._connection = _ACPDaemon()
    admitted = []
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
    runner.admit("older D", request_id="older-D", source="web")

    class _Dispatcher:
        def __init__(self):
            self.finish_calls = 0

        async def begin_batch(self, request):
            return await runner.begin_queue_handoff_batch(request.request_ids)

        async def __call__(self, request):
            payload = json.loads(request.payload.decode())
            admission = runner.admit(
                payload["text"],
                request_id=request.request_id,
                source="web",
                queue_handoff_batch=request.batch_lease,
            )
            admitted.append(admission)
            return AdmissionAccepted(
                conversation_uid=request.conversation_uid,
                conversation_revision=request.conversation_revision,
                request_id=request.request_id,
                custody_id=f"acp:{admission.generation}:{admission.turn_id}",
                recording_status=RecordingStatus.RECORDED,
            )

        def finish_batch(self, lease, *, accepted_count, uncertain):
            self.finish_calls += 1
            if self.finish_calls == 1:
                return False
            return runner.finish_queue_handoff_batch(
                lease, accepted_count=accepted_count, uncertain=uncertain
            )

    dispatcher = _Dispatcher()
    worker = WebMessageQueueWorker(queue, identity, lambda: identity, dispatcher)

    result = await worker.dispatch_batch(batch_id, send_now=True)
    blocked = await worker.dispatch_batch(batch_id, send_now=True)

    assert result.status is WorkerStatus.IN_DOUBT
    assert blocked.status is WorkerStatus.IN_DOUBT
    assert [item.request_id for item in admitted] == list(request_ids)
    assert [item.request_id for item in runner._queue._queue] == [
        "client-B",
        "client-C",
        "older-D",
    ]
    assert runner._queue_release.is_set() is False
    assert await worker.close()
    assert dispatcher.finish_calls == 2
    assert runner._queue_release.is_set()

    acp_worker = asyncio.create_task(runner._drain_queue())
    try:
        await asyncio.wait_for(
            asyncio.gather(*(admission.future for admission in admitted)),
            timeout=1,
        )
        assert started == ["client-B", "client-C", "older-D"]
    finally:
        runner._closing = True
        runner._queue_release.set()
        runner._queue_changed.set()
        acp_worker.cancel()
        await asyncio.gather(acp_worker, return_exceptions=True)
