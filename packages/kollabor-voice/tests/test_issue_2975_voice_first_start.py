"""#2975: a voice first start shows its live step."""

import asyncio

import pytest
from kollabor_voice.speech_adapter import map_readiness


def test_starting_setup_shows_the_live_speech_step():
    status = {
        "state": "warming",
        "detail": "Warming transcription and speech",
        "transcription": {},
        "speech": {
            "state": "loading",
            "engine": "vibevoice",
            "detail": "Installing isolated VibeVoice support",
        },
    }
    ready = map_readiness(status)
    assert ready.state == "starting"
    assert ready.detail == "Installing isolated VibeVoice support"


def test_starting_setup_shows_the_live_transcription_step():
    status = {
        "state": "warming",
        "detail": "Warming transcription and speech",
        "transcription": {
            "state": "warming",
            "engine": "parakeet",
            "detail": "Loading and warming Parakeet v3",
        },
        "speech": {"state": "ready", "engine": "vibevoice"},
    }
    ready = map_readiness(status)
    assert ready.state == "starting"
    assert ready.detail == "Loading and warming Parakeet v3"


def test_ready_setup_shows_the_live_transcription_step():
    status = {
        "state": "off",
        "transcription": {
            "state": "loading",
            "engine": "parakeet",
            "detail": "Installing isolated Parakeet v3 support",
        },
        "speech": {"state": "ready", "engine": "vibevoice"},
    }
    ready = map_readiness(status)
    assert ready.state == "starting"
    assert ready.detail == "Installing isolated Parakeet v3 support"


def test_starting_setup_keeps_its_detail_without_a_live_step():
    status = {"state": "warming", "detail": "Warming transcription and speech"}
    ready = map_readiness(status)
    assert ready.state == "starting"
    assert ready.detail == "Warming transcription and speech"


def test_wait_ready_reposts_when_only_the_step_detail_changes(monkeypatch):
    pytest.importorskip("numpy")
    pytest.importorskip("livekit.agents")
    from kollabor_voice import livekit_worker as lw
    from kollabor_voice.speech_adapter import SpeechReadiness
    from test_livekit_worker import CONFIG, Rig, events

    rig = Rig()
    rig.adapter.states = iter(
        [
            SpeechReadiness("starting", "Installing isolated Parakeet v3 support"),
            SpeechReadiness("starting", "Loading and warming Parakeet v3"),
            SpeechReadiness("ready"),
        ]
    )
    monkeypatch.setattr(lw, "READINESS_POLL_S", 0)
    worker = lw.Worker(CONFIG, rig.room, rig.adapter, rig.poster)

    async def scenario():
        await worker.wait_ready()
        await worker.drain()

    asyncio.run(asyncio.wait_for(scenario(), 10))
    progress = [e["payload"] for e in events(rig.poster, "voice.state")]
    assert [(p["state"], p["detail"]) for p in progress] == [
        ("starting", "Installing isolated Parakeet v3 support"),
        ("starting", "Loading and warming Parakeet v3"),
    ]
