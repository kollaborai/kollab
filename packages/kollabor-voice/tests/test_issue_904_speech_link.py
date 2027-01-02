"""A talk whose ears and mouth are on another computer (#904): both ends of the link, with stand-ins for the models."""

import asyncio
import contextlib
import json
import math
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")  # the voice runtime has it; the host venv may not
pytest.importorskip("av")

from kollabor_voice.control import VOICE_STARTING, VoiceError, link_socket_path  # noqa: E402
from kollabor_voice.far_speech import FarSpeech  # noqa: E402
from kollabor_voice.opus import Packer, Unpacker, pack, unpack  # noqa: E402
from kollabor_voice.service import VoiceService  # noqa: E402
from kollabor_voice.speech_adapter import AdapterError, AudioFrame, RoomBinding, SpeechAdapter  # noqa: E402
from kollabor_voice.speech_link import SpeechLink  # noqa: E402

BINDING = RoomBinding("owner", "room-1", 1)


def tone(seconds, rate, hertz=220):
    return (0.3 * np.sin(2 * math.pi * hertz * np.arange(int(seconds * rate)) / rate)).astype(np.float32)


class Segmenter:
    """One segment for all of it."""

    def __init__(self):
        self.parts, self.active = [], False

    def feed(self, audio, started):
        self.parts.append(audio)
        return []

    def flush(self):
        return SimpleNamespace(audio=np.concatenate(self.parts), started_at=0.0, ended_at=1.0, final=True)


class Ears:
    def __init__(self):
        self.heard, self.wait = [], None

    def status(self):
        return {"state": "ready", "engine": "parakeet"}

    def transcribe(self, audio, names=()):
        self.heard.append(audio)
        return "what is new", "en"


class Mouth:
    def __init__(self):
        self.said, self.pieces, self.closed = [], 3, 0

    def status(self):
        return {"state": "ready", "engine": "vibevoice"}

    def stream(self, text):
        self.said.append(text)
        try:
            for _ in range(self.pieces):
                yield tone(0.2, 24000), 24000
        finally:
            self.closed += 1


class Client:
    """VoiceClient's calls without its socket."""

    def __init__(self, service):
        self.service, self.root = service, service.root

    async def call(self, op, **params):
        try:
            return await self.service.dispatch({"op": op, **params})
        except Exception as exc:
            raise VoiceError(getattr(exc, "code", "service_error"), str(exc)) from exc


class Computer:
    """The other computer: its voice service with the link, and a way to cut that link."""

    def __init__(self):
        self.root = Path(tempfile.mkdtemp(dir="/tmp", prefix="kv"))
        self.service = VoiceService(self.root)
        self.service.stt, self.service.speech = Ears(), Mouth()
        self.service.segmenter_factory = Segmenter
        self.service.setup = {"state": "ready"}
        self.service.transcript = SimpleNamespace(probe=lambda: None, seq=0, path="t.jsonl")
        self.link = SpeechLink(self.root, lambda: SpeechAdapter(Client(self.service)))
        self.asked = 0

    async def __aenter__(self):
        await self.service.audio_ipc.start()
        await self.link.start()
        return self

    async def __aexit__(self, *_):
        await self.link.close()
        await self.service.audio_ipc.close()
        shutil.rmtree(self.root, ignore_errors=True)

    async def way(self):
        self.asked += 1
        return str(link_socket_path(self.root))

    async def cut(self):
        for ws in list(self.link.talks):
            ws._req.transport.abort()


@contextlib.asynccontextmanager
async def talking(computer, way=None):
    speech = FarSpeech(way or computer.way, "studio")
    try:
        async with asyncio.timeout(5):
            while (await speech.readiness()).state != "ready":
                await asyncio.sleep(0.01)
        await speech.acquire("room-1")
        yield speech
    finally:
        await speech.release()


async def line(samples):
    yield AudioFrame(1, 16000, samples)


async def hear(speech, samples):
    return [event async for event in speech.transcribe(BINDING, line(samples))]


async def speak(speech, text, cancel=None):
    return [frame async for frame in speech.synthesize(BINDING, text, cancel or asyncio.Event())]


def run(work):
    return asyncio.run(asyncio.wait_for(work, 20))


# --- sound ---


