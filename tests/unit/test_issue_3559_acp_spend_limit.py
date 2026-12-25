"""ACP cost reports count once per process in the chat's spend limit."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor_agent.spend_limit import SpendLimit


@pytest.fixture
def harness(tmp_path):
    stats = {"total_cost_usd": 0.0}
    llm = SimpleNamespace(session_stats=stats, message_display_service=None)
    bus = Mock()
    bus.get_service.side_effect = lambda name: llm if name == "llm_service" else None
    acp = ACPOrchestrator(bus)
    llm.spend_limit = SpendLimit(tmp_path, lambda: "Lapis", stats, lambda: acp.reports_cost is not False)
    return acp, llm


def test_reports_count_only_new_usd_and_restart(harness):
    acp, llm = harness
    for cost in ({"amount": "0.12", "currency": "usd"}, None,
                 {"amount": 0.2, "currency": "USD"}, {"amount": 0.05, "currency": "USD"}):
        acp._count_spend_report(cost)
    assert llm.session_stats["total_cost_usd"] == pytest.approx(0.25)
    assert acp.reports_cost is True


@pytest.mark.parametrize("amount", [True, -1, "nan", "inf", {}, None])
def test_invalid_dollar_amount_is_not_a_report(harness, amount):
    acp, llm = harness
    acp._count_spend_report({"amount": amount, "currency": "USD"})
    assert llm.session_stats["total_cost_usd"] == 0
    assert acp.reports_cost is None


def test_other_currency_is_unknown(harness):
    acp, llm = harness
    acp._count_spend_report({"amount": 2, "currency": "EUR"})
    assert llm.session_stats["total_cost_usd"] == 0
    assert acp.reports_cost is False


@pytest.mark.asyncio
async def test_runner_calls_prompt_gate_before_dequeue():
    import asyncio

    from kollabor.llm.acp_bridge import ACPProfile, ACPRunner

    runner = ACPRunner(ACPProfile("fake", ("fake",)))
    runner.session_id = "fake"
    runner._connection = object()
    order = []

    async def gate():
        order.append("gate")

    async def prompt(admission, generation):
        order.append(admission.text)
        return None

    runner.before_prompt = gate
    runner._run_prompt = prompt
    admission = runner.admit("hello", request_id="one", source="user")
    worker = asyncio.create_task(runner._drain_queue())
    try:
        await admission.future
        assert order[:2] == ["gate", "hello"]
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_cut_only_the_same_active_turn_after_grace(harness, monkeypatch):
    from kollabor.llm import acp_orchestrator as module

    acp, llm = harness
    llm.spend_limit.set(1)
    llm.session_stats["total_cost_usd"] = 2
    runner = SimpleNamespace(session_id="session", generation=1, _active_turn_id=7, _active_rpc_task=object())
    acp._runner = runner
    cancel = Mock(return_value=True)
    acp.schedule_cancel = cancel

    async def no_wait(_seconds):
        pass

    monkeypatch.setattr(module, "spend_poll_sleep", no_wait)
    await acp._cut_after_spend_grace(runner, 1, 7)
    assert llm.session_stats["cut_by_spend_limit"] == 1
    cancel.assert_called_once_with(session_id="session", generation=1)


@pytest.mark.asyncio
async def test_cut_continuation_precedes_full_waiting_queue(harness):
    from kollabor.llm.acp_bridge import ACPProfile, ACPRunner

    acp, llm = harness
    runner = ACPRunner(ACPProfile("fake", ("fake",)))
    runner.session_id = "fake"
    runner._connection = object()
    runner._queue._maxsize = 2
    runner.admit("first", request_id="one", source="user")
    runner.admit("second", request_id="two", source="user")
    acp._runner = runner
    llm.session_stats["cut_by_spend_limit"] = 1
    acp.admit = lambda text, **kw: runner.admit(text, request_id=kw["request_id"], source=kw["source"])
    await acp._wait_for_limit()
    assert [item.text for item in runner._queue._queue] == [
        "Continue where you stopped.", "first", "second"
    ]
    assert "cut_by_spend_limit" not in llm.session_stats


@pytest.mark.asyncio
async def test_waiting_for_limit_releases_after_raise(harness, monkeypatch):
    import asyncio

    from kollabor.llm import acp_orchestrator as module

    acp, llm = harness
    llm.spend_limit.set(1)
    llm.session_stats["total_cost_usd"] = 1
    entered, release = asyncio.Event(), asyncio.Event()

    async def poll(_seconds):
        entered.set()
        await release.wait()

    monkeypatch.setattr(module, "spend_poll_sleep", poll)
    task = asyncio.create_task(acp._wait_for_limit())
    await entered.wait()
    assert not task.done()
    llm.spend_limit.set(5)
    release.set()
    await task


@pytest.mark.asyncio
async def test_turn_without_a_cost_reports_unknown(harness):
    acp, llm = harness
    acp._on_runner_update({"kind": "turn_finished", "stop_reason": "end_turn"})
    assert acp.reports_cost is False
    assert llm.session_stats["total_cost_usd"] == 0


@pytest.mark.asyncio
async def test_new_process_does_not_reset_chat_cost(harness):
    acp, llm = harness
    acp._count_spend_report({"currency": "USD", "amount": 2})
    runner = object()
    acp._runner = runner
    await acp._runner_lifecycle("starting", runner)
    acp._count_spend_report({"currency": "USD", "amount": 1})
    assert llm.session_stats["total_cost_usd"] == 3


@pytest.mark.asyncio
async def test_fake_adapter_queues_two_prompts_until_limit_is_raised(harness, monkeypatch):
    import asyncio

    from kollabor.llm import acp_orchestrator as module
    from kollabor.llm.acp_bridge import ACPProfile, ACPRunner

    acp, llm = harness
    llm.spend_limit.set(1)
    runner = ACPRunner(ACPProfile("fake", ("fake",)))
    runner.session_id = "fake"
    runner._connection = object()
    runner.before_prompt = acp._wait_for_limit
    acp._runner = runner
    entered, release = asyncio.Event(), asyncio.Event()
    prompts = []

    async def poll(seconds):
        if seconds == 1:
            entered.set()
        await release.wait()

    async def fake_prompt(admission, _generation):
        prompts.append(admission.text)
        if admission.text == "first":
            acp._count_spend_report({"amount": 1, "currency": "USD"})
        return None

    monkeypatch.setattr(module, "spend_poll_sleep", poll)
    runner._run_prompt = fake_prompt
    first = runner.admit("first", request_id="one", source="user")
    second = runner.admit("second", request_id="two", source="user")
    third = runner.admit("third", request_id="three", source="user")
    worker = asyncio.create_task(runner._drain_queue())
    try:
        await first.future
        await entered.wait()
        assert prompts == ["first"]
        assert not second.future.done() and not third.future.done()
        llm.spend_limit.set(5)
        release.set()
        await asyncio.gather(second.future, third.future)
        assert prompts == ["first", "second", "third"]
    finally:
        release.set()
        worker.cancel()
        await asyncio.gather(worker, *acp._spend_grace_tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_finished_turn_is_not_cancelled_after_grace(harness, monkeypatch):
    import asyncio

    from kollabor.llm import acp_orchestrator as module

    acp, llm = harness
    llm.spend_limit.set(1)
    llm.session_stats["total_cost_usd"] = 1
    entered, release = asyncio.Event(), asyncio.Event()
    runner = SimpleNamespace(session_id="session", generation=1, _active_turn_id=7, _active_rpc_task=object())
    acp._runner = runner
    acp.schedule_cancel = Mock(return_value=True)

    async def grace(_seconds):
        entered.set()
        await release.wait()

    monkeypatch.setattr(module, "spend_poll_sleep", grace)
    task = asyncio.create_task(acp._cut_after_spend_grace(runner, 1, 7))
    await entered.wait()
    runner._active_turn_id = 0
    runner._active_rpc_task = None
    release.set()
    await task
    acp.schedule_cancel.assert_not_called()
    assert "cut_by_spend_limit" not in llm.session_stats


@pytest.mark.asyncio
async def test_close_while_paused_settles_hub_and_user_prompts(harness, monkeypatch):
    import asyncio

    from kollabor.llm import acp_orchestrator as module
    from kollabor.llm.acp_bridge import ACPError, ACPProfile, ACPRunner

    acp, llm = harness
    llm.spend_limit.set(1)
    llm.session_stats["total_cost_usd"] = 1
    entered = asyncio.Event()

    async def poll(_seconds):
        entered.set()
        await asyncio.Event().wait()

    async def close_connection():
        pass

    monkeypatch.setattr(module, "spend_poll_sleep", poll)
    runner = ACPRunner(ACPProfile("fake", ("fake",)))
    runner.session_id = "fake"
    runner._connection = SimpleNamespace(close=close_connection)
    runner.before_prompt = acp._wait_for_limit
    acp._runner = runner
    runner._worker = asyncio.create_task(runner._drain_queue())
    admissions = [runner.admit(text, request_id=text, source=source)
                  for text, source in (("one", "hub"), ("two", "user"))]
    await entered.wait()
    assert not acp.is_processing
    await runner.close()
    for admission in admissions:
        with pytest.raises(ACPError, match="runner closed"):
            await admission.future
    assert runner._worker is None


@pytest.mark.asyncio
async def test_unnamed_agent_has_no_pause(tmp_path):
    stats = {"total_cost_usd": 100}
    limit = SpendLimit(tmp_path, lambda: "", stats, lambda: False)
    llm = SimpleNamespace(session_stats=stats, spend_limit=limit, message_display_service=None)
    bus = Mock()
    bus.get_service.return_value = llm
    acp = ACPOrchestrator(bus)
    assert not acp.spend_paused
    await acp._wait_for_limit()


@pytest.mark.asyncio
async def test_multiple_reports_do_not_erase_the_reserved_spend_cut(harness, monkeypatch):
    from kollabor.llm import acp_orchestrator as module

    acp, llm = harness
    llm.spend_limit.set(1)
    llm.session_stats["total_cost_usd"] = 2
    runner = SimpleNamespace(session_id="session", generation=1, _active_turn_id=7, _active_rpc_task=object())
    acp._runner = runner
    acp.schedule_cancel = Mock(side_effect=[True, False])

    async def grace(_seconds):
        pass

    monkeypatch.setattr(module, "spend_poll_sleep", grace)
    await acp._cut_after_spend_grace(runner, 1, 7)
    await acp._cut_after_spend_grace(runner, 1, 7)
    assert acp._spend_cut_turn == (runner, 7)
    assert llm.session_stats["cut_by_spend_limit"] == 1
    acp.schedule_cancel.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("spend_cut", [False, True])
async def test_turn_completion_distinguishes_human_stop_from_spend_cut(harness, monkeypatch, spend_cut):
    from unittest.mock import AsyncMock

    from kollabor.llm import acp_orchestrator as module
    from kollabor.llm.acp_bridge import ACPError, ACPProfile, ACPRunner

    acp, llm = harness
    llm.spend_limit.set(1)
    llm.session_stats["total_cost_usd"] = 2
    runner = ACPRunner(ACPProfile("fake", ("fake",)))
    runner.session_id = "fake"
    runner._connection = object()
    acp._runner = runner
    admission = runner.admit("hello", request_id="request", source="user")
    if spend_cut:
        acp._spend_cut_turn = (runner, admission.turn_id)
    admission.future.set_exception(ACPError("ACP turn cancelled"))
    acp._persist_chat_stream_outcome = AsyncMock()
    acp._notify_hub_completion = AsyncMock()
    acp._requeue_observations = Mock()
    acp._flush_observations = Mock()
    events = []
    monkeypatch.setattr(module, "publish_semantic", lambda _bus, name, **kw: events.append((name, kw)))

    result = await acp._complete(admission)
    reason = "spend_limit" if spend_cut else "cancelled"
    assert result["stop_reason"] == reason
    assert result["end_frame"]["stopReason"] == reason
    assert acp._persist_chat_stream_outcome.await_args.args[1] == ("completed" if spend_cut else "cancelled")
    turn = next(event for name, event in events if name == "turn_complete")
    assert turn["stop_reason"] == reason
    if spend_cut:
        assert turn["error"] == llm.spend_limit.pause_text


@pytest.mark.asyncio
async def test_human_stop_during_grace_is_not_relabelled(harness, monkeypatch):
    from kollabor.llm import acp_orchestrator as module

    acp, llm = harness
    llm.spend_limit.set(1)
    llm.session_stats["total_cost_usd"] = 2
    runner = SimpleNamespace(session_id="session", generation=1, _active_turn_id=7,
                             _cancelled_turn_id=7, _active_rpc_task=object())
    acp._runner = runner
    acp.schedule_cancel = Mock(return_value=True)

    async def grace(_seconds):
        pass

    monkeypatch.setattr(module, "spend_poll_sleep", grace)
    await acp._cut_after_spend_grace(runner, 1, 7)
    acp.schedule_cancel.assert_not_called()
    assert acp._spend_cut_turn is None
    assert "cut_by_spend_limit" not in llm.session_stats


@pytest.mark.asyncio
async def test_send_now_remains_gated_until_limit_is_raised(harness, monkeypatch):
    import asyncio

    from kollabor.llm import acp_orchestrator as module
    from kollabor.llm.acp_bridge import ACPProfile, ACPRunner

    acp, llm = harness
    llm.spend_limit.set(1)
    llm.session_stats["total_cost_usd"] = 1
    runner = ACPRunner(ACPProfile("fake", ("fake",)))
    runner.session_id = "fake"
    runner._connection = object()
    runner.before_prompt = acp._wait_for_limit
    acp._runner = runner
    entered, release = asyncio.Event(), asyncio.Event()
    prompts = []

    async def poll(_seconds):
        entered.set()
        await release.wait()

    async def prompt(admission, _generation):
        prompts.append(admission.text)

    monkeypatch.setattr(module, "spend_poll_sleep", poll)
    runner._run_prompt = prompt
    waiting = runner.admit("waiting", request_id="waiting", source="user")
    worker = asyncio.create_task(runner._drain_queue())
    try:
        await entered.wait()
        token = await runner.begin_queue_handoff_batch(("forced",))
        assert token is not None
        forced = runner.admit("send now", request_id="forced", source="user", queue_handoff_batch=token)
        assert runner.finish_queue_handoff_batch(token, accepted_count=1, uncertain=False)
        assert prompts == []
        llm.spend_limit.set(5)
        release.set()
        await asyncio.gather(forced.future, waiting.future)
        assert prompts == ["send now", "waiting"]
    finally:
        release.set()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_new_process_resets_knowledge_of_reported_price(harness):
    acp, llm = harness
    acp._count_spend_report({"currency": "EUR", "amount": 2})
    assert acp.reports_cost is False
    runner = object()
    acp._runner = runner
    await acp._runner_lifecycle("starting", runner)
    assert acp.reports_cost is None
    assert llm.spend_limit.price_known
