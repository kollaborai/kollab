"""LiveKit worker: a real AgentSession over fake audio, a scripted VAD, a fake
voice service and a fake Engine. No network, no audio device, no livekit-server.
"""

import asyncio
import dataclasses
import itertools
import json
import os
import re
import signal
import socket
import time
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("livekit.agents")

from kollabor_voice import livekit_worker as lw  # noqa: E402
from kollabor_voice.speech_adapter import (  # noqa: E402
    AdapterError,
    AudioFrame,
    SpeechReadiness,
    SttEvent,
)
from livekit import rtc  # noqa: E402
from livekit.agents import inference, vad  # noqa: E402
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS  # noqa: E402
from livekit.agents.voice import io  # noqa: E402

ENGINE_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")

CONFIG = lw.WorkerConfig(
    "ws://x", "jwt", "room", "room-1", 1, "http://127.0.0.1:1", "tok"
)
S1, S2 = "Checking the build now.", "It is green."


def run(coro, timeout=20):
    return asyncio.run(asyncio.wait_for(coro, timeout))


async def until(predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < end, "timed out waiting for the condition"
        await asyncio.sleep(0.01)


# -- fakes -----------------------------------------------------------------------


class FakeEngine:
    """The Engine's worker routes: /turns takes the user's words, /speech says the agent's.

    Each turn runs the next script. A step is one line the agent says (a sentence, or a
    list of them), a dict to send as it is, or "wait" (hold until `gate`). A script that
    is a tuple (HTTP status, detail) refuses the turn. `away` refuses /speech too.
    """

    def __init__(self, scripts=()):
        self.scripts, self.requests = list(scripts), []
        self.gate, self.away = asyncio.Event(), False
        self.streams = []  # the open /speech streams
        self.opened = 0

    async def start(self):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.url = "http://127.0.0.1:%d" % self.server.sockets[0].getsockname()[1]

    async def handle(self, reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        if head.startswith(b"GET "):
            return await self.speech(reader, writer)
        size = next(
            int(h.split(b":")[1])
            for h in head.split(b"\r\n")
            if h.lower().startswith(b"content-length")
        )
        self.requests.append(json.loads(await reader.readexactly(size)))
        script = self.scripts.pop(0) if self.scripts else []
        if isinstance(script, tuple):
            return self.answer(writer, script[0], {"detail": script[1]})
        self.answer(writer, 200, {"accepted": True})
        await self.play(script)

    @staticmethod
    def answer(writer, status, payload):
        body = json.dumps(payload).encode()
        head = "HTTP/1.1 %d X\r\nConnection: close\r\nContent-Length: %d\r\n\r\n"
        writer.write((head % (status, len(body))).encode() + body)
        writer.close()

    async def speech(self, reader, writer):
        if self.away:
            return self.answer(writer, 409, {"detail": "The agent is gone."})
        writer.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
        self.streams.append(writer)
        self.opened += 1
        await self.send({"busy": False})
        await reader.read()  # returns once the worker hangs up
        if writer in self.streams:
            self.streams.remove(writer)
        writer.close()

    async def send(self, item):
        data = json.dumps(item).encode() + b"\n"
        for writer in self.streams:
            writer.write(b"%x\r\n%s\r\n" % (len(data), data))

    async def play(self, script):
        await self.send({"busy": True})
        for step in script:
            if step == "wait":
                await self.gate.wait()
            elif isinstance(step, dict):
                await self.send(step)
            else:
                await self.send({"say": [step] if isinstance(step, str) else step})
        await self.send({"busy": False})

    def drop(self):
        """The agent, or the Engine's hold on it, is gone mid-stream."""
        while self.streams:
            self.streams.pop().transport.abort()

    async def stop(self):
        self.server.close()


class FakeAdapter:
    """SpeechAdapter stand-in: scripted transcripts, paced synthetic audio."""

    def __init__(
        self, utterances=(), states=None, tts_chunks=100, tts_pace=0.03, tts_lead=0
    ):
        self.utterances, self.tts_chunks, self.tts_pace = (
            list(utterances),
            tts_chunks,
            tts_pace,
        )
        self.tts_lead = tts_lead  # silent 40 ms frames first, like VibeVoice
        self.states = states or itertools.repeat(SpeechReadiness("ready"))
        self.heard, self.spoken, self.finalized = [], [], []
        self.fenced = self.released = None
        self.order = []  # service and room teardown, in the order they happened

    async def readiness(self, owner_id=""):
        return next(self.states)

    async def acquire(self, sid):
        pass

    async def release(self):
        self.released = True
        self.order.append("release")

    async def fence(self, binding):
        self.fenced = binding.generation
        self.order.append("fence")

    async def cancel(self, binding, stream_id=None):
        pass

    async def transcribe(self, binding, frames):
        samples = 0
        async for frame in frames:
            samples += len(frame.samples)
        self.heard.append(samples)
        yield SttEvent("transcript", self.utterances.pop(0), "en", True, 42)

    async def synthesize(self, binding, text, cancel):
        self.spoken.append(text)
        try:
            for i in range(self.tts_lead + self.tts_chunks):
                if cancel.is_set():
                    return
                level = 0.0 if i < self.tts_lead else 0.05
                yield AudioFrame(i + 1, 24000, np.full(960, level, np.float32))  # 40 ms
                await asyncio.sleep(self.tts_pace)
        finally:
            self.finalized.append(text)


class Recorder:
    def __init__(self):
        self.posts = []

    async def post(self, path, body):
        self.posts.append((path, body))
        return True


def events(poster, name):
    return [b for p, b in poster.posts if p == "events" and b["event"] == name]


class ScriptedVADStream(vad.VADStream):
    async def _main_task(self):
        async for _ in self._input_ch:
            pass


class ScriptedVAD(vad.VAD):
    """The test decides when speech starts and ends; the audio is ignored."""

    KINDS = {
        "start": vad.VADEventType.START_OF_SPEECH,
        "inference": vad.VADEventType.INFERENCE_DONE,
        "end": vad.VADEventType.END_OF_SPEECH,
    }

    def __init__(self):
        super().__init__(capabilities=vad.VADCapabilities(update_interval=0.032))
        self.streams = []

    def stream(self):
        self.streams.append(ScriptedVADStream(self))
        return self.streams[-1]

    def emit(self, kind, seconds=0.0):
        frames = [rtc.AudioFrame(bytes(3200), 16000, 1, 1600)] if kind == "end" else []
        event = vad.VADEvent(
            type=self.KINDS[kind], samples_index=0, timestamp=time.time(),
            speech_duration=seconds, silence_duration=0.0, frames=frames,
            probability=0.9, speaking=kind != "end",
        )  # fmt: skip
        for stream in self.streams:
            if not stream._event_ch.closed:
                stream._event_ch.send_nowait(event)


class FakeAudioInput(io.AudioInput):
    def __init__(self):
        super().__init__(label="fake-mic")

    async def __anext__(self):
        await asyncio.sleep(0.01)
        return rtc.AudioFrame(bytes(320), 16000, 1, 160)


class FakeAudioOutput(io.AudioOutput):
    """A speaker that can pause, like the room's, and counts what reached it."""

    def __init__(self):
        super().__init__(
            label="fake-speaker",
            capabilities=io.AudioOutputCapabilities(pause=True),
            sample_rate=24000,
        )
        self.frames, self.cleared, self.pushed = 0, 0, 0.0
        self.paused = self.resumed = 0
        self.heard = None  # what the room's transcript shows of a line that is cut

    async def capture_frame(self, frame):
        await super().capture_frame(frame)
        if not self.pushed:
            self.on_playback_started(created_at=time.time())
        self.frames, self.pushed = self.frames + 1, self.pushed + frame.duration

    def flush(self):
        super().flush()
        position, self.pushed = self.pushed, 0.0
        asyncio.get_running_loop().call_later(
            0.01,
            lambda: self.on_playback_finished(
                playback_position=position, interrupted=False
            ),
        )

    def pause(self):
        self.paused += 1

    def resume(self):
        self.resumed += 1

    def clear_buffer(self):
        position, self.pushed = self.pushed, 0.0
        self.cleared += 1
        self.on_playback_finished(
            playback_position=position,
            interrupted=True,
            synchronized_transcript=self.heard,
        )


class FakeRoom:
    def __init__(self):
        self.closed, self.participant = asyncio.Event(), asyncio.Event()
        self.connected = self.output = None
        self.is_closed = False
        self.order = []
        self.joins = []

    async def connect(self, url, token):
        self.connected = (url, token)

    async def attach(self, session, agent):
        session.input.audio = FakeAudioInput()
        self.output = session.output.audio = FakeAudioOutput()
        await session.start(agent=agent)

    async def wait_participant(self):
        await self.participant.wait()

    def on_join(self, callback):
        self.joins.append(callback)

    def join(self):  # a page joins the room
        self.participant.set()
        for callback in self.joins:
            callback()

    async def close(self):
        self.is_closed = True
        self.order.append("room")


class Rig:
    """A running Worker: real AgentSession, real AgentClient, everything else fake."""

    def __init__(self, utterances=(), scripts=(), tts_chunks=100, detector="vad", echo=False):
        self.engine, self.adapter = FakeEngine(scripts), FakeAdapter(
            utterances, tts_chunks=tts_chunks
        )
        self.vad, self.room, self.poster = ScriptedVAD(), FakeRoom(), Recorder()
        self.detector = detector
        self.echo = echo  # the agent's voice may still come back through the microphone
        self.room.order = self.adapter.order

    async def __aenter__(self):
        await self.engine.start()
        config = dataclasses.replace(CONFIG, engine_url=self.engine.url)
        self.worker = lw.Worker(
            config,
            self.room,
            self.adapter,
            self.poster,
            models=lw.Models(self.vad, self.detector),
        )
        self.worker.endpointing = {"min_delay": 0.05, "max_delay": 0.5}
        self.worker.echoing = self.echo
        self.task = asyncio.create_task(self.worker.run())
        await until(lambda: self.worker.greeting_task and self.worker.listening.is_set())
        return self

    async def __aexit__(self, *exc):
        self.worker.stopping.set()
        await asyncio.wait_for(self.task, 10)
        await self.engine.stop()

    async def say(self, text, seconds=0.8):
        self.adapter.utterances.append(text)
        self.vad.emit("start")
        self.vad.emit("inference", seconds)
        await asyncio.sleep(0.05)
        self.vad.emit("end", seconds)


# -- turn handling and models ---------------------------------------------------


def test_turn_handling_is_the_demos():
    handling = lw.turn_handling(inference.TurnDetector(version="v1-mini"))
    assert isinstance(handling["turn_detection"], inference.TurnDetector)
    # The demo sets only the mode: a talk-over pauses, words cancel, a cough resumes.
    assert handling["interruption"].pop("mode") == "vad"
    # Words said over the first line, which cannot be cut at once, are heard too (#3506).
    assert handling["interruption"] == {"discard_audio_if_uninterruptible": False}
    # Nothing answers in the worker: the agent does.
    assert handling["preemptive_generation"] == {"enabled": False}


def test_models_prewarm_without_the_network(monkeypatch):
    attempts, connect = [], socket.socket.connect

    def guarded(self, address, *rest):
        if self.family != socket.AF_UNIX:
            attempts.append(address)
            raise OSError("no network in this test")
        return connect(self, address, *rest)

    def no_dns(*args, **kwargs):
        raise OSError("no dns in this test")

    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(socket, "getaddrinfo", no_dns)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    models = lw.load_models()
    assert models.vad is not None
    assert isinstance(models.turn_detection, inference.TurnDetector)
    assert attempts == []


# -- the session ----------------------------------------------------------------


def test_a_speech_failure_reports_an_error_and_the_session_keeps_going():
    # TTS failure changes state only (#295): the next line is said again
    async def scenario():
        async with Rig(scripts=[[S1], ["Okay."]]) as rig:
            works = rig.adapter.synthesize

            async def broken(binding, text, cancel):
                rig.adapter.spoken.append(text)
                raise AdapterError("tts_failed", "speech engine stopped", True)
                yield  # never reached: makes this an async generator like the real one

            rig.adapter.synthesize = broken
            await rig.say("is the build green")
            await until(lambda: events(rig.poster, "voice.error"))
            rig.adapter.synthesize = works
            await rig.say("still there")
            await until(lambda: "Okay." in rig.adapter.spoken)
        return rig

    rig = run(scenario())
    [error] = events(rig.poster, "voice.error")
    assert error["payload"] == {
        "code": "tts_failed",
        "message": "speech engine stopped",
        "retryable": True,
    }
    assert [r["display_text"] for r in rig.engine.requests] == [
        "is the build green",
        "still there",
    ]
    assert rig.adapter.spoken == [S1, "Okay."]  # each line went to speech once


def test_a_cough_over_a_line_pauses_it_and_it_resumes():
    async def scenario():
        async with Rig(scripts=[[[S1, S2]]], tts_chunks=150) as rig:
            await rig.say("is the build green")
            await until(
                lambda: rig.adapter.spoken[:1] == [S1] and rig.room.output.frames >= 3
            )
            await rig.say("", seconds=0.7)  # speech, no words: a cough
            await until(lambda: rig.room.output.paused >= 1)
            await until(lambda: rig.room.output.resumed >= 1)  # 2 s without words
            await until(lambda: rig.adapter.spoken == [S1, S2], timeout=15)  # it goes on
        return rig

    rig = run(scenario())
    assert len(rig.engine.requests) == 1  # the cough was no turn
    assert rig.adapter.spoken == [S1, S2]


def test_greeting_on_join():
    hello = "Hey there, what do you want to talk about?"

    async def scenario():
        async with Rig(scripts=[[hello]], tts_chunks=10) as rig:
            await asyncio.sleep(0.1)
            assert not rig.engine.requests  # nobody has joined yet
            rig.room.participant.set()
            await until(lambda: rig.adapter.spoken == [hello])
        return rig

    rig = run(scenario())
    [body] = rig.engine.requests
    assert body["kind"] == "greeting" and body["display_text"] == ""
    assert body["speaker"] == "user" and body["language"] is None
    assert not events(rig.poster, "voice.metrics")  # it answers no words: nothing to time


def test_a_page_that_comes_back_hears_the_rooms_state():
    """A reload rejoins a room whose state its joining does not change: it is said again."""
    hello = "Hey there."

    def said(rig):
        return [e["payload"]["state"] for e in events(rig.poster, "voice.state")]

    async def scenario():
        async with Rig(scripts=[[hello]], tts_chunks=5) as rig:
            await asyncio.sleep(0.1)
            first = len(said(rig))
            rig.room.join()
            await until(lambda: "speaking" in said(rig) and said(rig)[-1] == "listening")
            await until(rig.worker.greeting_task.done)  # a reload comes later
            greeting = said(rig)[first:]
            back = len(said(rig))
            rig.room.join()  # the page reloads
            await until(lambda: len(said(rig)) > back)
            return greeting, said(rig)[back:]

    greeting, rejoined = run(scenario())
    assert greeting[0] == "thinking"  # the first join is greeted, not told the state twice
    assert rejoined == ["listening"]


def test_the_production_turn_detector_runs_a_session_and_a_greeting():
    hello = "Hey there."

    async def scenario():
        detector = inference.TurnDetector(version="v1-mini")
        async with Rig(
            scripts=[[hello]], tts_chunks=5, detector=detector
        ) as rig:
            rig.room.participant.set()
            await until(lambda: rig.adapter.spoken == [hello])
        return rig

    rig = run(scenario())
    assert rig.engine.requests[0]["kind"] == "greeting" and not events(
        rig.poster, "voice.error"
    )


def test_ready_line_then_sigterm_stops_and_fences(capsys):
    async def scenario():
        async with Rig() as rig:
            await until(lambda: rig.worker.greeting_task is not None)  # starts right after the line
            assert capsys.readouterr().out == "WORKER_READY -\n"
            assert rig.room.connected == ("ws://x", "jwt")
            assert (
                signal.getsignal(signal.SIGTERM) is not signal.SIG_DFL
            )  # run() owns SIGTERM
            os.kill(os.getpid(), signal.SIGTERM)
            await asyncio.wait_for(rig.task, 10)
            return rig

    rig = run(scenario())
    assert rig.adapter.fenced == CONFIG.generation + 1 and rig.adapter.released
    assert rig.room.is_closed and rig.worker.stopping.is_set()
    # the service lease goes back before LiveKit's slow teardown (SIGKILL follows SIGTERM by 3 s)
    assert rig.adapter.order == ["fence", "release", "room"]
    assert signal.getsignal(signal.SIGTERM) is signal.SIG_DFL  # restored

    async def after_stop():
        await rig.worker.user_said("late words")
        return await rig.worker.transcribe(np.zeros(1600, np.float32))

    assert run(after_stop()) == ("", None)  # the old generation neither listens nor asks
    assert rig.adapter.heard == [] and len(rig.engine.requests) == 0


def test_a_worker_whose_engine_dies_stops_and_fences(monkeypatch):
    parent = [os.getppid()]
    monkeypatch.setattr(lw.os, "getppid", lambda: parent[0])
    monkeypatch.setattr(lw, "PARENT_POLL_S", 0.01)

    async def scenario():
        async with Rig() as rig:
            parent[0] = 1  # a SIGKILLed Engine sends no SIGTERM: launchd adopts the worker
            await asyncio.wait_for(rig.task, 10)
            return rig

    rig = run(scenario())
    assert rig.worker.stopping.is_set() and rig.room.is_closed
    assert rig.adapter.fenced == CONFIG.generation + 1 and rig.adapter.released


def test_the_stt_node_hands_one_utterance_to_the_single_parakeet_owner():
    async def scenario():
        rig = Rig(["hello there"])
        worker = lw.Worker(CONFIG, rig.room, rig.adapter, rig.poster, models=None)
        half_second = rtc.AudioFrame(
            bytes(48000), 48000, 1, 24000
        )  # 48 kHz in, Parakeet wants 16 kHz
        speech = lw.SpeechSTT(worker)
        return (
            await speech._recognize_impl(
                [half_second], conn_options=DEFAULT_API_CONNECT_OPTIONS
            ),
            rig,
        )

    event, rig = run(scenario())
    assert event.alternatives[0].text == "hello there"
    assert rig.adapter.heard == [8000]


# -- startup --------------------------------------------------------------------


def test_a_room_never_starts_while_parakeet_is_not_ready(capsys):
    rig = Rig()
    rig.adapter.states = iter(
        [SpeechReadiness("error", "Parakeet is not selected", retryable=True)]
    )
    worker = lw.Worker(CONFIG, rig.room, rig.adapter, rig.poster)
    with pytest.raises(AdapterError) as err:
        run(worker.run())
    assert err.value.code == "models_not_ready"
    assert rig.room.connected is None and "WORKER_READY" not in capsys.readouterr().out
    [error] = events(rig.poster, "voice.error")
    assert (
        error["payload"]["code"] == "models_not_ready" and error["payload"]["retryable"]
    )


def test_a_start_that_failed_names_a_memory_shortage_on_its_last_line(
    monkeypatch, capsys
):
    for code, line in (
        ("resource_shortage", "WORKER_SHORTAGE MemoryError: VibeVoice\n"),
        ("models_not_ready", "WORKER_ERROR MemoryError: VibeVoice\n"),
    ):

        async def failed(code=code):
            raise AdapterError(code, "MemoryError: VibeVoice", True)

        monkeypatch.setattr(lw, "amain", failed)
        with pytest.raises(SystemExit):
            lw.main()
        assert capsys.readouterr().out == line


def test_a_model_out_of_memory_shows_as_a_resource_shortage():
    rig = Rig()
    rig.adapter.states = iter(
        [SpeechReadiness("resource_shortage", "MemoryError: VibeVoice", retryable=True)]
    )
    worker = lw.Worker(CONFIG, rig.room, rig.adapter, rig.poster)
    with pytest.raises(AdapterError) as err:
        run(worker.run())
    assert err.value.code == "resource_shortage"
    assert rig.room.connected is None
    states = [e["payload"] for e in events(rig.poster, "voice.state")]
    assert states[-1] == {
        "state": "resource_shortage",
        "detail": "MemoryError: VibeVoice",
        "retryable": True,
    }
    assert not events(rig.poster, "voice.error")


def test_download_progress_is_posted_while_models_load(monkeypatch):
    rig = Rig()
    rig.adapter.states = iter(
        [
            SpeechReadiness("downloading", "parakeet / m", "parakeet", 1, 10),
            SpeechReadiness("downloading", "parakeet / m", "parakeet", 6, 10),
            SpeechReadiness("ready"),
        ]
    )
    monkeypatch.setattr(lw, "READINESS_POLL_S", 0)
    worker = lw.Worker(CONFIG, rig.room, rig.adapter, rig.poster)

    async def scenario():
        await worker.wait_ready()
        await worker.drain()

    run(scenario())
    progress = [e["payload"] for e in events(rig.poster, "voice.state")]
    assert [
        (p["state"], p["model"], p["bytes_done"], p["bytes_total"]) for p in progress
    ] == [
        ("downloading", "parakeet", 1, 10),
        ("downloading", "parakeet", 6, 10),
    ]


# -- helpers --------------------------------------------------------------------


def test_rebatch_and_resample():
    async def frames():
        for _ in range(5):
            yield AudioFrame(1, 16000, np.zeros(700, dtype=np.float32))

    async def collect():
        return [len(f.samples) async for f in lw.rebatch(frames())]

    assert run(collect()) == [1600, 1600, 300]
    assert len(lw.resample(np.zeros(16000, np.float32), 16000, 24000)) == 24000


def test_edge_trim_keeps_a_breath_of_a_clips_silence():
    rate = lw.PLAY_RATE
    quiet, word = np.zeros(rate // 2, np.float32), np.full(rate // 5, 0.3, np.float32)
    pause = quiet[: rate * 3 // 10]
    trim = lw._EdgeTrim()
    # 1.5 s of lead-in over three chunks, a word, a pause, a word, 0.6 s of tail
    chunks = [quiet, quiet, np.concatenate([quiet, word])]
    chunks += [np.concatenate([pause, word, quiet]), quiet[: rate // 10]]
    out = np.concatenate([trim.push(chunk) for chunk in chunks] + [trim.end()])
    loud = np.flatnonzero(out)
    assert loud[0] == lw.LEAD_KEEP
    assert out.size - 1 - loud[-1] == lw.TAIL_KEEP
    assert out.size == lw.LEAD_KEEP + 2 * word.size + pause.size + lw.TAIL_KEEP

    silent = lw._EdgeTrim()
    assert silent.push(quiet).size == 0 and silent.end().size == lw.LEAD_KEEP


def test_a_clip_plays_its_voice_after_a_breath_not_its_lead_in():
    # 0.8 s of silence, then 0.4 s of voice: what plays is 0.1 s, then the voice
    adapter = FakeAdapter(tts_chunks=10, tts_pace=0, tts_lead=20)
    worker = SimpleNamespace(adapter=adapter, binding=None, error=lambda *_: None)

    async def play():
        async with lw.SpeechTTS(worker).synthesize(S1) as stream:
            return [event.frame async for event in stream]

    frames = run(play())
    pcm = np.concatenate([np.frombuffer(f.data, np.int16) for f in frames])
    assert np.flatnonzero(pcm)[0] == lw.LEAD_KEEP
    assert np.count_nonzero(pcm) == 10 * 960
    assert pcm.size < lw.LEAD_KEEP + 11 * 960  # LiveKit may pad the last frame


def test_config_loads_from_json_and_the_poster_never_raises():
    raw = {k: getattr(CONFIG, k) for k in lw.WorkerConfig.__dataclass_fields__}
    assert lw.WorkerConfig.from_json(json.dumps(raw)) == CONFIG
    unreachable = lw.WorkerConfig("ws://x", "j", "r", "s", 1, "http://127.0.0.1:9", "t")
    assert run(lw.EnginePoster(unreachable).post("events", {})) is False


def test_a_room_keeps_its_session_when_its_user_leaves():
    """A user who leaves may be reloading: the Engine ends a room they stay gone from."""
    started = {}

    class Session:
        async def start(self, **kwargs):
            started.update(kwargs)

    async def attach():  # rtc.Room wants a running loop
        await lw.LiveKitRoom().attach(Session(), agent=None)

    run(attach())
    assert started["room_options"].close_on_disconnect is False
