"""Regression coverage for stale queue cancellation latches (#1515)."""

from __future__ import annotations

import logging
from unittest.mock import MagicMock

from kollabor_agent.queue_processor import TaggedInput
from tests.unit.llm.test_queue_processor import TestQueueProcessor as _QueueProcessorFixture
_QueueProcessorFixture.__test__ = False


def test_next_admitted_input_runs_after_idle_external_cancellation(caplog):
    fixture = _QueueProcessorFixture()
    fixture.setUp()
    try:
        processor = fixture.processor
        processor.request_cancellation(origin="external")
        fixture.loop.run_until_complete(processor.enqueue(TaggedInput("next message", ())))
        processed = []

        async def process_batch(messages):
            processed.extend(messages)

        with caplog.at_level(logging.INFO, logger="kollabor_agent.queue_processor"):
            fixture.loop.run_until_complete(
                processor.process_queue(
                    MagicMock(), process_batch, lambda: None
                )
            )

        assert len(processed) == 1
        assert isinstance(processed[0], TaggedInput)
        assert processed[0].content == "next message"
        assert "stale cancellation" in caplog.text
        assert "external" in caplog.text
        assert "generation 1" in caplog.text
    finally:
        fixture.tearDown()
