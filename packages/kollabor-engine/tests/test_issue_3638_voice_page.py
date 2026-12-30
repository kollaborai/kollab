"""#3638: Settings > Voice, for the computer of this engine and with no chat open."""

import asyncio
import base64
import json
import os
import platform
import subprocess
import sys
import threading
import time
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine import phone_link, voice_computers, voice_here, voice_setup
from kollabor_engine.routes import voice as voice_routes
from kollabor_engine.voice_computers import VoiceComputers
from kollabor_engine.voice_here import HereVoice
from kollabor_engine.voice_page import VoicePage
from kollabor_engine.voice_settings import DEFAULT_PROMPT, PERSONALITY_LINES, VoiceSettingsService
from kollabor_engine.voice_setup import RoomSetup
from kollabor_voice.assets import DROPPED
from kollabor_voice.control import manifest
from kollabor_voice.speech_settings import KOKORO_VOICES, load_speech_preferences, save_speech_preferences

from kollabor_ai.profile_manager import LLMProfile
from kollabor_ai.prompt_overrides import PromptOverrideStore
from kollabor_config.config_utils import get_global_config_path

GB = 1_000_000_000


class Config:
    def __init__(self, **values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)

    def save_key(self, key, value, save_target=None):
        assert save_target == "global"
        self.values[key] = value
        return True


class Profiles:
    def __init__(self, *profiles):
        self.profiles = {profile.name: profile for profile in profiles}

    def get_profile(self, name):
        return self.profiles.get(name)

    def list_profiles(self):
        return list(self.profiles.values())


class Computer:
    """A Mac that has what a talk needs. Each model takes 1 GB."""

    def __init__(self, root):
        self.root, self.here, self.free = root, {"parakeet", "vibevoice"}, 100 * GB
        self.calls, self.speaker, self.stopped = [], None, 0

    def setup(self, root, parts, by_size=False):
        missing = [name for name in parts if name not in self.here]
        total = {"downloaded": (len(parts) - len(missing)) * GB, "total": len(parts) * GB}
        return SimpleNamespace(space=len(missing) * GB, step=lambda _: {**total, "parts": {}})

    def bring(self, client, model):
        """What bootstrap.bring does, in a process of its own: the test says how it ends."""
        waits, self.ends = os.pipe()
        script = f"import os, sys; sys.exit(eval(os.read({waits}, 999)))"
        self.process = subprocess.Popen(
            [sys.executable, "-c", script], stdout=subprocess.PIPE, start_new_session=True, pass_fds=[waits]
        )
        os.close(waits)
        self.calls.append(model)
        return self.process

    async def started(self, *models):
        async with asyncio.timeout(10):
            while self.calls != list(models):
                await asyncio.sleep(0.005)

    def end(self, says="0"):
        if says == "0":
            self.here.add(self.calls[-1])
        os.write(self.ends, says.encode())
        os.close(self.ends)

    async def call(self, client, op, **request):
        self.calls.append((op, request))
        if self.speaker is None:
            raise ConnectionRefusedError
        return self.speaker

    async def stop_all(self):
        self.stopped += 1

    async def ensure_runtime(self, _progress):
        self.calls.append("ensure")


@pytest.fixture
def computer(tmp_path, monkeypatch):
    computer = Computer(tmp_path / "voice")
    monkeypatch.setattr(voice_setup, "apple_silicon", lambda: True)
    monkeypatch.setattr("kollabor_voice.speech_settings.apple_silicon", lambda: True)
    monkeypatch.setattr(voice_setup, "offline", lambda: False)
    monkeypatch.setattr(voice_setup, "RETRY_S", 0.01)
    monkeypatch.setattr(voice_setup, "Setup", computer.setup)
    usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(voice_setup.shutil, "disk_usage", lambda _: usage(0, 0, computer.free))
    monkeypatch.setattr(voice_setup.VoiceClient, "bring", lambda client, model: computer.bring(client, model))
    monkeypatch.setattr(voice_setup.VoiceClient, "call", lambda client, op, **k: computer.call(client, op, **k))
    monkeypatch.setattr(voice_here, "ensure_models", lambda *_: computer.calls.append("voice file"))
    monkeypatch.setattr(voice_computers, "network_daemons", nobody)
    return computer


async def nobody(_skip):
    """No other computer."""
    for row in ():
        yield row


