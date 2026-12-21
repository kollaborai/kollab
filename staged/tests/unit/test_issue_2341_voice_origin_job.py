"""Dictated chat request failures belong to the Default job (#2341)."""

from kollabor_events import EventType
from tests.unit.llm.test_queue_processor import TestQueueProcessor as _BaseQueueFixture
from tests.unit.llm.voice_admission_helpers import (
    make_voice_origin_context,
    revoke_voice_admission_context,
)


class _QueueFixture(_BaseQueueFixture):
    __test__ = False


del _BaseQueueFixture


def test_voice_origin_chat_request_error_is_tagged_as_default_job():
    fixture = _QueueFixture()
    fixture.setUp()
    context = make_voice_origin_context()
    fixture.streaming_handler.call_llm.side_effect = RuntimeError(
        "Rate limit exceeded."
    )

    try:
        fixture.loop.run_until_complete(
            fixture.processor._execute_llm_turn_inner(
                user_message_provided=True,
                current_parent_uuid="turn",
                execution_context=context,
            )
        )
        errors = [
            call.args[1]
            for call in fixture.event_bus.emit_with_hooks.await_args_list
            if call.args[0] == EventType.LLM_REQUEST_ERROR
        ]
        assert len(errors) == 1
        assert errors[0]["job"] == "default"
    finally:
        revoke_voice_admission_context(context)
        fixture.tearDown()
