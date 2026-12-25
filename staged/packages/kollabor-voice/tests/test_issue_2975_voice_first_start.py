"""#2975: a voice first start shows its live step and labels fallback downloads."""

import asyncio
import json

import pytest
from kollabor_voice.service import VoiceService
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


class _Models:
    def warmup(self):
        pass


class _ReadyEngine:
    def configure(self, force=False):
        pass

    def status(self):
        return {"state": "ready", "detail": ""}


class _Output:
    def run(self):
        async def idle():
            await asyncio.Event().wait()

        return idle()


def _prepare_with(tmp_path, preferences, details):
    (tmp_path / "preferences.json").write_text(json.dumps(preferences))

    def assets(root, progress):
        for detail in details:
            progress(state="downloading", detail=detail, downloaded=1, total=10)
        return {}

    service = VoiceService(
        tmp_path, load_assets=assets, load_models=lambda _: _Models()
    )
    service.models = _Models()
    service.speech = _ReadyEngine()
    service.stt = _ReadyEngine()
    service.output = _Output()
    seen = []
    original = service.progress

    def record(**state):
        seen.append(state)
        original(**state)

    service.progress = record
    return service, seen


@pytest.mark.asyncio
async def test_fallback_bundles_are_labelled_in_the_download_banner(tmp_path, monkeypatch):
    from kollabor_voice import speech_settings

    monkeypatch.setattr(speech_settings, "apple_silicon", lambda: True)
    service, seen = _prepare_with(
        tmp_path,
        {"stt_engine": "parakeet", "tts_engine": "vibevoice"},
        [
            "whisper-base / model.onnx",
            "kokoro / model.onnx",
            "parakeet-v3 / model.safetensors",
        ],
    )
    await service.prepare()
    if service.stt_prepare_task is not None:
        await service.stt_prepare_task

    details = [s["detail"] for s in seen if s.get("state") == "downloading"]
    assert details == [
        "whisper-base (fallback) / model.onnx",
        "kokoro (fallback) / model.onnx",
        "parakeet-v3 / model.safetensors",
    ]


@pytest.mark.asyncio
async def test_selected_bundles_are_not_labelled_as_fallbacks(tmp_path):
    service, seen = _prepare_with(
        tmp_path,
        {"stt_engine": "whisper", "tts_engine": "kokoro"},
        ["whisper-base / model.onnx", "kokoro / model.onnx"],
    )
    await service.prepare()
    if service.stt_prepare_task is not None:
        await service.stt_prepare_task

    details = [s["detail"] for s in seen if s.get("state") == "downloading"]
    assert details == ["whisper-base / model.onnx", "kokoro / model.onnx"]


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
