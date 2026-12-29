"""#3004: hearing and speaking load at the same time, and an engine that is not picked is not on this computer."""

import asyncio
import io
import itertools
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

import pytest

np = pytest.importorskip("numpy", reason="Run audio backend checks with the isolated audio runtime")

from kollabor_voice import audio, speech, speech_settings, transcription  # noqa: E402
from kollabor_voice import client as client_module  # noqa: E402
from kollabor_voice.client import VoiceClient  # noqa: E402
from kollabor_voice.control import VoiceError  # noqa: E402
from kollabor_voice.service import VoiceService  # noqa: E402
from kollabor_voice.speech import SpeechEngine  # noqa: E402
from kollabor_voice.speech_adapter import map_readiness  # noqa: E402
from kollabor_voice.speech_settings import save_speech_preferences  # noqa: E402
from kollabor_voice.transcription import TranscriptionEngine  # noqa: E402

AUDIO = np.zeros(16000, np.float32)


@pytest.fixture
def root(monkeypatch):
    # Short: the service's socket path must fit in sun_path.
    with tempfile.TemporaryDirectory(prefix="kv-", dir="/tmp") as directory:
        monkeypatch.setenv("HOME", directory)
        monkeypatch.setattr(speech_settings, "apple_silicon", lambda: True)
        yield Path(directory)


async def until(condition, seconds=20):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.01)


class Local:
    """Stands in for LocalModels: remembers what was fetched and loaded."""

    def __init__(self):
        self.prepared = []

    def prepare(self, name, progress=lambda **_: None):
        self.prepared.append(name)

    def transcribe(self, samples, names=()):
        self.prepare("whisper-base")
        return "from whisper", "en"

    def synthesize(self, text, **_):
        self.prepare("kokoro")
        return AUDIO, 24000


class Worker:
    """Stands in for the Parakeet and the VibeVoice worker."""

    loading = staticmethod(lambda: None)

    def __init__(self, root, *args):
        type(self).loading()
        self.ready = {"device": "gpu", "rate": 24000, "cold_seconds": 1.0}
        self.process = types.SimpleNamespace(pid=42, poll=lambda: None)

    def transcribe(self, samples):
        return "from parakeet"

    def close(self):
        pass


@pytest.fixture
def workers(monkeypatch):
    ears, voice = type("Ears", (Worker,), {}), type("Voice", (Worker,), {})
    monkeypatch.setattr(transcription, "ParakeetWorker", ears)
    monkeypatch.setattr(speech, "VibeVoiceWorker", voice)
    return ears, voice


@pytest.mark.asyncio
async def test_hearing_and_speaking_load_at_the_same_time(root, workers):
    together = threading.Barrier(2, timeout=15)
    for worker in workers:
        worker.loading = staticmethod(together.wait)
    service = VoiceService(root, load_models=lambda _: Local())
    await service.start()
    try:
        await until(lambda: service.setup["state"] in {"ready", "error"})
        assert service.setup["state"] == "ready" and not together.broken
        assert map_readiness(service.status()).state == "ready"
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_voice_is_ready_only_when_it_can_hear(root, workers):
    ears, _ = workers
    heard = threading.Event()
    ears.loading = staticmethod(lambda: heard.wait(15))
    service = VoiceService(root, load_models=lambda _: Local())
    await service.start()
    try:
        await until(lambda: service.speech and service.speech.status()["state"] == "ready")
        assert not service.status()["ready"], "nothing would hear the first words"
        heard.set()
        await until(lambda: service.status()["ready"])
    finally:
        heard.set()
        await service.close()


@pytest.mark.asyncio
async def test_whisper_and_kokoro_are_fetched_only_when_something_needs_them(root, workers):
    ears, _ = workers
    models = Local()
    service = VoiceService(root, load_models=lambda _: models)
    await service.start()
    try:
        await until(lambda: service.setup["state"] == "ready")
        assert await asyncio.to_thread(service.stt.transcribe, AUDIO) == ("from parakeet", None)
        assert models.prepared == []

        def stopped(self, samples):
            raise RuntimeError("worker stopped")

        ears.transcribe = stopped
        assert await asyncio.to_thread(service.stt.transcribe, AUDIO) == ("from whisper", "en")
        assert models.prepared == ["whisper-base"]
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_a_whisper_that_cannot_be_downloaded_fails_the_setup(root, workers):
    class Offline(Local):
        def prepare(self, name, progress=lambda **_: None):
            raise RuntimeError("The internet connection dropped.")

    save_speech_preferences({"stt_engine": "whisper"}, root)
    service = VoiceService(root, load_models=lambda _: Offline())
    await service.start()
    try:
        await until(lambda: service.setup["state"] == "error")
        assert "The internet connection dropped." in service.setup["detail"]
    finally:
        await service.close()


