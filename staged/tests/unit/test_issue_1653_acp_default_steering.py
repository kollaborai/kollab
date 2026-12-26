"""Regression coverage for default steering of plain WebUI queue messages."""

from __future__ import annotations

import asyncio
import json
import sys
from unittest.mock import MagicMock

import acp
import pytest

from kollabor.llm.acp_bridge import ACPError, ACPProfile, ACPResult, ACPRunner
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


class _Connection:
    def __init__(self, on_cancel):
        self.on_cancel = on_cancel
        self.steering = []
        self.cancel_calls = 0

    async def ext_method(self, method, params):
        assert method == "session/steering"
        self.steering.append(params)

    async def cancel(self, *, session_id):
        assert session_id == "session"
        self.cancel_calls += 1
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
        end_frame={"stopReason": "end_turn"},
        turn_id=admission.turn_id,
        request_id=admission.request_id,
        source=admission.source,
        thread_id=admission.thread_id,
        history_key=admission.history_key,
    )


@pytest.mark.asyncio
async def test_plain_web_queue_send_steers_active_turn_by_default(tmp_path):
    queue = WebMessageQueue(scope_id="conversation-scope")
    batch_id = queue.new_batch_id()
    request_id = queue.new_request_id()
    await queue.enqueue_batch(
        queue.new_operation_id(),
        batch_id,
        (WebMessage(request_id, json.dumps({"text": "follow up"}).encode()),),
    )
    attachments = WebMessageAttachmentRegistry(
        resolve_scope=lambda _params, _caller: AttachmentScopeBinding(
            queue.scope_id, queue.incarnation
        ),
        validate_owner_id=lambda _binding, _request_id: True,
    )
    finish_active = asyncio.Event()
    active_started = asyncio.Event()
    connection = _Connection(on_cancel=finish_active)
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
        result = await worker.dispatch_batch(batch_id, send_now=False)

        assert result.status is WorkerStatus.ADMITTED
        assert [item.request_id for item in result.items] == [request_id]
        assert [call["prompt"][0]["text"] for call in connection.steering] == [
            "follow up"
        ]
        assert connection.cancel_calls == 0
        assert started == ["active"]
        assert runner._queue.empty()
        rows = [json.loads(line) for line in logger.session_file.read_text().splitlines()]
        assert sum(
            row.get("type") == "user"
            and row.get("message", {}).get("metadata", {}).get("request_id")
            == request_id
            for row in rows
        ) == 1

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


class _LostReceiptConnection(_Connection):
    async def ext_method(self, method, params):
        await super().ext_method(method, params)
        raise ConnectionError("receipt lost")


class _RefusedSteeringConnection(_Connection):
    async def ext_method(self, method, params):
        assert method == "session/steering"
        raise acp.RequestError(-32601, "steering refused")


