"""#3501: the room waits while the user thinks. #3500: LiveKit's own filters run on every line."""

import asyncio

import pytest

pytest.importorskip("numpy")
pytest.importorskip("livekit.agents")

from kollabor_voice import livekit_worker as lw  # noqa: E402
from livekit.agents import inference  # noqa: E402
from test_livekit_worker import CONFIG, Rig, run, until  # noqa: E402


def test_the_session_learns_how_long_this_user_pauses():
    async def main():
        detector = inference.TurnDetector(version="v1-mini")
        worker = lw.Worker(CONFIG, None, None, None, models=lw.Models(None, detector))
        return worker.build_session().options.endpointing

    options = asyncio.run(main())
    assert options == {
        "mode": "dynamic",
        "min_delay": 0.7,
        "max_delay": 4.0,
        "alpha": 0.9,
    }


async def two_halves(first, second):
    """`second` is still being written when LiveKit ends the turn after it, as on a busy
    computer. Returns what the Engine was sent."""
    async with Rig([first, second], [["done"], ["done"]]) as rig:
        ended, written = asyncio.Event(), asyncio.Event()
        transcribe, turn_over = (
            rig.adapter.transcribe,
            rig.worker.agent.on_user_turn_completed,
        )

        async def slow(binding, frames):
            if len(rig.adapter.utterances) == 1:
                await written.wait()
            async for event in transcribe(binding, frames):
                yield event

        async def noted(turn_ctx, new_message):
            ended.set()
            await turn_over(turn_ctx, new_message)

        rig.adapter.transcribe = slow
        rig.worker.agent.on_user_turn_completed = noted
        for kind in ("start", "end", "start"):  # they go on before the pause is over
            rig.vad.emit(kind, 0.8)
        await until(lambda: len(rig.adapter.heard) == 1)
        rig.vad.emit("end", 0.8)
        await asyncio.wait_for(ended.wait(), 5)
        written.set()
        await until(lambda: rig.engine.requests and len(rig.adapter.heard) == 2)
        await until(lambda: rig.worker.agent_state == "listening")
    return [request["display_text"] for request in rig.engine.requests]


def test_words_still_being_written_stay_in_the_same_message():
    halves = "I want to change the checkout page, and", "make the buy button bigger."
    assert run(two_halves(*halves)) == [" ".join(halves)]


def test_a_cough_after_the_words_holds_nothing_back():
    assert run(two_halves("What changed today?", "")) == ["What changed today?"]


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ("**Done.** The `cart` works 🎉", "Done. The cart works"),
        ("It takes ~~two days~~ an hour.", "It takes  an hour."),
        ("I fixed a file and pushed a commit.", "I fixed a file and pushed a commit."),
        ("🎉", ""),
    ],
)
def test_livekit_filters_each_line(line, said):
    assert asyncio.run(lw.plain(line)) == said
