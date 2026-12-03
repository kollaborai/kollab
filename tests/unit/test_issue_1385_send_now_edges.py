"""Ports of PR #1385's Send Now edge cases onto main's queue-handoff gate.

Main has no send_now flag, prioritize_queued, schedule_prepared_cancel or send-now lease.
Its Send Now is the queue-handoff batch: begin_queue_handoff_batch fences the owner and
holds dequeue, admit(queue_handoff_batch=...) inserts at the queue head, and
finish_queue_handoff_batch releases the gate. Ported cases assert the original behavior
through that path. Skipped cases have no main mechanism. Strict xfails have a main path
that behaves differently.
"""

import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.llm.acp_bridge import ACPError, ACPProfile, ACPResult, ACPRunner
from kollabor.llm.llm_coordinator import LLMService
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService

SESSION = "session-A"


class _Rpc:
    def __init__(self):
        self.handlers = {}

    def register(self, name, handler):
        self.handlers[name] = handler


def _mark_retrieved(future: asyncio.Future) -> None:
    """Read the owner future that cancel fails, so no test leaves an unretrieved exception."""
    if not future.cancelled():
        future.exception()


class _Owner:
    """Runner driven by the real drain. Owner "active-A" runs until the ACP cancel arrives."""

    def __init__(self, name: str):
        self.runner = ACPRunner(ACPProfile(name, (sys.executable,)))
        self.runner.session_id = SESSION
        self.runner.generation = 7
        self.runner._connection = self
        self.cancels: list[str] = []
        self.queue_at_cancel: list[list[str]] = []
        self.started: asyncio.Queue[str] = asyncio.Queue()
        self.owner_done = asyncio.Event()
        self.worker: asyncio.Task | None = None

    async def cancel(self, *, session_id: str) -> None:
        self.cancels.append(session_id)
        self.queue_at_cancel.append([item.request_id for item in self.runner._queue._queue])
        self.owner_done.set()

    async def close(self) -> None:
        return None

    async def _run_prompt(self, admission, generation):
        admission.future.add_done_callback(_mark_retrieved)
        self.runner._active_turn_id = admission.turn_id
        self.runner._active_generation = generation
        self.started.put_nowait(admission.request_id)
        if admission.request_id == "active-A":
            await self.owner_done.wait()
        stop = "cancelled" if admission.request_id == "active-A" and self.cancels else "end_turn"
        return ACPResult(
            generation=generation,
            session_id=SESSION,
            text="",
            stop_reason=stop,
            updates=(),
            end_frame={},
            turn_id=admission.turn_id,
            request_id=admission.request_id,
            source=admission.source,
        )

    def start(self) -> None:
        self.runner._run_prompt = self._run_prompt
        self.worker = asyncio.create_task(self.runner._drain_queue())

    async def next_started(self) -> str:
        return await asyncio.wait_for(self.started.get(), timeout=1)

    async def close_owner(self) -> None:
        self.owner_done.set()
        if self.worker is not None:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)


class _LostCancelReceipt:
    def __init__(self):
        self.cancel_calls = 0

    async def cancel(self, *, session_id: str) -> None:
        assert session_id == SESSION
        self.cancel_calls += 1
        raise ConnectionError("cancel receipt was lost")

    async def close(self) -> None:
        return None


# orig_atomic.py


