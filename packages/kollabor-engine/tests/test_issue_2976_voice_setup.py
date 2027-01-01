"""#2976: the computer's one voice setup, which no chat has to wait for."""

import asyncio
import json
import os
from collections import namedtuple
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from kollabor_engine import phone_link, voice_computers, voice_here, voice_setup
from kollabor_engine.routes import voice as voice_routes
from kollabor_engine.voice_runtime_host import RuntimeHostError
from kollabor_engine.voice_setup import VoiceSetup
from kollabor_voice.assets import DROPPED
from kollabor_voice.control import VoiceError
from kollabor_voice.speech_settings import load_speech_preferences

READY = {"state": "ready", "transcription": {"engine": "parakeet", "state": "ready"}, "speech": {"state": "ready"}}
GB = 1_000_000_000


class Disk:
    """Stands in for bootstrap.Setup: the test says what is on the disk."""

    here, total, space = 0, 5 * GB, 7 * GB

    def __init__(self, root, preferences, by_size=False):
        pass

    def step(self, running):
        part = {"downloaded": Disk.here, "total": Disk.total, "state": "ready"}
        return {**part, "parts": {"support": part}}


@pytest.fixture
def computer(tmp_path, monkeypatch):
    """A Mac with room on its disk and the internet, where the voice service is ready as soon as it is asked."""
    monkeypatch.setattr(voice_setup, "apple_silicon", lambda: True)
    monkeypatch.setattr("kollabor_voice.speech_settings.apple_silicon", lambda: True)  # so it speaks with VibeVoice
    monkeypatch.setattr(voice_setup, "offline", lambda: False)
    monkeypatch.setattr(voice_setup, "Setup", Disk)
    monkeypatch.setattr(voice_setup, "RETRY_S", 0.01)
    monkeypatch.setattr(Disk, "here", 0)
    space = SimpleNamespace(free=100 * GB)
    monkeypatch.setattr(
        voice_setup.shutil, "disk_usage", lambda _: namedtuple("Usage", "total used free")(0, 0, space.free)
    )
    calls = []

    async def call(self, op, **_):
        calls.append(op)
        return READY

    monkeypatch.setattr(voice_setup.VoiceClient, "call", call)
    return SimpleNamespace(root=tmp_path / "voice", space=space, calls=calls)


class Downloads:
    """Stands in for LiveKitRuntime.ensure_runtime. Each start ends the way the test says next."""

    def __init__(self):
        self.starts, self.ends = 0, asyncio.Queue()

    async def __call__(self, progress):
        self.starts += 1
        end = await self.ends.get()
        if isinstance(end, Exception):
            raise end
        Disk.here = Disk.total


async def until(setup, state):
    async with asyncio.timeout(5):
        while (status := await setup.status())["state"] != state:
            await asyncio.sleep(0.005)
    return status


async def test_a_press_brings_voice_and_no_chat_has_to_wait(computer):
    downloads = Downloads()
    setup = VoiceSetup(downloads, computer.root)
    assert (await setup.status())["state"] == "needed"
    assert (await setup.start())["state"] == "running"
    assert (await setup.start())["state"] == "running"  # a second page: the same setup
    downloads.ends.put_nowait(None)
    done = await until(setup, "ready")
    assert (done["downloaded"], done["total"], done["problem"]) == (5 * GB, 5 * GB, None)
    assert downloads.starts == 1 and computer.calls == ["status"]


async def test_it_says_what_is_here_of_each_part(computer, monkeypatch):
    from kollabor_voice.bootstrap import Setup

    monkeypatch.setattr(voice_setup, "Setup", Setup)
    monkeypatch.setenv("HF_HUB_CACHE", str(computer.root / "no-hub"))
    status = await VoiceSetup(Downloads(), computer.root).status()
    assert set(status["parts"]) == {"support", "hearing", "speaking"}
    assert status["total"] == sum(part["total"] for part in status["parts"].values()) > 0
    assert status["downloaded"] == 0


async def test_pause_ends_the_download_and_start_goes_on(computer):
    downloads = Downloads()
    setup = VoiceSetup(downloads, computer.root)
    await setup.start()
    Disk.here = 2 * GB
    paused = await setup.pause()
    assert (paused["state"], paused["downloaded"]) == ("paused", 2 * GB)
    await asyncio.sleep(0.05)
    assert not (computer.root / "wanted").exists(), "the setup's own process sees at once that nobody waits"
    assert (await setup.start())["state"] == "running"
    downloads.ends.put_nowait(None)
    await until(setup, "ready")


async def test_a_new_engine_goes_on_with_it_but_not_with_a_paused_one(computer):
    downloads = Downloads()
    first = VoiceSetup(downloads, computer.root)
    await first.start()
    await first.close()  # the engine ends
    second = VoiceSetup(downloads, computer.root)
    await second.resume()
    assert (await second.status())["state"] == "running"
    await second.pause()
    third = VoiceSetup(downloads, computer.root)
    await third.resume()
    assert (await third.status())["state"] == "paused"
    await third.start()
    downloads.ends.put_nowait(None)
    await until(third, "ready")
    fourth = VoiceSetup(downloads, computer.root)
    Disk.here = 0
    await fourth.resume()  # it was done: whoever removes the files is asked again
    assert (await fourth.status())["state"] == "needed"


