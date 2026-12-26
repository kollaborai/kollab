"""#3627: the microphone is green only in the chat that Kollab hears. A chat whose voice another chat took ends its room."""

import asyncio
import time

from kollabor_voice import speech_adapter
from test_livekit_worker import Rig
from test_speech_adapter import run, service, with_room  # noqa: F401


def take(voice):
    """A newer press in another chat."""
    return voice.dispatch(
        {
            "op": "claim",
            "client_id": "livekit:newer",
            "claim_id": "n",
            "activated_at": time.time() + 1,
            "capture": False,
        }
    )


def test_the_room_hears_that_another_chat_took_voice(service, monkeypatch):  # noqa: F811
    monkeypatch.setattr(speech_adapter, "LEASE_BEAT_S", 0.01)

    async def scenario(adapter):
        lost = asyncio.Event()
        adapter.on_lost = lost.set
        await asyncio.sleep(0.1)
        before = lost.is_set()
        await take(service)
        await asyncio.wait_for(lost.wait(), 5)
        return before, service.owner["client_id"]

    assert run(with_room(service, scenario)) == (False, "livekit:newer")


def test_a_service_that_does_not_answer_is_no_loss(service, monkeypatch):  # noqa: F811
    monkeypatch.setattr(speech_adapter, "LEASE_BEAT_S", 0.01)

    async def scenario(adapter):
        lost, asked = asyncio.Event(), []
        adapter.on_lost = lost.set

        async def silent(op, **params):
            asked.append(op)
            raise TimeoutError

        call, adapter.client.call = adapter.client.call, silent
        while len(asked) < 3:
            await asyncio.sleep(0.01)
        adapter.client.call = call
        return lost.is_set()

    assert run(with_room(service, scenario)) is False


def test_the_room_says_why_and_ends():
    async def scenario():
        async with Rig() as rig:
            rig.adapter.on_lost()
            await asyncio.wait_for(asyncio.shield(rig.task), 10)
        return [body for path, body in rig.poster.posts if path == "events"]

    events = run(scenario())
    said = [e["payload"] for e in events if e["event"] == "voice.error"]
    assert [p["message"] for p in said] == ["Voice is active in another chat"]