@pytest.mark.asyncio
@pytest.mark.xfail(
    strict=True,
    reason="main gap: _admit_acp keeps joined_request_id and joined_turn_id but drops joined_generation",
)
async def test_injected_send_keeps_client_request_and_joined_turn_owner():
    joined = {"joined_request_id": "active-A", "joined_turn_id": 12, "joined_generation": 7}
    acp = SimpleNamespace(
        supports_image_input=False,
        steer=AsyncMock(return_value=joined),
        admit=AsyncMock(),
    )

    result = await LLMService._admit_acp(
        object.__new__(LLMService),
        acp,
        {"message": "message B", "request_id": "client-B"},
        "state_rpc",
    )

    assert acp.steer.await_args.kwargs["request_id"] == "client-B"
    assert result == {"status": "injected", "request_id": "client-B", **joined}
    acp.admit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.xfail(
    strict=True,
    reason="main gap: begin_queue_handoff_batch sends the owner cancel before the send-now message is queued",
)
async def test_send_now_admits_and_prioritizes_before_fencing_same_turn_cancel():
    owner = _Owner("atomic-send-now")
    runner = owner.runner
    runner.admit("active A", request_id="active-A", source="rpc")
    runner.admit("older queued", request_id="older-queued", source="rpc")
    owner.start()
    try:
        assert await owner.next_started() == "active-A"
        token = await asyncio.wait_for(runner.begin_queue_handoff_batch(("client-B",)), timeout=1)
        assert token is not None
        # The send-now message must already sit at the queue head when the cancel goes out.
        assert owner.queue_at_cancel == [["client-B", "older-queued"]]
        runner.admit("message B", request_id="client-B", source="rpc", queue_handoff_batch=token)
        assert runner.finish_queue_handoff_batch(token, accepted_count=1, uncertain=False) is True
        assert [item.request_id for item in runner._queue._queue] == ["client-B", "older-queued"]
    finally:
        await owner.close_owner()


@pytest.mark.skip(
    reason="N/A on main: forced sends skip steer; no steer refusal or turn_changed rejection exists"
)
@pytest.mark.asyncio
async def test_send_now_does_not_cancel_a_replacement_turn_after_steer_refusal():
    """Original: a steer refusal followed by an owner change rejects the send and cancels nothing."""


@pytest.mark.asyncio
async def test_runner_prioritizes_exact_admission_without_dropping_waiting_turns():
    runner = ACPRunner(ACPProfile("priority-test", (sys.executable,)))
    runner.session_id = SESSION
    runner._connection = object()
    runner.admit("older", request_id="older", source="rpc")
    token = await asyncio.wait_for(runner.begin_queue_handoff_batch(("send-now",)), timeout=1)
    assert token is not None
    send_now = runner.admit("send now", request_id="send-now", source="rpc", queue_handoff_batch=token)
    assert [item.request_id for item in runner._queue._queue] == ["send-now", "older"]
    assert runner.finish_queue_handoff_batch(token, accepted_count=1, uncertain=False) is True
    assert runner._queue.get_nowait() is send_now
    assert runner._queue.get_nowait().request_id == "older"
    assert runner._queue.empty()


@pytest.mark.asyncio
@pytest.mark.xfail(
    strict=True,
    reason="main gap: a refused cancel fence aborts the send-now batch, so the message is never queued",
)
async def test_send_now_keeps_one_admission_when_cancel_fence_is_refused():
    runner = ACPRunner(ACPProfile("send-now-refused-fence", (sys.executable,)))
    runner.session_id = SESSION
    runner.generation = 7
    runner._connection = object()
    owner_task = asyncio.create_task(asyncio.Event().wait())
    runner._active_context = SimpleNamespace(request_id="active-A", turn_id=12)
    runner._active_rpc_task = owner_task
    runner.prepare_cancel = lambda **_kwargs: False
    try:
        token = await asyncio.wait_for(runner.begin_queue_handoff_batch(("client-B",)), timeout=1)
        assert token is not None
        runner.admit("message B", request_id="client-B", source="rpc", queue_handoff_batch=token)
        assert runner.finish_queue_handoff_batch(token, accepted_count=1, uncertain=False) is True
        assert [item.request_id for item in runner._queue._queue] == ["client-B"]
    finally:
        owner_task.cancel()
        await asyncio.gather(owner_task, return_exceptions=True)


