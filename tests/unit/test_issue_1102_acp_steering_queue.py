"""Regression coverage for steering a forced web queue handoff."""

import asyncio
import json
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import acp
import pytest

from kollabor.llm.acp_bridge import (
    ACPError,
    ACPProfile,
    ACPResult,
    ACPRunner,
    ACPSteeringUnconfirmed,
)
from kollabor.state.web_message_attachments import (
    AttachmentScopeBinding,
    WebMessageAttachmentRegistry,
)
from kollabor.state.web_message_queue import WebMessage, WebMessageQueue
from kollabor.state.web_message_queue_dispatch import WebMessageQueueDispatcher
from kollabor.state.web_message_queue_worker import (
    ConversationIdentity,
    WebMessageQueueWorker,
    WorkerStatus,
)
from kollabor_rpc import RpcCallerContext


@pytest.mark.asyncio
async def test_steering_capable_batch_does_not_cancel_running_turn():
    runner = ACPRunner(ACPProfile("queue-test", (sys.executable,)))
    runner.session_id = "session"
    runner.generation = 3
    runner.initialize_metadata = {"steering": {"supported": True}}
    started = asyncio.Event()
    finish = asyncio.Event()
    cancelled = []
    cancel_called = asyncio.Event()

    async def cancel(*, session_id):
        cancelled.append(session_id)
        cancel_called.set()
        finish.set()

    runner._connection = SimpleNamespace(cancel=cancel)

    async def run_prompt(admission, generation):
        started.set()
        await finish.wait()
        return ACPResult(generation=generation, session_id="session", text="",
                         stop_reason="cancelled", updates=(), end_frame={},
                         turn_id=admission.turn_id, request_id=admission.request_id,
                         source=admission.source, thread_id=admission.thread_id)

    runner._run_prompt = run_prompt
    worker = asyncio.create_task(runner._drain_queue())
    admission = runner.admit("active", request_id="active", source="web")
    try:
        await started.wait()
        begin = asyncio.create_task(runner.begin_queue_handoff_batch(("next",)))
        cancellation = asyncio.create_task(cancel_called.wait())
        done, _ = await asyncio.wait((begin, cancellation), return_when=asyncio.FIRST_COMPLETED)
        assert cancellation not in done, "steering-capable batch cancelled the active turn"
        token = await begin
        assert token is not None
        assert cancelled == []
        assert runner._active_context is not None
    finally:
        finish.set()
        for task in (begin, cancellation):
            if not task.done():
                task.cancel()
        await asyncio.gather(begin, cancellation, return_exceptions=True)
        if admission.future.done() and not admission.future.cancelled():
            admission.future.exception()
        runner._closing = True
        runner._queue_release.set()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_steered_batch_items_are_settled_once_without_queue_copies():
    runner = ACPRunner(ACPProfile("queue-test", (sys.executable,)))
    runner.session_id = "session"
    runner.generation = 3
    runner.initialize_metadata = {"steering": {"supported": True}}
    started = []
    start_active = asyncio.Event()
    finish_active = asyncio.Event()
    steering_calls = []

    async def cancel(*, session_id):
        finish_active.set()

    async def steer(_method, params):
        steering_calls.append(params["prompt"][0]["text"])

    runner._connection = SimpleNamespace(cancel=cancel, ext_method=steer)

    async def run_prompt(admission, generation):
        started.append(admission.request_id)
        runner._active_generation = generation
        runner._active_turn_id = admission.turn_id
        start_active.set()
        await finish_active.wait()
        return ACPResult(generation=generation, session_id="session", text="active",
                         stop_reason="end_turn", updates=(), end_frame={},
                         turn_id=admission.turn_id, request_id=admission.request_id,
                         source=admission.source, thread_id=admission.thread_id)

    runner._run_prompt = run_prompt
    worker = asyncio.create_task(runner._drain_queue())
    active = runner.admit("active", request_id="active", source="web")
    try:
        await start_active.wait()
        token = await runner.begin_queue_handoff_batch(("first", "second"))
        assert token is not None
        assert runner.prepare_queue_handoff_steering(token, "first") is active
        assert await runner.steer("one", origin={"operator": True}) is True
        assert runner.settle_queue_handoff_steering(token, "first", accepted=True)
        assert runner.prepare_queue_handoff_steering(token, "second") is active
        assert await runner.steer("two", origin={"operator": True}) is True
        assert runner.settle_queue_handoff_steering(token, "second", accepted=True)

        assert steering_calls == ["one", "two"]
        assert runner._queue.empty()
        assert runner.finish_queue_handoff_batch(
            token, accepted_count=2, uncertain=False
        ) is True
        finish_active.set()
        await active.future
        assert started == ["active"]
    finally:
        finish_active.set()
        runner._closing = True
        runner._queue_release.set()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_explicit_steering_refusal_stops_then_queues_one_copy():
    runner = ACPRunner(ACPProfile("queue-test", (sys.executable,)))
    runner.session_id = "session"
    runner.generation = 3
    runner.initialize_metadata = {"steering": {"supported": True}}
    started = []
    active_started = asyncio.Event()
    finish_active = asyncio.Event()
    cancel_calls = []

    async def cancel(*, session_id):
        cancel_calls.append(session_id)
        finish_active.set()

    async def refuse(_method, _params):
        raise acp.RequestError(-32601, "steering refused")

    runner._connection = SimpleNamespace(cancel=cancel, ext_method=refuse)

    async def run_prompt(admission, generation):
        started.append(admission.request_id)
        runner._active_generation = generation
        runner._active_turn_id = admission.turn_id
        if admission.request_id == "active":
            active_started.set()
            await finish_active.wait()
            reason = "cancelled"
        else:
            reason = "end_turn"
        return ACPResult(generation=generation, session_id="session", text="",
                         stop_reason=reason, updates=(), end_frame={},
                         turn_id=admission.turn_id, request_id=admission.request_id,
                         source=admission.source, thread_id=admission.thread_id)

    runner._run_prompt = run_prompt
    worker = asyncio.create_task(runner._drain_queue())
    active = runner.admit("active", request_id="active", source="web")
    try:
        await active_started.wait()
        token = await runner.begin_queue_handoff_batch(("forced",))
        assert token is not None
        assert runner.prepare_queue_handoff_steering(token, "forced") is active
        assert await runner.steer("next turn", origin={"operator": True}) is False
        assert runner.settle_queue_handoff_steering(
            token, "forced", accepted=False
        )
        assert await runner.stop_queue_handoff_active(token) is True
        queued = runner.admit(
            "next turn", request_id="forced", source="web",
            queue_handoff_batch=token,
        )
        assert runner.finish_queue_handoff_batch(
            token, accepted_count=1, uncertain=False
        ) is True
        results = await asyncio.gather(
            active.future, queued.future, return_exceptions=True
        )
        assert isinstance(results[0], ACPError)
        assert isinstance(results[1], ACPResult)
        assert results[1].request_id == "forced"
        assert started == ["active", "forced"]
        assert cancel_calls == ["session"]
    finally:
        finish_active.set()
        runner._closing = True
        runner._queue_release.set()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_uncertain_steering_holds_batch_and_never_queues_a_copy():
    runner = ACPRunner(ACPProfile("queue-test", (sys.executable,)))
    runner.session_id = "session"
    runner.generation = 3
    runner.initialize_metadata = {"steering": {"supported": True}}
    active_started = asyncio.Event()
    finish_active = asyncio.Event()
    steering_calls = []

    async def cancel(*, session_id):
        finish_active.set()

    async def lose_receipt(_method, _params):
        steering_calls.append("sent")
        raise TimeoutError("receipt timed out")

    runner._connection = SimpleNamespace(cancel=cancel, ext_method=lose_receipt)

    async def run_prompt(admission, generation):
        runner._active_generation = generation
        runner._active_turn_id = admission.turn_id
        active_started.set()
        await finish_active.wait()
        return ACPResult(generation=generation, session_id="session", text="active",
                         stop_reason="end_turn", updates=(), end_frame={},
                         turn_id=admission.turn_id, request_id=admission.request_id,
                         source=admission.source, thread_id=admission.thread_id)

    runner._run_prompt = run_prompt
    worker = asyncio.create_task(runner._drain_queue())
    active = runner.admit("active", request_id="active", source="web")
    try:
        await active_started.wait()
        token = await runner.begin_queue_handoff_batch(("uncertain",))
        assert token is not None
        assert runner.prepare_queue_handoff_steering(token, "uncertain") is active
        with pytest.raises(ACPSteeringUnconfirmed):
            await runner.steer("maybe delivered", origin={"operator": True})
        assert runner.mark_queue_handoff_in_doubt(token)
        assert runner._queue.empty()
        assert steering_calls == ["sent"]
        assert runner.finish_queue_handoff_batch(
            token, accepted_count=0, uncertain=True
        ) is False
        assert runner._queue_release.is_set() is False
    finally:
        finish_active.set()
        runner._closing = True
        runner._queue_release.set()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


