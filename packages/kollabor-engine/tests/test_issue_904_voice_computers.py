"""#904: which of the person's computers hears and speaks, and what the pages see of it."""

import asyncio
import base64
import json
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from kollabor_engine import phone_link, voice_computers, voice_here, voice_livekit, voice_setup
from kollabor_engine.routes import voice as voice_routes
from kollabor_engine.voice_computers import VoiceComputers
from kollabor_engine.voice_control import OWNER_ID, VoiceControl
from kollabor_engine.voice_page import VoicePage
from kollabor_engine.voice_runtime_host import CANNOT_RUN, EngineRuntimeHost, ResolvedVoiceTarget, RuntimeHostError
from kollabor_engine.voice_settings import VoiceSettingsService
from kollabor_engine.voice_types import Computer, CreateVoiceSessionRequest, RuntimeStatus
from kollabor_voice import adpcm
from kollabor_voice.control import prepare_root

from kollabor_ai.prompt_overrides import PromptOverrideStore
from kollabor_config.managed_config import ManagedConfig
from plugins.hub.relay_owner import RelayOwnerError

GB = 1_000_000_000
ME, STUDIO, ATTIC = "a" * 32, "b" * 32, "c" * 32


class Config:
    def __init__(self):
        self.values = {}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def save_key(self, key, value, save_target=None):
        assert save_target == "global"
        self.values[key] = value
        return True


