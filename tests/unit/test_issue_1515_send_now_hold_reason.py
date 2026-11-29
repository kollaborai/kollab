"""Regression coverage for WebUI Send Now cancellation holds (#1515)."""

from __future__ import annotations

import base64
import json

import pytest

from kollabor.state.web_message_queue_runtime import register_web_message_queue_runtime
from kollabor_rpc import RpcServer
from tests.unit.test_web_message_queue_runtime_rpc import _DispatchState, _call


@pytest.mark.asyncio
async def test_send_now_reports_why_a_batch_remains_queued_when_admission_is_held():
    server = RpcServer()
    state = _DispatchState("conversation-a")

    async def cancellation_cleanup_pending(_request):
        return None

    state.begin_queue_handoff_batch = cancellation_cleanup_pending
    runtime = register_web_message_queue_runtime(server, state)
    binding = {"expected_conversation_uid": "conversation-a"}
    minted = (
        await _call(
            server,
            "state.web_queue.allocate_ids",
            {**binding, "item_count": 1},
        )
    )["result"]
    queued = await _call(
        server,
        "state.web_queue.enqueue_batch",
        {
            **binding,
            "operation_id": minted["operation_ids"][0],
            "batch_id": minted["batch_id"],
            "items": [
                {
                    "request_id": minted["request_ids"][0],
                    "payload_b64": base64.b64encode(
                        json.dumps({"text": "queued"}, separators=(",", ":")).encode()
                    ).decode("ascii"),
                }
            ],
        },
    )
    assert queued["error"] is None

    response = await _call(
        server,
        "state.web_queue.send_now",
        {**binding, "id": minted["request_ids"][0]},
    )

    assert response["error"] is None
    assert response["result"] == {
        "found": True,
        "accepted": False,
        "state": "queued",
        "reason": "dispatch_unavailable",
    }
    await runtime.close()
