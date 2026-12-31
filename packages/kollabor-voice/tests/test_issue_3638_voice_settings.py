"""What Settings > Voice asks of the voice package (#3638)."""

import asyncio
import base64
import io
import json
import pickle
import struct
import sys
import time
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

np = pytest.importorskip("numpy", reason="Run voice service checks with the audio runtime")

from kollabor_voice import assets, bootstrap, voice_file  # noqa: E402
from kollabor_voice.client import VoiceClient  # noqa: E402
from kollabor_voice.control import VoiceError  # noqa: E402
from kollabor_voice.speaker import model_id, save_voiceprint  # noqa: E402
from kollabor_voice.speech import SpeechEngine  # noqa: E402
from kollabor_voice.speech_adapter import map_readiness  # noqa: E402
from kollabor_voice.speech_settings import load_speech_preferences, save_speech_preferences  # noqa: E402
from test_issue_3317_room_speaker_gate import Segments  # noqa: E402
from test_speaker_gate import (  # noqa: E402, F401 - root and service are fixtures
    USER,
    Voices,
    claim,
    root,
    service,
    speech,
    until,
)
from test_speech_adapter import BINDING, mic, run, with_room  # noqa: E402
from test_speech_adapter import service as room_service  # noqa: E402, F401

# -- a voice of one's own is a pickle, and a pickle can run code --------------------


def voice(width=896, parts=voice_file.PARTS):
    """The script of a voice file, as torch writes it: each part holds what the model heard, 896 numbers wide."""

    def key(name):
        return b"X" + struct.pack("<I", len(name)) + name.encode()

    heard = b"ctorch._utils\n_rebuild_tensor_v2\n(NK\x00K\x01K\x4aM" + struct.pack("<H", width) + b"\x87)\x89NtR"
    output = b"ctransformers.modeling_outputs\nBaseModelOutputWithPast\n)\x81" + key("last_hidden_state") + heard + b"s"
    return b"\x80\x02}(" + b"".join(key(part) + output for part in parts) + b"u."


def pt(path, script=None, extra=()):
    with zipfile.ZipFile(path, "w") as file:
        file.writestr("carter/data.pkl", script or voice())
        for name, content in extra:
            file.writestr(name, content)
    return path


class Evil:
    def __reduce__(self):
        return sys.exit, ("somebody else's code ran",)


def test_a_voice_is_let_in(tmp_path):
    voice_file.check(pt(tmp_path / "mine.pt"))


@pytest.mark.parametrize("protocol", [0, 2, 4])
def test_a_voice_that_brings_code_is_refused(tmp_path, protocol):
    script = pickle.dumps({"lm": Evil()}, protocol)
    with pytest.raises(ValueError, match="not a VibeVoice voice"):
        voice_file.check(pt(tmp_path / "evil.pt", script))
    with pytest.raises(pickle.UnpicklingError, match="does not belong in a voice"):
        voice_file.Unpickler(io.BytesIO(script)).load()


@pytest.mark.parametrize("content", [b"", b"no zip", b"PK\x03\x04 cut off"])
def test_a_file_that_is_no_voice_is_refused(tmp_path, content):
    path = tmp_path / "song.pt"
    path.write_bytes(content)
    with pytest.raises(ValueError, match="not a VibeVoice voice"):
        voice_file.check(path)


def test_other_weights_and_a_huge_voice_are_refused(tmp_path, monkeypatch):
    others = [pickle.dumps(thing, 2) for thing in ({"lm": [1, 2]}, [], None)]
    for script in (*others, voice(width=1536), voice(parts=("lm", "tts_lm"))):
        with pytest.raises(ValueError, match="not a VibeVoice voice"):
            voice_file.check(pt(tmp_path / "weights.pt", script))
    monkeypatch.setattr(voice_file, "MAX_BYTES", 1000)
    with pytest.raises(ValueError, match="not a VibeVoice voice"):
        voice_file.check(pt(tmp_path / "huge.pt", extra=[("carter/data/0", b"\0" * 2000)]))


# -- another voice with the model that is loaded ------------------------------------