@pytest.mark.asyncio
async def test_send_now_does_not_resubmit_after_ambiguous_cancel_task():
    runner = ACPRunner(ACPProfile("send-now-ambiguous", (sys.executable,)))
    runner.session_id = SESSION
    runner.generation = 7
    daemon = _LostCancelReceipt()
    runner._connection = daemon
    runner.admit("older D", request_id="older-D", source="rpc")
    owner_task = asyncio.create_task(asyncio.Event().wait())
    runner._active_context = SimpleNamespace(request_id="active-A", turn_id=12)
    runner._active_rpc_task = owner_task
    try:
        with pytest.raises(ACPError, match="outcome is uncertain"):
            await asyncio.wait_for(runner.begin_queue_handoff_batch(("client-B",)), timeout=1)
        held = runner._queue_handoff_batch
        assert held is not None and held.in_doubt is True
        assert daemon.cancel_calls == 1
        assert runner._queue_release.is_set() is False
        with pytest.raises(ACPError, match="held for a forced batch"):
            runner.admit("message B", request_id="client-B", source="rpc")
        assert [item.request_id for item in runner._queue._queue] == ["older-D"]
        assert daemon.cancel_calls == 1
    finally:
        owner_task.cancel()
        await asyncio.gather(owner_task, return_exceptions=True)


# orig_rpc.py


@pytest.mark.asyncio
@pytest.mark.xfail(
    strict=True,
    reason="main gap: state.send_message RPC handler does not forward force_next_turn to the state service",
)
async def test_state_rpc_preserves_send_now_and_joined_turn_receipt():
    # Not ported: the state.send_now_capabilities RPC does not exist on main.
    state = SimpleNamespace(
        send_message=AsyncMock(return_value={
            "accepted": True,
            "request_id": "client-B",
            "joined_request_id": "active-A",
            "joined_turn_id": 12,
            "joined_generation": 7,
        }),
    )
    rpc = _Rpc()
    register_state_handlers(rpc, state)

    result = await rpc.handlers["state.send_message"]({
        "message": "message B",
        "request_id": "client-B",
        "force_next_turn": True,
    })

    state.send_message.assert_awaited_once_with(
        "message B",
        request_id="client-B",
        thread_id=None,
        origin_context=None,
        force_next_turn=True,
    )
    assert result["joined_request_id"] == "active-A"


@pytest.mark.asyncio
@pytest.mark.xfail(
    strict=True,
    reason="main gap: LocalStateService.send_message drops joined_request_id, joined_turn_id and joined_generation",
)
async def test_local_state_preserves_join_metadata_and_send_now_flag():
    # Not ported: send_now_batch_id/size/index have no main equivalent (main's batch identity is the gate token).
    llm = SimpleNamespace(submit_human_input=AsyncMock(return_value={
        "status": "injected",
        "request_id": "client-B",
        "joined_request_id": "active-A",
        "joined_turn_id": 12,
        "joined_generation": 7,
    }))
    state = object.__new__(LocalStateService)
    state._llm_service = llm
    state._event_bus = None

    result = await state.send_message("message B", request_id="client-B", force_next_turn=True)

    assert llm.submit_human_input.await_args.kwargs["force_next_turn"] is True
    assert result == {
        "accepted": True,
        "reason": "",
        "request_id": "client-B",
        "joined_request_id": "active-A",
        "joined_turn_id": 12,
        "joined_generation": 7,
    }


@pytest.mark.skip(
    reason="N/A on main: no state.send_now_capabilities RPC; EngineSession.send_message has no send-now flag"
)
@pytest.mark.asyncio
async def test_engine_session_checks_send_now_capability_before_forwarding():
    """Original: the engine asks the daemon for send-now capability, then forwards the joined receipt."""


@pytest.mark.skip(
    reason="N/A on main: no state.send_now_capabilities RPC; EngineSession.send_message has no send-now flag"
)
@pytest.mark.asyncio
async def test_engine_session_rejects_send_now_when_daemon_lacks_capability():
    """Original: a daemon without send-now capability refuses the send before forwarding it."""


@pytest.mark.asyncio
async def test_engine_session_rejects_batch_when_daemon_only_supports_single_send_now():
    from kollabor_engine.session import EngineSession

    # A daemon state without send_message_batch: the batch must be refused and nothing forwarded.
    state = SimpleNamespace(send_message=AsyncMock())
    session = EngineSession.__new__(EngineSession)
    session.daemon = SimpleNamespace(state=state, rpc=None, alive=True)

    result = await session.send_message_batch(
        [
            {"content": "message B", "request_id": "client-B"},
            {"content": "message C", "request_id": "client-C"},
        ],
        expected_active_request_ids=("active-A",),
    )

    assert result["accepted"] is False
    assert result["reason"] == "force_send_unavailable"
    state.send_message.assert_not_awaited()