def test_a_local_engine_loads_once_and_when_it_is_first_needed(root, monkeypatch):
    loaded, decoded = [], []

    class Whisper:
        def __init__(self, folder, **_):
            loaded.append(folder)

        def transcribe(self, samples, **_):
            def segments():
                decoded.append(len(samples))
                yield types.SimpleNamespace(text=" hi", avg_logprob=0, no_speech_prob=0, compression_ratio=1)

            return segments(), types.SimpleNamespace(language="en")

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Whisper))
    monkeypatch.setattr(audio, "StreamingVad", lambda: lambda samples: False)
    monkeypatch.setattr(
        "kollabor_voice.assets.ensure_models", lambda root, progress, bundles: {name: root / name for name in bundles}
    )
    models = audio.LocalModels(root)
    assert loaded == []
    threads = [threading.Thread(target=models.prepare, args=("whisper-base",)) for _ in range(2)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert loaded == [str(root / "whisper-base")]
    assert decoded == [16000], "warmed: the decoding is lazy, so the warm-up has to read it"
    assert models.transcribe(AUDIO) == ("hi", "en") and len(loaded) == 1


def test_picking_kokoro_later_shows_its_download(root):
    engine, seen = None, []

    def prepare(progress):
        progress(state="downloading", detail="kokoro / voices.bin", downloaded=5, total=10)
        seen.append(map_readiness({"state": "off", "transcription": {}, "speech": engine.status()}))
        progress(state="warming", detail="Loading Kokoro")
        seen.append(engine.status())

    save_speech_preferences({"tts_engine": "kokoro"}, root)
    engine = SpeechEngine(root, lambda text: (AUDIO, 24000), prepare)
    engine.configure()
    assert (seen[0].state, seen[0].bytes_done, seen[0].bytes_total) == ("downloading", 5, 10)
    assert "total" not in seen[1], "a finished download is not shown while the engine loads"
    assert engine.status()["state"] == "ready"


def test_whisper_is_named_as_the_stand_in_only_when_it_is_one(root, workers):
    ears, _ = workers
    seen = []
    engine = TranscriptionEngine(root, lambda *_: ("", "en"), lambda progress: None)
    ears.loading = staticmethod(lambda: seen.append(engine.status()["detail"]))
    engine.configure()
    save_speech_preferences({"stt_engine": "whisper"}, root)
    engine.configure()
    save_speech_preferences({"stt_engine": "parakeet"}, root)
    engine.configure()
    assert seen == ["Preparing Parakeet v3", "Preparing Parakeet v3. Whisper Base transcribes until it is ready"]


# -- VibeVoice starts from this computer -------------------------------------------------------------


@pytest.fixture
def started(root, monkeypatch):
    """What the VibeVoice worker process is started with; the process itself is a stand-in."""
    seen = types.SimpleNamespace(env=None, config=None, bundles=None)

    class Input(io.BytesIO):
        def write(self, line):
            request = json.loads(line)
            seen.config = request["config"]
            answer = {"ok": True, "device": "mps", "rate": 24000, "id": request["id"]}
            os.write(replies, json.dumps(answer).encode() + b"\n")
            return len(line)

    answers, replies = os.pipe()  # a real pipe: the engine selects and reads the worker's file descriptor
    stdout = types.SimpleNamespace(fileno=lambda: answers, close=lambda: None)
    process = types.SimpleNamespace(pid=1, poll=lambda: 0, stdin=Input(), stdout=stdout)

    def popen(command, env, **_):
        seen.env = env
        return process

    def ensure_models(root, progress, bundles):
        seen.bundles = set(bundles)
        return {key: root / "models" / key for key in bundles}

    monkeypatch.setattr("kollabor_voice.bootstrap.ensure_runtime", lambda *_, **__: Path("/runtime/python"))
    monkeypatch.setattr("kollabor_voice.assets.ensure_models", ensure_models)
    monkeypatch.setattr(speech.subprocess, "Popen", popen)
    yield seen
    os.close(answers)
    os.close(replies)


def test_vibevoice_gets_verified_files_and_never_goes_online(root, started):
    engine = SpeechEngine(root, lambda text: None)
    engine.configure()
    assert started.bundles == {"vibevoice", "vibevoice-code", "qwen2.5-tokenizer", "vibevoice-prompts"}
    assert started.config["code_path"] == str(root / "models/vibevoice-code")
    assert started.config["model_path"] == str(root / "models/vibevoice")
    assert started.config["tokenizer_path"] == str(root / "models/qwen2.5-tokenizer")
    assert started.config["prompt_path"] == str(root / "models/vibevoice-prompts/en-Carter_man.pt")
    assert started.env["HF_HUB_OFFLINE"] == "1"


def test_a_persons_own_model_and_voice_are_not_downloaded(root, started):
    own = root / "own"
    own.mkdir()
    (own / "config.json").write_text("{}")
    (own / "me.pt").write_bytes(b"")
    save_speech_preferences({"vibevoice_model": str(own), "vibevoice_prompt": str(own / "me.pt")}, root)
    SpeechEngine(root, lambda text: None).configure()
    assert started.bundles == {"vibevoice-code", "qwen2.5-tokenizer"}
    assert started.config["model_path"] == str(own) and started.config["prompt_path"] == str(own / "me.pt")


# -- waiting ------------------------------------------------------------------------------------------


class Clock:
    """time.time() that jumps ten minutes each time somebody looks."""

    def __init__(self):
        self.now = 1_000_000.0

    def time(self):
        self.now += 600
        return self.now


@pytest.fixture
def waiting(root, monkeypatch):
    """A client whose service never answers until `answer` is set, and whose setup.json is steps()."""

    async def call(self, op, **_):
        if state.answer is None:
            raise OSError("not yet")
        return state.answer

    async def at_once(seconds):
        pass

    state = types.SimpleNamespace(answer=None, client=VoiceClient(root))
    monkeypatch.setattr(VoiceClient, "call", call)
    monkeypatch.setattr(VoiceClient, "launch", lambda self: None)
    monkeypatch.setattr(client_module, "time", Clock())
    monkeypatch.setattr(client_module, "asyncio", types.SimpleNamespace(**{**vars(asyncio), "sleep": at_once}))
    return state


@pytest.mark.asyncio
async def test_a_setup_that_moves_is_waited_for_however_long_it_takes(waiting, monkeypatch):
    steps = itertools.count()

    def step(self):
        if (done := next(steps)) == 30:  # five hours later
            waiting.answer = {"state": "warming"}
        return {"state": "downloading", "detail": "Downloading voice", "downloaded": done}

    monkeypatch.setattr(VoiceClient, "setup_status", step)
    assert await waiting.client.ensure(lambda state: None) == {"state": "warming"}


@pytest.mark.asyncio
async def test_a_setup_that_stands_still_ends_with_an_error(waiting, monkeypatch):
    monkeypatch.setattr(VoiceClient, "setup_status", lambda self: {"state": "starting", "detail": "Checking"})
    with pytest.raises(VoiceError) as failure:
        await waiting.client.ensure(lambda state: None)
    assert failure.value.code == "setup_timeout"


def test_the_service_may_use_the_persons_hugging_face_folder(root, monkeypatch):
    seen = []
    monkeypatch.setenv("HF_HOME", "/models/hf")
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: seen.append(kwargs["env"]))
    VoiceClient(root).launch()
    assert seen[0]["HF_HOME"] == "/models/hf"