class Vibe:
    made = []

    def __init__(self, root, preferences, progress):  # noqa: F811
        self.preferences, self.closed, self.tuned = preferences, False, []
        self.process = SimpleNamespace(pid=42, poll=lambda: None)
        self.ready = {"device": "mps", "rate": 24000}
        Vibe.made.append(self)

    def tune(self, preferences, progress):
        if preferences["vibevoice_voice"] == "Frank":
            raise RuntimeError("Frank is broken")
        self.tuned.append(preferences)

    def close(self):
        self.closed = True


@pytest.fixture
def speaking(root, monkeypatch):  # noqa: F811
    Vibe.made = []
    monkeypatch.setattr("kollabor_voice.speech.VibeVoiceWorker", Vibe)
    save_speech_preferences({"tts_engine": "vibevoice", "vibevoice_voice": "Carter"}, root)
    engine = SpeechEngine(root, Mock())
    engine.configure()
    return engine


def test_another_voice_keeps_the_loaded_model(speaking, root):  # noqa: F811
    seen = []
    tune = speaking.worker.tune
    speaking.worker.tune = lambda *args: (seen.append(speaking.status()["state"]), tune(*args))
    save_speech_preferences({"vibevoice_voice": "Emma", "vibevoice_steps": 8, "vibevoice_cfg": 2.0}, root)
    speaking.configure()
    [worker] = Vibe.made
    assert worker.tuned[0]["vibevoice_voice"] == "Emma" and worker.tuned[0]["vibevoice_steps"] == 8
    assert seen == ["ready"], "a talk goes on while the voice changes"
    assert speaking.status()["voice"] == "Emma"


def test_another_model_or_a_broken_worker_loads_again(speaking, root):  # noqa: F811
    save_speech_preferences({"vibevoice_device": "cpu"}, root)
    speaking.configure()
    assert len(Vibe.made) == 2 and Vibe.made[0].closed
    save_speech_preferences({"vibevoice_voice": "Frank"}, root)
    with pytest.raises(RuntimeError, match="Frank is broken"):
        speaking.configure()
    assert speaking.status()["state"] == "error"
    save_speech_preferences({"vibevoice_voice": "Grace"}, root)
    speaking.configure()
    assert speaking.status() | {"state": "ready", "voice": "Grace"} == speaking.status()


# -- models that are not used yet ----------------------------------------------------


def test_a_model_comes_while_the_voice_that_is_here_goes_on(root, monkeypatch, capsys):  # noqa: F811
    asked = []
    monkeypatch.setattr(bootstrap, "Setup", lambda *what: SimpleNamespace(run=lambda report: asked.append(what)))
    before = load_speech_preferences(root)
    lock = (root / "service.lock").open("a+")
    assert bootstrap.file_lock.try_lock(lock.fileno())  # the running voice service holds it
    monkeypatch.setattr(sys, "argv", ["bootstrap", "--root", str(root), "--bring", "kokoro"])
    bootstrap.main()
    [(folder, parts)] = asked
    assert folder == root and list(parts) == ["support", "kokoro"]
    assert load_speech_preferences(root) == before and not (root / "setup.json").exists()

    def broken(*_):
        raise RuntimeError(assets.DISK_FULL)

    monkeypatch.setattr(bootstrap, "Setup", broken)
    with pytest.raises(SystemExit):
        bootstrap.main()
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {"error": assets.DISK_FULL}


def test_two_that_need_one_model_get_one_download(root, monkeypatch):  # noqa: F811
    here, most, calls = 0, 0, []

    def download(url, path, item, progress):
        nonlocal here, most
        here += 1
        most = max(most, here)
        calls.append(url)
        time.sleep(0.05)
        path.write_bytes(b"model")
        here -= 1

    monkeypatch.setattr(assets, "download_patiently", download)
    monkeypatch.setattr(assets, "verified", lambda path, item: path.is_file())
    bundle = {"tiny": {"revision": "1", "base_url": "https://example.com/", "files": [{"name": "m", "size": 5}]}}

    async def both():
        fetch = [asyncio.to_thread(assets.ensure_models, root, lambda **_: None, bundle) for _ in range(2)]
        await asyncio.gather(*fetch)

    asyncio.run(both())
    assert calls == ["https://example.com/m"] and most == 1


