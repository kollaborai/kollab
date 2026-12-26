"""The agent itself answers the user's voice, through the real turn loop (#3506)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.llm.voice_mode import ANSWER_REMINDER, ON_NOTE, REMINDER, XML_NOTE, VoiceMode
from kollabor_agent.queue_processor import QueuedInput, merge_livekit_origin_contexts
from kollabor_events.data_models import ConversationMessage
from kollabor_tui.display_tap import DisplayTap
from tests.unit.llm import test_queue_processor as queue_rig
from tests.unit.llm.voice_admission_helpers import make_voice_origin_context


class Agent:
    """One agent's queue; its model answers from `replies`, one per call.

    A reply that ends in "..." is a round with tools: the turn goes on after it.
    """

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._case = queue_rig.TestQueueProcessor()
        self._case.setUp()
        self._case.loop.close()
        self._case._reply_with("")
        self.queue = self._case.processor
        self.said: list[str] = []
        self.voice = self.queue.voice_mode = VoiceMode(self.said.append)
        self.tools = self._case.native_tools_handler
        self.tools.tools = [{"name": "terminal"}]
        self.history = self._case.conversation_history
        self._case.add_message_fn.side_effect = lambda message, **_: self.history.append(message)
        self.queue._add_message_fn = self._case.add_message_fn
        self.replies: list[object] = []
        self.tap = DisplayTap()
        self._case.renderer.get_service = MagicMock(return_value=self.tap)
        self.calls = 0
        self.offered: list[list[str]] = []  # the tools each model call had
        self._case.streaming_handler.call_llm = AsyncMock(side_effect=self._answer)

        async def handle(response, clean_response, *_args, **_kwargs):
            return clean_response, False, False

        self.queue._emit_llm_response_and_handle = AsyncMock(side_effect=handle)
        self._case.response_parser.parse_response.side_effect = lambda text: {
            "content": text, "components": {}, "turn_completed": not text.endswith("..."),
        }
        self.between_rounds = lambda: None

    async def _answer(self, *_args, **_kwargs) -> str:
        self.calls += 1
        self.offered.append([tool["name"] for tool in self.queue._native_tools_for_turn() or []])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply() if callable(reply) else str(reply)

    @property
    def shown(self) -> list[str]:
        """What went on the screen as the agent's reply."""
        display = self._case.message_display_service.display_complete_response
        return [call.kwargs["response"] for call in display.call_args_list]

    def told(self) -> list[str]:
        """The notes on each message and tool result, "" where there are none."""
        return [m.metadata.get("injected_context", "") for m in self.history if m.role != "assistant"]

    async def hear(self, text: str, turn: str = "turn-1", *, typed: bool = False) -> None:
        origin = None if typed else make_voice_origin_context(turn)
        self.voice.user_said(spoken=not typed)
        await self.queue.enqueue(QueuedInput(text, {}, origin_context=origin))

    async def run(self) -> None:
        async def next_round():
            if self.history[-1].content.endswith("..."):
                self.history.append(ConversationMessage(role="tool", content="result"))
            self.between_rounds()
            await self.queue.continue_conversation("parent")

        await self.queue.process_queue(
            MagicMock(), lambda m: self.queue.process_message_batch(m, "parent"), next_round
        )


@pytest.fixture
def agent():
    loop = asyncio.new_event_loop()
    yield Agent(loop)
    loop.close()


@pytest.mark.asyncio
async def test_the_agent_can_speak_only_while_the_user_listens(agent):
    agent.replies = ["one", "two", "three"]
    await agent.hear("hi", typed=True)
    await agent.run()
    agent.voice.turn_on()
    await agent.hear("and now", typed=True)
    await agent.run()
    agent.voice.turn_off()
    await agent.hear("and now", typed=True)
    await agent.run()

    assert agent.offered == [["terminal"], ["terminal", "speak"], ["terminal"]]


@pytest.mark.asyncio
async def test_it_is_told_once_that_voice_is_on_and_once_that_it_is_off(agent):
    agent.voice.turn_on()
    for words in ("one", "two"):
        agent.replies = ["Fine."]
        await agent.hear(words, typed=True)
        await agent.run()
    agent.voice.turn_off()
    for words in ("three", "four"):
        agent.replies = ["Fine."]
        await agent.hear(words, typed=True)
        await agent.run()

    on, nothing, off, still_nothing = agent.told()
    assert on == ON_NOTE and nothing == still_nothing == ""
    assert off.startswith("Voice mode is off.")


@pytest.mark.asyncio
async def test_a_model_without_native_tools_learns_the_tag(agent):
    agent.tools.tools = None
    agent.voice.turn_on()
    agent.replies = ["Fine."]
    await agent.hear("hi", typed=True)
    await agent.run()

    assert agent.told() == [f"{ON_NOTE}\n{XML_NOTE}"]