class _SteeringConnection:
    def __init__(self, outcomes=(), on_cancel=None):
        self.outcomes = list(outcomes)
        self.on_cancel = on_cancel
        self.steering = []
        self.cancel_calls = 0

    async def ext_method(self, method, params):
        assert method == "session/steering"
        self.steering.append(params)
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    async def cancel(self, *, session_id):
        assert session_id == "session"
        self.cancel_calls += 1
        if self.on_cancel is not None:
            self.on_cancel.set()

    async def close(self):
        return None


async def _integration_services(tmp_path, connection):
    from kollabor.llm.acp_orchestrator import ACPOrchestrator
    from kollabor.llm.llm_coordinator import LLMService
    from kollabor.state import LocalStateService
    from kollabor_ai.conversation_logger import KollaborConversationLogger
    from kollabor_events import EventBus

    config = MagicMock()
    config.get.side_effect = lambda _key, default=None: default
    event_bus = EventBus()
    llm = LLMService(config, event_bus, MagicMock())
    event_bus.register_service("llm_service", llm)
    llm.api_service.supports_image_input = lambda: True
    logger = KollaborConversationLogger(tmp_path / "conversations")
    logger.reset_session(llm.conversation_logger.session_id)
    llm.conversation_logger = logger
    llm.config._conversations_dir = logger.conversations_dir
    llm.conversation_manager.current_session_id = logger.session_id
    await llm.register_hooks()
    state = LocalStateService(
        llm_service=llm,
        profile_manager=MagicMock(),
        event_bus=event_bus,
    )

    profile = MagicMock()
    profile.get_provider.return_value = "acp"
    profile_manager = MagicMock()
    profile_manager.get_active_profile.return_value = profile
    llm.profile_manager = profile_manager

    runner = ACPRunner(ACPProfile("queue-test", (sys.executable,)))
    runner.session_id = "session"
    runner.generation = 3
    runner.initialize_metadata = {"steering": {"supported": True}}
    runner.capabilities = {"promptCapabilities": {"image": True}}
    runner._connection = connection
    acp_service = ACPOrchestrator(event_bus)
    acp_service._runner = runner
    acp_service._start_completion = lambda _admission: True
    event_bus.register_service("acp_orchestrator", acp_service)
    return state, llm, logger, acp_service, runner


