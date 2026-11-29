"""Regression coverage for stale queue cancellation latches (#1515)."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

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