@pytest.mark.skip(
    reason="N/A on main: no state.finish_send_now_batch RPC; batch finish is finish_queue_handoff_batch"
)
@pytest.mark.asyncio
async def test_state_rpc_finishes_batch_after_partial_or_complete_admission():
    """Original: the state RPC finishes a batch after partial or complete admission and returns the result."""


# orig_startup_owner.py


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reserve_cancel",
    [
        True,
        pytest.param(
            False,
            marks=pytest.mark.xfail(
                strict=True,
                reason="main gap: a refused cancel fence waits for the owner to settle instead of queuing the send-now",
            ),
        ),
    ],
    ids=["cancel-reserved", "cancel-refused"],
)
async def test_send_now_fences_owner_claimed_before_turn_start_marker(reserve_cancel):
    owner = _Owner("startup-owner")
    runner = owner.runner
    owner_admission = runner.admit("active A", request_id="active-A", source="rpc")
    runner.admit("older D", request_id="older-D", source="rpc")
    if not reserve_cancel:
        runner.prepare_cancel = lambda **_kwargs: False
    seen: dict[str, object] = {}

    async def send_now_as_soon_as_owner_is_claimed() -> bool:
        while runner._active_context is not owner_admission:
            await asyncio.sleep(0)
        # The drain has claimed A, but its _run_prompt task has not set the turn markers yet.
        seen["turn_id_at_claim"] = runner._active_turn_id
        token = await runner.begin_queue_handoff_batch(("client-B",))
        assert token is not None
        runner.admit("send now B", request_id="client-B", source="rpc", queue_handoff_batch=token)
        finished = runner.finish_queue_handoff_batch(token, accepted_count=1, uncertain=False)
        # Snapshot before this task yields: the drain starts B as soon as it does.
        seen["queue_after_finish"] = [item.request_id for item in runner._queue._queue]
        return finished

    watcher = asyncio.create_task(send_now_as_soon_as_owner_is_claimed())
    owner.start()
    try:
        assert await asyncio.wait_for(watcher, timeout=1) is True
        assert seen["turn_id_at_claim"] == 0
        assert owner.cancels == [SESSION]
        assert seen["queue_after_finish"] == ["client-B", "older-D"]
        assert [await owner.next_started() for _ in range(3)] == ["active-A", "client-B", "older-D"]
    finally:
        watcher.cancel()
        await owner.close_owner()


@pytest.mark.asyncio
async def test_send_now_prioritizes_when_active_owner_has_just_finished():
    runner = ACPRunner(ACPProfile("settled-owner", (sys.executable,)))
    runner.session_id = SESSION
    runner.generation = 8
    cancels: list[str] = []

    class _Connection:
        async def cancel(self, *, session_id: str) -> None:
            cancels.append(session_id)

    runner._connection = _Connection()
    runner.admit("older D", request_id="older-D", source="rpc")
    # Turn markers are cleared and no RPC task is live; the waiting queue is still held.
    runner._active_context = SimpleNamespace(request_id="finished-A", turn_id=12)
    runner._active_turn_id = 0
    runner._active_generation = 0
    runner._active_rpc_task = None
    token = await asyncio.wait_for(runner.begin_queue_handoff_batch(("send-now-B",)), timeout=1)
    assert token is not None
    runner.admit("send now B", request_id="send-now-B", source="rpc", queue_handoff_batch=token)
    assert runner.finish_queue_handoff_batch(token, accepted_count=1, uncertain=False) is True
    assert [item.request_id for item in runner._queue._queue] == ["send-now-B", "older-D"]
    assert cancels == []


@pytest.mark.skip(
    reason="N/A on main: a forced send skips steer, so no owner change lands mid-steer; no turn_changed"
)
@pytest.mark.parametrize("owner_change", ["gone", "replaced"], ids=["owner-gone", "owner-replaced"])
@pytest.mark.asyncio
async def test_send_now_rejects_when_startup_owner_changes_after_snapshot(owner_change):
    """Original: an owner that is gone or replaced after the steer snapshot rejects the send as turn_changed."""