def _acp_result(admission, generation, stop_reason="end_turn"):
    return ACPResult(
        generation=generation,
        session_id="session",
        text=admission.request_id,
        stop_reason=stop_reason,
        updates=(),
        end_frame={"stopReason": stop_reason},
        turn_id=admission.turn_id,
        request_id=admission.request_id,
        source=admission.source,
        thread_id=admission.thread_id,
        history_key=admission.history_key,
    )


@pytest.mark.asyncio
async def test_web_send_now_steers_ordered_batch_and_keeps_attachments_once(tmp_path):
    queue = WebMessageQueue(scope_id="conversation-scope")
    batch_id = queue.new_batch_id()
    first_id, second_id = queue.new_request_id(), queue.new_request_id()
    attachments = WebMessageAttachmentRegistry(
        resolve_scope=lambda _params, _caller: AttachmentScopeBinding(
            queue.scope_id, queue.incarnation
        ),
        validate_owner_id=lambda _binding, _request_id: True,
    )
    attachment_scope = await attachments.bind_scope(
        {}, RpcCallerContext.from_unix_peer(501)
    )
    staged = await attachment_scope.stage(
        attachment_scope.new_operation_id(),
        "image/png",
        b"\x89PNG\r\n\x1a\nsteering-image",
    )
    await queue.enqueue_batch_with_attachments(
        queue.new_operation_id(),
        batch_id,
        (
            WebMessage(
                first_id,
                json.dumps({"text": "first"}).encode(),
                (staged.ref,),
            ),
            WebMessage(second_id, json.dumps({"text": "second"}).encode()),
        ),
        attachment_scope=attachment_scope,
    )

    finish_active = asyncio.Event()
    active_started = asyncio.Event()
    connection = _SteeringConnection(on_cancel=finish_active)
    state, llm, logger, acp_service, runner = await _integration_services(
        tmp_path, connection
    )
    started = []

    async def run_prompt(admission, generation):
        runner._active_generation = generation
        runner._active_turn_id = admission.turn_id
        started.append(admission.request_id)
        if admission.request_id == "active":
            active_started.set()
            await finish_active.wait()
        return _acp_result(admission, generation)

    runner._run_prompt = run_prompt
    active = acp_service.admit("current work", request_id="active", source="web")
    await asyncio.gather(*tuple(acp_service._history_tasks))
    identity = ConversationIdentity(
        llm._current_conversation_uid(), llm.get_conversation_revision()
    )
    worker = WebMessageQueueWorker(
        queue,
        identity,
        state.get_conversation_identity,
        WebMessageQueueDispatcher(state, attachments),
    )
    drain = asyncio.create_task(runner._drain_queue())
    try:
        await active_started.wait()
        result = await worker.dispatch_batch(batch_id, send_now=True)

        assert result.status is WorkerStatus.ADMITTED
        assert [item.request_id for item in result.items] == [first_id, second_id]
        assert [call["prompt"][0]["text"] for call in connection.steering] == [
            "first\n[image1]",
            "second",
        ]
        assert connection.cancel_calls == 0
        assert started == ["active"]
        assert runner._queue.empty()
        assert connection.steering[0]["prompt"][1] == {
            "type": "image",
            "data": "iVBORw0KGgpzdGVlcmluZy1pbWFnZQ==",
            "mimeType": "image/png",
        }

        rows = [json.loads(line) for line in logger.session_file.read_text().splitlines()]
        handoff_rows = [
            row["message"]
            for row in rows
            if row.get("type") == "user"
            and (row.get("message", {}).get("metadata", {}).get("request_id")
                 in {first_id, second_id})
        ]
        assert [row["metadata"]["request_id"] for row in handoff_rows] == [
            first_id,
            second_id,
        ]
        assert handoff_rows[0]["metadata"]["queue_handoff"][
            "source_attachment_refs"
        ] == [staged.ref]
        assert handoff_rows[0]["metadata"]["queue_handoff"]["media_refs"]

        finish_active.set()
        await active.future
        assert started == ["active"]
    finally:
        finish_active.set()
        runner._closing = True
        runner._queue_release.set()
        runner._queue_changed.set()
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
        await acp_service.close()


