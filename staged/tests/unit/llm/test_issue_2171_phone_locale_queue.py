"""A phone turn's locale line rides the queue and reaches the model only as injected context (#2171)."""

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from kollabor_agent.queue_processor import QueuedInput
from tests.unit.llm import test_llm_service as service_suite
from tests.unit.llm import test_queue_processor as queue_suite

TOKYO_LINE = "The user is on their phone: time zone Asia/Tokyo, language ja-JP."


class TestPhoneLocaleSubmit(unittest.TestCase):
    setUp = service_suite.TestLLMServiceIntegration.setUp
    _get_config_value = service_suite.TestLLMServiceIntegration._get_config_value

    def _submit(self, **kwargs):
        with (
            patch.object(self.service, "conversation_logger") as logger,
            patch.object(self.service, "_process_queue"),
        ):
            logger.log_user_message = AsyncMock(return_value="test-uuid")
            result = asyncio.run(self.service.process_user_input("what time is it", **kwargs))
        self.assertEqual(result["status"], "queued")
        return self.service.processing_queue.get_nowait()

    def test_phone_locale_rides_the_queued_input(self):
        queued = self._submit(prompt_context=TOKYO_LINE)
        self.assertIsInstance(queued, QueuedInput)
        self.assertEqual(queued.content, "what time is it")
        self.assertEqual(queued.prompt_context, TOKYO_LINE)

    def test_overlong_prompt_context_is_dropped(self):
        queued = self._submit(prompt_context="x" * 257)
        self.assertIsNone(getattr(queued, "prompt_context", None))


class TestPhoneLocaleQueue(unittest.TestCase):
    setUp = queue_suite.TestQueueProcessor.setUp
    tearDown = queue_suite.TestQueueProcessor.tearDown

    def test_locale_is_model_only_context_for_the_phone_turn_alone(self):
        self.processor._execute_llm_turn = AsyncMock(return_value="parent")

        phone_turn = QueuedInput("what time is it", {}, None, prompt_context=TOKYO_LINE)
        self.loop.run_until_complete(self.processor.process_message_batch([phone_turn], "parent"))
        sent = self.add_message_fn.call_args.args[0]
        self.assertEqual(sent.content, "what time is it")
        self.assertEqual(sent.metadata["injected_context"], TOKYO_LINE)

        self.loop.run_until_complete(
            self.processor.process_message_batch(["typed on the computer"], "parent")
        )
        self.assertNotIn("injected_context", self.add_message_fn.call_args.args[0].metadata)