@pytest.mark.asyncio
async def test_an_answer_only_in_writing_gets_one_more_round_to_say_it(agent):
    agent.voice.turn_on()

    def says_it():
        agent.voice.say("Yes, it's green.")
        return "."

    agent.replies = ["The build is green.", says_it]
    await agent.hear("is it green")
    await agent.run()

    assert agent.calls == 2 and agent.said == ["Yes, it's green."]
    [reminder] = [m for m in agent.history if m.content == ANSWER_REMINDER]
    assert reminder.metadata["hidden"] is True  # the user never said it
    assert agent.shown == ["The build is green."]  # the lone period stays off the screen
    ends = [e for e in agent.tap.get_snapshot() if e["type"] == "turn_complete"]
    assert len(ends) == 1  # one turn for the client


@pytest.mark.asyncio
async def test_the_reminder_never_comes_twice_or_after_typed_words(agent):
    agent.voice.turn_on()
    agent.replies = ["Green.", "Still only written."]
    await agent.hear("is it green")
    await agent.run()
    assert agent.calls == 2

    agent.replies = ["Yes."]
    await agent.hear("typed", typed=True)
    await agent.run()
    assert agent.calls == 3


@pytest.mark.asyncio
async def test_a_line_that_was_not_for_the_agent_gets_no_reminder(agent):
    agent.voice.turn_on()
    agent.replies = ["."]
    await agent.hear("honey, dinner is ready")
    await agent.run()

    assert agent.calls == 1 and agent.shown == []


@pytest.mark.asyncio
async def test_words_said_meanwhile_come_before_the_reminder(agent):
    """The agent answers those first, and their answer is the one asked for out loud."""
    agent.voice.turn_on()

    def talked_on():
        asyncio.ensure_future(agent.hear("and the tests?", "turn-2"))
        return "The build is green."

    async def answer(*_args, **_kwargs):
        reply = await Agent._answer(agent)
        await asyncio.sleep(0)  # their words arrive while the answer is written
        return reply

    agent._case.streaming_handler.call_llm = AsyncMock(side_effect=answer)

    def says_it():
        agent.voice.say("Both are green.")
        return "."

    agent.replies = [talked_on, "The tests passed.", says_it]
    await agent.hear("is it green")
    await agent.run()

    assert [m.content for m in agent.history] == [
        "is it green", "The build is green.", "and the tests?", "The tests passed.",
        ANSWER_REMINDER, ".",
    ]
    assert agent.said == ["Both are green."]


@pytest.mark.asyncio
async def test_a_long_silence_is_mentioned_once(agent):
    agent.voice.turn_on()

    def work():  # 25 s of it before every round
        agent.queue.processing_start_time -= 25
        agent.voice._silent_since -= 25

    agent.between_rounds = work
    agent.replies = ["Looking...", "Fixing...", "Testing...", "."]
    await agent.hear("fix the build", typed=True)
    await agent.run()

    # with the first result after 20 s, and never again
    assert agent.told() == [ON_NOTE, REMINDER, "", ""]


@pytest.mark.asyncio
async def test_spoken_words_that_join_a_typed_turn_never_change_its_model(agent):
    agent.voice.turn_on()
    origins = []

    def look():
        origins.append(agent.queue.voice_model_origin)
        agent.voice.say("On it.")
        return "."

    async def answer(*_args, **_kwargs):
        reply = await Agent._answer(agent)
        if agent.calls == 1:
            await agent.hear("and the tests?")
        return reply

    agent._case.streaming_handler.call_llm = AsyncMock(side_effect=answer)
    agent.replies = ["Looking...", look]
    await agent.hear("is it green", typed=True)
    await agent.run()
    assert origins == [None]

    agent.replies = [look]
    await agent.hear("a turn that begins with the voice")
    await agent.run()
    assert origins[1]["source"] == "livekit_voice"
    assert agent.queue.voice_model_origin is None  # nothing runs now


@pytest.mark.asyncio
@pytest.mark.parametrize(("typed", "job"), [(True, "default"), (False, "voice")])
async def test_a_failed_model_is_named_by_the_job_it_ran_for(agent, typed, job):
    """The Voice column of Providers has its own fallback Profile (#2341)."""
    agent.replies = [RuntimeError("Usage limit reached.")] * 4
    await agent.hear("is it green", typed=typed)
    await agent.run()

    from kollabor_events import EventType

    errors = [
        call.args[1] for call in agent._case.event_bus.emit_with_hooks.await_args_list
        if call.args[0] == EventType.LLM_REQUEST_ERROR
    ]
    assert errors and {error["job"] for error in errors} == {job}


def test_words_said_one_after_the_other_in_one_room_stay_one_grant():
    first, second = make_voice_origin_context("turn-1"), make_voice_origin_context("turn-2")
    merged = merge_livekit_origin_contexts(
        [QueuedInput("a", {}, origin_context=first), QueuedInput("b", {}, origin_context=second)]
    )
    assert merged is not None and merged["turn_id"] == "turn-2"
    assert merged["voice_tool_policy"] == "voice_terminal_hub_v1"


@pytest.mark.parametrize("other", [{"generation": 2}, {"voice_session_id": "voice-session-2"}])
def test_words_from_two_rooms_never_share_a_grant(other):
    merged = merge_livekit_origin_contexts([
        QueuedInput("a", {}, origin_context=make_voice_origin_context("turn-1")),
        QueuedInput("b", {}, origin_context=make_voice_origin_context("turn-2", **other)),
    ])
    assert merged is not None and merged["voice_tool_policy"] == "invalid"