# orig_batch.py


@pytest.mark.asyncio
async def test_send_now_batch_admits_b_and_c_contiguously_before_older_d_once():
    owner = _Owner("send-now-batch")
    runner = owner.runner
    runner.admit("active A", request_id="active-A", source="rpc")
    runner.admit("older D", request_id="older-D", source="rpc")
    owner.start()
    try:
        assert await owner.next_started() == "active-A"
        token = await asyncio.wait_for(runner.begin_queue_handoff_batch(("client-B", "client-C")), timeout=1)
        assert token is not None
        assert owner.cancels == [SESSION], "the owner is fenced once, before the batch is admitted"
        runner.admit("message B", request_id="client-B", source="rpc", queue_handoff_batch=token)
        runner.admit("message C", request_id="client-C", source="rpc", queue_handoff_batch=token)
        assert owner.cancels == [SESSION], "no second stop between B and C"
        assert runner.finish_queue_handoff_batch(token, accepted_count=2, uncertain=False) is True
        assert [item.request_id for item in runner._queue._queue] == ["client-B", "client-C", "older-D"]
        assert [await owner.next_started() for _ in range(3)] == ["client-B", "client-C", "older-D"]
    finally:
        await owner.close_owner()


@pytest.mark.asyncio
@pytest.mark.xfail(
    strict=True,
    reason="main gap: a refused cancel fence aborts the whole send-now batch before member B is admitted",
)
async def test_send_now_batch_partial_admission_is_not_resent_when_cancel_fence_refuses():
    runner = ACPRunner(ACPProfile("send-now-batch-refused", (sys.executable,)))
    runner.session_id = SESSION
    runner.generation = 7
    runner._connection = object()
    owner_task = asyncio.create_task(asyncio.Event().wait())
    runner._active_context = SimpleNamespace(request_id="active-A", turn_id=12)
    runner._active_rpc_task = owner_task
    runner.admit("older D", request_id="older-D", source="rpc")
    runner.prepare_cancel = lambda **_kwargs: False
    try:
        token = await asyncio.wait_for(runner.begin_queue_handoff_batch(("client-B", "client-C")), timeout=1)
        assert token is not None
        runner.admit("message B", request_id="client-B", source="rpc", queue_handoff_batch=token)
        # C is refused before ACP admission; finishing with one member releases B ahead of D, once.
        assert runner.finish_queue_handoff_batch(token, accepted_count=1, uncertain=False) is True
        assert [item.request_id for item in runner._queue._queue] == ["client-B", "older-D"]
    finally:
        owner_task.cancel()
        await asyncio.gather(owner_task, return_exceptions=True)


@pytest.mark.asyncio
async def test_runner_holds_older_work_if_original_owner_ends_between_batch_messages():
    owner = _Owner("send-now-batch-gate")
    runner = owner.runner
    runner.admit("active", request_id="active-A", source="rpc")
    runner.admit("older", request_id="older-D", source="rpc")
    owner.start()
    try:
        assert await owner.next_started() == "active-A"
        token = await asyncio.wait_for(runner.begin_queue_handoff_batch(("client-B", "client-C")), timeout=1)
        assert token is not None
        runner.admit("message B", request_id="client-B", source="rpc", queue_handoff_batch=token)
        # The batch is still open for C, so the worker must not start D.
        for _ in range(3):
            await asyncio.sleep(0)
        assert owner.started.empty()
        assert runner._queue_release.is_set() is False
        runner.admit("message C", request_id="client-C", source="rpc", queue_handoff_batch=token)
        assert runner.finish_queue_handoff_batch(token, accepted_count=2, uncertain=False) is True
        assert [await owner.next_started() for _ in range(3)] == ["client-B", "client-C", "older-D"]
    finally:
        await owner.close_owner()


