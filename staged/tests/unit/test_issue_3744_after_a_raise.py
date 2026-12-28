"""What an agent does after a raise of its spend limit shows like any other work (#3744)."""

import contextvars
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.state.chat_stream import ChatStreamService
from kollabor_agent.queue_processor import QueuedInput
from kollabor_tui.display_tap import DisplayTap, publish_semantic
from kollabor_tui.turn_context import current_turn
from tests.unit.test_issue_2168_spend_gate import Agent


class Watched(Agent):
    """An agent with an open chat page. An answer may also be a function that gives the text, or fails."""

    def __init__(self, folder, answers):
        super().__init__(folder, answers)
        self.offered_stop = []  # whether the page did, during each model call
        self.waiting = None
        self.queue.on_spend_pause = self._wait
        del self.queue._execute_llm_turn_inner  # the real one, down to the model
        case = self.fixture
        case._reply_with("")
        case.streaming_handler.call_llm = AsyncMock(side_effect=self.call_model)
        case.response_parser.parse_response.side_effect = lambda text: {
            "content": text, "components": {}, "turn_completed": text != "tool",
        }
        shown = AsyncMock(side_effect=lambda _all, text, *_, **__: (text, False, False))
        self.queue._emit_llm_response_and_handle = shown
        self.events = []
        tap = DisplayTap(on_event=self.events.append)
        tap.conversation_source = lambda: "chat"
        find = MagicMock(side_effect=lambda name: tap if name == "display_tap" else None)
        self.queue.renderer.get_service = find
        self.page = ChatStreamService(SimpleNamespace(
            _event_bus=SimpleNamespace(get_service=find),
            _llm_service=SimpleNamespace(conversation_history=[]),
            get_conversation_uid=lambda: "chat",
            chat_stream_snapshot=lambda: {"rows": [], "turns": [], "inputs": []},
        ))
        self.page.subscribe({"after": None, "conversation_uid": None})

    def _wait(self):
        self.waiting = self.waiting or contextvars.copy_context()

    def raise_limit(self):
        """The app's wait for a raise starts where the limit cut the turn, so it has the context of that turn."""
        self.limit.set(20)
        loop = self.fixture.loop
        loop.run_until_complete(loop.create_task(self.go_on(), context=self.waiting))

    async def call_model(self, *_args, **_kwargs):
        self.calls.append([row.content for row in self.history])
        self.offered_stop.append(self.offers_stop)
        self.fixture.session_stats["total_cost_usd"] = len(self.calls)
        answer = self.answers.pop(0)
        text = answer() if callable(answer) else answer
        self.publish("token", text="Working." if text == "tool" else text)
        if text == "tool":
            call = f"tool-{len(self.calls)}"
            self.publish("tool_start", tool_id=call, tool_name="terminal")
            self.publish("tool_result", tool_id=call, tool_name="terminal", success=True, output="ok")
        return text

    def publish(self, event, **fields):
        publish_semantic(self.queue.renderer, event, **fields)

    async def ask(self, text):
        """A message from the page."""
        self.page._ensure_input_row("chat", text, text=text)
        await self.queue.enqueue(QueuedInput(text, {}, request_ids=(text,)))

    def asks(self, text):
        async def ask():
            await self.ask(text)
            await self.drain()

        self.run(ask())

    @property
    def chat(self):
        """The chat from top to bottom."""
        rows = self.page._rows.get("chat", {}).values()
        return ["".join(part.get("text", "") for part in row["parts"]) or row["kind"] for row in rows]

    @property
    def ends(self):
        """Why each turn ended, in the order that the page heard it."""
        return [event["stop_reason"] for event in self.events if event["type"] == "turn_complete"]

    @property
    def offers_stop(self):
        return any(turn["state"] == "running" for turn in self.page._turns.get("chat", {}).values())


@pytest.fixture
def agent(tmp_path):
    made = []

    def make(*answers):
        made.append(Watched(tmp_path, answers))
        made[-1].limit.set(1)
        return made[-1]

    yield make
    for each in made:
        each.fixture.tearDown()


