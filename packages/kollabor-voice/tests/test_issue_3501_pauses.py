"""#3501: the room waits while the user thinks. #3500: LiveKit's own filters run on every line."""

import asyncio

import pytest

pytest.importorskip("numpy")
pytest.importorskip("livekit.agents")

from kollabor_voice import livekit_worker as lw  # noqa: E402
from livekit.agents import inference  # noqa: E402

CONFIG = lw.WorkerConfig(
    "ws://x", "jwt", "room", "room-1", 1, "http://127.0.0.1:1", "tok"
)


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