@pytest.mark.skip(
    reason="N/A on main: no send-now batch lease or expiry API; main holds the queue until finish"
)
@pytest.mark.asyncio
async def test_send_now_batch_expiry_releases_accepted_members_and_rejects_late_member():
    """Original: a lost batch finish expires, releases the accepted prefix ahead of D, and rejects a late member."""


@pytest.mark.skip(reason="N/A on main: no send-now batch lease to renew (send_now_batch_timeout_seconds)")
@pytest.mark.asyncio
async def test_send_now_batch_renews_timeout_when_later_member_is_admitted():
    """Original: admitting a later member extends the batch lease past the original timeout."""


@pytest.mark.skip(
    reason="N/A on main: no begin_send_now_batch or record_send_now_batch_injected; no batch injection"
)
@pytest.mark.asyncio
async def test_injected_send_now_member_renews_batch_admission_lease():
    """Original: an injected batch member refreshes the batch lease."""


@pytest.mark.skip(reason="N/A on main: no send-now lease expiry that cancels the captured owner")
@pytest.mark.asyncio
async def test_expired_send_now_lease_stops_captured_owner_before_running_batch():
    """Original: an expired lease stops the captured owner before the batch runs."""


@pytest.mark.asyncio
async def test_expired_send_now_lease_does_not_stop_replacement_owner():
    # Lease expiry is not on main. Ported: a cancel fenced to the captured generation is a no-op
    # once the runner has moved on to a replacement owner.
    cancels: list[str] = []

    class _Connection:
        async def cancel(self, *, session_id: str) -> None:
            cancels.append(session_id)

    runner = ACPRunner(ACPProfile("send-now-replacement", (sys.executable,)))
    runner.session_id = SESSION
    runner.generation = 8
    runner._connection = _Connection()
    replacement = asyncio.create_task(asyncio.Event().wait())
    runner._active_context = SimpleNamespace(request_id="replacement-E", turn_id=13)
    runner._active_rpc_task = replacement
    runner._active_turn_id = 13
    runner._active_generation = 8
    try:
        await asyncio.wait_for(runner.cancel(expected_session_id=SESSION, expected_generation=7), timeout=1)
        assert cancels == []
        assert runner._active_rpc_task is replacement
        assert not replacement.done()
        assert runner._cancel_hold is False
    finally:
        replacement.cancel()
        await asyncio.gather(replacement, return_exceptions=True)


@pytest.mark.skip(
    reason="N/A on main: no delayed expiry cancel; the prepared-cancel hold keeps the queue held"
)
@pytest.mark.asyncio
async def test_expired_send_now_cancel_rechecks_owner_before_sending_cancel_rpc():
    """Original: a delayed cancel rechecks the owner and never reaches a replacement."""


@pytest.mark.skip(
    reason="N/A on main: main's Send Now never injects a batch member; it fences once, then admits"
)
@pytest.mark.asyncio
async def test_send_now_batch_does_not_cancel_owner_after_one_member_was_injected():
    """Original: after one member is injected, the owner is not cancelled for the queued member."""


@pytest.mark.asyncio
async def test_send_now_batch_does_not_cancel_a_replacement_owner():
    owner = _Owner("send-now-finish")
    runner = owner.runner
    runner.admit("active A", request_id="active-A", source="rpc")
    runner.admit("older D", request_id="older-D", source="rpc")
    owner.start()
    try:
        assert await owner.next_started() == "active-A"
        token = await asyncio.wait_for(runner.begin_queue_handoff_batch(("client-B", "client-C")), timeout=1)
        assert token is not None
        runner.admit("message B", request_id="client-B", source="rpc", queue_handoff_batch=token)
        runner.admit("message C", request_id="client-C", source="rpc", queue_handoff_batch=token)
        cancels_before_finish = list(owner.cancels)
        runner._active_context = SimpleNamespace(request_id="replacement-owner", turn_id=14)
        runner._active_turn_id = 14
        runner._active_generation = 8
        assert runner.finish_queue_handoff_batch(token, accepted_count=2, uncertain=False) is True
        assert owner.cancels == cancels_before_finish
        assert [item.request_id for item in runner._queue._queue] == ["client-B", "client-C", "older-D"]
    finally:
        await owner.close_owner()