@pytest.fixture
def page(computer, tmp_path):
    config = Config()
    settings = VoiceSettingsService(
        config=config, profiles=lambda: Profiles(), prompts=PromptOverrideStore(tmp_path / "prompts")
    )
    control = SimpleNamespace(settings=settings, stop_all=computer.stop_all, runtime=computer)
    here, room = HereVoice(computer.ensure_runtime, computer.root), RoomSetup(computer.ensure_runtime, computer.root)
    page = VoicePage(control, VoiceComputers(here, room, settings, dict))
    page.config = config
    return page


@pytest.fixture
async def web(page):
    app = FastAPI()
    app.include_router(voice_routes.router)
    app.state.voice_page = page
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as client:
        yield client
    await page.computers.close()


async def until(web, name, state):
    async with asyncio.timeout(10):
        while (model := (await web.get("/voice/settings")).json()["models"][name])["state"] != state:
            await asyncio.sleep(0.01)
    return model


async def test_the_page_shows_this_computer_and_no_file_paths(web, page, computer):
    save_speech_preferences({"speaker_gate": True}, computer.root)
    said = await web.get("/voice/settings")
    state = said.json()
    assert state["computer"] and state["system"] == platform.system()
    assert state["voiceprint"] is False and state["own_voice"] is None
    assert state["voices"]["vibevoice"][0] == "Carter" and len(state["voices"]["kokoro"]) == 28
    assert state["preferences"]["speaker_gate"] is True and state["preferences"]["speaker_threshold"] == 0.35
    assert (state["instructions"], state["personality"], state["reasoning"]) == (DEFAULT_PROMPT, "casual", "chat")
    ready = {name: model["state"] for name, model in state["models"].items()}
    assert ready == {
        "parakeet": "ready", "whisper": "needed", "vibevoice": "ready", "kokoro": "needed", "match": "needed",
    }  # fmt: skip
    assert state["models"]["kokoro"]["total"] == GB
    assert str(computer.root) not in said.text


async def test_each_change_is_saved_and_the_page_comes_back(web, page, computer):
    state = (await web.put("/voice/settings", json={"vibevoice_steps": 8, "speaker_gate": True})).json()
    assert state["preferences"]["vibevoice_steps"] == 8 and state["preferences"]["speaker_gate"] is True
    assert load_speech_preferences(computer.root)["vibevoice_steps"] == 8
    talk = {"instructions": "Be brief.", "personality": "neutral", "reasoning": "low"}
    state = (await web.put("/voice/settings", json=talk)).json()
    assert {key: state[key] for key in talk} == talk
    assert page.settings.overlay("lapis").startswith("Be brief.\n") and page.settings.reasoning() == "low"
    state = (await web.put("/voice/settings", json={"instructions": ""})).json()
    assert state["instructions"] == DEFAULT_PROMPT and state["personality"] == "neutral"


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"vibevoice_steps": 21}, "Choose 1–20 in steps of 1"),
        ({"vibevoice_voice": "Zoe"}, "Choose one of the available options"),
        ({"personality": "pirate"}, "Invalid voice request: personality."),
        ({"reasoning": "high"}, "Thinking is chat, low or off."),
        ({"vibevoice_prompt": "/etc/passwd"}, "Kollab has no voice setting vibevoice_prompt."),
        ({"tts_engine": "kokoro"}, "Kollab has no voice setting tts_engine."),  # only with its files: /voice/models
    ],
)
async def test_what_cannot_be_is_refused_and_changes_nothing(web, page, computer, change, said):
    before = (await web.get("/voice/settings")).json()
    refused = await web.put("/voice/settings", json=change)
    assert (refused.status_code, refused.json()["detail"]) == (400, said)
    assert (await web.get("/voice/settings")).json() == before


async def test_a_choice_that_an_older_kollab_saved_is_the_default_again(web, page):
    page.config.values |= {"voice.livekit.personality": "max_gen_z", "voice.livekit.reasoning": 3}
    state = (await web.get("/voice/settings")).json()
    assert (state["personality"], state["reasoning"]) == ("casual", "chat")


async def test_the_page_goes_on_with_what_another_program_saved(web, page, tmp_path):
    """An agent writes the same file after each answer."""
    page.settings = VoiceSettingsService(prompts=PromptOverrideStore(tmp_path / "prompts"))
    assert (await web.put("/voice/settings", json={"personality": "neutral"})).status_code == 200
    file = get_global_config_path()
    assert tmp_path in file.parents
    saved = json.loads(file.read_text())
    saved["voice"]["livekit"]["reasoning"] = "low"
    file.write_text(json.dumps(saved))
    assert (await web.get("/voice/settings")).json()["reasoning"] == "low"
    assert (await web.put("/voice/settings", json={"personality": "professional"})).status_code == 200
    now = json.loads(file.read_text())["voice"]["livekit"]
    assert now == {"personality": "professional", "reasoning": "low"}


