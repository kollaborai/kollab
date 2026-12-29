"""Regression coverage for stale queue cancellation latches (#1515)."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from kollabor.llm.llm_coordinator import LLMService
from kollabor_agent.queue_processor import QueueProcessor, TaggedInput


def _processor() -> QueueProcessor:
    discovery_complete = asyncio.Event()
    discovery_complete.set()
    return QueueProcessor(
        conversation_history=[],
        session_stats={},
        stats={},
        queue_metrics={"total_enqueue_attempts": 0, "total_enqueue_successes": 0},
        task_config=SimpleNamespace(
            queue=SimpleNamespace(
                overflow_strategy="drop_oldest",
                log_queue_events=False,
                enable_queue_metrics=False,
                block_timeout=None,
            )
        ),
        api_service=AsyncMock(),
        tool_executor=MagicMock(),
        response_parser=MagicMock(),
        message_display_service=MagicMock(),
        renderer=MagicMock(),
        config=MagicMock(),
        event_bus=MagicMock(),
        conversation_logger=AsyncMock(),
        streaming_handler=MagicMock(),
        native_tools_handler=SimpleNamespace(
            tools=None,
            tool_calling_enabled=False,
            discovery_complete=discovery_complete,
        ),
        add_message_fn=MagicMock(),
        max_queue_size=4,
    )


def test_next_admitted_input_runs_after_idle_external_cancellation(caplog):
    processor = _processor()
    processor.turn_completed = True
    processor.request_cancellation(origin="external")
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(processor.enqueue(TaggedInput("next message", ())))
        processed = []

        async def process_batch(messages):
            processed.extend(messages)

        with caplog.at_level(logging.INFO, logger="kollabor_agent.queue_processor"):
            loop.run_until_complete(
                processor.process_queue(MagicMock(), process_batch, lambda: None)
            )

        assert len(processed) == 1
        assert isinstance(processed[0], TaggedInput)
        assert processed[0].content == "next message"
        assert "Cleared stale cancellation latch" in caplog.text
        assert "origin=external generation=1" in caplog.text
        assert "Processing cancelled by user" not in caplog.text
    finally:
        loop.close()


def test_cancellation_log_names_remote_task_origin_and_generation(caplog):
    processor = _processor()
    generation = processor.request_cancellation(origin="remote_task")
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(processor.enqueue(TaggedInput("queued", ())))

        async def process_batch(_messages):
            return None

        with caplog.at_level(logging.INFO, logger="kollabor_agent.queue_processor"):
            loop.run_until_complete(
                processor.process_queue(MagicMock(), process_batch, lambda: None)
            )

        assert "Processing cancelled; origin=remote_task" in caplog.text
        assert f"generation={generation}" in caplog.text
    finally:
        loop.close()


def _handoff_service(processor: QueueProcessor) -> LLMService:
    service = object.__new__(LLMService)
    service._queue_processor = processor
    service._queue_handoff_batch_lease = None
    service._acp_queue_handoff_batch_lease = None
    service.conversation_manager = SimpleNamespace(conversation_uid="conversation")
    service._conversation_revision = 0
    service.event_bus = SimpleNamespace(get_service=lambda _name: None)
    service._active_acp = lambda: None
    service._profile_selects_acp = lambda: (False, None)
    return service


def test_send_now_admission_retires_idle_external_cancellation():
    processor = _processor()
    processor.request_cancellation(origin="external")
    service = _handoff_service(processor)

    async def scenario():
        lease = await service.begin_queue_handoff_batch(
            conversation_uid="conversation",
            conversation_revision=0,
            queue_scope_id="scope",
            queue_incarnation="incarnation",
            batch_id="batch",
            claim_id="claim",
            request_ids=("request",),
        )
        assert lease is not None
        assert processor.cancel_processing is False
        assert processor.cancel_origin is None
        for reservation in lease.reservations:
            if reservation is not None:
                processor.release_admission_slot(reservation)
        processor.end_forced_send(lease.gate_token)

    asyncio.run(scenario())


def test_send_now_waits_for_remote_cancellation_cleanup_before_admission():
    processor = _processor()
    generation = processor.request_cancellation(origin="remote_task")
    service = _handoff_service(processor)
    cleanup_ready = False
    service.remote_task_cancellation_ready = lambda current, *, task_id=None: (
        current == generation and cleanup_ready
    )

    async def scenario():
        nonlocal cleanup_ready
        arguments = {
            "conversation_uid": "conversation",
            "conversation_revision": 0,
            "queue_scope_id": "scope",
            "queue_incarnation": "incarnation",
            "batch_id": "batch",
            "claim_id": "claim",
            "request_ids": ("request",),
        }
        assert await service.begin_queue_handoff_batch(**arguments) is None
        assert processor.cancel_processing is True
        assert processor.cancel_origin == "remote_task"

        cleanup_ready = True
        lease = await service.begin_queue_handoff_batch(**arguments)
        assert lease is not None
        assert processor.cancel_processing is False
        assert processor.cancel_origin is None
        for reservation in lease.reservations:
            if reservation is not None:
                processor.release_admission_slot(reservation)
        processor.end_forced_send(lease.gate_token)

    asyncio.run(scenario())