@pytest.mark.parametrize("rate", [16000, 24000])
def test_sound_is_small_on_the_way_and_the_same_after_it(rate):
    before = tone(2, rate)
    packed = pack(before, rate, 24000)
    after = unpack(packed, rate)
    assert len(packed) < 2 * 24000 / 8 * 1.3  # 2 s of float32 are 128 KB or more
    assert abs(len(after) - len(before)) < 0.05 * rate
    peak = np.fft.rfftfreq(rate, 1 / rate)[np.abs(np.fft.rfft(after[rate // 2 : rate // 2 + rate])).argmax()]
    assert abs(peak - 220) < 3 and 0.2 < np.abs(after).max() < 0.4


def test_sound_can_be_packed_and_unpacked_piece_by_piece():
    packer, unpacker, whole = Packer(24000, 40000), Unpacker(24000), tone(1, 24000)
    after = [unpacker.push(packer.push(whole[at : at + 777])) for at in range(0, len(whole), 777)]
    after += [unpacker.push(packer.end()), unpacker.end()]
    assert sum(len(part) > 0 for part in after) > 5
    assert abs(sum(map(len, after)) - 24000) < 1200


@pytest.mark.parametrize("junk", [b"\x00", b"\x00\x00", b"\x00\x09short", b"\xff" * 40])
def test_junk_is_refused(junk):
    with pytest.raises(ValueError):
        unpack(junk, 16000)


# --- a talk ---


def test_a_line_is_written_down_there():
    async def scenario():
        async with Computer() as there, talking(there) as speech:
            assert there.service.owner["client_id"] == "livekit:room-1"
            events = await hear(speech, tone(1.5, 16000))
            assert [(e.kind, e.text, e.language) for e in events] == [("transcript", "what is new", "en")]
            assert abs(len(there.service.stt.heard[0]) - 24000) < 1600
        assert there.service.owner is None  # the lease goes back with the talk

    run(scenario())


def test_a_sentence_is_spoken_there_and_heard_here():
    async def scenario():
        async with Computer() as there, talking(there) as speech:
            frames = await speak(speech, "Hello there.")
            assert there.service.speech.said == ["Hello there."]
            assert {frame.sample_rate_hz for frame in frames} == {24000}
            assert [frame.sequence for frame in frames] == list(range(1, len(frames) + 1)) and len(frames) > 2
            assert abs(sum(len(frame.samples) for frame in frames) - 0.6 * 24000) < 1500
            assert speech.stats.total_ms is not None

    run(scenario())


def test_a_line_that_is_not_the_persons_is_left_out():
    async def scenario():
        async with Computer() as there, talking(there) as speech:

            async def other(*_):
                return {"speaker": "other_speaker"}

            there.service.judge_speaker, there.service.left_out_lines = other, 7
            events = await hear(speech, tone(1, 16000))
            assert [(e.kind, e.text, e.keep) for e in events] == [("speaker_rejected", "what is new", 7)]

    run(scenario())


def test_hearing_goes_on_while_a_sentence_is_spoken():
    async def scenario():
        async with Computer() as there, talking(there) as speech:
            there.service.speech.pieces = 20
            spoken, heard = await asyncio.gather(speak(speech, "A long one."), hear(speech, tone(1, 16000)))
            assert heard[0].text == "what is new" and len(spoken) > 10

    run(scenario())


def test_a_sentence_that_nobody_listens_to_any_more_ends_there_too():
    async def scenario():
        async with Computer() as there, talking(there) as speech:
            there.service.speech.pieces, cancel, frames = 100000, asyncio.Event(), 0
            async for _ in speech.synthesize(BINDING, "It never ends.", cancel):
                frames += 1
                if frames == 3:
                    cancel.set()
            async with asyncio.timeout(5):
                while not there.service.speech.closed:
                    await asyncio.sleep(0.01)
            assert (await hear(speech, tone(1, 16000)))[0].text == "what is new"

    run(scenario())


def test_a_model_that_fails_says_why():
    async def scenario():
        async with Computer() as there, talking(there) as speech:
            there.service.stt.status = lambda: {"state": "error", "engine": "parakeet", "detail": "Parakeet v3 stopped"}
            with pytest.raises(AdapterError, match="Parakeet v3 stopped") as caught:
                await hear(speech, tone(1, 16000))
            assert caught.value.code == "models_not_ready"

    run(scenario())


# --- the link breaks ---


def test_a_line_that_was_on_its_way_is_sent_again_and_heard_once():
    async def scenario():
        async with Computer() as there, talking(there) as speech:
            whole, cut = there.service.stt.transcribe, []

            def transcribe(audio, names=()):
                if not cut:
                    cut.append(asyncio.run_coroutine_threadsafe(there.cut(), loop).result())
                return whole(audio, names)

            loop, there.service.stt.transcribe = asyncio.get_running_loop(), transcribe
            events = await hear(speech, tone(1, 16000))
            assert [event.text for event in events] == ["what is new"]
            assert there.asked == 2 and there.service.owner["client_id"] == "livekit:room-1"

    run(scenario())


def test_a_sentence_ends_where_the_link_broke_and_the_next_one_is_whole():
    async def scenario():
        async with Computer() as there, talking(there) as speech:
            there.service.speech.pieces, frames = 100000, 0
            async for _ in speech.synthesize(BINDING, "It never ends.", asyncio.Event()):
                frames += 1
                if frames == 3:
                    await there.cut()
            there.service.speech.pieces = 3
            assert len(await speak(speech, "The next one.")) > 2
            assert there.service.speech.said == ["It never ends.", "The next one."]

    run(scenario())


def test_the_person_reads_about_a_break_only_when_it_lasts(monkeypatch):
    monkeypatch.setattr("kollabor_voice.far_speech.AWAY_S", 0.05)
    monkeypatch.setattr("kollabor_voice.far_speech.AGAIN_S", 0.05)

    async def scenario():
        async with Computer() as there:
            on, shown = asyncio.Event(), []
            on.set()

            async def way():
                if not on.is_set():
                    raise AdapterError("computer_away", "studio does not answer.", True)
                return await there.way()

            async with talking(there, way) as speech:
                speech.on_away = shown.append
                on.clear()
                await there.cut()
                async with asyncio.timeout(5):
                    while not shown:
                        await asyncio.sleep(0.01)
                assert shown == ["Looking for studio"]
                on.set()
                assert (await hear(speech, tone(1, 16000)))[0].text == "what is new"
                assert shown == ["Looking for studio", None]

    run(scenario())


def test_a_computer_that_does_not_come_back_ends_the_talk(monkeypatch):
    monkeypatch.setattr("kollabor_voice.far_speech.GONE_S", 0.1)
    monkeypatch.setattr("kollabor_voice.far_speech.AGAIN_S", 0.05)

    async def scenario():
        async with Computer() as there:
            on, over = asyncio.Event(), []
            on.set()

            async def way():
                if not on.is_set():
                    raise AdapterError("computer_away", "studio does not answer.", True)
                return await there.way()

            async with talking(there, way) as speech:
                speech.on_lost = lambda *why: over.append(why)
                on.clear()
                await there.cut()
                with pytest.raises(AdapterError, match="studio does not answer any more"):
                    await hear(speech, tone(1, 16000))
                assert over == [("computer_gone", "studio does not answer any more.")]
                assert (await speech.readiness()).state == "error"

    run(scenario())


def test_a_refusal_ends_the_talk_at_once():
    async def scenario():
        async def way():
            raise AdapterError("not_allowed", "studio does not allow this.")

        speech = FarSpeech(way, "studio")
        await speech.readiness()
        async with asyncio.timeout(5):
            while (ready := await speech.readiness()).state != "error":
                await asyncio.sleep(0.01)
        assert ready.detail == "studio does not allow this." and not ready.retryable

    run(scenario())


def test_a_talk_does_not_start_with_a_long_wait_for_a_computer_that_is_off(monkeypatch):
    monkeypatch.setattr("kollabor_voice.far_speech.AGAIN_S", 0.05)

    async def scenario():
        tries = []

        async def way():
            tries.append(1)
            raise AdapterError("computer_away", "studio is off. Voice runs there.", True)

        speech = FarSpeech(way, "studio")
        async with asyncio.timeout(5):  # much less than a break in a talk may last
            while (ready := await speech.readiness()).state != "error":
                await asyncio.sleep(0.01)
        assert ready.detail == "studio is off. Voice runs there." and len(tries) == 2

    run(scenario())


def test_a_computer_whose_voice_only_starts_is_waited_for(monkeypatch):
    monkeypatch.setattr("kollabor_voice.far_speech.GONE_S", 0.1)
    monkeypatch.setattr("kollabor_voice.far_speech.AGAIN_S", 0.05)

    async def scenario():
        async with Computer() as there:
            tries = []

            async def way():
                tries.append(1)
                if len(tries) < 8:
                    raise AdapterError(VOICE_STARTING, "Voice starts on studio.", True)
                return await there.way()

            async with talking(there, way) as speech:
                assert (await hear(speech, tone(1, 16000)))[0].text == "what is new"

    run(scenario())


def test_a_computer_that_says_nothing_at_all_is_given_up_too(monkeypatch):
    monkeypatch.setattr("kollabor_voice.far_speech.AWAY_S", 0.05)
    monkeypatch.setattr("kollabor_voice.far_speech.GONE_S", 0.3)
    monkeypatch.setattr("kollabor_voice.far_speech.AGAIN_S", 0.05)

    async def scenario():
        async with Computer() as there:
            on, shown, over = asyncio.Event(), [], []
            on.set()

            async def way():
                return await there.way() if on.is_set() else await asyncio.sleep(60)

            async with talking(there, way) as speech:
                speech.on_away, speech.on_lost = shown.append, lambda *why: over.append(why)
                on.clear()
                await there.cut()
                with pytest.raises(AdapterError, match="studio does not answer any more"):
                    await hear(speech, tone(1, 16000))
                assert shown == ["Looking for studio"] and over[0][0] == "computer_gone"

    run(scenario())


# --- two talks ---


def test_the_newest_talk_wins_and_the_other_one_is_told():
    async def scenario():
        async with Computer() as there, talking(there) as first:
            over = []
            first.on_lost = lambda *why: over.append(why)
            async with talking(there) as second:
                assert (await hear(second, tone(1, 16000)))[0].text == "what is new"
                async with asyncio.timeout(5):
                    while not over:
                        await asyncio.sleep(0.01)
                assert over == [("not_owner", "Voice is active in another chat")]

    run(scenario())


def test_after_a_break_a_newer_talk_keeps_the_voice():
    async def scenario():
        async with Computer() as there, talking(there) as first:
            over = []
            first.on_lost = lambda *why: over.append(why)
            await there.cut()
            newer = SpeechAdapter(Client(there.service))
            await newer.acquire("somebody-else")
            async with asyncio.timeout(5):
                while not over:
                    await asyncio.sleep(0.01)
            assert over[0][0] == "not_owner" and there.service.owner["client_id"] == "livekit:somebody-else"
            await newer.release()

    run(scenario())


# --- the room ---


def said(rig, event):
    return [body["payload"] for path, body in rig.poster.posts if path == "events" and body["event"] == event]


def test_the_room_shows_that_it_looks_for_the_computer():
    from test_livekit_worker import Rig

    async def scenario():
        async with Rig() as rig:
            rig.adapter.on_away("Looking for studio")
            rig.worker.busy = True
            rig.worker._show()  # what the agent does meanwhile changes nothing about it
            rig.adapter.on_away(None)
            await rig.worker.drain()
            return said(rig, "voice.state")[-2:]

    looking, back = run(scenario())
    assert (looking["state"], looking["detail"], back["state"]) == ("starting", "Looking for studio", "thinking")


def test_the_room_ends_when_the_computer_is_gone():
    from test_livekit_worker import Rig

    async def scenario():
        async with Rig() as rig:
            rig.adapter.on_lost("computer_gone", "studio does not answer any more.")
            await asyncio.wait_for(asyncio.shield(rig.task), 10)
            return said(rig, "voice.error")

    (error,) = run(scenario())
    assert (error["code"], error["message"], error["retryable"]) == (
        "computer_gone",
        "studio does not answer any more.",
        True,
    )


@pytest.mark.parametrize("status", [200, 503])
def test_the_room_asks_the_engine_for_a_link(status):
    from aiohttp import web
    from kollabor_voice.livekit_worker import AgentClient, WorkerConfig

    starting = {"code": VOICE_STARTING, "message": "Voice starts.", "retryable": True}
    answers = {200: {"path": "/tmp/a.sock"}, 503: starting}

    async def scenario():
        asked = []

        async def link(request):
            asked.append((request.path, request.headers["Authorization"]))
            return web.json_response(answers[status], status=status)

        app = web.Application()
        app.router.add_post("/voice/sessions/room-1/link", link)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        raw = {"livekit_url": "", "worker_token": "", "room": "", "voice_session_id": "room-1", "generation": 1}
        raw |= {"engine_url": f"http://127.0.0.1:{port}", "engine_token": "secret", "computer": "studio"}
        config = WorkerConfig.from_json(json.dumps(raw))
        client = AgentClient(config)
        try:
            return config.computer, asked, await client.link()
        except AdapterError as exc:
            return config.computer, asked, (exc.code, str(exc), exc.retryable)
        finally:
            await client.close()
            await runner.cleanup()

    computer, asked, answer = run(scenario())
    assert computer == "studio" and asked == [("/voice/sessions/room-1/link", "Bearer secret")]
    assert answer == ("/tmp/a.sock" if status == 200 else (VOICE_STARTING, "Voice starts.", True))