async def test_a_picked_voice_speaks_when_its_file_is_here(web, page, computer, monkeypatch):
    state = (await web.put("/voice/settings", json={"vibevoice_voice": "Emma"})).json()
    assert state["preferences"]["vibevoice_voice"] == "Emma" and computer.calls == ["voice file"]

    def dropped(*_):
        raise RuntimeError(DROPPED)

    monkeypatch.setattr(voice_here, "ensure_models", dropped)
    refused = await web.put("/voice/settings", json={"vibevoice_voice": "Grace"})
    assert refused.status_code == 503 and refused.json()["detail"] == voice_here.NO_VOICE
    assert load_speech_preferences(computer.root)["vibevoice_voice"] == "Emma"


async def test_a_model_that_comes_changes_nothing_until_it_is_used(web, page, computer):
    assert (await web.post("/voice/models/whisper", json={})).json()["models"]["whisper"]["state"] == "running"
    await computer.started("whisper")
    computer.end()
    await until(web, "whisper", "ready")
    assert load_speech_preferences(computer.root)["stt_engine"] == "parakeet"
    state = (await web.post("/voice/models/whisper", json={"use": True})).json()
    assert state["preferences"]["stt_engine"] == "whisper" and computer.calls == ["whisper"]
    assert (await web.post("/voice/models/siri", json={})).status_code == 404


async def test_voice_switches_over_when_the_model_is_here(web, page, computer):
    state = (await web.post("/voice/models/kokoro", json={"use": True})).json()
    assert state["models"]["kokoro"]["use"] is True and state["preferences"]["tts_engine"] == "vibevoice"
    await computer.started("kokoro")
    computer.end()
    await until(web, "kokoro", "ready")
    state = (await web.get("/voice/settings")).json()
    assert state["preferences"]["tts_engine"] == "kokoro" and state["models"]["kokoro"]["use"] is False


async def test_a_change_of_mind_keeps_the_one_that_speaks(web, page, computer):
    await web.post("/voice/models/kokoro", json={"use": True})
    await computer.started("kokoro")
    state = (await web.post("/voice/models/vibevoice", json={"use": True})).json()
    assert state["models"]["kokoro"] | {"state": "running", "use": False} == state["models"]["kokoro"]
    computer.end()
    await until(web, "kokoro", "ready")
    assert load_speech_preferences(computer.root)["tts_engine"] == "vibevoice"


async def test_a_new_engine_goes_on_with_a_model(web, page, computer):
    await web.post("/voice/models/kokoro", json={"use": True})
    await computer.started("kokoro")
    first = computer.process
    await page.computers.close()  # the engine ends, and the download with it
    assert await asyncio.to_thread(first.wait, 5) != 0
    await page.computers.resume()
    await computer.started("kokoro", "kokoro")
    computer.end()
    await until(web, "kokoro", "ready")
    assert load_speech_preferences(computer.root)["tts_engine"] == "kokoro"


async def test_a_download_that_just_starts_ends_with_the_engine_too(web, page, computer, monkeypatch):
    told, bring = threading.Event(), computer.bring

    def slow_start(client, model):
        process = bring(client, model)
        assert told.wait(5)
        return process

    monkeypatch.setattr(voice_setup.VoiceClient, "bring", slow_start)
    await web.post("/voice/models/kokoro", json={})
    await computer.started("kokoro")
    ending = asyncio.create_task(page.computers.close())
    await asyncio.sleep(0)  # the download is told to stop before the engine holds its process
    told.set()
    await ending
    assert await asyncio.to_thread(computer.process.wait, 5) != 0


@pytest.mark.parametrize(
    ("line", "detail"),
    [(json.dumps({"error": "Kokoro is broken."}), "Kokoro is broken."), ("pip was here", "The download stopped.")],
)
async def test_a_model_that_did_not_come_says_why(web, page, computer, line, detail):
    await web.post("/voice/models/kokoro", json={})
    await computer.started("kokoro")
    computer.end(f"print({line!r}) or 1")
    assert (await until(web, "kokoro", "error"))["problem"] == {"kind": "other", "detail": detail}
    computer.free = 0
    await web.post("/voice/models/kokoro", json={})
    async with asyncio.timeout(5):
        while (await until(web, "kokoro", "error"))["problem"]["kind"] != "space":
            await asyncio.sleep(0.01)