@pytest.mark.asyncio
async def test_plain_send_with_lost_receipt_does_not_hold_later_turns(tmp_path):
    """Only the uncertain message stays in doubt; the harness queue goes on."""
    queue = WebMessageQueue(scope_id="conversation-scope")
    batch_id = queue.new_batch_id()
    request_id = queue.new_request_id()
    await queue.enqueue_batch(
        queue.new_operation_id(),
        batch_id,
        (WebMessage(request_id, json.dumps({"text": "follow up"}).encode()),),
    )
    attachments = WebMessageAttachmentRegistry(
        resolve_scope=lambda _params, _caller: AttachmentScopeBinding(
            queue.scope_id, queue.incarnation
        ),
        validate_owner_id=lambda _binding, _request_id: True,
    )
    finish_active = asyncio.Event()
    active_started = asyncio.Event()
    connection = _LostReceiptConnection(on_cancel=finish_active)
    state, llm, _logger, acp_service, runner = await _integration_services(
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
    worker = WebMessageQueueWorker(
        queue,
        ConversationIdentity(
            llm._current_conversation_uid(), llm.get_conversation_revision()
        ),
        state.get_conversation_identity,
        WebMessageQueueDispatcher(state, attachments),
    )
    drain = asyncio.create_task(runner._drain_queue())
    try:
        await active_started.wait()
        result = await worker.dispatch_batch(batch_id, send_now=False)

        assert result.status is WorkerStatus.IN_DOUBT
        assert len(connection.steering) == 1
        assert connection.cancel_calls == 0
        assert llm._acp_queue_handoff_batch_lease is None

        later = acp_service.admit("later work", request_id="later", source="web")
        finish_active.set()
        await active.future
        await asyncio.wait_for(later.future, timeout=5)
        assert started == ["active", "later"]
        assert len(connection.steering) == 1
    finally:
        finish_active.set()
        runner._closing = True
        runner._queue_release.set()
        runner._queue_changed.set()
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
        await acp_service.close()


@pytest.mark.asyncio
async def test_queue_runtime_delivers_a_plain_message_while_the_turn_runs(
    tmp_path, monkeypatch
):
    """The page's own path: add_input, then the supervisor. No Send Now, no direct worker call."""
    from kollabor.state.web_message_queue_runtime import register_web_message_queue_runtime
    from kollabor_rpc.context import (
        RpcCallerContext,
        _reset_rpc_caller_context,
        _set_rpc_caller_context,
    )

    finish_active = asyncio.Event()
    active_started = asyncio.Event()
    connection = _Connection(on_cancel=finish_active)
    state, _llm, _logger, acp_service, runner = await _integration_services(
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
    acp_service.admit("current work", request_id="active", source="web")
    await asyncio.gather(*tuple(acp_service._history_tasks))
    runtime = register_web_message_queue_runtime(MagicMock(), state)
    drain = asyncio.create_task(runner._drain_queue())
    announced = []
    monkeypatch.setattr(
        "kollabor.llm.acp_orchestrator.publish_semantic",
        lambda _bus, kind, **fields: announced.append((kind, fields)),
    )
    steered = lambda: [call["prompt"][0]["text"] for call in connection.steering]  # noqa: E731
    try:
        await active_started.wait()
        caller = _set_rpc_caller_context(RpcCallerContext.from_unix_peer(501))
        try:
            for request_id, text in (
                ("plain", "turn left"),
                ("command", "/status"),
                ("later", "after the command"),
            ):
                added = await runtime.add_input({"id": request_id, "text": text})
                assert added["accepted"] is True
        finally:
            _reset_rpc_caller_context(caller)
        async with asyncio.timeout(5):
            while not steered():
                await asyncio.sleep(0.01)
        # Let the supervisor finish its pass over the command behind it.
        async with asyncio.timeout(5):
            while runtime._active_workers or not runtime._changes.empty():
                await asyncio.sleep(0.01)
        # The command needs its own turn, and what was typed after it keeps its place.
        assert steered() == ["turn left"]
        # The page learns that the message joined this turn, so it stops showing it as queued.
        joins = [
            fields
            for kind, fields in announced
            if kind == "hub_message" and fields.get("input_source") == "steering"
        ]
        assert [
            (f["message_id"], f["joined_request_id"], f["joined_turn_id"]) for f in joins
        ] == [("plain", "active", runner._active_turn_id)]
        assert started == ["active"]
        assert connection.cancel_calls == 0
    finally:
        await runtime.close()
        finish_active.set()
        runner._closing = True
        runner._queue_release.set()
        runner._queue_changed.set()
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
        await acp_service.close()


@pytest.mark.asyncio
async def test_queue_runtime_interrupts_unsteerable_acp_for_plain_message(
    tmp_path, monkeypatch
):
    from kollabor.state.web_message_queue_runtime import register_web_message_queue_runtime
    from kollabor_rpc.context import (
        RpcCallerContext,
        _reset_rpc_caller_context,
        _set_rpc_caller_context,
    )

    finish_active = asyncio.Event()
    active_started = asyncio.Event()
    plain_started = asyncio.Event()
    connection = _Connection(on_cancel=finish_active)
    state, llm, logger, acp_service, runner = await _integration_services(
        tmp_path, connection
    )
    runner.initialize_metadata = {"steering": {"supported": False}}
    started = []

    async def run_prompt(admission, generation):
        runner._active_generation = generation
        runner._active_turn_id = admission.turn_id
        started.append(admission.request_id)
        if admission.request_id == "active":
            active_started.set()
            await finish_active.wait()
        else:
            plain_started.set()
        return _acp_result(
            admission,
            generation,
            "cancelled" if admission.request_id == "active" else "end_turn",
        )

    runner._run_prompt = run_prompt
    active = acp_service.admit("current work", request_id="active", source="web")
    await asyncio.gather(*tuple(acp_service._history_tasks))
    runtime = register_web_message_queue_runtime(MagicMock(), state)
    monkeypatch.setattr(type(runtime), "_ensure_supervisor", lambda _self: None)
    drain = asyncio.create_task(runner._drain_queue())
    try:
        await active_started.wait()
        caller = _set_rpc_caller_context(RpcCallerContext.from_unix_peer(501))
        try:
            added = await runtime.add_input({"id": "plain", "text": "send this now"})
        finally:
            _reset_rpc_caller_context(caller)

        assert added["accepted"] is True
        await runtime._dispatch_known_scopes()
        assert connection.cancel_calls == 1
        await asyncio.wait_for(plain_started.wait(), timeout=5)
        with pytest.raises(ACPError, match="cancelled"):
            await active.future
        assert started == ["active", "plain"]
        rows = [json.loads(line) for line in logger.session_file.read_text().splitlines()]
        assert sum(
            row.get("type") == "user"
            and row.get("message", {}).get("metadata", {}).get("request_id") == "plain"
            for row in rows
        ) == 1
    finally:
        await runtime.close()
        finish_active.set()
        runner._closing = True
        runner._queue_release.set()
        runner._queue_changed.set()
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
        await acp_service.close()


@pytest.mark.asyncio
async def test_refused_message_is_not_overtaken_by_the_next_one(tmp_path):
    """After a refusal the message waits in the harness queue; later ones stay behind it."""
    from kollabor.llm.acp_bridge import ACPAdmission

    finish_active = asyncio.Event()
    _state, llm, _logger, acp_service, runner = await _integration_services(
        tmp_path, _Connection(on_cancel=finish_active)
    )
    try:
        runner._active_context = MagicMock(spec=ACPAdmission)
        assert llm.can_steer_active_turn() is True
        acp_service.admit("refused earlier", request_id="refused", source="state_rpc")
        assert llm.can_steer_active_turn() is False
    finally:
        runner._active_context = None
        await acp_service.close()


@pytest.mark.asyncio
async def test_refused_plain_web_message_stops_turn_and_is_admitted(tmp_path):
    queue = WebMessageQueue(scope_id="conversation-scope")
    batch_id = queue.new_batch_id()
    request_id = queue.new_request_id()
    await queue.enqueue_batch(
        queue.new_operation_id(),
        batch_id,
        (WebMessage(request_id, json.dumps({"text": "deliver promptly"}).encode()),),
    )
    attachments = WebMessageAttachmentRegistry(
        resolve_scope=lambda _params, _caller: AttachmentScopeBinding(
            queue.scope_id, queue.incarnation
        ),
        validate_owner_id=lambda _binding, _request_id: True,
    )
    finish_active = asyncio.Event()
    active_started = asyncio.Event()
    connection = _RefusedSteeringConnection(on_cancel=finish_active)
    state, llm, _logger, acp_service, runner = await _integration_services(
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
            return _acp_result(admission, generation, "cancelled")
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
        result = await worker.dispatch_batch(batch_id, send_now=False)

        assert result.status is WorkerStatus.ADMITTED
        assert connection.cancel_calls == 1
        assert started == ["active"]
        assert runner._queue.qsize() == 1
        queued = runner._queue._queue[0]
        assert queued.request_id == request_id
        finish_active.set()
        with pytest.raises(ACPError, match="cancelled"):
            await active.future
        await asyncio.wait_for(queued.future, timeout=5)
        assert started == ["active", request_id]
        assert runner._queue.empty()
    finally:
        finish_active.set()
        runner._closing = True
        runner._queue_release.set()
        runner._queue_changed.set()
        drain.cancel()
        await asyncio.gather(drain, return_exceptions=True)
        await acp_service.close()