async def test_it_tries_again_by_itself_when_the_internet_dropped(computer, monkeypatch):
    monkeypatch.setattr(voice_setup, "RETRY_S", 0.2)
    downloads = Downloads()
    setup = VoiceSetup(downloads, computer.root)
    await setup.start()
    downloads.ends.put_nowait(VoiceError("setup_failed", f"Voice setup failed: {DROPPED}"))
    assert (await until(setup, "error"))["problem"] == {"kind": "internet", "detail": DROPPED}
    await until(setup, "running")
    monkeypatch.setattr(voice_setup, "offline", lambda: True)
    monkeypatch.setattr(voice_setup, "RETRY_S", 1000)
    downloads.ends.put_nowait(RuntimeError("uv ended"))
    assert (await until(setup, "error"))["problem"]["kind"] == "internet"
    assert (await setup.start())["state"] == "running"  # Try Again does not wait
    downloads.ends.put_nowait(None)
    await until(setup, "ready")
    assert downloads.starts == 3


async def test_it_downloads_nothing_onto_a_disk_that_is_too_small(computer):
    computer.space.free = 3 * GB
    downloads = Downloads()
    setup = VoiceSetup(downloads, computer.root)
    await setup.start()
    problem = (await until(setup, "error"))["problem"]
    assert (problem["kind"], problem["needed"], problem["free"]) == ("space", 7 * GB, 3 * GB)
    assert downloads.starts == 0
    computer.space.free = 100 * GB
    await setup.start()
    downloads.ends.put_nowait(None)
    await until(setup, "ready")


async def test_another_problem_waits_for_the_person(computer):
    downloads = Downloads()
    setup = VoiceSetup(downloads, computer.root)
    await setup.start()
    downloads.ends.put_nowait(VoiceError("setup_failed", "Voice setup failed: The file changed (404)."))
    assert (await until(setup, "error"))["problem"] == {"kind": "other", "detail": "The file changed (404)."}
    await asyncio.sleep(0.05)
    assert downloads.starts == 1
    await setup.start()
    downloads.ends.put_nowait(None)
    await until(setup, "ready")


async def test_an_error_of_the_voice_service_is_tried_once_more(computer, monkeypatch):
    full = {"state": "error", "error": "Out of memory"}
    answers = iter([full, READY, READY, full, full, full])

    async def call(self, op, **_):
        computer.calls.append(op)
        return next(answers)

    monkeypatch.setattr(voice_setup.VoiceClient, "call", call)
    monkeypatch.setattr(voice_setup.asyncio, "sleep", lambda _, sleep=asyncio.sleep: sleep(0))
    downloads = Downloads()
    downloads.ends.put_nowait(None)
    setup = VoiceSetup(downloads, computer.root)
    await setup.start()
    await until(setup, "ready")
    assert computer.calls == ["status", "retry", "status"]
    downloads.ends.put_nowait(None)
    await setup.start()
    assert (await until(setup, "error"))["problem"] == {"kind": "memory", "detail": "Out of memory"}


async def test_a_setup_from_the_terminal_shows_here_too(computer):
    computer.root.mkdir()
    step = {"state": "downloading", "detail": "", "pid": os.getpid(), "updated_at": 9e9}
    (computer.root / "setup.json").write_text(json.dumps(step))
    assert (await VoiceSetup(Downloads(), computer.root).status())["state"] == "running"


async def test_the_time_left_follows_the_speed_of_the_last_minute(computer, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(voice_setup.time, "monotonic", lambda: now[0])
    setup = VoiceSetup(Downloads(), computer.root)
    assert (await setup.start())["seconds_left"] is None
    now[0], Disk.here = 110.0, 1 * GB
    assert (await setup.status())["seconds_left"] == 40
    now[0] = 180.0  # nothing came for more than a minute
    await setup.status()
    now[0] = 190.0
    assert (await setup.status())["seconds_left"] is None
    await setup.pause()
    assert (await setup.status())["seconds_left"] is None


async def test_a_computer_that_cannot_run_voice_says_so_and_downloads_nothing(computer, monkeypatch):
    monkeypatch.setattr(voice_setup, "apple_silicon", lambda: False)
    downloads = Downloads()
    setup = VoiceSetup(downloads, computer.root)
    assert (await setup.status())["state"] == "unsupported"
    with pytest.raises(RuntimeHostError):
        await setup.start()
    assert downloads.starts == 0


async def test_the_picked_voice_is_saved(computer):
    setup = VoiceSetup(Downloads(), computer.root)
    assert (await setup.status())["voice"] == "Carter"
    assert (await setup.pick_voice("Emma"))["voice"] == "Emma"
    assert load_speech_preferences(computer.root)["vibevoice_voice"] == "Emma"
    with pytest.raises(RuntimeHostError):
        await setup.pick_voice("../Emma")


def test_the_page_and_a_phone_reach_it(computer, monkeypatch):
    async def nobody(_skip):
        for row in ():
            yield row

    monkeypatch.setattr(voice_computers, "network_daemons", nobody)
    kollab_picks = SimpleNamespace(runs_on=lambda: {"id": "", "name": ""})
    app = FastAPI()
    app.include_router(voice_routes.router)
    here = voice_here.HereVoice(Downloads(), computer.root)
    app.state.voice_computers = voice_computers.VoiceComputers(here, None, kollab_picks, dict)
    with TestClient(app) as page:
        assert page.get("/voice/setup").json()["state"] == "needed"
        assert page.post("/voice/setup/start").json()["state"] == "running"
        assert page.post("/voice/setup/pause").json()["state"] == "paused"
        assert page.post("/voice/setup/voice", json={"voice": "Grace"}).json()["voice"] == "Grace"
        assert page.post("/voice/setup/voice", json={"voice": "Nobody"}).status_code == 400
        app.state.voice_computers = None
        assert page.get("/voice/setup").status_code == 503
    for method, path in (("GET", ""), ("POST", "/start"), ("POST", "/pause"), ("POST", "/voice")):
        assert phone_link.voice_route_allowed(method, f"/voice/setup{path}")
    assert not phone_link.voice_route_allowed("POST", "/voice/setup")
    assert not phone_link.voice_route_allowed("PUT", "/voice/setup")
