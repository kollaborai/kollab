"""Words said while Kollab's own agent works show up at once, like typed ones (#3506)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from kollabor_agent.queue_processor import QueuedInput
from kollabor_agent.voice_admission import validate_voice_admission_context
from kollabor_tui.display_tap import publish_semantic
from tests.unit.llm.voice_admission_helpers import make_voice_origin_context
from tests.unit.test_chat_stream_native_review import (
    _prepare_triggered_plugin_stream,
    _rpc_call,
    _State,
)

WORDS = "What folder are we in?"


@pytest.fixture
def chat(tmp_path):
    """A native agent in the middle of a turn, and the stream its chat page reads."""
    state = _State()
    _logger, coordinator, queue, _stream, rpc = _prepare_triggered_plugin_stream(
        state, tmp_path, max_queue_size=3
    )
    queue.is_processing = True

    async def say(words=WORDS, turn="turn-1", **more):
        origin = {**make_voice_origin_context(turn), **more}
        assert await queue.enqueue(QueuedInput(words, {}, origin, request_ids=(turn,)))
        return origin

    async def page():
        events = (await _rpc_call(rpc, "state.chat_stream.subscribe", {}))["events"]
        shown = next(event["data"] for event in events if event["type"] == "snapshot")
        words = [
            (row["id"], "".join(part.get("text", "") for part in row["parts"]))
            for row in shown["rows"]
            if row["kind"] == "input"
        ]
        return words, {item["id"]: item["state"] for item in shown["inputs"]}

    return SimpleNamespace(
        say=say, page=page, queue=queue, coordinator=coordinator,
        call=lambda method, turn: _rpc_call(rpc, f"state.chat_stream.{method}", {"id": turn}),
    )  # fmt: skip


@pytest.mark.asyncio
async def test_spoken_words_are_listed_while_they_wait_and_shown_once_when_taken(chat):
    await chat.say()
    assert await chat.page() == ([("turn-1", WORDS)], {"turn-1": "queued"})
    publish_semantic(
        chat.queue.renderer, "turn_start", request_id="turn-1", request_ids=["turn-1"],
        turn_id="native-1", input_source="native",
    )  # fmt: skip
    assert await chat.page() == ([("turn-1", WORDS)], {"turn-1": "started"})


@pytest.mark.asyncio
async def test_words_that_start_a_turn_and_the_hidden_greeting_are_never_listed(chat):
    await chat.say("The user just turned voice on.", "greeting", voice_hidden=True)
    chat.queue.is_processing = False
    await chat.say()
    assert await chat.page() == ([], {})


@pytest.mark.asyncio
async def test_remove_takes_the_words_back_with_what_they_allowed(chat):
    origin = await chat.say()
    assert validate_voice_admission_context(origin)
    assert await chat.call("cancel_queued_input", "turn-1") == {"found": True, "cancelled": True}
    assert chat.queue.processing_queue.empty()
    assert not validate_voice_admission_context(origin)
    assert (await chat.page())[1] == {"turn-1": "ended"}


@pytest.mark.asyncio
async def test_send_now_takes_the_words_first_and_alone(chat):
    chat.coordinator.is_processing = False  # the running turn has just ended
    await chat.say("First thing.", "turn-1")
    origin = await chat.say(WORDS, "turn-2")
    assert await chat.call("send_now", "turn-2") == {
        "found": True, "accepted": True, "state": "queued",
    }  # fmt: skip
    waiting = [item.request_ids[0] for item in chat.queue.processing_queue._queue]
    assert waiting == ["turn-2", "turn-1"]
    assert validate_voice_admission_context(origin)