# -- a page records the voiceprint with its own microphone ----------------------------


def sound(seconds, value=16000):
    return base64.b64encode(np.full(int(16000 * seconds), value, "<i2").tobytes()).decode()


async def read(client, seconds):
    for _ in range(int(seconds * 2)):
        said = await client.call("speaker_read", sound=sound(0.5))
    return said


@pytest.mark.asyncio
async def test_a_page_records_a_voiceprint_without_a_lease(service, root):  # noqa: F811
    client = VoiceClient(root)
    assert (await client.call("speaker_read", start=True))["enrollment"]["seconds"] == 0
    assert (await read(client, 3))["enrollment"]["seconds"] == pytest.approx(3, abs=0.1)
    assert service.owner is None and service.recorder is None, "no microphone opens on this computer"
    await read(client, 29)
    await until(lambda: (root / "voiceprint.json").exists())
    said = await read(client, 1)  # the page still sends what it heard meanwhile
    assert said["enrollment"] is None and said["voiceprint"]["seconds"] >= 30
    assert not list(root.rglob("*.wav")) and service.transcript.seq == 0, "the reading is not kept"


@pytest.mark.asyncio
async def test_the_newest_press_wins(service, root):  # noqa: F811
    client = VoiceClient(root)
    await claim(client)
    await client.call("speaker_read", start=True)
    assert service.owner is None, "the talk is over: the agent would hear the reading"
    await client.call("claim", client_id="two", claim_id="two", activated_at=time.time())
    assert service.gate.enrollment is None and not service.gate.recording
    assert (await read(client, 1))["enrollment"] is None


@pytest.mark.asyncio
async def test_a_page_that_went_away_ends_the_recording(service, root, monkeypatch):  # noqa: F811
    monkeypatch.setattr("kollabor_voice.service.READING_SILENT_S", 0.2)
    client = VoiceClient(root)
    await client.call("speaker_read", start=True)
    await read(client, 2)
    await until(lambda: not service.gate.recording)
    assert (await client.call("status"))["speaker"]["enrollment"] is None


@pytest.mark.asyncio
async def test_what_is_no_sound_is_refused(service, root):  # noqa: F811
    client = VoiceClient(root)
    await client.call("speaker_read", start=True)
    for junk in ("%%%", base64.b64encode(b"odd").decode(), sound(3)):
        with pytest.raises(VoiceError):
            await client.call("speaker_read", sound=junk)


# -- lines that were left out ----------------------------------------------------------


def test_a_left_out_line_keeps_its_words(room_service):  # noqa: F811
    save_voiceprint(room_service.root, model_id(), USER, 30, 5)
    room_service.gate.reload()
    room_service.gate.model = Voices()
    (room_service.root / "preferences.json").write_text(json.dumps({"speaker_gate": True, "context_lines": 7}))
    room_service.segmenter_factory = Segments

    async def scenario(adapter):
        return [event async for event in adapter.transcribe(BINDING, mic(2))]

    [left_out] = [event for event in run(with_room(room_service, scenario)) if event.kind == "speaker_rejected"]
    assert left_out.text and left_out.keep == 7


# -- the engine that is picked is the one that hears ---------------------------------


def test_whisper_hears_in_a_room_when_it_is_picked(monkeypatch):
    monkeypatch.setattr("kollabor_voice.speech_settings.apple_silicon", lambda: True)
    status = {"state": "off", "speech": {"state": "ready", "engine": "kokoro"}}
    picked = {"state": "ready", "engine": "whisper"}
    assert map_readiness({**status, "transcription": picked}).state == "ready"
    stand_in = {"state": "error", "engine": "parakeet", "detail": "Parakeet v3 stopped"}
    assert map_readiness({**status, "transcription": stand_in}).state == "error"


def test_a_match_of_35_percent_is_the_default(root):  # noqa: F811
    assert load_speech_preferences(root)["speaker_threshold"] == 0.35