def test_every_voice_has_a_clip_of_each_way_of_talking():
    """The page plays files that come with Kollab. Without one, a press on the voice is silent."""
    tones = Path(__file__).resolve().parents[3] / "packages/kollabor-webui/frontend/src/voice/tones"
    voices = [*manifest()["tts"]["vibevoice"]["voices"], *KOKORO_VOICES]
    wanted = {f"{voice.lower()}-{tone}.mp3" for voice in voices for tone in PERSONALITY_LINES}
    assert {clip.name for clip in tones.glob("*.mp3")} == wanted


# --- a voice of one's own ---


@pytest.fixture
def checked(monkeypatch):
    """The check of the file itself has its own tests, in the voice package."""

    def check(path):
        if not path.read_bytes().startswith(b"voice"):
            raise ValueError(voice_here.voice_file.NOT_A_VOICE)

    monkeypatch.setattr(voice_here.voice_file, "check", check)


async def test_a_voice_of_ones_own_speaks_in_place_of_the_seven(web, page, computer, checked):
    def used():
        return load_speech_preferences(computer.root)["vibevoice_prompt"]

    state = (await web.post("/voice/own-voice?name=me.pt", content=b"voice 1")).json()
    first = used()
    assert state["own_voice"] == "me" and first.startswith(str(computer.root.resolve()))
    await web.post("/voice/own-voice?name=me.pt", content=b"voice 2")
    assert used() != first, "the voice service sees that the file changed"
    assert len(list((computer.root / "own-voice").rglob("*.pt"))) == 1
    state = (await web.put("/voice/settings", json={"vibevoice_voice": "Emma"})).json()
    assert state["own_voice"] is None and used() == ""
    await web.post("/voice/own-voice?name=me.pt", content=b"voice 1")
    assert (await web.delete("/voice/own-voice")).json()["own_voice"] is None
    assert not list((computer.root / "own-voice").rglob("*.pt"))


@pytest.mark.parametrize(
    ("name", "content"), [("song.mp3", b"voice"), ("me.pt", b"no voice"), ("..", b"voice"), ("/x/..", b"voice")]
)
async def test_another_file_is_refused_and_not_kept(web, page, computer, checked, name, content):
    refused = await web.post("/voice/own-voice", params={"name": name}, content=content)
    assert (refused.status_code, refused.json()["detail"]) == (400, "This file is not a VibeVoice voice.")
    assert load_speech_preferences(computer.root)["vibevoice_prompt"] == ""
    assert not [path for path in computer.root.rglob("*") if path.is_file() and "own-voice" in str(path)]


async def test_a_file_cannot_leave_the_voice_folder(web, page, computer, checked, tmp_path):
    await web.post("/voice/own-voice", params={"name": "../../../out.pt"}, content=b"voice")
    assert [path.parent.parent.name for path in tmp_path.rglob("out.pt")] == ["own-voice"]


async def test_a_file_that_is_too_large_is_refused_while_it_arrives(web, page, computer, monkeypatch):
    monkeypatch.setattr(voice_here.voice_file, "MAX_BYTES", 10)
    assert (await web.post("/voice/own-voice?name=me.pt", content=b"voice" * 9)).status_code == 413


# --- Only My Voice ---


def speaker(state="ready", seconds=None, saved_at=None, detail=""):
    reading = None if seconds is None else {"seconds": seconds, "target": 30.0, "dropped": 0}
    return {"state": state, "detail": detail, "enrollment": reading, "saved_at": saved_at}


async def test_a_reading_goes_from_the_page_to_the_voice_service(web, page, computer):
    computer.speaker = speaker("preparing", 0, detail="Downloading the speaker model (3/25 MB)")
    said = (await web.post("/voice/voiceprint")).json()
    assert said == {"state": "preparing", "detail": computer.speaker["detail"], "seconds": 0, "target": 30.0}
    assert computer.stopped == 1, "an agent would hear the reading"
    assert computer.calls == ["ensure", ("speaker_read", {"start": True})]
    computer.speaker = speaker(seconds=12.5)
    said = (await web.post("/voice/voiceprint/sound", content=b"\0\1" * 8000)).json()
    assert (said["state"], said["seconds"]) == ("reading", 12.5)
    assert base64.b64decode(computer.calls[-1][1]["sound"]) == b"\0\1" * 8000
    computer.speaker = speaker(saved_at=time.time() + 1)
    assert (await web.post("/voice/voiceprint/sound", content=b"\0\0")).json()["state"] == "done"


