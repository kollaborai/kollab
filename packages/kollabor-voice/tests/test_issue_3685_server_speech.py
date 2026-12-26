"""A room whose ears and mouth are on a server (#3685)."""

import asyncio
import contextlib
import dataclasses
import math

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("livekit.agents")

import test_livekit_worker as rigs  # noqa: E402
from aiohttp import web  # noqa: E402
from kollabor_voice import livekit_worker as lw  # noqa: E402
from kollabor_voice import server_speech  # noqa: E402
from kollabor_voice.far_speech import FarSpeech  # noqa: E402
from kollabor_voice.server_speech import ServerSpeech  # noqa: E402
from kollabor_voice.speech_adapter import AdapterError, AudioFrame, RoomBinding, SpeechAdapter  # noqa: E402
from test_issue_3685_speech_server import SOUND, Server, running, says, ways  # noqa: E402

BINDING = RoomBinding("owner", "room-1", 1)


@contextlib.asynccontextmanager
async def talking(way, root, name="room-1"):
    speech = ServerSpeech(way, root)
    assert (await speech.readiness("owner")).state == "ready"
    await speech.acquire(name)
    try:
        yield speech
    finally:
        await speech.release()


async def line(samples):
    for start in range(0, len(samples), 1600):
        yield AudioFrame(1, 16_000, samples[start : start + 1600])


async def heard(speech, samples=None):
    samples = np.full(16_000, 0.25, np.float32) if samples is None else samples
    return [event async for event in speech.transcribe(BINDING, line(samples))]


async def said(speech, cancel=None):
    return [it async for it in speech.synthesize(BINDING, "Hi there.", cancel or asyncio.Event())]


def drops(times):
    """The connection breaks for as many times. Then the server answers as always."""
    left = [times]

    async def dropped(request, handler):
        if left[0]:
            left[0] -= 1
            await request.read()
            request.transport.abort()
        return await handler(request)

    return web.middleware(dropped)


@pytest.mark.asyncio
@pytest.mark.parametrize("way", ["api", "websocket", "livekit"])
async def test_a_line_and_a_sentence_of_a_room(way, tmp_path):
    server = Server()
    server.words = "what is new"
    async with running(server) as at, talking(ways(at)[way], tmp_path) as speech:
        [event] = await heard(speech, np.array([0.5, -0.5, 2.0, -2.0] * 400, np.float32))
        assert (event.kind, event.text, event.final) == ("transcript", "what is new", True)
        assert event.stt_ms is not None
        assert np.frombuffer(server.last["sound"], "<i2")[:4].tolist() == [16383, -16383, 32767, -32767]
        frames = await said(speech)
        assert [frame.sequence for frame in frames] == list(range(1, len(frames) + 1))
        assert {frame.sample_rate_hz for frame in frames} == {24_000}


@pytest.mark.asyncio
async def test_a_sentence_comes_as_it_was_spoken(tmp_path):
    async with running(Server()) as at, talking(ways(at)["api"], tmp_path) as speech:
        [frame] = await said(speech)
    assert frame.samples.dtype == np.float32
    assert (frame.samples * 32768).astype("<i2").tobytes() == SOUND


@pytest.mark.asyncio
async def test_a_line_without_words_is_no_line(tmp_path):
    server = Server()
    server.words = " "
    async with running(server) as at, talking(ways(at)["api"], tmp_path) as speech:
        assert await heard(speech) == []


@pytest.mark.asyncio
async def test_another_rate_has_no_seams(tmp_path):
    """In many small pieces it sounds as in one."""
    tone = (8000 * np.sin(2 * math.pi * 440 * np.arange(22_050) / 22_050)).astype("<i2").tobytes()
    server = Server()

    async def spoken(pieces):
        server.pieces = pieces
        async with running(server) as at, talking(ways(at)["websocket"], tmp_path) as speech:
            frames = await said(speech)
        assert {frame.sample_rate_hz for frame in frames} == {24_000}
        return np.concatenate([frame.samples for frame in frames])

    whole = await spoken([tone])
    pieces = await spoken([tone[at : at + 500] for at in range(0, len(tone), 500)])
    assert abs(len(whole) - 24_000) < 500
    size = min(len(whole), len(pieces))
    assert abs(len(whole) - len(pieces)) < 500
    assert np.abs(whole[:size] - pieces[:size]).max() < 0.001


@pytest.mark.asyncio
async def test_what_the_server_says_is_wrong_is_said_to_the_person(tmp_path):
    server = Server()
    server.answer = says(503, {"error": "Out of graphics memory"})
    async with running(server) as at, talking(ways(at)["api"], tmp_path) as speech:
        for doing in (heard(speech), said(speech)):
            with pytest.raises(AdapterError) as caught:
                await doing
            assert str(caught.value) == "127.0.0.1 says: Out of graphics memory"
            assert (caught.value.code, caught.value.retryable) == ("voice_server", True)
    assert len(server.asked) == 2  # it answered, so it is not asked again