class Voice:
    """The voice of a computer: what it is asked, and what the test lets it say."""

    part = "hearing"

    def __init__(self, name, state="ready", system="Darwin", total=5 * GB):
        self.name, self.state, self.system, self.total = name, state, system, total
        self.asked, self.refuse, self.on = [], None, True
        self.setup = self  # here, the engine reads its setup directly

    async def status(self):
        here = {"ready": self.total, "needed": 0, "unsupported": 0}.get(self.state, self.total // 2)
        return {
            "state": self.state,
            "problem": {"kind": "internet", "detail": "gone"} if self.state == "error" else None,
            "downloaded": here,
            "total": self.total,
            "seconds_left": 60 if self.state == "running" else None,
            "parts": {"support": {"downloaded": 0, "total": 0}, self.part: {"downloaded": here, "total": self.total}},
            "computer": self.name,
            "voice": "Carter",
            "system": self.system,
            "apple_chip": self.system == "Darwin",
        }

    async def ask(self, what, **data):
        self.asked.append((what, data) if data else what)
        if self.refuse and what in self.refuse:
            raise HTTPException(*self.refuse[what])
        if what == "status":
            return await self.status()
        if what in ("wake", "load"):
            return {"on": self.on}
        if what == "start":
            self.state = "running"
        if what == "pause":
            self.state = "paused"
        if what == "leave" and self.state != "ready":
            self.state = "needed"
        return {"computer": self.name, "models": {}, "preferences": {}}

    def __getattr__(self, name):
        if name in ("start", "pause", "leave", "resume", "close"):
            return lambda: self.ask(name)
        raise AttributeError(name)


class Here(Voice):
    here = True


class Room(Voice):
    part = "support"


class World:
    """This computer, and those that an agent here sees on the network."""

    def __init__(self):
        self.me, self.room = Here("devbox"), Room("devbox", "needed", total=GB // 10)
        self.far, self.rows, self.looks, self.links = {}, [], 0, []

    def add(self, id, name, state="ready", folders=("home",), **about):
        self.far[id] = Voice(name, state, **about)
        for folder in folders:
            self.rows.append({"machine_id": id, "device": f"{name}-{folder}", "handle": f"onyx@{name}-{folder}"})
        return self.far[id]

    def go(self, id):
        self.rows = [row for row in self.rows if row["machine_id"] != id]

    async def network_daemons(self, _skip):
        self.looks += 1
        if self.rows:
            yield {"socket_path": "/tmp/lapis.sock"}, {"device": "devbox-home", "agents": self.rows}

    async def ask_device(self, socket, handle, operation, data):
        assert (socket, operation) == ("/tmp/lapis.sock", "voice") and set(data) == {"ask", "with"}
        row = next((row for row in self.rows if row["handle"] == handle), None)
        if row is None:
            raise HTTPException(503, "The selected device is unavailable for settings")
        voice = self.far[row["machine_id"]]
        if refused := (voice.refuse or {}).get(handle):
            raise HTTPException(*refused)
        json.dumps(data)  # it crosses the network
        return await voice.ask(data["ask"], **data["with"])

    async def rpc(self, socket, method, question, timeout):
        if question["handle"] not in {row["handle"] for row in self.rows}:
            raise RelayOwnerError("no such agent")
        self.links.append((socket, method, question["handle"]))
        return self.link


@pytest.fixture
def world(tmp_path, monkeypatch):
    world = World()
    monkeypatch.setattr(voice_computers, "network_daemons", world.network_daemons)
    monkeypatch.setattr(voice_computers, "ask_device", world.ask_device)
    monkeypatch.setattr(voice_computers, "local_relay_rpc", world.rpc)
    monkeypatch.setattr(voice_computers, "local_machine_id", lambda _: ME)
    monkeypatch.setattr(voice_computers, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(voice_computers, "read_managed_config", lambda: world.main)
    monkeypatch.setattr(voice_computers, "AWAY_FRESH_S", -1)  # each question looks again
    monkeypatch.setattr(voice_computers, "WAKE_AGAIN_S", 0)
    world.main, world.config = None, Config()
    world.settings = VoiceSettingsService(
        config=world.config,
        profiles=lambda: SimpleNamespace(get_profile=lambda _: None, list_profiles=list),
        prompts=PromptOverrideStore(tmp_path / "prompts"),
    )
    world.computers = VoiceComputers(world.me, world.room, world.settings, dict)
    return world


async def now(world):
    world.computers._looked = float("-inf")
    voice = await world.computers.now()
    return voice.name


# --- Automatic ---


async def test_a_computer_that_has_voice_asks_nobody(world):
    world.add(STUDIO, "studio")
    for state in ("ready", "running", "paused", "error"):  # also while it is still set up here
        world.me.state = state
        assert await now(world) == "devbox"
    assert world.looks == 0 and await world.computers.for_talk() is None


async def test_another_one_that_has_voice_comes_before_a_setup_here(world):
    world.me.state = "needed"
    assert await now(world) == "devbox"
    studio = world.add(STUDIO, "studio", "needed")
    assert await now(world) == "devbox"  # nobody has it yet: then here
    studio.state = "ready"
    assert await now(world) == "studio"


async def test_a_computer_that_cannot_run_voice_takes_one_that_can(world):
    world.me.state = "unsupported"
    assert await now(world) == "devbox"  # alone, it says so itself
    world.add(ATTIC, "attic", "unsupported", system="Linux")
    assert await now(world) == "devbox"
    studio = world.add(STUDIO, "studio", "needed")
    assert await now(world) == "studio"
    world.far[ATTIC].state = "ready"
    assert await now(world) == "attic"
    studio.state = "ready"
    assert await now(world) == "attic", "always the same one of two"


async def test_the_folders_of_one_computer_are_one_computer(world):
    world.me.state = "unsupported"
    studio = world.add(STUDIO, "studio", folders=("home", "kollab"))
    studio.refuse = {"onyx@studio-home": (403, "This device does not allow access to this agent")}
    world.rows.append({"machine_id": ME, "device": "devbox-kollab", "handle": "pearl@devbox-kollab"})
    said = await world.computers.list()
    rows = [(row["name"], row["state"]) for row in said["computers"]]
    assert rows == [("devbox", "unsupported"), ("studio", "ready")] and said["now"] == STUDIO


async def test_other_peoples_computers_are_not_on_the_list(world):
    world.me.state = "unsupported"
    world.add(STUDIO, "studio")
    world.rows[0]["contact"] = True
    said = await world.computers.list()
    assert len(said["computers"]) == 1 and said["now"] == ""


# --- the list and the pick ---


async def test_each_row_says_how_that_computer_is(world):
    world.me.state = "unsupported"
    world.add(STUDIO, "studio", "running")
    world.add(ATTIC, "Attic").refuse = {"status": (403, "no")}
    world.add("d" * 32, "old mac").refuse = {"status": (400, "Invalid agent settings request")}
    said = await world.computers.list()
    assert {row["name"]: row["state"] for row in said["computers"]} == {
        "devbox": "unsupported",
        "Attic-home": "closed",
        "old mac-home": "old",
        "studio": "running",
    }
    studio = next(row for row in said["computers"] if row["name"] == "studio")
    assert (studio["system"], studio["apple_chip"], studio["downloaded"], studio["total"]) == (
        "Darwin", True, 5 * GB // 2, 5 * GB,
    )  # fmt: skip


async def test_a_computer_that_is_off_keeps_its_place(world):
    world.add(STUDIO, "studio")
    await world.computers.list()
    world.go(STUDIO)
    rows = (await world.computers.list())["computers"]
    assert [(row["name"], row["state"], row.get("system")) for row in rows] == [
        ("devbox", "ready", "Darwin"),
        ("studio", "off", "Darwin"),
    ]
    path = voice_computers.VoiceComputers._path()
    kept = json.loads(path.read_text())
    kept[STUDIO]["seen"] = time.time() - 31 * 86400
    path.write_text(json.dumps(kept))
    assert len((await world.computers.list())["computers"]) == 1


async def test_a_picked_computer_stays_picked_while_it_is_off(world):
    world.add(STUDIO, "studio")
    world.room.state = "ready"
    await world.computers.choose(STUDIO)
    assert world.config.values["voice.runs_on"] == {"id": STUDIO, "name": "studio"}
    assert await now(world) == "studio" and await world.computers.for_talk() == Computer(id=STUDIO, name="studio")
    world.go(STUDIO)
    assert await now(world) == "studio"
    with pytest.raises(RuntimeHostError, match="studio is off. Voice runs there."):
        await world.computers.for_talk()
    status = await world.computers.setup()
    assert (status["state"], status["computer"], status["here"]) == ("away", "studio", False)
    assert status["problem"] == {"kind": "off", "detail": "studio is off. Voice runs there."}
    said = await world.computers.list()
    assert (said["choice"], said["now"], said["automatic"]) == (STUDIO, "", ME), "Kollab would take this one"
    await world.computers.choose("")
    assert await now(world) == "devbox"


async def test_a_computer_that_has_voice_is_named_while_it_is_off(world):
    """Or this one says that voice cannot run here, each time the Mac beside it sleeps."""
    world.me.state, world.room.state = "unsupported", "ready"
    studio = world.add(STUDIO, "studio", "needed")
    await world.computers.list()
    world.go(STUDIO)
    assert await now(world) == "devbox", "it never had voice"
    studio = world.add(STUDIO, "studio")
    await world.computers.list()
    world.go(STUDIO)
    for _ in range(2):  # the first link finds out, and the next one after a new look
        with pytest.raises(RuntimeHostError, match="studio is off. Voice runs there."):
            await world.computers.link(await world.computers.for_talk())
    status = await world.computers.setup()
    assert (status["state"], status["computer"], status["problem"]["kind"]) == ("away", "studio", "off")
    assert (await world.computers.list())["now"] == ""
    world.add(STUDIO, studio.name)
    assert await world.computers.for_talk() == Computer(id=STUDIO, name="studio"), "it is back, and seen at once"


async def test_what_cannot_run_voice_cannot_be_picked(world):
    world.add(STUDIO, "studio", "unsupported", system="Linux")
    for id in (STUDIO, "f" * 32):
        with pytest.raises(RuntimeHostError, match="cannot run on that computer"):
            await world.computers.choose(id)
    assert "voice.runs_on" not in world.config.values


async def test_the_pick_of_this_computer(world):
    world.me.state = "needed"
    world.add(STUDIO, "studio")
    await world.computers.choose(ME)
    assert await now(world) == "devbox"
    said = await world.computers.list()
    assert (said["now"], said["automatic"]) == (ME, STUDIO)


@pytest.mark.parametrize("saved", [None, "studio", {"id": ["x"]}, {"name": "studio"}])
async def test_a_setting_that_makes_no_sense_is_automatic(world, saved):
    world.config.values["voice.runs_on"] = saved
    assert await now(world) == "devbox"


async def test_the_main_computer_gets_the_pick_too(world):
    studio = world.add(STUDIO, "studio")
    world.main = ManagedConfig(primary_key="k", primary_name="studio-home")
    await world.computers.choose(STUDIO)
    choice = {"id": STUDIO, "name": "studio"}
    assert ("runs_on", {"choice": choice}) in studio.asked and world.config.values["voice.runs_on"] == choice


async def test_a_pick_that_would_come_back_is_not_pretended(world):
    world.add(STUDIO, "studio")
    world.main = ManagedConfig(primary_key="k", primary_name="attic-home")
    await world.computers.choose(STUDIO)  # the main one never sent this setting, so it stays
    world.config.values.clear()
    world.main = ManagedConfig(primary_key="k", primary_name="attic-home", keys=(("voice", "runs_on", "id"),))
    with pytest.raises(RuntimeHostError, match="^attic-home keeps the settings of all .* Try again when it is on.$"):
        await world.computers.choose(STUDIO)
    world.add(ATTIC, "attic").refuse = {"runs_on": (403, "Nobody changes it from another computer.")}
    world.computers._looked = float("-inf")
    with pytest.raises(RuntimeHostError, match="^attic keeps the settings of all .* Change it there.$"):
        await world.computers.choose(STUDIO)
    assert not world.config.values


# --- one setup of two ---


@pytest.fixture
def linux(world):
    """This computer cannot hear or speak, and studio can."""
    world.me.state, world.me.system = "unsupported", "Linux"
    world.studio = world.add(STUDIO, "studio", "needed")
    return world


async def test_the_page_shows_both_downloads_as_one(linux):
    status = await linux.computers.setup()
    assert (status["state"], status["computer"], status["total"]) == ("needed", "studio", 5 * GB + GB // 10)
    status = await linux.computers.start()
    assert (status["state"], status["seconds_left"]) == ("running", 60)
    assert "start" in linux.studio.asked and "start" in linux.room.asked
    assert status["parts"] == {
        "support": {"downloaded": GB // 20, "total": GB // 10},
        "hearing": {"downloaded": 5 * GB // 2, "total": 5 * GB},
    }
    linux.studio.state = "ready"
    assert (await linux.computers.setup())["state"] == "running", "this computer's part still comes"
    linux.room.state = "ready"
    status = await linux.computers.setup()
    assert (status["state"], status["downloaded"]) == ("ready", status["total"])


async def test_what_stopped_there_is_said_here(linux):
    linux.studio.state, linux.room.state = "error", "running"
    status = await linux.computers.setup()
    assert (status["state"], status["problem"]["kind"]) == ("error", "internet")


@pytest.mark.parametrize("status, kind, words", [(403, "closed", "studio does not let this computer use its voice."),
                                                 (400, "old", "studio needs a newer Kollab."),
                                                 (503, "off", "studio is off. Voice runs there.")])  # fmt: skip
async def test_why_that_computer_does_not_answer(linux, status, kind, words):
    await linux.computers.choose(STUDIO)
    linux.studio.name = "studio"
    linux.studio.refuse = {"status": (status, "no")}
    said = await linux.computers.setup()
    assert (said["state"], said["problem"]) == ("away", {"kind": kind, "detail": words})


async def test_pause_stops_both(linux):
    await linux.computers.start()
    assert (await linux.computers.pause())["state"] == "paused"
    assert (linux.studio.state, linux.room.state) == ("paused", "paused")


async def test_a_computer_that_only_needs_the_room_changes_nothing_there(linux):
    linux.studio.state = "ready"
    linux.studio.refuse = {"start": (403, "This computer lets nobody change its voice from another one.")}
    assert (await linux.computers.start())["state"] == "running"
    linux.studio.state = "needed"
    with pytest.raises(RuntimeHostError, match="studio lets nobody change its voice from another computer"):
        await linux.computers.start()


async def test_the_other_computer_loads_its_models_meanwhile(linux):
    """Or the first talk waits for them, after the page said that voice is ready."""
    linux.studio.state, linux.studio.on = "ready", False
    assert (await linux.computers.start())["state"] == "running"
    await linux.computers.start()
    assert len(linux.computers._warming) == 1
    linux.room.state = "ready"
    while linux.studio.asked.count("load") < 3:  # asked until it is on
        await asyncio.sleep(0)
    assert (await linux.computers.setup())["state"] == "running"
    linux.studio.on = True
    await linux.computers._warming[STUDIO]
    assert (await linux.computers.setup())["state"] == "ready"


async def test_a_voice_that_does_not_start_there_holds_no_setup_up(linux, monkeypatch):
    linux.studio.state, linux.studio.on = "ready", False
    monkeypatch.setattr(voice_computers, "WAKE_S", 0)
    for refuse in ({"load": (503, "Voice setup failed.")}, None):  # it fails, or it takes too long
        linux.studio.refuse = refuse
        await linux.computers.start()
        while linux.computers._warming:
            await asyncio.sleep(0)
        linux.room.state = "ready"
        assert (await linux.computers.setup())["state"] == "ready"


async def test_nothing_waits_for_the_other_computer_once_kollab_ends(linux):
    linux.studio.state, linux.studio.on = "ready", False
    await linux.computers.start()
    await linux.computers.close()
    assert not linux.computers._warming


async def test_nothing_waits_when_kollab_ends_before_the_other_computer_was_asked(linux, monkeypatch):
    linux.studio.state, linux.studio.on = "ready", False
    monkeypatch.setattr(linux.computers, "setup", linux.room.status)  # no wait in it, so nothing else gets a turn
    await linux.computers.start()
    assert linux.computers._warming and "load" not in linux.studio.asked
    await linux.computers.close()
    assert not linux.computers._warming


async def test_a_talk_needs_a_room_here(linux):
    linux.studio.state, linux.room.state = "ready", "unsupported"
    with pytest.raises(RuntimeHostError, match="Voice cannot run on this computer."):
        await linux.computers.for_talk()


# --- the link of a talk ---


NO_LINK = {"refused": "voice is not running here any more"}


async def test_a_link_starts_the_voice_service_first(linux):
    linux.studio.state, linux.studio.on, computer = "ready", False, Computer(id=STUDIO, name="studio")
    linux.link = NO_LINK
    with pytest.raises(RuntimeHostError) as starting:
        await linux.computers.link(computer)
    assert (starting.value.code, starting.value.retryable) == ("voice_starting", True)
    linux.studio.on, linux.link = True, {"socket_path": "/tmp/one.sock"}
    linux.studio.asked.clear()
    assert await linux.computers.link(computer) == "/tmp/one.sock"
    assert linux.links[-1] == ("/tmp/lapis.sock", "relay.voice_link", "onyx@studio-home")
    assert "wake" not in linux.studio.asked, "it runs, and a question to it takes time"


async def test_a_lost_link_looks_for_another_agent_there(linux):
    linux.studio.state, linux.link = "ready", {"socket_path": "/tmp/one.sock"}
    computer = Computer(id=STUDIO, name="studio")
    await linux.computers.link(computer)
    linux.rows[0]["handle"] = "ruby@studio-home"  # onyx is gone
    with pytest.raises(RuntimeHostError) as away:
        await linux.computers.link(computer)
    assert away.value.retryable
    linux.computers._others[STUDIO].routes = []
    assert await linux.computers.link(computer) == "/tmp/one.sock"
    assert linux.links[-1][2] == "ruby@studio-home"


@pytest.mark.parametrize("status, words, again", [(403, "does not let this computer use its voice", False),
                                                  (409, "Voice is not set up on studio yet.", False),
                                                  (503, "studio is off", True)])  # fmt: skip
async def test_why_there_is_no_link(linux, status, words, again):
    linux.studio.state, linux.link = "ready", NO_LINK
    linux.studio.refuse = {"wake": (status, "Voice is not set up on studio yet.")}
    with pytest.raises(RuntimeHostError, match=words) as refused:
        await linux.computers.link(Computer(id=STUDIO, name="studio"))
    assert refused.value.retryable is again


# --- the routes ---


@pytest.fixture
async def web(world):
    stopped = []

    async def stop_all():
        stopped.append(1)

    app = FastAPI()
    app.include_router(voice_routes.router)
    app.state.voice_computers = world.computers
    app.state.voice_page = VoicePage(SimpleNamespace(settings=world.settings, stop_all=stop_all), world.computers)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as client:
        client.stopped = stopped
        yield client


async def test_picking_a_computer_ends_the_talk_that_is_on(web, world):
    world.add(STUDIO, "studio")
    said = await web.put("/voice/computers", json={"id": STUDIO})
    assert said.json()["choice"] == said.json()["now"] == STUDIO and web.stopped
    assert (await web.get("/voice/computers")).json() == said.json()
    assert (await web.put("/voice/computers", json={"id": "f" * 32})).status_code == 400
    for method in ("GET", "PUT"):
        assert phone_link.voice_route_allowed(method, "/voice/computers")
    assert not phone_link.voice_route_allowed("POST", "/voice/sessions/x/link")


async def test_settings_are_those_of_the_computer_that_speaks(web, world):
    studio = world.add(STUDIO, "studio")
    await world.computers.choose(STUDIO)
    state = (await web.get("/voice/settings")).json()
    assert (state["computer"], state["here"], state["away"], state["personality"]) == ("studio", False, None, "casual")
    assert state["picked"], "the page says who picked it"
    await web.put("/voice/settings", json={"kokoro_speed": 1.2, "personality": "neutral"})
    assert ("save", {"changes": {"kokoro_speed": 1.2}}) in studio.asked, "how the agent talks stays here"
    assert world.config.values["voice.livekit.personality"] == "neutral"
    await web.post("/voice/models/kokoro", json={"use": True})
    assert ("bring", {"name": "kokoro", "use": True}) in studio.asked
    refused = await web.post("/voice/own-voice?name=me.pt", content=b"x")
    assert refused.status_code == 400 and "Open Kollab there" in refused.json()["detail"]


async def test_settings_while_that_computer_is_off(web, world):
    world.add(STUDIO, "studio")
    await world.computers.choose(STUDIO)
    world.go(STUDIO)
    world.computers._looked = float("-inf")
    state = (await web.get("/voice/settings")).json()
    assert (state["computer"], state["away"]) == ("studio", "studio is off. Voice runs there.")
    assert state["personality"] == "casual" and "preferences" not in state
    changed = await web.put("/voice/settings", json={"kokoro_speed": 1.2})
    assert (changed.status_code, changed.json()["detail"]) == (503, "studio is off. Voice runs there.")
    assert (await web.put("/voice/settings", json={"reasoning": "low"})).json()["reasoning"] == "low"


async def test_a_reading_goes_to_the_computer_that_listens(web, world):
    studio = world.add(STUDIO, "studio")
    await world.computers.choose(STUDIO)
    await web.post("/voice/voiceprint")
    assert studio.asked[-2:] == ["wake", "record"] and web.stopped
    sound = bytes(range(256)) * 60
    await web.post("/voice/voiceprint/sound", content=sound)
    what, data = studio.asked[-1]
    assert what == "read" and len(data["sound"]) < len(sound) / 2
    assert len(adpcm.unpack(base64.b64decode(data["sound"]))) == len(sound)


# --- what another computer may ask here ---


@pytest.fixture
def asked(monkeypatch):
    voice = Voice("studio")
    voice.read = lambda sound: voice.ask("read", sound=sound)
    monkeypatch.setattr(voice_here, "_here", voice)
    return voice


async def test_a_question_from_elsewhere(asked):
    assert (await voice_here.answer({"ask": "status", "with": {}}, writable=False))["computer"] == "studio"
    with pytest.raises(HTTPException) as refused:
        await voice_here.answer({"ask": "start", "with": {}}, writable=False)
    assert refused.value.status_code == 403 and asked.state == "ready"
    await voice_here.answer({"ask": "start", "with": {}}, writable=True)
    assert asked.state == "running"


@pytest.mark.parametrize(
    "question",
    [
        {},
        {"ask": "close", "with": {}},
        {"ask": "__class__", "with": {}},
        {"ask": ["status"], "with": {}},
        {"ask": "status"},
        {"ask": "status", "with": {"root": "/"}},
        {"ask": "read", "with": {"sound": "%%%"}},
        {"ask": "read", "with": {"sound": 7}},
        {"ask": "read", "with": {"sound": "QUJD"}},
    ],
)
async def test_nothing_else_is_answered(asked, question):
    with pytest.raises(HTTPException) as refused:
        await voice_here.answer(question, writable=True)
    assert refused.value.status_code == 400 and not asked.asked


async def test_words_for_the_person_get_through(asked):
    asked.ask = None

    async def ask(what, **_):
        raise RuntimeHostError("voice_missing", 503, voice_here.NO_VOICE)

    asked.ask = ask
    with pytest.raises(HTTPException) as refused:
        await voice_here.answer({"ask": "settings", "with": {}}, writable=True)
    assert (refused.value.status_code, refused.value.detail) == (409, voice_here.NO_VOICE)


async def test_a_wake_downloads_nothing(monkeypatch, tmp_path):
    started, go, loaded = [], asyncio.Event(), asyncio.Event()

    async def ensure(_progress):
        started.append(1)
        await go.wait()

    here = voice_here.HereVoice(ensure, tmp_path)
    monkeypatch.setattr(voice_here, "WAKE_S", 0.01)
    state = {"state": "needed"}

    async def status():
        return state

    here.setup = SimpleNamespace(status=status, get_ready=loaded.wait)
    with pytest.raises(RuntimeHostError, match="Voice is not set up"):
        await here.wake()
    state["state"] = "ready"
    assert not started and await here.wake() == {"on": False} == await here.wake()
    go.set()
    await here._waking["wake"]
    assert (await here.wake())["on"] and len(started) <= 2
    assert await here.load() == {"on": False}, "it runs, and its models are not loaded yet"
    loaded.set()
    await here._waking["load"]
    assert (await here.load())["on"]


async def test_only_open_trust_asks_about_voice(asked):
    from kollabor_engine.agent_settings_operations import run_operation

    question = {"ask": "status", "with": {}}
    with pytest.raises(HTTPException) as refused:
        await run_operation("voice", question, workspace="/w", agent="onyx", open_trust=False)
    assert refused.value.status_code == 403
    assert (await run_operation("voice", question, workspace="/w", agent="onyx", open_trust=True))["state"] == "ready"


async def test_a_pause_from_elsewhere_is_no_error(monkeypatch, tmp_path):
    """The setup's own process ends with the pause. The program that did not press it must not call that a failure."""
    monkeypatch.setattr(voice_setup, "apple_silicon", lambda: True)
    monkeypatch.setattr(voice_setup, "offline", lambda: False)
    begun, ended = asyncio.Event(), asyncio.Event()

    async def ensure(_progress):
        begun.set()
        await ended.wait()
        raise RuntimeError("Voice setup failed: stopped")

    root = tmp_path / "voice"
    prepare_root(root)
    mine = voice_setup.VoiceSetup(ensure, root)
    monkeypatch.setattr(mine, "_space", lambda: (0, 1))
    assert (await mine.start())["state"] == "running"
    await begun.wait()
    (root / "asked").write_text("paused")
    ended.set()
    await mine._task
    assert (await mine.status())["state"] == "paused"


# --- the talk itself ---


class Runtime:
    """What the host starts: this computer's room, and its voice service only when it hears and speaks itself."""

    livekit_url = "ws://127.0.0.1:1"

    def __init__(self):
        self.calls, self.started = [], asyncio.Event()

    async def bring_server(self, _progress):
        self.calls.append("server")

    async def ensure_runtime(self, _progress):
        self.calls.append("everything")

    async def prepare(self):
        return RuntimeStatus(state="ready", component="livekit_server", detail="ready")

    async def start_session(self, binding):
        self.calls.append(binding.computer)
        self.started.set()
        return {}

    async def stop_session(self, *_):
        pass


class Chat:
    async def resolve(self, _owner, _session, thread):
        return ResolvedVoiceTarget(
            agent_id="lapis",
            thread_id=thread,
            voice_provider_profile_id="p",
            voice_prompt_revision="r",
            service_lease_epoch=0,
        )


@pytest.fixture
async def talk(linux):
    """A talk in the web UI of a computer that cannot hear, with studio's voice."""
    runtime = Runtime()
    control = VoiceControl(runtime=runtime, registry=dict, settings=linux.settings, computers=linux.computers)
    control.host = EngineRuntimeHost(session_resolver=Chat(), runtime=runtime, platform_supported=lambda: False)
    linux.studio.state = linux.room.state = "ready"
    yield SimpleNamespace(control=control, runtime=runtime, request=CreateVoiceSessionRequest(selected_thread_id=None))
    await control.host.shutdown()


async def test_a_talk_starts_on_a_computer_that_cannot_hear(talk, linux):
    linux.link = {"socket_path": "/tmp/one.sock"}
    computer = await linux.computers.for_talk()
    view = await talk.control.host.create_session(OWNER_ID, "chat", talk.request, computer)
    await asyncio.wait_for(talk.runtime.started.wait(), 5)
    assert talk.runtime.calls == ["server", Computer(id=STUDIO, name="studio")]
    assert await talk.control.link(view.voice_session_id) == "/tmp/one.sock"


async def test_a_talk_does_not_ask_every_computer_first(talk, linux):
    """One that is slow to answer would hold up each talk."""
    await linux.computers.list()
    linux.computers._looked -= 60
    looks, linux.link = linux.looks, {"socket_path": "/tmp/one.sock"}
    await linux.computers.link(await linux.computers.for_talk())
    assert linux.looks == looks
    linux.computers._looked -= 300
    await linux.computers.for_talk()
    assert linux.looks == looks + 1


MISSING = [("needed", "ready"), ("running", "ready"), ("ready", "needed"), ("ready", "error")]


@pytest.mark.parametrize("room, there", MISSING)
async def test_a_press_before_the_page_knows_the_setup_starts_no_talk(talk, linux, room, there):
    linux.room.state, linux.studio.state = room, there
    with pytest.raises(RuntimeHostError, match="Voice is not set up yet."):
        await linux.computers.for_talk()


async def test_without_another_computer_it_says_so(talk):
    with pytest.raises(RuntimeHostError) as refused:
        await talk.control.host.create_session(OWNER_ID, "chat", talk.request)
    assert refused.value.detail == CANNOT_RUN and not talk.runtime.calls


async def test_a_talk_that_is_heard_here_has_no_link(world):
    runtime = Runtime()
    control = VoiceControl(runtime=runtime, registry=dict, settings=world.settings, computers=world.computers)
    control.host = EngineRuntimeHost(session_resolver=Chat(), runtime=runtime, platform_supported=lambda: True)
    view = await control.host.create_session(OWNER_ID, "chat", CreateVoiceSessionRequest(selected_thread_id=None))
    await asyncio.wait_for(runtime.started.wait(), 5)
    assert runtime.calls == ["everything", None]
    with pytest.raises(RuntimeHostError, match="heard on this computer"):
        await control.link(view.voice_session_id)
    await control.host.shutdown()


async def test_only_a_computer_that_hears_starts_its_voice_service(monkeypatch):
    runtime = voice_livekit.LiveKitRuntime(engine_url=lambda: "http://x", engine_token=lambda: "t", server_binary="x")
    calls = []

    async def service(_progress):
        calls.append("service")

    monkeypatch.setattr(voice_livekit.LiveKitRuntime, "ensure_service", staticmethod(service))
    monkeypatch.delenv("KOLLAB_VOICE_PYTHON", raising=False)
    await runtime.bring_server(calls.append)
    assert calls == []
    await runtime.ensure_runtime(calls.append)
    assert calls == ["service"]
