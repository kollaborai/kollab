"""Hearing and speaking on a server (#3685): the three ways to ask one, against a small one of this test."""

import asyncio
import base64
import contextlib
import dataclasses
import io
import json
import re
import socket
import struct
import wave
from pathlib import Path

import aiohttp
import pytest
from aiohttp import WSMsgType, web
from kollabor_voice import speech_server
from kollabor_voice.speech_server import (
    SENTENCE,
    ServerError,
    SpeechServer,
    hear,
    resampled,
    session,
    speak,
    tidy,
    try_out,
)

LINE = struct.pack("<h", 1000) * 16_000  # one second
SOUND = struct.pack("<4h", 1, -2, 300, -400) * 600  # a tenth of a second at 24,000


def wav(sound, rate=24_000, channels=1, width=2):
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(sound)
    return file.getvalue()


class Server:
    """It speaks SOUND, hears `words`, and keeps what it was asked."""

    def __init__(self):
        self.words, self.asked, self.sounds = SENTENCE, [], []
        self.answer = self.mute = None  # what it says in place of its usual answers, or only when it has to speak
        self.pieces, self.gone = [SOUND], asyncio.Event()
        self.refuses = {}  # what it says to a kind of sound that it does not have
        self.finals, self.after = None, [{"type": "session.finalized"}]

    @property
    def last(self):
        return self.asked[-1]

    async def transcriptions(self, request):
        form = await request.post()
        file = form["file"]
        with wave.open(io.BytesIO(file.file.read())) as heard:
            self.asked.append({
                "key": request.headers.get("Authorization"), "model": form.get("model"), "file": file.filename,
                "rate": heard.getframerate(), "sound": heard.readframes(heard.getnframes()),
            })
        return self.answer() if self.answer else web.json_response({"text": f" {self.words} ", "language": "en"})

    async def speech(self, request):
        self.asked.append({"key": request.headers.get("Authorization"), **await request.json()})
        if other := self.refuses.get(self.last["response_format"]) or self.answer or self.mute:
            return other()
        if self.last["response_format"] == "wav":
            return web.Response(body=wav(b"".join(self.pieces)), content_type="audio/wav")
        answer = web.StreamResponse(headers={"Content-Type": "audio/pcm"})
        await answer.prepare(request)
        for piece in self.pieces:
            await answer.write(piece)
        return answer

    async def endless(self, request):
        answer = web.StreamResponse(headers={"Content-Type": "audio/pcm"})
        await answer.prepare(request)
        try:
            while True:
                await answer.write(SOUND)
                await asyncio.sleep(0.01)
        finally:
            self.gone.set()

    async def hearing(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        asked, sound = {"key": request.headers.get("Authorization"), **await ws.receive_json()}, b""
        self.asked.append(asked)
        if self.answer:
            await self.answer(ws)
            return ws
        async for message in ws:
            if message.type is WSMsgType.BINARY:
                sound += message.data
            elif message.json() == {"type": "end"}:
                asked["sound"] = sound
                await ws.send_json({"type": "text", "text": self.words})
        return ws

    async def speaking(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.asked.append({"key": request.headers.get("Authorization"), **await ws.receive_json()})
        if self.answer:
            await self.answer(ws)
            return ws
        await ws.send_json({"type": "start", "sample_rate": 22_050})
        for piece in self.pieces:
            await ws.send_bytes(piece)
        await ws.send_json({"type": "end"})
        return ws

    async def stt(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        asked = {"key": request.headers.get("Authorization"), "query": dict(request.query), **await ws.receive_json()}
        asked["sound"] = b""
        self.asked.append(asked)
        await ws.send_json({"type": "session.created", "session_id": "s1"})
        async for message in ws:
            said = message.json()
            if said["type"] == "input_audio":
                asked["sound"] += base64.b64decode(said["audio"])
            elif said["type"] == "session.finalize":
                for text in [self.words] if self.finals is None else self.finals:
                    final = {"type": "final_transcript", "session_id": "s1", "transcript": text, "language": "en"}
                    await ws.send_json({**final, "start": 0.0, "duration": 1.0, "confidence": 1.0, "words": []})
                for message in self.after:
                    await ws.send_json(message)
        return ws

    async def tts(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        asked = {"key": request.headers.get("Authorization"), "query": dict(request.query), **await ws.receive_json()}
        self.asked.append(asked)
        await ws.send_json({"type": "session.created", "session_id": "s1"})
        async for message in ws:
            said = message.json()
            if said["type"] == "input_transcript":
                asked["line"] = said
            elif said["type"] == "session.flush":
                for piece in self.pieces:
                    audio = base64.b64encode(piece).decode()
                    await ws.send_json({"type": "output_audio", "session_id": "s1", "audio": audio})
                await ws.send_json({"type": "done", "session_id": "s1"})
        return ws


@contextlib.asynccontextmanager
async def running(server, *middlewares):
    app = web.Application(client_max_size=64 * 1024**2, middlewares=middlewares)
    app.router.add_post("/v1/audio/transcriptions", server.transcriptions)
    app.router.add_post("/v1/audio/speech", server.speech)
    app.router.add_post("/endless/audio/speech", server.endless)
    for path in ("hearing", "speaking", "stt", "tts"):
        app.router.add_get(f"/{path}", getattr(server, path))
    runner = web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    try:
        yield f"127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    finally:
        await runner.cleanup()


def ways(at):
    models = {"hearing_model": "ear", "speaking_model": "mouth", "voice": "anna", "key": "k1"}
    return {
        "api": SpeechServer("api", f"http://{at}/v1", **models),
        "websocket": SpeechServer("websocket", f"ws://{at}/hearing", f"ws://{at}/speaking", voice="anna", key="k1"),
        "livekit": SpeechServer("livekit", f"ws://{at}", secret="s1", **models),
    }


def of_the_guide():
    """The example of docs/guides/voice-server.md, with models that need no graphics card."""
    guide = (Path(__file__).parents[3] / "docs/guides/voice-server.md").read_text()
    [code] = re.findall(r"```python\n(.*?)```", guide, re.DOTALL)
    example = {"__name__": "voice_server"}
    exec(code, example)

    async def write_down(sound):
        example["heard"] = sound
        return SENTENCE

    async def read_aloud(text, voice):
        example["asked"] = text, voice
        yield SOUND

    example |= {"write_down": write_down, "read_aloud": read_aloud}
    return example


async def spoken(http, server, text="Hi there."):
    return [it async for it in speak(http, server, text)]


async def wrong(doing):
    with pytest.raises(ServerError) as caught:
        await doing
    return caught.value


def closed_port():
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return free.getsockname()[1]


# --- the three ways ---


@pytest.mark.asyncio
async def test_api_hears_a_wav_file_and_speaks_in_pieces():
    server = Server()
    server.pieces = [SOUND[:701], SOUND[701:1500], SOUND[1500:]]  # a sample can be cut in two on the way
    async with running(server) as at, session() as http:
        api = ways(at)["api"]
        assert await hear(http, api, LINE) == (SENTENCE, "en")
        assert server.last == {"key": "Bearer k1", "model": "ear", "file": "line.wav", "rate": 16_000, "sound": LINE}
        sounds = await spoken(http, api)
    assert server.last == {
        "key": "Bearer k1", "model": "mouth", "voice": "anna", "input": "Hi there.", "response_format": "pcm",
    }
    assert {rate for rate, _ in sounds} == {24_000}
    assert all(len(sound) % 2 == 0 for _, sound in sounds)
    assert b"".join(sound for _, sound in sounds) == SOUND


@pytest.mark.asyncio
async def test_a_server_that_needs_neither_key_nor_model_nor_voice_is_asked_without_them():
    server = Server()
    async with running(server) as at, session() as http:
        api = SpeechServer("api", f"http://{at}/v1")
        await hear(http, api, LINE)
        assert (server.last["key"], server.last["model"]) == (None, None)
        await spoken(http, api)
        assert server.last == {"key": None, "input": "Hi there.", "response_format": "pcm"}


@pytest.mark.parametrize(("kind", "rate"), [("audio/wav", 22_050), ("application/octet-stream", 48_000)])
@pytest.mark.asyncio
async def test_a_wav_file_says_its_own_rate(kind, rate):
    server = Server()
    server.answer = lambda: web.Response(body=wav(SOUND, rate), content_type=kind)
    async with running(server) as at, session() as http:
        sounds = await spoken(http, ways(at)["api"])
    assert {it for it, _ in sounds} == {rate}
    assert b"".join(sound for _, sound in sounds) == SOUND


@pytest.mark.parametrize("size", [0, 0x7FFFFFFF, 0xFFFFFFFF])
@pytest.mark.asyncio
async def test_a_wav_file_that_is_still_being_made_does_not_know_its_length(size):
    file = wav(SOUND)
    server = Server()
    server.answer = lambda: web.Response(body=file[:40] + struct.pack("<I", size) + file[44:], content_type="audio/wav")
    async with running(server) as at, session() as http:
        assert b"".join(sound for _, sound in await spoken(http, ways(at)["api"])) == SOUND


@pytest.mark.asyncio
async def test_what_comes_before_and_after_the_sound_of_a_wav_file_is_not_played():
    file, note = wav(SOUND), b"LIST" + struct.pack("<I", 5) + b"notes\0"
    server = Server()
    server.answer = lambda: web.Response(body=file[:36] + note + file[36:] + note, content_type="audio/x-wav")
    async with running(server) as at, session() as http:
        assert b"".join(sound for _, sound in await spoken(http, ways(at)["api"])) == SOUND


@pytest.mark.asyncio
async def test_plain_samples_can_come_with_their_rate():
    server = Server()
    server.answer = lambda: web.Response(body=SOUND, headers={"Content-Type": "audio/L16; rate=22050; channels=1"})
    async with running(server) as at, session() as http:
        assert await spoken(http, ways(at)["api"]) == [(22_050, SOUND)]


@pytest.mark.asyncio
async def test_websocket_hears_and_speaks():
    server = Server()
    async with running(server) as at, session() as http:
        way = ways(at)["websocket"]
        assert await hear(http, way, LINE * 3) == (SENTENCE, None)
        assert server.last == {
            "key": "Bearer k1", "type": "start", "sample_rate": 16_000, "encoding": "pcm_s16le", "sound": LINE * 3,
        }
        assert await spoken(http, way) == [(22_050, SOUND)]
        assert server.last == {"key": "Bearer k1", "type": "speak", "text": "Hi there.", "voice": "anna"}


@pytest.mark.asyncio
async def test_livekit_hears_and_speaks():
    server = Server()
    async with running(server) as at, session() as http:
        way = ways(at)["livekit"]
        assert await hear(http, way, LINE) == (SENTENCE, "en")
        heard = server.last
        assert (heard["query"], heard["model"], heard["sound"]) == ({"model": "ear"}, "ear", LINE)
        assert heard["settings"] == {"sample_rate": "16000", "encoding": "pcm_s16le", "extra": {}}
        assert await spoken(http, way) == [(24_000, SOUND)]
        asked = server.last
        assert (asked["query"], asked["model"], asked["voice"]) == ({"model": "mouth"}, "mouth", "anna")
        assert asked["sample_rate"] == "24000"
        assert asked["line"]["transcript"] == "Hi there. "


@pytest.mark.asyncio
async def test_livekit_takes_all_words_of_a_line(monkeypatch):
    monkeypatch.setattr(speech_server, "THROUGH_S", (0.1, 0.1))
    monkeypatch.setattr(speech_server, "NOT_THROUGH_S", (0.3, 0.3))
    server = Server()
    server.finals = ["The quick brown fox", "jumps."]
    async with running(server) as at, session() as http:
        way = ways(at)["livekit"]
        assert await hear(http, way, LINE) == ("The quick brown fox jumps.", "en")
        server.after = []  # it may leave out that it is through with the sound
        assert await hear(http, way, LINE) == ("The quick brown fox jumps.", "en")
        server.finals = []
        assert await hear(http, way, LINE) == ("", None)


@pytest.mark.asyncio
async def test_livekit_picks_a_model_when_none_is_named_and_gets_the_rate_that_a_model_needs():
    server = Server()
    async with running(server) as at, session() as http:
        way = SpeechServer("livekit", f"ws://{at}", key="k", secret="s")
        await hear(http, way, LINE)
        assert server.last["query"] == {"model": "auto"} and "model" not in server.last
        await hear(http, dataclasses.replace(way, hearing_model="openai/gpt-live"), LINE)
        assert server.last["settings"]["sample_rate"] == "24000"
        assert len(server.last["sound"]) == len(LINE) * 3 // 2


@pytest.mark.asyncio
async def test_livekit_cloud_hears_and_speaks_at_its_own_address():
    server = tidy(SpeechServer("livekit", "wss://my-app.livekit.cloud", key="k", secret="s"))
    address, _ = speech_server._livekit(server, "/stt", "deepgram/nova-3")
    assert address == "wss://agent-gateway.livekit.cloud/v1/stt?model=deepgram%2Fnova-3"


@pytest.mark.asyncio
async def test_livekits_own_client_understands_the_server_of_this_test():
    """So the test above is about LiveKit's messages and not about what we think they are."""
    pytest.importorskip("livekit.agents")
    from livekit import api, rtc
    from livekit.agents import inference, stt

    server, sent = Server(), {"base_url": None, "api_key": "k1", "api_secret": "s" * 32}
    async with running(server) as at, aiohttp.ClientSession() as http:
        sent["base_url"] = f"http://{at}"
        ear = inference.STT("deepgram/nova-3", http_session=http, **sent).stream()
        ear.push_frame(rtc.AudioFrame(LINE, 16_000, 1, len(LINE) // 2))
        ear.end_input()
        async for event in ear:
            if event.type is stt.SpeechEventType.FINAL_TRANSCRIPT:
                assert event.alternatives[0].text == SENTENCE
                break
        await ear.aclose()
        theirs = server.last
        mouth = inference.TTS("cartesia/sonic", voice="anna", http_session=http, **sent)
        frame = await mouth.synthesize("Hi there.").collect()
        await mouth.aclose()
        assert bytes(frame.data).startswith(SOUND)  # it fills the last frame up with silence
        their_line = server.last

        ours = SpeechServer("livekit", f"ws://{at}", "", "deepgram/nova-3", "cartesia/sonic", "anna", "k1", "s" * 32)
        async with session() as own:
            await hear(own, ours, LINE)
            for name in ("type", "query", "model", "sound"):
                assert server.last[name] == theirs[name]
            for name in ("sample_rate", "encoding"):
                assert server.last["settings"][name] == theirs["settings"][name]
            await spoken(own, ours)
            for name in ("type", "query", "model", "voice", "sample_rate", "encoding", "extra"):
                assert server.last[name] == their_line[name]
            assert server.last["line"] == their_line["line"]
            claims = api.TokenVerifier("k1", "s" * 32).verify(server.last["key"].removeprefix("Bearer "))
            assert (claims.identity, claims.inference.perform) == ("agent", True)


# --- what goes wrong, in plain words ---


def says(status, body, kind="application/json"):
    text = body if isinstance(body, str) else json.dumps(body)
    return lambda: web.Response(status=status, text=text, content_type=kind)


UNPLAYABLE = "127.0.0.1 sends sound that Kollab cannot play. It needs WAV or PCM, 16-bit mono."


@pytest.mark.parametrize(("answer", "line"), [
    (says(401, {"error": {"message": "Incorrect API key provided: k1"}}), "127.0.0.1 does not accept this API key."),
    (says(403, ""), "127.0.0.1 does not accept this API key."),
    (says(403, {"error": "Your plan has no voices"}), "127.0.0.1 says: Your plan has no voices"),
    (says(404, {"detail": "Not Found"}), "127.0.0.1 has nothing at /v1/audio/speech. Check the address."),
    (says(405, "<h1>no</h1>", "text/html"), "127.0.0.1 has nothing at /v1/audio/speech. Check the address."),
    (says(404, {"error": {"message": "The model `mouth` does not exist"}}),
     "127.0.0.1 says: The model `mouth` does not exist"),
    (says(422, {"detail": [{"loc": ["body", "voice"], "msg": "Field required"}]}), "127.0.0.1 says: Field required"),
    (says(429, {"message": "Slow\n down k1 "}), "127.0.0.1 says: Slow down …"),
    (says(500, "Internal Server Error", "text/plain"), "127.0.0.1 answers with error 500."),
    (says(400, {"error": "x" * 999}), "127.0.0.1 says: " + "x" * 200),
    (says(200, "<h1>Hello</h1>", "text/html"), UNPLAYABLE),
    (says(200, "ID3", "audio/mpeg"), UNPLAYABLE),
    (lambda: web.Response(body=wav(SOUND, channels=2), content_type="audio/wav"), UNPLAYABLE),
    (lambda: web.Response(body=wav(SOUND, width=1), content_type="audio/wav"), UNPLAYABLE),
    (lambda: web.Response(body=b"", content_type="audio/pcm"), "127.0.0.1 sends no sound."),
    (lambda: web.Response(status=307, headers={"Location": "https://elsewhere.example/v1"}),
     "127.0.0.1 sends Kollab to another address. Type the one that it has now."),
])
@pytest.mark.asyncio
async def test_what_is_wrong_with_the_api_way(answer, line):
    server = Server()
    server.answer = answer
    async with running(server) as at, session() as http:
        assert str(await wrong(spoken(http, ways(at)["api"]))) == line


@pytest.mark.parametrize("status", [400, 415, 422])
@pytest.mark.asyncio
async def test_a_server_that_has_only_wav(status):
    """Several companies are like that. It is asked for the other kind only once."""
    server = Server()
    server.refuses["pcm"] = says(status, {"error": {"message": "response_format must be one of [wav]"}})
    async with running(server) as at, session() as http:
        for _ in range(2):
            assert await spoken(http, ways(at)["api"]) == [(24_000, SOUND)]
    assert [asked["response_format"] for asked in server.asked] == ["pcm", "wav", "wav"]


@pytest.mark.asyncio
async def test_a_server_that_refuses_both_says_why_it_refused_the_first():
    server = Server()
    server.refuses["pcm"] = says(400, {"error": "No voice anna"})
    server.refuses["wav"] = says(400, {"error": "No format wav"})
    async with running(server) as at, session() as http:
        for _ in range(2):
            assert str(await wrong(spoken(http, ways(at)["api"]))) == "127.0.0.1 says: No voice anna"
        server.refuses["pcm"] = says(401, "")
        server.asked.clear()
        assert "does not accept this API key" in str(await wrong(spoken(http, ways(at)["api"])))
    assert len(server.asked) == 1


@pytest.mark.asyncio
async def test_an_answer_without_words():
    server = Server()
    server.answer = says(200, {"result": 1})
    async with running(server) as at, session() as http:
        exc = await wrong(hear(http, ways(at)["api"], LINE))
        assert str(exc) == "127.0.0.1 does not answer with the words that it heard."
        server.answer = lambda: web.Response(body=b"[" * 2**21, content_type="application/json")
        assert str(await wrong(hear(http, ways(at)["api"], LINE))) == str(exc)


@pytest.mark.asyncio
async def test_a_websocket_says_what_is_wrong_and_closes():
    async def refuse(ws):
        await ws.send_json({"type": "error", "message": "No such voice"})
        await ws.close()

    server = Server()
    server.answer = refuse
    async with running(server) as at, session() as http:
        way = ways(at)["websocket"]
        assert str(await wrong(hear(http, way, LINE * 20))) == "127.0.0.1 says: No such voice"
        assert str(await wrong(spoken(http, way))) == "127.0.0.1 says: No such voice"
        server.answer = lambda ws: ws.close()
        exc = await wrong(spoken(http, way))
        assert str(exc) == "127.0.0.1 ended the connection." and exc.lost
        nowhere = SpeechServer("websocket", f"ws://{at}/nothing", f"ws://{at}/nothing")
        assert str(await wrong(spoken(http, nowhere))) == "127.0.0.1 has nothing at /nothing. Check the address."


@pytest.mark.parametrize("way", ["api", "websocket", "livekit"])
@pytest.mark.asyncio
async def test_nobody_is_there(way):
    async with session() as http:
        server = ways(f"127.0.0.1:{closed_port()}")[way]
        for doing in (hear(http, server, LINE), spoken(http, server)):
            exc = await wrong(doing)
            assert str(exc) == "127.0.0.1 does not answer. That is this computer itself." and exc.lost


@pytest.mark.parametrize(("host", "mine"), [
    ("localhost", True), ("voice.localhost", True), ("::1", True), ("127.0.0.5", True),
    ("10.0.0.5", False), ("studio", False), ("localhost.example.com", False),
])
def test_an_address_that_is_another_computer_on_each_of_them(host, mine):
    assert bool(speech_server._mine(host)) is mine


@pytest.mark.asyncio
async def test_a_test_as_a_whole_ends_too(monkeypatch):
    """A phone that waits for it gives up after a minute."""
    monkeypatch.setattr(speech_server, "TEST_S", 0.2)
    server = Server()
    async with running(server) as at:
        exc = await wrong(try_out(SpeechServer("api", f"http://{at}/endless")))
    assert str(exc) == "127.0.0.1 takes too long to answer."


@pytest.mark.asyncio
async def test_a_server_that_never_answers(monkeypatch):
    monkeypatch.setattr(speech_server, "PATIENCE_S", 0.1)

    async def silent(ws):
        await asyncio.sleep(5)

    server = Server()
    server.answer = silent
    async with running(server) as at, session() as http:
        way = ways(at)["websocket"]
        for doing in (hear(http, way, LINE), spoken(http, way)):
            exc = await wrong(doing)
            assert str(exc) == "127.0.0.1 takes too long to answer." and exc.retryable and not exc.lost


@pytest.mark.asyncio
async def test_a_sentence_that_never_ends_is_cut(monkeypatch):
    monkeypatch.setattr(speech_server, "MOST_S", 0.5)
    server = Server()
    async with running(server) as at, session() as http:
        sounds = await spoken(http, SpeechServer("api", f"http://{at}/endless"))
        await asyncio.wait_for(server.gone.wait(), 5)
    assert 0.5 <= sum(len(sound) for _, sound in sounds) / 48_000 < 2


@pytest.mark.asyncio
async def test_a_sentence_that_nobody_listens_to_any_more_closes_its_connection():
    server = Server()
    async with running(server) as at, session() as http:
        async with contextlib.aclosing(speak(http, SpeechServer("api", f"http://{at}/endless"), "Hi.")) as sounds:
            await anext(sounds)
        await asyncio.wait_for(server.gone.wait(), 5)


def test_the_key_is_in_no_text_about_a_server():
    assert "k1" not in repr(SpeechServer("livekit", "wss://a.example", key="k1", secret="k1"))


# --- addresses ---


@pytest.mark.parametrize(("way", "typed", "whole"), [
    ("api", "https://voice.example.com/v1/", "https://voice.example.com/v1"),
    ("api", "voice.example.com/v1", "https://voice.example.com/v1"),
    ("api", "192.168.1.20:8000/v1", "http://192.168.1.20:8000/v1"),
    ("api", "http://localhost:8000/v1", "http://localhost:8000/v1"),
    ("api", "http://100.101.1.2/v1", "http://100.101.1.2/v1"),
    ("api", "http://gpu-box.local:8000", "http://gpu-box.local:8000"),
    ("api", "http://[::1]:8000/v1", "http://[::1]:8000/v1"),
    ("api", "wss://voice.example.com", "https://voice.example.com"),
    ("livekit", "https://voice.example.com", "wss://voice.example.com"),
    ("livekit", "ws://10.0.0.5:7880", "ws://10.0.0.5:7880"),
])
def test_addresses_that_are_fine(way, typed, whole):
    assert tidy(SpeechServer(way, typed)).address == whole


def test_a_websocket_has_two_addresses_and_may_have_a_query():
    server = tidy(SpeechServer("websocket", "voice.example.com/hear?language=en", "voice.example.com/speak"))
    assert server.address == "wss://voice.example.com/hear?language=en"
    assert server.speak_address == "wss://voice.example.com/speak"
    assert tidy(SpeechServer("api", "voice.example.com", "left over")).speak_address == ""


PLAIN = "is outside of your network, so its address begins with"


@pytest.mark.parametrize(("server", "line"), [
    (SpeechServer("api", ""), "Type the address of the server."),
    (SpeechServer("websocket", "wss://a.example"), "Type the address of the server."),
    (SpeechServer("api", "ftp://a.example"), "An address begins with https:// and the name of the server."),
    (SpeechServer("livekit", "wss://"), "An address begins with wss:// and the name of the server."),
    (SpeechServer("api", "https://a.example:port"), "An address begins with https:// and the name of the server."),
    (SpeechServer("api", "https://me:word@a.example"), "Take the name and the password out of the address."),
    (SpeechServer("api", "http://voice.example.com"), f"voice.example.com {PLAIN} https://."),
    (SpeechServer("livekit", "ws://8.8.8.8"), f"8.8.8.8 {PLAIN} wss://."),
    (SpeechServer("api", "http://169.254.169.254"), f"169.254.169.254 {PLAIN} https://."),
])
def test_addresses_that_are_not(server, line):
    with pytest.raises(ServerError) as caught:
        tidy(server)
    assert str(caught.value).startswith(line)


# --- the test of a server ---


@pytest.mark.parametrize("way", ["api", "websocket", "livekit"])
@pytest.mark.asyncio
async def test_a_server_that_hears_what_it_said_passes(way):
    server = Server()
    server.words = "the quick brown fox jumped over the lazy dogs"  # nobody hears perfectly
    async with running(server) as at:
        await try_out(ways(at)[way])
    assert [asked.get("sound") is None for asked in server.asked] == [True, False]
    assert abs(len(server.last["sound"]) / 32_000 - 0.1) < 0.02  # what it said, at the rate for hearing


@pytest.mark.parametrize(("words", "line"), [
    ("Thank you for watching!", "It speaks, but it heard “Thank you for watching!”."),
    ("", "It speaks, but it heard nothing."),
])
@pytest.mark.asyncio
async def test_a_server_that_hears_something_else_does_not(words, line):
    server = Server()
    server.words = words
    async with running(server) as at:
        assert str(await wrong(try_out(ways(at)["api"]))) == line


def test_another_rate_keeps_the_length_and_the_shape():
    assert resampled(LINE, 16_000, 16_000) is LINE
    ramp = struct.pack("<5h", 0, 300, 600, 900, 1200)
    assert struct.unpack("<3h", resampled(ramp, 24_000, 16_000)) == (0, 450, 900)
    assert len(resampled(LINE, 16_000, 24_000)) == len(LINE) * 3 // 2


@pytest.mark.asyncio
async def test_the_example_of_the_guide_is_a_server_that_works():
    example = of_the_guide()
    runner = web.AppRunner(example["app"], shutdown_timeout=0.1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    at = f"ws://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    server = SpeechServer("websocket", f"{at}/hear", f"{at}/speak", voice="anna", key=example["KEY"])
    try:
        await try_out(server)
        assert "does not accept this API key" in str(await wrong(try_out(dataclasses.replace(server, key="k2"))))
    finally:
        await runner.cleanup()
    assert example["asked"] == (SENTENCE, "anna") and len(example["heard"]) == len(SOUND) * 2 // 3