@pytest.fixture
def room(monkeypatch):
    """A room's worker that asks for the models once every 15 minutes."""
    pytest.importorskip("livekit.agents")
    from kollabor_voice import livekit_worker as lw
    from test_livekit_worker import CONFIG, Rig

    rig, now = Rig(), itertools.count(step=900.0)
    clock = types.SimpleNamespace(**{**vars(time), "monotonic": lambda: next(now)})
    monkeypatch.setattr(lw, "time", clock)
    monkeypatch.setattr(lw, "READINESS_POLL_S", 0)
    rig.worker = lw.Worker(CONFIG, rig.room, rig.adapter, rig.poster)
    rig.shortage = lw.AdapterError
    return rig


def test_a_room_waits_as_long_as_its_models_come_closer(room, capsys):
    from kollabor_voice.speech_adapter import SpeechReadiness

    steps = [SpeechReadiness("downloading", "vibevoice / model", "vibevoice", done, 6) for done in range(6)]
    room.adapter.states = iter([*steps, SpeechReadiness("ready")])
    asyncio.run(asyncio.wait_for(room.worker.wait_ready(), 20))
    # The engine that started this worker waits too: each step tells it to go on waiting.
    assert capsys.readouterr().out.splitlines() == ["WORKER_WAITING"] * 6


def test_a_room_gives_up_on_models_that_stand_still(room):
    from kollabor_voice.speech_adapter import SpeechReadiness

    room.adapter.states = itertools.repeat(SpeechReadiness("starting", "Loading"))
    with pytest.raises(room.shortage, match="did not become ready"):
        asyncio.run(asyncio.wait_for(room.worker.wait_ready(), 20))
