"""#3685: a server that hears the person and speaks. What is saved of it, who gets its key, and how a talk uses it."""

import asyncio
import contextlib
import json
from dataclasses import asdict
from types import SimpleNamespace

import pytest
from aiohttp import web as aio
from fastapi import HTTPException
from kollabor_engine import phone_link, voice_here, voice_livekit, voice_servers
from kollabor_engine.voice_computers import VoiceComputers
from kollabor_engine.voice_control import OWNER_ID, VoiceControl
from kollabor_engine.voice_runtime_host import EngineRuntimeHost, RuntimeHostError
from kollabor_engine.voice_settings import VoiceSettingsService
from kollabor_engine.voice_types import CreateVoiceSessionRequest, VoiceSessionBinding
from kollabor_voice.speech_server import SENTENCE, ServerError, SpeechServer
from test_issue_904_voice_computers import (  # noqa: F401
    ATTIC,
    ME,
    STUDIO,
    Chat,
    Runtime,
    web,
    world,
)

from kollabor_ai import profile_manager
from kollabor_ai.prompt_overrides import PromptOverrideStore
from kollabor_config.config_utils import get_global_config_path
from kollabor_config.managed_config import ManagedConfig
from plugins.hub.config_sync import SnapshotBuilder

HOST = "voice.example.com"
TYPED = {
    "way": "api",
    "address": f"https://{HOST}/v1",
    "hearing_model": "ears",
    "speaking_model": "mouth",
    "voice": "alloy",
    "key": "k-1",
}
PLACE = "/voice/servers/server"


