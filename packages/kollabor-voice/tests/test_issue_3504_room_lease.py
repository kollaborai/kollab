"""#3504: a room that missed its check-in with the voice service takes voice back by itself."""

import asyncio
import time

import pytest
from kollabor_voice import speech_adapter
from kollabor_voice.speech_adapter import AdapterError
from test_speech_adapter import BINDING, mic, run, service, with_room  # noqa: F401


async def lose(voice, seconds=60):
    """The room was frozen: the service's own loop finds the lease too old and drops it."""
    voice.owner["heartbeat"] -= seconds
    if not voice.owner_alive():
        await voice.release_owner()


async def hear(adapter):
    return [
        e.text
        async for e in adapter.transcribe(BINDING, mic(6))
        if e.kind == "transcript"
    ]


def test_what_is_said_and_heard_after_the_loss_goes_through(service):  # noqa: F811
    async def scenario(adapter):
        await lose(service)
        heard = await hear(adapter)
        await lose(service)
        spoken = [
            frame
            async for frame in adapter.synthesize(BINDING, "Hello.", asyncio.Event())
        ]
        return heard, len(spoken)

    heard, spoken = run(with_room(service, scenario))
    assert heard == ["hello room", "hello room"] and spoken > 0


def test_a_quiet_room_takes_voice_back_with_its_next_check_in(
    service, monkeypatch
):  # noqa: F811
    monkeypatch.setattr(speech_adapter, "LEASE_BEAT_S", 0.01)

    async def scenario(adapter):
        await lose(service)
        assert service.owner is None
        end = time.monotonic() + 5
        while service.owner is None and time.monotonic() < end:
            await asyncio.sleep(0.01)
        return service.owner and service.owner["client_id"]

    assert run(with_room(service, scenario)) == "livekit:room-1"


def test_a_room_keeps_voice_through_a_freeze_of_ten_seconds(service):  # noqa: F811
    async def scenario(adapter):
        epoch = service.owner["epoch"]
        await lose(service, 10)
        return service.owner is not None and service.owner["epoch"] == epoch

    assert run(with_room(service, scenario))


def test_a_terminal_chat_still_gives_the_microphone_back_after_three_seconds(
    service,
):  # noqa: F811
    async def scenario():
        await service.dispatch(
            {"op": "claim", "client_id": "tui", "claim_id": "c", "activated_at": 1}
        )
        service.owner["heartbeat"] -= 4
        return service.owner_alive()

    service.recorder_factory = lambda: pytest.fail("no microphone in a test")
    service.setup = {"state": "starting"}
    assert not run(scenario())


def test_a_chat_that_took_voice_later_keeps_it(service):  # noqa: F811
    async def scenario(adapter):
        await service.dispatch(
            {
                "op": "claim",
                "client_id": "livekit:newer",
                "claim_id": "n",
                "activated_at": time.time() + 1,
                "capture": False,
            }
        )
        with pytest.raises(AdapterError) as taken:
            await hear(adapter)
        await lose(
            service
        )  # the newer one is gone too: this room is still the older one
        with pytest.raises(AdapterError) as gone:
            await hear(adapter)
        return taken.value.code, gone.value.code, service.owner

    assert run(with_room(service, scenario)) == ("not_owner", "superseded", None)
