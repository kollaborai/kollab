"""A chat with Claude Code or Codex stops at the agent's spend limit (#3559).

Claude Code says what its process has cost so far at the end of a turn. Codex says nothing.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio

from kollabor.llm import acp_orchestrator as module
from kollabor.llm.acp_bridge import ACPError, ACPProfile, ACPResult, ACPRunner
from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor_agent.spend_limit import SpendLimit


def usd(amount):
    return {"amount": amount, "currency": "USD"}


@pytest.fixture
def chat(tmp_path, monkeypatch):
    """An agent at a $1 limit whose harness is played by ``said``: every prompt that reached it, in order."""
    stats = {"total_cost_usd": 0.0}
    llm = SimpleNamespace(session_stats=stats, message_display_service=Mock())
    bus = Mock()
    bus.get_service.side_effect = lambda name: llm if name == "llm_service" else None
    acp = ACPOrchestrator(bus)
    llm.spend_limit = SpendLimit(tmp_path, lambda: "Lapis", stats, lambda: acp.reports_cost is not False)
    llm.spend_limit.set(1)
    runner = ACPRunner(ACPProfile("fake", ("fake",)))
    runner.session_id = "fake"
    runner._connection = SimpleNamespace(close=AsyncMock())
    runner.before_prompt = acp._wait_for_limit
    acp._runner = runner
    said, polled = [], asyncio.Event()

    async def prompt(admission, generation):
        said.append(admission.text)
        return ACPResult(generation, "fake", "ok", "end_turn", (), {}, admission.turn_id,
                         admission.request_id, admission.source, admission.thread_id)

    async def poll(_seconds):
        polled.set()
        await asyncio.sleep(0)

    monkeypatch.setattr(module, "spend_poll_sleep", poll)
    runner._run_prompt = prompt
    return SimpleNamespace(
        acp=acp, llm=llm, limit=llm.spend_limit, stats=stats, runner=runner, said=said, polled=polled,
        send=lambda text, source="user": runner.admit(text, request_id=text, source=source),
    )


@pytest_asyncio.fixture
async def running(chat):
    chat.runner._worker = asyncio.create_task(chat.runner._drain_queue())
    yield chat
    await chat.runner.close()
    await asyncio.gather(*chat.acp._spend_grace_tasks, return_exceptions=True)


def test_only_what_is_new_counts_also_after_a_restart_of_the_process(chat):
    for cost in ({"amount": "0.12", "currency": "usd"}, None, usd(0.2), usd(0.05)):
        chat.acp._count_spend_report(cost)
    assert chat.stats["total_cost_usd"] == pytest.approx(0.25)
    assert chat.acp.reports_cost is True


@pytest.mark.asyncio
async def test_a_new_process_that_starts_above_the_old_amount_counts_in_full(chat):
    chat.acp._count_spend_report(usd(2))
    await chat.acp._runner_lifecycle("starting", chat.runner)
    chat.acp._count_spend_report(usd(3))
    assert chat.stats["total_cost_usd"] == 5


@pytest.mark.parametrize("amount", [True, -1, "nan", "inf", "much", {}, None])
def test_an_amount_that_is_no_number_is_no_report(chat, amount):
    chat.acp._count_spend_report(usd(amount))
    assert chat.stats["total_cost_usd"] == 0
    assert chat.acp.reports_cost is None


def test_another_currency_is_an_unknown_price(chat):
    chat.acp._count_spend_report({"amount": 2, "currency": "EUR"})
    assert chat.stats["total_cost_usd"] == 0
    assert not chat.limit.price_known


@pytest.mark.asyncio
async def test_a_program_that_never_names_a_cost_has_an_unknown_price_after_its_first_turn(running):
    assert running.limit.price_known
    await running.acp._complete(running.send("hello"))
    assert not running.limit.price_known
    running.send("next")
    await running.polled.wait()
    assert running.said == ["hello"]


@pytest.mark.asyncio
async def test_prompts_wait_at_the_limit_and_go_on_in_their_order(running):
    first = running.send("first")
    await first.future
    running.acp._count_spend_report(usd(1))
    running.polled.clear()
    waiting = [running.send(text, source) for text, source in (("second", "user"), ("third", "hub"))]
    await running.polled.wait()
    assert running.said == ["first"]
    assert not running.acp.is_processing  # New Chat and a change of the model do not wait for them
    assert await running.acp.steer("now", origin={}) is False
    running.llm.message_display_service.display_system_message.assert_called_once_with(running.limit.pause_text)

    running.limit.set(5)
    await asyncio.gather(*(admission.future for admission in waiting))
    assert running.said == ["first", "second", "third"]


@pytest.mark.asyncio
async def test_send_now_waits_at_the_limit_too(running):
    running.stats["total_cost_usd"] = 1
    waiting = running.send("waiting")
    await running.polled.wait()
    batch = await running.runner.begin_queue_handoff_batch(("forced",))
    forced = running.runner.admit("send now", request_id="forced", source="user", queue_handoff_batch=batch)
    assert running.runner.finish_queue_handoff_batch(batch, accepted_count=1, uncertain=False)
    running.polled.clear()
    await running.polled.wait()
    assert running.said == []
    running.limit.set(5)
    await asyncio.gather(forced.future, waiting.future)
    assert running.said == ["send now", "waiting"]


@pytest.mark.asyncio
async def test_a_cut_turn_keeps_queue_accounting_when_cancelled(chat):
    queued = [chat.send(f"waiting-{number}") for number in range(chat.runner._queue.maxsize)]
    continuation = chat.runner.admit(
        "Continue where you stopped.",
        request_id="spend-limit-test",
        source="spend_limit",
        first=True,
    )
    assert chat.runner._queue.qsize() == chat.runner._queue.maxsize + 1
    assert chat.runner.cancel_queued(continuation.request_id)
    assert continuation.future.cancelled()
    assert chat.runner._queue._unfinished_tasks == chat.runner._queue.maxsize
    for admission in queued:
        assert chat.runner.cancel_queued(admission.request_id)
    assert chat.runner._queue._unfinished_tasks == 0


@pytest.mark.asyncio
async def test_a_cut_turn_goes_on_before_a_full_queue(chat):
    chat.stats.update(total_cost_usd=1, cut_by_spend_limit=1)
    for number in range(chat.runner._queue.maxsize):
        chat.send(str(number))
    chat.limit.set(5)
    chat.runner._worker = asyncio.create_task(chat.runner._drain_queue())
    try:
        while len(chat.said) < 2:
            await asyncio.sleep(0)
        assert chat.said[:2] == ["Continue where you stopped.", "0"]
        assert "cut_by_spend_limit" not in chat.stats
    finally:
        await chat.runner.close()


@pytest.mark.asyncio
async def test_a_cut_turn_waits_until_the_agent_has_started(chat):
    chat.stats["cut_by_spend_limit"] = 1
    chat.acp._starting = True
    chat.runner._worker = asyncio.create_task(chat.runner._drain_queue())
    await chat.polled.wait()
    assert chat.stats["cut_by_spend_limit"] == 1
    chat.acp._starting = False
    try:
        while not chat.said:
            await asyncio.sleep(0)
        assert chat.said == ["Continue where you stopped."]
    finally:
        await chat.runner.close()


@pytest.mark.asyncio
async def test_notes_from_other_agents_go_out_as_one_prompt_after_the_pause(running, monkeypatch):
    running.stats["total_cost_usd"] = 1
    running.send("waiting")
    await running.polled.wait()
    monkeypatch.setattr(running.acp, "_record_user", Mock())
    for number in range(running.runner._queue.maxsize + 2):
        assert running.acp.observe_notification(SimpleNamespace(
            from_identity="Opal", to="all", content=f"note {number}", timestamp=0, id=str(number), metadata={},
            thread_id=None, reply_to=None,
        ))
    assert running.runner._queue.qsize() == 1
    running.limit.set(5)
    while len(running.said) < 2:
        await asyncio.sleep(0)
    assert running.said[0] == "waiting"
    assert "note 0" in running.said[1] and "note 11" in running.said[1]


@pytest.mark.asyncio
async def test_closing_ends_the_wait(running):
    running.stats["total_cost_usd"] = 1
    waiting = [running.send(text, source) for text, source in (("one", "hub"), ("two", "user"))]
    await running.polled.wait()
    await running.runner.close()
    for admission in waiting:
        with pytest.raises(ACPError, match="runner closed"):
            await admission.future
    assert running.said == []


@pytest.mark.asyncio
async def test_an_agent_without_a_name_has_no_limit(chat, tmp_path):
    chat.stats["total_cost_usd"] = 100
    chat.llm.spend_limit = SpendLimit(tmp_path, lambda: "", chat.stats, lambda: False)
    await chat.acp._wait_for_limit()
    assert not chat.polled.is_set()


def in_a_turn(chat, **runner):
    """The harness answers turn 7. Returns what stops it."""
    chat.stats["total_cost_usd"] = 2
    chat.acp._runner = SimpleNamespace(
        **{"session_id": "s", "generation": 1, "_active_turn_id": 7, "_active_rpc_task": object(), **runner})
    chat.acp.schedule_cancel = Mock(return_value=True)
    return chat.acp.schedule_cancel


@pytest.mark.asyncio
async def test_a_turn_that_goes_on_after_the_limit_is_cut_once(chat):
    stop = in_a_turn(chat)
    await chat.acp._cut_after_spend_grace(chat.acp._runner, 1, 7)
    await chat.acp._cut_after_spend_grace(chat.acp._runner, 1, 7)
    stop.assert_called_once_with(session_id="s", generation=1)
    assert chat.stats["cut_by_spend_limit"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("then", [
    {"_active_turn_id": 0, "_active_rpc_task": None},  # it ended by itself
    {"_active_turn_id": 8},  # the next one runs
    {"_cancelled_turn_id": 7},  # the person pressed Stop
])
async def test_a_turn_that_is_over_is_not_cut(chat, then):
    stop = in_a_turn(chat, **then)
    await chat.acp._cut_after_spend_grace(chat.acp._runner, 1, 7)
    stop.assert_not_called()
    assert "cut_by_spend_limit" not in chat.stats


@pytest.mark.asyncio
@pytest.mark.parametrize(("cut", "reason", "outcome"), [
    (True, "spend_limit", "completed"), (False, "cancelled", "cancelled"),
])
async def test_a_cut_turn_ends_as_paused_and_a_persons_stop_as_cancelled(chat, monkeypatch, cut, reason, outcome):
    chat.stats["total_cost_usd"] = 2
    admission = chat.send("hello")
    if cut:
        chat.acp._spend_cut_turn = (chat.runner, admission.turn_id)
    admission.future.set_exception(ACPError("ACP turn cancelled"))
    chat.acp._persist_chat_stream_outcome = AsyncMock()
    chat.acp._notify_hub_completion = AsyncMock()
    events = {}
    monkeypatch.setattr(module, "publish_semantic", lambda _bus, name, **fields: events.setdefault(name, fields))

    result = await chat.acp._complete(admission)
    assert result["stop_reason"] == events["turn_complete"]["stop_reason"] == events["turn_end"]["stopReason"] == reason
    assert chat.acp._persist_chat_stream_outcome.await_args.args[1] == outcome
    assert chat.acp._notify_hub_completion.await_args.kwargs["failed"] is not cut
    assert events["turn_complete"]["error"] == (chat.limit.pause_text if cut else "ACP turn cancelled")