@pytest.mark.asyncio
async def test_web_send_now_refusal_stops_then_starts_one_next_turn(tmp_path):
    queue = WebMessageQueue(scope_id="conversation-scope")
    batch_id = queue.new_batch_id()
    request_id = queue.new_request_id()
    await queue.enqueue_batch(
        queue.new_operation_id(),
        batch_id,
        (WebMessage(request_id, json.dumps({"text": "next turn"}).encode()),),
    )
    finish_active = asyncio.Event()
    connection = _SteeringConnection(
        (acp.RequestError(-32601, "refused"),), on_cancel=finish_active
    )
    attachments = WebMessageAttachmentRegistry(
        resolve_scope=lambda _params, _caller: AttachmentScopeBinding(
            queue.scope_id, queue.incarnation
        ),
        validate_owner_id=lambda _binding, _request_id: True,
    )
    state, llm, logger, acp_service, runner = await _integration_services(
        tmp_path, connection
    )
    active_started = asyncio.Event()
    next_started = asyncio.Event()
    started = []

    async def run_prompt(admission, generation):
        runner._active_generation = generation
        runner._active_turn_id = admission.turn_id
        started.append(admission.request_id)
        if admission.request_id == "active":
            active_started.set()
            await finish_active.wait()
            return _acp_result(admission, generation, "cancelled")
        next_started.set()
        return _acp_result(admission, generation)

    runner._run_prompt = run_prompt
    active = acp_service.admit("current work", request_id="active", source="web")
    await asyncio.gather(*tuple(acp_service._history_tasks))
    identity = ConversationIdentity(
        llm._current_conversation_uid(), llm.get_conversation_revision()
    )
    worker = WebMessageQueueWorker(
        queue,
        identity,
        state.get_conversation_identity,
        WebMessageQueueDispatcher(state, attachments),
    )
    drain = asyncio.create_task(runner._drain_queue())
    try:
        await active_started.wait()
        result = await worker.dispatch_batch(batch_id, send_now=True)

        assert result.status is WorkerStatus.ADMITTED
        assert [item.request_id for item in result.items] == [request_id]
        assert len(connection.steering) == 1
        assert connection.cancel_calls == 1
        await next_started.wait()
        await runner._active_done.wait()
        results = await asyncio.gather(active.future, return_exceptions=True)
        assert isinstance(results[0], ACPError)
        assert started == ["active", request_id]
        assert runner._queue.empty()
        rows = [json.loads(line) for line in logger.session_file.read_text().splitlines()]
        assert sum(
            row.get("type") == "user"
            and row.get("message", {}).get("metadata", {}).get("request_id") == request_id
            for row in rows
        ) == 1
    finally:
        finish_active.set()
        runner._closing = True
        runner._queue_release.set()
        runner._queue_changed.set()
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
        await acp_service.close()


