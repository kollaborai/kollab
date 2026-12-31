"""An agent that pauses at its spend limit (#2168) says so to a user who listens (#3506)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.llm.llm_coordinator import LLMService
from kollabor.llm.voice_mode import PAUSED_LINE, VoiceMode
from kollabor_agent.queue_processor import QueuedInput
from tests.unit.llm.voice_admission_helpers import make_voice_origin_context
from tests.unit.test_issue_3506_agent_speaks import agent  # noqa: F401 - the fixture


@pytest.fixture
def at_limit(agent):  # noqa: F811
    """The agent of the test, whose limit is reached after its first model call, or after `paid` ones."""
    limit = SimpleNamespace(paused=False, limit_usd=1, pause_text="Paused.", state=dict)
    limit.paused_after = lambda _cost: limit.paused
    agent.queue.spend_limit = limit
    agent.paid = 1
    agent.models = []  # whether each model call was the voice's own
    ask = agent._case.streaming_handler.call_llm.side_effect

    async def call(*args, **kwargs):
        agent.models.append("voice" if agent.queue.voice_model_origin else "chat")
        limit.paused = len(agent.models) == agent.paid
        return await ask(*args, **kwargs)

    agent._case.streaming_handler.call_llm = AsyncMock(side_effect=call)

    async def raise_it():
        limit.paused = False
        if agent.queue.take_up_after_limit():
            await agent.run()

    agent.raise_limit = raise_it
    return agent


@pytest.mark.asyncio
async def test_the_user_hears_that_the_limit_cut_the_work(at_limit):
    at_limit.voice.turn_on()

    def look():
        at_limit.voice.say("I'll have a look.")
        return "Looking..."

    at_limit.replies = [look]
    await at_limit.hear("tidy up the folder")
    await at_limit.run()

    assert at_limit.calls == 1
    assert at_limit.said == ["I'll have a look.", PAUSED_LINE]


@pytest.mark.asyncio
async def test_words_said_in_the_pause_get_the_line_again_and_other_agents_do_not(at_limit):
    at_limit.voice.turn_on()
    at_limit.replies = ["All done."]
    await at_limit.hear("tidy up the folder", typed=True)
    await at_limit.run()
    assert at_limit.said == [], "it finished its work: there is nothing to say yet"

    await at_limit.hear("are you there", "turn-2")
    await at_limit.run()
    assert at_limit.said == [PAUSED_LINE]

    await at_limit.queue.enqueue("a message of another agent")
    await at_limit.run()
    assert at_limit.said == [PAUSED_LINE]


@pytest.mark.asyncio
async def test_words_that_waited_when_the_limit_cut_the_work_get_one_line(at_limit):
    at_limit.voice.turn_on()

    def look():
        at_limit.voice.user_said(spoken=True)
        at_limit.queue.processing_queue.put_nowait("and the docs too")
        return "Looking..."

    at_limit.replies = [look]
    await at_limit.hear("tidy up the folder")
    await at_limit.run()

    assert at_limit.said == [PAUSED_LINE]


@pytest.mark.asyncio
async def test_nothing_is_said_when_nobody_listens(at_limit):
    at_limit.replies = ["Looking..."]
    await at_limit.hear("tidy up the folder", typed=True)
    await at_limit.run()

    assert at_limit.calls == 1 and at_limit.said == []


@pytest.mark.asyncio
async def test_a_spoken_turn_goes_on_with_the_voice_model(at_limit):
    at_limit.voice.turn_on()
    at_limit.replies = ["Looking...", "All done.", "Hi."]
    await at_limit.hear("tidy up the folder")
    await at_limit.run()
    await at_limit.raise_limit()
    assert at_limit.models == ["voice", "voice"]

    await at_limit.hear("hi", typed=True)
    await at_limit.run()
    assert at_limit.models[2:] == ["chat"], "a typed turn after it has its own model"


@pytest.mark.asyncio
async def test_a_typed_turn_that_spoken_words_joined_goes_on_with_its_own_model(at_limit):
    at_limit.voice.turn_on()
    at_limit.paid = 2
    at_limit.replies = ["Looking...", "Looking...", "All done."]
    at_limit.between_rounds = lambda: None if at_limit.calls > 1 else at_limit.queue.processing_queue.put_nowait(
        QueuedInput("and the docs too", {}, origin_context=make_voice_origin_context("turn-2"))
    )
    await at_limit.hear("tidy up the folder", typed=True)
    await at_limit.run()
    assert at_limit.said == [PAUSED_LINE]

    await at_limit.raise_limit()
    assert at_limit.models == ["chat", "chat", "chat"]


@pytest.mark.asyncio
async def test_after_a_new_chat_a_cut_typed_turn_does_not_decide_the_model_of_a_spoken_one(at_limit):
    at_limit.voice.turn_on()
    at_limit.replies = ["Looking...", lambda: at_limit.voice.say("Hi.") or "."]
    await at_limit.hear("tidy up the folder", typed=True)
    await at_limit.run()
    at_limit.queue.session_stats.clear()  # New Chat
    at_limit.queue.spend_limit.paused = False

    await at_limit.hear("hello")
    await at_limit.run()
    assert at_limit.models == ["chat", "voice"]


@pytest.mark.parametrize(
    ("paused", "acp", "queued"), [(True, None, False), (False, None, True), (True, object(), True)]
)
def test_a_paused_agent_says_so_instead_of_a_greeting(paused, acp, queued):
    said = []
    service = MagicMock(spec=LLMService)
    service.voice_mode = VoiceMode(said.append)
    service.voice_mode.turn_on()
    service._queue_processor = SimpleNamespace(spend_paused=paused)
    service._active_acp.return_value = acp
    service._spoken_stop.return_value = False
    greeting = {**make_voice_origin_context("turn-1"), "voice_hidden": True}

    answer = LLMService._hear(service, "Greet the user.", greeting, by_user=False)

    assert (answer is None) == queued
    assert said == ([] if queued else [PAUSED_LINE])