@pytest.fixture(autouse=True)
def real(world, monkeypatch, tmp_path):  # noqa: F811
    """With real settings, a real vault for the keys, and servers that all work until a test says otherwise."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    assert str(get_global_config_path()).startswith(str(tmp_path))
    world.settings = VoiceSettingsService(
        profiles=lambda: SimpleNamespace(get_profile=lambda _: None, list_profiles=list),
        prompts=PromptOverrideStore(tmp_path / "prompts"),
    )
    world.computers = VoiceComputers(world.me, world.room, world.settings, dict)
    world.tried, world.wrong, world.room.state = [], None, "ready"

    async def try_out(server):
        world.tried.append(server)
        if world.wrong:
            raise world.wrong

    monkeypatch.setattr(voice_servers, "try_out", try_out)


def saved():
    return json.loads(get_global_config_path().read_text())["voice"]


async def add(web, **other):  # noqa: F811
    return await web.post(PLACE, json={**TYPED, **other})


# --- typed, tested, saved ---


async def test_a_server_that_works_hears_and_speaks_from_now_on(web, world):  # noqa: F811
    said = await add(web)
    assert said.status_code == 200 and web.stopped, "a talk that is on belongs to the one before"
    state = said.json()
    assert (state["choice"], state["now"], state["servers"]["online"]) == ("server", "server", None)
    assert [row["name"] for row in state["computers"]] == ["devbox"], "a server is no computer of the person's"
    assert state["servers"]["server"] == {
        **{name: TYPED[name] for name in TYPED if name != "key"},
        "speak_address": "",
        "host": HOST,
        "company": False,
        "has_key": True,
        "has_secret": False,
    }
    assert (await web.get("/voice/computers")).json() == state
    [tried] = world.tried
    assert tried == SpeechServer("api", f"https://{HOST}/v1", "", "ears", "mouth", "alloy", "k-1")
    assert saved()["runs_on"] == {"id": "server", "name": HOST}


async def test_the_key_is_not_in_the_settings_and_not_on_a_page(web, world):  # noqa: F811
    said = await add(web, key=" k-1\n", secret="s-1", way="livekit", address=f"wss://{HOST}")
    assert world.tried[0].key == "k-1", "a copied key often has a line end"
    for text in (said.text, (await web.get("/voice/settings")).text, get_global_config_path().read_text()):
        assert "k-1" not in text and "s-1" not in text
    talk = await world.computers.for_talk()
    assert (talk.name, talk.server.key, talk.server.secret) == (HOST, "k-1", "s-1")
    assert "k-1" not in repr(talk) and "k-1" not in talk.model_dump_json()


async def test_the_other_computers_get_the_key_as_those_of_providers(web, world, tmp_path):  # noqa: F811
    await add(web)
    config = SnapshotBuilder(root=get_global_config_path().parent).build().config
    assert (config["voice"]["servers"]["server"]["key"], config["voice"]["runs_on"]["id"]) == ("k-1", "server")
    get_global_config_path().write_text(json.dumps(config))  # as it is saved on another computer
    assert (await world.computers.for_talk()).server.key == "k-1"


async def test_nothing_is_saved_when_the_test_fails(web, world):  # noqa: F811
    await add(web)
    before = saved()
    world.wrong, web.stopped[:] = ServerError(f"{HOST} does not accept this API key."), []
    said = await add(web, key="k-2", voice="ash")
    assert (said.status_code, said.json()["detail"]) == (422, f"{HOST} does not accept this API key.")
    assert saved() == before and not web.stopped
    assert (await world.computers.for_talk()).server.key == "k-1"


@pytest.mark.parametrize(("typed", "words"), [
    ({"address": ""}, "Type the address of the server."),
    ({"address": "http://voice.example.com/v1"}, "outside of your network"),
    ({"way": "smoke"}, "Invalid voice request: way."),
    ({"key": "k\x001"}, "Invalid voice request: key."),
    ({"colour": "blue"}, "Invalid voice request: colour."),
    ({"voice": "x" * 3000}, "Invalid voice request: voice."),
])  # fmt: skip
async def test_what_makes_no_sense_is_not_even_tried(web, world, typed, words):  # noqa: F811
    said = await add(web, **typed)
    assert said.status_code in (400, 422) and words in said.json()["detail"]
    assert "k-1" not in said.text and "k\x001" not in said.text
    assert not world.tried and not get_global_config_path().exists()


async def test_a_real_test_of_a_small_server(web, world, monkeypatch):  # noqa: F811
    from kollabor_voice.speech_server import try_out

    async def speech(request):
        said.append(await request.json())
        return aio.Response(body=bytes(48_000), content_type="audio/pcm")

    async def words(request):
        said.append(await request.post())
        return aio.json_response({"text": SENTENCE.upper()})

    said, app = [], aio.Application()
    app.add_routes([aio.post("/v1/audio/speech", speech), aio.post("/v1/audio/transcriptions", words)])
    runner = aio.AppRunner(app)
    await runner.setup()
    site = aio.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    monkeypatch.setattr(voice_servers, "try_out", try_out)
    port = site._server.sockets[0].getsockname()[1]
    answer = await add(web, address=f"127.0.0.1:{port}/v1")
    assert (answer.status_code, answer.json()["now"]) == (200, "server")
    assert (said[0]["input"], said[0]["voice"], said[1]["model"]) == (SENTENCE, "alloy", "ears")
    await runner.cleanup()
    again = await add(web, address=f"127.0.0.1:{port}/v1", key=None)
    assert again.json()["detail"] == "127.0.0.1 does not answer. That is this computer itself."


# --- a key goes only where it was typed for ---


async def test_a_key_that_did_not_change_is_not_typed_again(web, world):  # noqa: F811
    await add(web)
    said = await add(web, key=None, voice="ash", address=f"https://{HOST}/v2")
    assert said.json()["servers"]["server"]["voice"] == "ash" and world.tried[-1].key == "k-1"
    assert (await world.computers.for_talk()).server.key == "k-1"


@pytest.mark.parametrize("address", ["https://evil.example/v1", f"https://{HOST}:8443/v1", f"https://{HOST}.evil.example"])
async def test_another_server_does_not_get_the_saved_key(web, world, address):  # noqa: F811
    await add(web)
    said = await add(web, key=None, address=address)
    assert said.status_code == 422 and said.json()["detail"].startswith("Type the API key for ")
    assert len(world.tried) == 1
    assert (await add(web, key="", address=address)).status_code == 200 and world.tried[-1].key == ""


async def test_neither_of_two_addresses_gets_the_key_of_another_server(web, world):  # noqa: F811
    both = {"way": "websocket", "address": f"wss://{HOST}/hear", "speak_address": f"wss://{HOST}/speak"}
    await add(web, **both)
    assert (await add(web, **both, key=None)).status_code == 200
    said = await add(web, **{**both, "speak_address": "wss://evil.example/speak"}, key=None)
    assert said.json()["detail"] == f"Type the API key for {HOST}."


async def test_a_key_that_cannot_be_read_any_more(web, world, monkeypatch):  # noqa: F811
    await add(web)
    monkeypatch.setattr(voice_servers, "_keyring_get", lambda _: None)
    words = f"Kollab cannot read its API key for {HOST}. Type it again."
    with pytest.raises(RuntimeHostError, match=words):
        await world.computers.for_talk()
    assert (await add(web, key=None)).json()["detail"] == words
    assert (await web.get("/voice/computers")).json()["servers"]["server"]["has_key"], "the page is there anyway"


async def test_a_key_that_cannot_be_stored_is_not_written_down(web, world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(voice_servers, "_keyring_set", lambda *_: False)
    assert (await add(web)).json()["detail"] == "Kollab could not store the API key."
    assert not get_global_config_path().exists()


async def test_a_server_that_is_removed_takes_its_key_along(web, world):  # noqa: F811
    await add(web, secret="s-1")
    slots = [voice_servers._slot("server", name) for name in voice_servers.KEYS]
    assert [profile_manager._keyring_get(slot) for slot in slots] == ["k-1", "s-1"]
    await add(web, key="", secret=None)
    assert [profile_manager._keyring_get(slot) for slot in slots] == [None, "s-1"]
    web.stopped.clear()
    state = (await web.delete(PLACE)).json()
    assert (state["choice"], state["now"], state["servers"]["server"]) == ("", state["computers"][0]["id"], None)
    assert [profile_manager._keyring_get(slot) for slot in slots] == [None, None] and web.stopped
    assert (await web.delete(PLACE)).status_code == 200


# --- which one ---


async def test_a_saved_server_is_picked_again_with_one_press(web, world):  # noqa: F811
    world.add(STUDIO, "studio")
    await add(web)
    state = (await web.put("/voice/computers", json={"id": STUDIO})).json()
    assert (state["now"], state["servers"]["server"]["host"]) == (STUDIO, HOST)
    assert (await web.put("/voice/computers", json={"id": "server"})).json()["now"] == "server"
    assert len(world.tried) == 1
    refused = await web.put("/voice/computers", json={"id": "online"})
    assert (refused.status_code, refused.json()["detail"]) == (400, "Type the address of the server first.")


async def test_a_download_here_ends_when_something_else_takes_over(web, world):  # noqa: F811
    """5 GB for a computer that shall not hear and speak any more."""
    world.me.state = "running"
    world.wrong = ServerError(f"{HOST} does not answer.")
    await add(web)
    assert world.me.state == "running", "voice stays here until a server works"
    world.wrong = None
    assert (await add(web)).status_code == 200 and world.me.state == "needed"
    world.add(STUDIO, "studio")
    for id, state in ((STUDIO, "needed"), ("server", "needed"), ("", "running"), ("here", "running"), (ME, "running")):
        world.me.state = "running"
        said = await web.put("/voice/computers", json={"id": id})
        assert (said.status_code, world.me.state) == (200, state), id


@pytest.mark.parametrize("before, after", [("needed", "running"), ("ready", "ready"), ("unsupported", "unsupported")])
async def test_this_computer_gets_its_own_part_by_itself(web, world, before, after):  # noqa: F811
    world.room.state, world.wrong = before, ServerError(f"{HOST} does not answer.")
    await add(web)
    assert world.room.state == before, "nothing is downloaded for a server that does not work"
    world.wrong = None
    assert (await add(web)).status_code == 200 and saved()["runs_on"]["id"] == "server"
    assert world.room.state == after and ("start" in world.room.asked) == (before == "needed")


async def test_automatic_never_takes_a_server(web, world):  # noqa: F811
    await add(web)
    world.me.state = "unsupported"
    state = (await web.put("/voice/computers", json={"id": ""})).json()
    assert (state["choice"], state["now"], state["automatic"]) == ("", "", "")


async def test_removing_the_one_that_is_not_used_changes_no_pick(web, world):  # noqa: F811
    await add(web)
    online = await web.post("/voice/servers/online", json={**TYPED, "key": "k-2"})
    assert (online.json()["now"], online.json()["servers"]["online"]["company"]) == ("online", True)
    state = (await web.delete(PLACE)).json()
    assert (state["now"], state["servers"]["server"]) == ("online", None)
    assert (await world.computers.for_talk()).server.key == "k-2"


async def test_livekit_cloud_is_a_company(web, world):  # noqa: F811
    said = await add(web, way="livekit", address="wss://mine.livekit.cloud", secret="s-1")
    assert said.json()["servers"]["server"]["company"]


@pytest.mark.parametrize("broken", [None, "x", {"way": "smoke", "address": "https://x"}, {"way": "api"}, ["api"]])
async def test_a_pick_without_its_server_is_automatic(web, world, broken):  # noqa: F811
    world.settings.write({"voice.runs_on": {"id": "server", "name": HOST}, "voice.servers.server": broken})
    state = (await web.get("/voice/computers")).json()
    assert (state["now"], state["servers"]["server"]) == (state["computers"][0]["id"], None)
    assert await world.computers.for_talk() is None


# --- the pages ---


async def test_the_setup_is_only_the_part_of_this_computer(web, world):  # noqa: F811
    world.me.state, world.room.state = "unsupported", "needed"
    await add(web)
    now = await world.computers.setup()
    assert (now["computer"], now["here"], now["server"]["company"]) == (HOST, False, False), "the pages say whose it is"
    assert (now["state"], now["computer"], now["here"], now["voice"]) == ("running", HOST, False, None)
    assert now["total"] == world.room.total and list(now["parts"]) == ["support"]
    assert (await world.computers.pause())["state"] == "paused"
    assert (await world.computers.start())["state"] == "running" and not world.computers._warming
    world.room.state = "ready"
    assert (await world.computers.setup())["state"] == "ready"
    assert set(world.me.asked) <= {"status", "leave"}


async def test_the_page_has_no_settings_of_a_voice_there(web, world):  # noqa: F811
    await add(web)
    state = (await web.get("/voice/settings")).json()
    assert (state["computer"], state["here"], state["away"], state["picked"]) == (HOST, False, None, True)
    assert state["server"]["voice"] == "alloy" and "preferences" not in state and "models" not in state
    assert (await web.put("/voice/settings", json={"personality": "neutral"})).json()["personality"] == "neutral"
    for method, path, body in (
        ("PUT", "/voice/settings", {"kokoro_speed": 1.2}),
        ("POST", "/voice/models/kokoro", {"use": True}),
        ("POST", "/voice/own-voice?name=me.pt", {}),
        ("POST", "/voice/setup/voice", {"voice": "Emma"}),
        ("POST", "/voice/voiceprint", None),
    ):
        refused = await web.request(method, path, json=body)
        assert (refused.status_code, refused.json()["detail"]) == (400, voice_servers.ONLY_HERE)


def test_a_phone_may_do_it_too():
    for method in ("POST", "DELETE"):
        assert phone_link.voice_route_allowed(method, PLACE)
        assert not phone_link.voice_route_allowed(method, "/voice/servers/other")


# --- all of the person's computers ---


async def test_the_main_computer_gets_the_server_and_keeps_the_key(web, world):  # noqa: F811
    studio = world.add(STUDIO, "studio")
    world.main = ManagedConfig(primary_key="k", primary_name="studio-home", keys=(("voice", "runs_on", "id"),))
    await add(web)
    [(_, sent)] = [it for it in studio.asked if it[0] == "server"]
    assert sent["kind"] == "server" and SpeechServer(**sent["server"]) == world.tried[0]
    assert profile_manager._keyring_get(voice_servers._slot("server", "key")) is None
    assert (await world.computers.for_talk()).server.key == "k-1", "before the settings come from there"
    await web.delete(PLACE)
    assert ("server", {"kind": "server", "server": None}) in studio.asked


async def test_a_server_that_the_main_computer_does_not_take(web, world):  # noqa: F811
    world.main = ManagedConfig(primary_key="k", primary_name="attic-home", keys=(("voice", "servers", "online"),))
    said = await add(web)
    assert said.status_code == 409 and said.json()["detail"].endswith("Try again when it is on.")
    world.add(ATTIC, "attic").refuse = {"server": (403, "Nobody changes it from another computer.")}
    world.computers._looked = float("-inf")
    said = await add(web)
    assert said.json()["detail"].startswith("attic keeps the settings of all your computers")
    assert not get_global_config_path().exists()
    world.main = ManagedConfig(primary_key="k", primary_name="attic-home")
    assert (await add(web)).status_code == 200, "it never sent such a setting, so ours stays"
    assert "k-1" not in get_global_config_path().read_text()


async def test_the_main_computer_saves_what_another_one_sends(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(voice_here, "VoiceSettingsService", lambda: world.settings)
    question = {"ask": "server", "with": {"kind": "server", "server": asdict(SpeechServer(**TYPED))}}
    with pytest.raises(HTTPException) as refused:
        await voice_here.answer(question, writable=False)
    assert refused.value.status_code == 403
    assert await voice_here.answer(question, writable=True) == {}
    assert saved()["runs_on"] == {"id": "server", "name": HOST} and "k-1" not in json.dumps(saved())
    assert (await world.computers.for_talk()).server.key == "k-1"
    question["with"]["server"] = None
    await voice_here.answer(question, writable=True)
    assert saved()["servers"]["server"] is None and saved()["runs_on"]["id"] == ""


@pytest.mark.parametrize("sent", [
    {"kind": "other", "server": None},
    {"kind": ["server"], "server": None},
    {"kind": "server", "server": {**TYPED, "address": "http://voice.example.com/v1"}},
    {"kind": "server", "server": {"way": "api"}},
    {"kind": "server", "server": "x"},
])  # fmt: skip
async def test_the_main_computer_takes_nothing_else(world, monkeypatch, sent):  # noqa: F811
    monkeypatch.setattr(voice_here, "VoiceSettingsService", lambda: world.settings)
    with pytest.raises(HTTPException) as refused:
        await voice_here.answer({"ask": "server", "with": sent}, writable=True)
    assert refused.value.status_code == 400 and not get_global_config_path().exists()


async def test_a_pick_that_makes_no_sense_is_said_in_words(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(voice_here, "VoiceSettingsService", lambda: world.settings)
    with pytest.raises(HTTPException, match="Pick one of your computers"):
        await voice_here.answer({"ask": "runs_on", "with": {"choice": {"id": 7}}}, writable=True)


# --- a talk ---


async def test_a_talk_with_a_server_needs_only_the_room(web, world):  # noqa: F811
    world.me.state, world.room.state = "unsupported", "needed"
    await add(web)
    with pytest.raises(RuntimeHostError, match="Voice is not set up yet."):
        await world.computers.for_talk()
    world.room.state, runtime = "ready", Runtime()
    control = VoiceControl(runtime=runtime, registry=dict, settings=world.settings, computers=world.computers)
    control.host = EngineRuntimeHost(session_resolver=Chat(), runtime=runtime, platform_supported=lambda: False)
    await control.create("chat", CreateVoiceSessionRequest(selected_thread_id=None))
    await asyncio.wait_for(runtime.started.wait(), 5)
    [first, computer] = runtime.calls
    assert first == "server" and (computer.name, computer.server.key) == (HOST, "k-1")
    await control.host.shutdown()
    world.room.state = "unsupported"
    with pytest.raises(RuntimeHostError, match="Voice cannot run on this computer."):
        await world.computers.for_talk()


async def test_the_room_gets_the_server_with_its_key_on_its_own_line(web, world, monkeypatch):  # noqa: F811
    await add(web)
    runtime = voice_livekit.LiveKitRuntime(engine_url=lambda: "http://x", engine_token=lambda: "t", server_binary="x")
    got = {}

    class Process:
        def __init__(self, *command, **options):
            got["command"], got["env"] = command, options["env"]
            self.stdin = SimpleNamespace(
                write=lambda data: got.update(config=json.loads(data)), drain=self._done, close=lambda: None,
                wait_closed=self._done,
            )  # fmt: skip

        async def _done(self):
            pass

    async def process(*command, **options):
        return Process(*command, **options)

    async def nothing(*_):
        pass

    monkeypatch.setattr(voice_livekit.asyncio, "create_subprocess_exec", process)
    monkeypatch.setattr(runtime, "_worker_command", lambda: (["worker"], {}))
    monkeypatch.setattr(runtime, "_log", lambda _: contextlib.nullcontext())
    for name in ("_ensure_server", "_read_ready", "_drain"):
        monkeypatch.setattr(runtime, name, nothing)
    binding = VoiceSessionBinding(
        owner_id=OWNER_ID, voice_session_id="0" * 8 + "-0000-4000-8000-" + "0" * 12, control_session_id="chat",
        conversation_session_id="chat", agent_id="lapis", thread_id=None, voice_provider_profile_id="p",
        voice_prompt_revision="r", voice_tool_policy="voice_terminal_hub_v1", generation=1, service_lease_epoch=0,
        computer=await world.computers.for_talk(),
    )  # fmt: skip
    await runtime._start_worker(binding)
    assert SpeechServer(**got["config"]["server"]) == world.tried[0] and got["config"]["computer"] == HOST
    assert "k-1" not in str(got["command"]) + str(got["env"]) + repr(binding) + binding.model_dump_json()