@pytest.mark.asyncio
async def test_web_send_now_lost_steering_receipt_is_in_doubt_not_resent(tmp_path):
    queue = WebMessageQueue(scope_id="conversation-scope")
    batch_id = queue.new_batch_id()
    request_id = queue.new_request_id()
    await queue.enqueue_batch(
        queue.new_operation_id(),
        batch_id,
        (WebMessage(request_id, json.dumps({"text": "maybe sent"}).encode()),),
    )
    finish_active = asyncio.Event()
    connection = _SteeringConnection((TimeoutError("lost receipt"),))
    attachments = WebMessageAttachmentRegistry(
        resolve_scope=lambda _params, _caller: AttachmentScopeBinding(
            queue.scope_id, queue.incarnation
        ),
        validate_owner_id=lambda _binding, _request_id: True,
    )
    state, llm, _logger, acp_service, runner = await _integration_services(
        tmp_path, connection
    )
    active_started = asyncio.Event()
    started = []

    async def run_prompt(admission, generation):
        runner._active_generation = generation
        runner._active_turn_id = admission.turn_id
        started.append(admission.request_id)
        if admission.request_id == "active":
            active_started.set()
            await finish_active.wait()
        return _acp_result(admission, generation)

    runner._run_prompt = run_prompt
    acp_service.admit("current work", request_id="active", source="web")
    await asyncio.gather(*tuple(acp_service._history_tasks))
    identity = ConversationIdentity(
        llm._current_conversation_uid(), llm.get_conversation_revision()
    )
    worker = WebMessageQueueWorker(
        queue,
        identity,
        state.get_conversation_identity,
        WebMessageQueueDispatcher(state, attachments),
    )
    drain = asyncio.create_task(runner._drain_queue())
    try:
        await active_started.wait()
        result = await worker.dispatch_batch(batch_id, send_now=True)

        assert result.status is WorkerStatus.IN_DOUBT
        assert len(connection.steering) == 1
        assert connection.cancel_calls == 0
        assert runner._queue_handoff_batch is not None
        assert runner._queue_handoff_batch.in_doubt
        assert runner._queue.empty()
        assert started == ["active"]
    finally:
        finish_active.set()
        runner._closing = True
        runner._queue_release.set()
        runner._queue_changed.set()
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
        await acp_service.close()