@pytest.mark.asyncio
async def test_a_connection_that_broke_is_tried_once_more(tmp_path):
    server = Server()
    async with running(server, drops(1)) as at, talking(ways(at)["api"], tmp_path) as speech:
        assert [event.text for event in await heard(speech)] == [server.words]
    async with running(server, drops(1)) as at, talking(ways(at)["api"], tmp_path) as speech:
        assert len(await said(speech)) == 1
    async with running(server, drops(2)) as at, talking(ways(at)["api"], tmp_path) as speech:
        with pytest.raises(AdapterError, match="does not answer"):
            await said(speech)


@pytest.mark.asyncio
async def test_a_sentence_that_broke_off_is_not_said_again(tmp_path):
    async def half(ws):
        await ws.send_bytes(SOUND)
        await ws.close()

    server = Server()
    server.answer = half
    async with running(server) as at, talking(ways(at)["websocket"], tmp_path) as speech:
        frames = []
        with pytest.raises(AdapterError, match="ended the connection"):
            async for frame in speech.synthesize(BINDING, "Hi there.", asyncio.Event()):
                frames.append(frame)
    assert (len(frames), len(server.asked)) == (1, 1)


@pytest.mark.asyncio
async def test_a_sentence_ends_when_nobody_listens_to_it(tmp_path):
    server = Server()
    async with running(server) as at:
        endless = dataclasses.replace(ways(at)["api"], address=f"http://{at}/endless")
        async with talking(endless, tmp_path) as speech:
            cancel, frames = asyncio.Event(), 0
            async for _ in speech.synthesize(BINDING, "Hi there.", cancel):
                frames += 1
                cancel.set()
            assert frames == 1
            await asyncio.wait_for(server.gone.wait(), 5)
            assert await said(speech, cancel) == []


@pytest.mark.asyncio
async def test_the_newest_talk_of_a_computer_has_voice(tmp_path, monkeypatch):
    monkeypatch.setattr(server_speech, "LOOK_S", 0.01)
    root = tmp_path / "voice"  # a computer that never had voice has no such folder
    server, lost = ways("127.0.0.1:9")["api"], []
    async with talking(server, root, "first") as first, talking(server, root, "second") as second:
        over = asyncio.Event()
        first.on_lost, second.on_lost = over.set, lambda: lost.append("second")
        await asyncio.wait_for(over.wait(), 5)
        (root / "server-talk").unlink()  # nobody took it
        await asyncio.sleep(0.05)
        assert not lost
        async with talking(server, root, "third"):
            await rigs.until(lambda: lost == ["second"])


def test_a_room_knows_who_hears_and_speaks(tmp_path, monkeypatch):
    monkeypatch.setenv("KOLLAB_VOICE_ROOT", str(tmp_path))
    agent = lw.AgentClient(rigs.CONFIG)
    fields = {"way": "api", "address": "https://voice.example.com/v1", "key": "k1"}
    server = lw.speech_for(dataclasses.replace(rigs.CONFIG, computer="voice.example.com", server=fields), agent)
    assert isinstance(server, ServerSpeech) and server.server.key == "k1"
    assert server.path == tmp_path / "server-talk"
    assert isinstance(lw.speech_for(dataclasses.replace(rigs.CONFIG, computer="studio"), agent), FarSpeech)
    assert isinstance(lw.speech_for(rigs.CONFIG, agent), SpeechAdapter)


def test_a_talk_goes_on_when_the_server_is_back(tmp_path):
    """A line that nobody heard and a sentence that nobody spoke are said to the person, and the next ones work."""

    async def scenario():
        server = Server()
        async with running(server) as at:
            rig = rigs.Rig(scripts=[["It is green."], ["Okay."]])
            rig.adapter = ServerSpeech(ways(at)["api"], tmp_path)

            async def say(text):
                server.words = text
                rig.vad.emit("start")
                rig.vad.emit("inference", 0.8)
                await asyncio.sleep(0.05)
                rig.vad.emit("end", 0.8)

            def problems():
                return [it["payload"]["message"] for it in rigs.events(rig.poster, "voice.error")]

            async with rig:
                server.answer = says(500, {"error": "No memory"})
                await say("is the build green")
                await rigs.until(lambda: len(problems()) == 1)
                assert not rig.engine.requests
                server.mute, server.answer = server.answer, None  # it hears again, and does not speak yet
                await say("is the build green")
                await rigs.until(lambda: len(problems()) == 2)
                server.mute = None
                await say("still there")
                await rigs.until(lambda: server.last.get("input") == "Okay.")
            return problems(), [it["display_text"] for it in rig.engine.requests]

    problems, turns = rigs.run(scenario())
    assert problems == ["127.0.0.1 says: No memory"] * 2
    assert turns == ["is the build green", "still there"]
