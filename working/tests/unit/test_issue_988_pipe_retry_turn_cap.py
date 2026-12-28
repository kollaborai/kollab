"""Pipe request caps count timeout retries as provider requests."""

from unittest.mock import AsyncMock

import pytest

import tests.unit.llm.test_queue_processor as queue_processor_tests


def test_pipe_request_cap_does_not_retry_after_last_allowed_request():
    fixture = queue_processor_tests.TestQueueProcessor()
    fixture.setUp()
    try:
        processor = fixture.processor
        processor.pipe_turn_limit = 1
        provider_request = AsyncMock(side_effect=TimeoutError("read timeout"))
        processor._goal_scoped_call_llm = provider_request

        with pytest.raises(TimeoutError, match="read timeout"):
            fixture.loop.run_until_complete(
                processor._call_llm_retry_once_on_timeout()
            )

        assert provider_request.await_count == 1
        assert processor.pipe_turn_count == 1
        assert processor.pipe_turn_limit_reached is True
    finally:
        fixture.tearDown()