@pytest.mark.parametrize(
    ("service", "state"),
    [
        (speaker(saved_at=1.0), "stopped"),  # there is an older one; a talk took over
        (speaker(), "stopped"),
        (speaker("error", detail="Speaker model failed: disk"), "error"),
    ],
)
async def test_a_reading_that_ended_early_says_so(web, page, computer, service, state):
    computer.speaker = speaker(seconds=0)
    await web.post("/voice/voiceprint")
    computer.speaker = service
    said = (await web.post("/voice/voiceprint/sound", content=b"\0\0")).json()
    assert said == {"state": state, "detail": service["detail"]}


async def test_cancel_and_delete_work_without_the_voice_service(web, page, computer):
    assert (await web.delete("/voice/voiceprint/reading")).status_code == 200
    computer.root.mkdir(exist_ok=True)
    (computer.root / "voiceprint.json").write_text("{}")
    assert (await web.get("/voice/settings")).json()["voiceprint"] is True
    assert (await web.delete("/voice/voiceprint")).json()["voiceprint"] is False
    assert (await web.post("/voice/voiceprint/sound", content=b"\0\0")).status_code == 503


# --- who answers ---


def provider(name, kind, url=""):
    return LLMProfile(name=name, provider=kind, model="big", api_key="key", base_url=url)


CLAUDE = provider("work", "anthropic", "https://api.anthropic.com")
HOME = provider("home", "custom", "http://localhost:1234")
AGENT = provider("codex", "acp")
CHAT = provider("chat", "openai", "https://api.openai.com/v1")


def answered_by(**jobs):
    values = {
        "kollabor.llm.jobs": {job: {"use": pick} for job, pick in jobs.items()},
        "kollabor.llm.loadouts": {
            "Quick Talk": {"provider_profile": "work", "model": "small"},
            "At Home": {"provider_profile": "home", "model": "small"},
            "Codex": {"provider_profile": "codex", "model": "small"},
        },
    }
    return VoiceSettingsService(config=Config(**values), profiles=lambda: Profiles(CLAUDE, HOME, AGENT))


@pytest.mark.parametrize(
    ("jobs", "chat", "answers"),
    [
        ({"voice": "Quick Talk", "default": "At Home"}, CHAT, CLAUDE),
        ({"default": "At Home"}, CHAT, HOME),
        ({}, CHAT, CHAT),
        ({"voice": "Codex"}, CHAT, CHAT),  # an agent CLI cannot answer another chat's talk
        ({"voice": "Quick Talk"}, AGENT, AGENT),  # and answers its own
        ({"voice": "gone"}, CHAT, CHAT),
    ],
)
def test_the_words_go_to_the_one_that_answers(jobs, chat, answers):
    assert answered_by(**jobs).answering_profile(chat) is answers


def test_the_page_names_the_pick_and_where_the_words_go():
    quick = {"with": "Quick Talk", "job": "voice", "remote": True, "host": "api.anthropic.com"}
    assert answered_by(voice="Quick Talk", default="At Home").answers() == quick
    home = {"with": "At Home", "job": "default", "remote": False, "host": "localhost"}
    assert answered_by(default="At Home").answers() == home
    assert answered_by().answers() == {"with": None, "job": "default", "remote": True, "host": None}


def test_a_phone_may_change_them_and_nothing_else_of_voice():
    allowed = [
        ("GET", "/voice/settings"), ("PUT", "/voice/settings"), ("POST", "/voice/models/kokoro"),
        ("POST", "/voice/own-voice"), ("DELETE", "/voice/own-voice"), ("POST", "/voice/voiceprint"),
        ("POST", "/voice/voiceprint/sound"), ("DELETE", "/voice/voiceprint/reading"), ("DELETE", "/voice/voiceprint"),
    ]  # fmt: skip
    refused = [("PUT", "/voice/settings/prompt"), ("GET", "/voice/settings/prompt"), ("GET", "/voice/models/kokoro")]
    assert all(phone_link.voice_route_allowed(*route) for route in allowed)
    assert not any(phone_link.voice_route_allowed(*route) for route in refused)