def test_the_rest_comes_last_and_can_be_stopped(agent):
    lapis = agent("tool", "Done.")
    lapis.asks("fix the test")
    assert not lapis.offers_stop, "it waits for the limit"

    lapis.raise_limit()
    assert lapis.chat == ["fix the test", "Working.", "tool", "Done."]
    assert lapis.offered_stop == [True, True]
    assert not lapis.offers_stop
    assert lapis.ends == ["spend_limit", "end_turn"]


def test_the_answer_to_a_message_of_the_pause_shows_below_it(agent):
    lapis = agent("tool", "Both done.")
    lapis.asks("fix the test")
    lapis.asks("and the docs too")

    lapis.raise_limit()
    assert lapis.chat == ["fix the test", "Working.", "tool", "and the docs too", "Both done."]
    assert lapis.offered_stop == [True, True]
    assert not lapis.offers_stop


def test_a_message_that_comes_as_the_rest_is_done_has_its_own_answer(agent):
    lapis = agent("tool", "tool", "Sure.")

    def done():
        lapis.fixture.loop.call_soon(lambda: lapis.fixture.loop.create_task(lapis.ask("one more")))
        return "Done."

    lapis.answers[1] = done
    lapis.asks("fix the test")
    lapis.raise_limit()
    assert lapis.chat == ["fix the test", "Working.", "tool", "Done.", "one more", "Sure."]
    assert lapis.offered_stop == [True, True, True]
    assert not lapis.offers_stop


def test_the_chat_shows_the_rest_after_a_restart_in_the_pause(agent):
    before = agent("tool")
    before.asks("fix the test")

    after = agent("Done.")
    after.fixture.session_stats.update(before.fixture.session_stats)
    after.raise_limit()
    assert after.chat == ["Done."]
    assert after.offered_stop == [True]
    assert not after.offers_stop


def test_the_rest_of_a_goal_belongs_to_nobody_else(agent):
    lapis = agent("tool", "Done.")

    async def goal():
        current_turn.set({"turn_id": "goal-turn", "origin": {"kind": "goal"}})
        await lapis.send("fix the test")

    lapis.run(goal())
    lapis.raise_limit()
    assert lapis.offered_stop[1:] == [True]
    assert not lapis.offers_stop, "the page waits for the goal's own end of a turn that says it is a goal's"


def test_a_second_cut_ends_it_again(agent):
    lapis = agent("tool", "tool", "Done.")
    lapis.asks("fix the test")
    lapis.limit.set(2)
    loop = lapis.fixture.loop
    loop.run_until_complete(loop.create_task(lapis.go_on(), context=lapis.waiting))
    assert not lapis.offers_stop

    lapis.raise_limit()
    assert lapis.chat == ["fix the test", "Working.", "tool", "Working.", "tool", "Done."]
    assert lapis.offered_stop == [True, True, True]
    assert not lapis.offers_stop


def test_stop_ends_it(agent):
    lapis = agent("tool", "tool", "tool")
    lapis.answers[1] = lambda: lapis.queue.request_cancellation(origin="human") and "tool"
    lapis.asks("fix the test")
    lapis.raise_limit()
    assert lapis.offered_stop == [True, True]
    assert not lapis.offers_stop
    assert lapis.ends == ["spend_limit", "cancelled"]


def test_stop_between_two_calls_ends_it(agent):
    lapis = agent("tool", "tool", "tool")
    lapis.asks("fix the test")
    one_call = lapis.queue.continue_conversation

    async def then_stop(parent):
        await one_call(parent)
        lapis.queue.request_cancellation(origin="human")

    lapis.queue.continue_conversation = then_stop
    lapis.raise_limit()
    assert lapis.offered_stop == [True, True]
    assert not lapis.offers_stop
    assert lapis.ends == ["spend_limit", "cancelled"]


def test_a_failure_ends_it_and_shows(agent):
    lapis = agent("tool")
    lapis.asks("fix the test")
    lapis.fixture.event_bus.emit_with_hooks = AsyncMock(side_effect=RuntimeError("a hook said no"))
    lapis.raise_limit()
    assert not lapis.offers_stop
    assert lapis.ends == ["spend_limit", "error"]
    assert "a hook said no" in lapis.chat[-1]
