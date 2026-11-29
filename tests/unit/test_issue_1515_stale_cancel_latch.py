"""Regression coverage for cancellations that outlive their queue drain."""

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from kollabor.llm.llm_coordinator import LLMService
from kollabor.llm.queue_handoff import QueueHandoffContext
from kollabor.user_input_source import UserInputSource
from kollabor_agent.queue_processor import QueueProcessor, TaggedInput


class TestIssue1515StaleCancelLatch(unittest.IsolatedAsyncioTestCase):
    def _make_coordinator(
        self, cancel_origin: str, *, supersede_with_human_stop: bool = False
    ):
        config = MagicMock()
        config.get.side_effect = lambda _key, default=None: default
        event_bus = MagicMock()
        service_ref = None

        async def dispatch_input(_event_type, data, source):
            if "message_pre_displayed" not in data:
                return {}
            result = await service_ref.process_user_input(
                data["message"],
                pre_displayed=data["message_pre_displayed"],
                request_id=data["request_id"],
                thread_id=data["thread_id"],
                origin_context=data["origin_context"],
                queue_handoff=data["queue_handoff"],
                queue_handoff_batch=data["queue_handoff_batch"],
                force_next_turn=data["force_next_turn"],
                force_reservation=data["force_reservation"],
                force_gate_token=data["force_gate_token"],
                operator_source=source,
            )
            return {
                "main": {
                    "hook_results": [
                        {
                            "hook_key": "llm_core.process_user_input",
                            "success": True,
                            "result": result,
                        }
                    ]
                }
            }

        event_bus.emit_with_hooks = AsyncMock(side_effect=dispatch_input)
        renderer = MagicMock()
        service = LLMService(config=config, event_bus=event_bus, renderer=renderer)
        service_ref = service
        processor = service._queue_processor
        self.assertIsInstance(processor, QueueProcessor)

        service.conversation_manager = SimpleNamespace(
            conversation_uid="conversation-a"
        )
        service._conversation_revision = 4
        service.message_display_service = SimpleNamespace(
            display_user_message=MagicMock(),
            display_system_message=MagicMock(),
            display_cancellation_message=MagicMock(),
        )
        processor.message_display_service = service.message_display_service
        service.publish_cursor = MagicMock()
        service.api_service.cancel_current_request = MagicMock()
        service.tool_executor = None
        service._cancel_open_prompts = MagicMock()

        background_tasks: list[asyncio.Task] = []

        def start_task(factory, *, name):
            task = asyncio.create_task(factory(), name=name)
            background_tasks.append(task)
            return task

        service.create_background_task = start_task

        row_number = 0

        async def append_user_message(
            _content, *, parent_uuid, message_metadata, queue_transaction
        ):
            nonlocal row_number
            row_number += 1
            row_uuid = f"history-{row_number}"
            row = {
                "uuid": row_uuid,
                "parentUuid": parent_uuid,
                "message": {"metadata": message_metadata},
            }
            if queue_transaction["prepare"](row_uuid, row) is not True:
                raise RuntimeError("queue handoff admission was refused")
            queue_transaction["finalize"](row_uuid, row)
            return row_uuid

        service.conversation_logger = SimpleNamespace(
            log_user_message=append_user_message
        )

        cancelled = asyncio.Event()
        later_turn = asyncio.Event()
        batches: list[tuple[str, ...]] = []

        async def process_batch(messages):
            request_ids = tuple(
                request_id
                for message in messages
                for request_id in getattr(message, "request_ids", ())
            )
            batches.append(request_ids)
            if len(batches) == 1:
                generation = service.cancel_current_request(origin=cancel_origin)
                self.assertIsNotNone(generation)
                if supersede_with_human_stop:
                    newer_generation = service.cancel_current_request(origin="human")
                    self.assertGreater(newer_generation, generation)
                cancelled.set()
            else:
                later_turn.set()
            processor.turn_completed = True

        async def continue_turn():
            processor.turn_completed = True

        service._process_message_batch = process_batch
        service._continue_conversation = continue_turn

        async def cancel_first_turn():
            await processor.enqueue("interrupted turn")
            await service._process_queue()
            self.assertTrue(cancelled.is_set())

        return service, processor, background_tasks, batches, later_turn, cancel_first_turn

    @staticmethod
    def _handoff(request_id: str, *, force_send: bool) -> QueueHandoffContext:
        return QueueHandoffContext(
            request_id=request_id,
            conversation_uid="conversation-a",
            conversation_revision=4,
            images=(),
            attempt_id=f"attempt-{request_id}",
            force_send=force_send,
            queue_scope_id="queue-scope",
            queue_incarnation="queue-incarnation",
            batch_id=f"batch-{request_id}",
            claim_id=f"claim-{request_id}",
        )

    async def test_later_ordinary_queue_input_reaches_a_turn(self):
        (
            service,
            processor,
            background_tasks,
            batches,
            later_turn,
            cancel_first_turn,
        ) = self._make_coordinator("external")
        with self.assertLogs("kollabor_agent.queue_processor", level="INFO") as logs:
            await cancel_first_turn()
        self.assertTrue(
            any(
                "Processing cancelled (origin=external, generation=1)" in entry
                for entry in logs.output
            )
        )
        self.assertFalse(processor.cancel_processing)
        # A direct external write can still arrive while no drain is active.
        processor.cancel_processing = True

        result = await service.submit_human_input(
            "ordinary follow-up",
            source=UserInputSource.STATE_RPC,
            request_id="ordinary-follow-up",
            queue_handoff=self._handoff(
                "ordinary-follow-up", force_send=False
            ),
        )
        self.assertEqual(result["status"], "queued")
        await background_tasks[-1]

        self.assertTrue(later_turn.is_set())
        self.assertEqual(batches[-1], ("ordinary-follow-up",))

    async def test_later_send_now_reaches_a_turn_after_remote_stop(self):
        (
            service,
            processor,
            background_tasks,
            batches,
            later_turn,
            cancel_first_turn,
        ) = self._make_coordinator("remote_task")
        with self.assertLogs("kollabor_agent.queue_processor", level="INFO") as logs:
            await cancel_first_turn()
        self.assertTrue(
            any(
                "Processing cancelled (origin=remote_task, generation=1)" in entry
                for entry in logs.output
            )
        )
        self.assertFalse(processor.cancel_processing)
        # A late remote token must not make Send Now refuse an idle processor.
        processor.request_cancellation(origin="remote_task")

        handoff = self._handoff("send-now-follow-up", force_send=True)
        result = await service.submit_forced_queue_handoff_input(
            "send now follow-up", handoff
        )
        self.assertEqual(result["status"], "queued")
        await background_tasks[-1]

        self.assertTrue(later_turn.is_set())
        self.assertEqual(batches[-1], ("send-now-follow-up",))

    async def test_native_plugin_send_now_clears_idle_external_cancellation(self):
        (
            service,
            processor,
            background_tasks,
            batches,
            later_turn,
            cancel_first_turn,
        ) = self._make_coordinator("remote_task")
        await cancel_first_turn()
        processor.cancel_processing = True
        processor.processing_queue.put_nowait(
            TaggedInput(
                "plugin send now",
                ("plugin-send-now",),
                stream_origin="plugin",
            )
        )

        result = await service.send_now_native_plugin_input("plugin-send-now")
        self.assertEqual(
            result,
            {"found": True, "accepted": True, "state": "queued"},
        )
        await background_tasks[-1]

        self.assertTrue(later_turn.is_set())
        self.assertEqual(batches[-1], ("plugin-send-now",))

    async def test_remote_stop_cannot_clear_a_newer_human_stop(self):
        (
            _service,
            processor,
            background_tasks,
            _batches,
            _later_turn,
            cancel_first_turn,
        ) = self._make_coordinator(
            "remote_task", supersede_with_human_stop=True
        )
        with self.assertLogs("kollabor_agent.queue_processor", level="INFO") as logs:
            await cancel_first_turn()

        self.assertTrue(
            any(
                "Processing cancelled (origin=human, generation=2)" in entry
                for entry in logs.output
            )
        )
        self.assertTrue(processor.cancel_processing)
        self.assertEqual(processor.cancel_origin, "human")
        self.assertEqual(processor.cancel_generation, 2)
        if background_tasks:
            await asyncio.gather(*background_tasks)


if __name__ == "__main__":
    unittest.main()
