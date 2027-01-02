"""LiveKit voice worker: one livekit-agents AgentSession per voice session.

Run by the Engine with the prepared voice interpreter and Kollab's exact
`kollabor_voice` package path. The Engine writes the JSON worker configuration
to stdin so its engine token is not inherited through the process environment.

The session mirrors ~/dev/livekit-demo: Silero VAD, the local v1-mini turn
detector, VAD interruptions. Speech-to-text and text-to-speech are nodes over
the shared voice service (Parakeet, VibeVoice), here or on another of the
person's computers (#904); there is no second model manager. There is no LLM here either: the Kollab agent
itself is in the room (#3506). The user's words go to it as POST
/voice/sessions/{id}/turns, and each line it says with its speak tool comes back
over one stream, /voice/sessions/{id}/speech, that stays open for the room's life.
Words spoken over a line cut it, and the next words tell the agent what was heard;
its work goes on. A cough only pauses the line.

Stdout carries `WORKER_WAITING` for each step of its models, then one line, `WORKER_READY -`, once joined. SIGTERM
stops it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import signal
import sys
import time
import urllib.request
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from difflib import SequenceMatcher

import aiohttp
import numpy as np
from livekit import local_inference, rtc
from livekit.agents import (
    Agent,
    AgentSession,
    APIError,
    inference,
    stt,
    tts,
    utils,
)
from livekit.agents.language import LanguageCode
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN
from livekit.agents.voice import room_io
from livekit.agents.voice.transcription.filters import filter_emoji, filter_markdown
from livekit.plugins import silero

from kollabor_voice.turn_errors import rejected_detail

from .far_speech import FarSpeech
from .server_speech import ServerSpeech
from .speech_adapter import AdapterError, AudioFrame, RoomBinding, SpeechAdapter
from .speech_server import SpeechServer

log = logging.getLogger(__name__)

STT_RATE = 16000
STT_BATCH = 1600  # 100 ms, the KVA1 frame ceiling
PLAY_RATE = 24000
READINESS_POLL_S = 1.0
READY_TIMEOUT_S = 1200  # without a new step; models that come closer may take hours
PARENT_POLL_S = 1.0
RECONNECT_S = 1.0
AGENT_AWAY_S = 5.0  # words wait this long for the agent to be back, then the user is told
SPEECH_SILENT_S = 45.0  # the Engine sends something every 15 s: past this its stream is dead
LINK_TIMEOUT_S = 75.0  # the other computer may have to start its voice service first (#904)
# How long a pause may be before it ends the user's turn. LiveKit learns it from how this
# user talks, between these bounds (#3501); its own 0.5 s cuts people off mid-thought.
ENDPOINTING = {"mode": "dynamic", "min_delay": 0.7, "max_delay": 4.0, "alpha": 0.9}
# A page's browser cancels the agent's voice once it has heard this much of it. Until then
# that voice comes back through the microphone.
ECHO_S = 3.0


@dataclass(frozen=True)
class WorkerConfig:
    livekit_url: str
    worker_token: str
    room: str
    voice_session_id: str
    generation: int
    engine_url: str
    engine_token: str
    computer: str = ""  # another one that hears and speaks for this room (#904)
    server: dict | None = None  # or a server does: the fields of SpeechServer (#3685)

    @classmethod
    def from_json(cls, payload: str | bytes) -> "WorkerConfig":
        raw = json.loads(payload)
        return cls(**{k: raw[k] for k in cls.__dataclass_fields__ if k in raw})


def resample(samples, source: int, target: int):
    if source == target or len(samples) == 0:
        return samples
    count = max(1, round(len(samples) * target / source))
    return np.interp(
        np.linspace(0, len(samples) - 1, count), np.arange(len(samples)), samples
    ).astype(np.float32)


async def rebatch(frames, size: int = STT_BATCH):
    """Group audio frames into 100 ms STT frames."""
    pending, sequence = np.empty(0, dtype=np.float32), 0
    async for frame in frames:
        pending = np.concatenate((pending, frame.samples))
        while len(pending) >= size:
            sequence += 1
            yield AudioFrame(sequence, STT_RATE, pending[:size])
            pending = pending[size:]
    if len(pending):
        yield AudioFrame(sequence + 1, STT_RATE, pending)


async def _single(item):
    yield item


def echoes(heard: str, said: str) -> bool:
    """Whether these words are the agent's own line, come back through the microphone.

    Parakeet mishears some of an echo, and a user who answers has words of their own.
    """
    heard, said = (re.findall(r"\w+", text.lower()) for text in (heard, said))
    same = SequenceMatcher(None, heard, said, autojunk=False).get_matching_blocks()
    return sum(block.size for block in same) >= 0.7 * len(heard)


async def plain(line: str) -> str:
    """One whole line through LiveKit's own markdown and emoji filters (#3500)."""
    parts = filter_emoji(filter_markdown(_single(line)))
    return "".join([part async for part in parts]).strip()


# -- engine ---------------------------------------------------------------------


# The Engine is on this computer, where a proxy does not lead (#3575).
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class EnginePoster:
    """Bearer HTTP posts to the Engine; failures are logged, never raised."""

    def __init__(self, config: WorkerConfig):
        self.base = config.engine_url.rstrip("/")
        self.session = config.voice_session_id
        self.headers = {
            "Authorization": f"Bearer {config.engine_token}",
            "Content-Type": "application/json",
        }

    def _post(self, path: str, body: dict) -> bool:
        request = urllib.request.Request(
            f"{self.base}/voice/sessions/{self.session}/{path}",
            json.dumps(body).encode(),
            self.headers,
            method="POST",
        )
        try:
            with _NO_PROXY.open(request, timeout=5):
                return True
        except Exception as exc:  # status only: the URL and headers hold secrets
            log.warning("Engine post %s failed: %s", path, type(exc).__name__)
            return False

    async def post(self, path: str, body: dict) -> bool:
        return await asyncio.to_thread(self._post, path, body)


class EngineError(RuntimeError):
    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code, self.retryable = code, retryable


class AgentClient:
    """The Kollab agent, through the Engine: the user's words go in, what it says comes out."""

    def __init__(self, config: WorkerConfig):
        self.base = (
            f"{config.engine_url.rstrip('/')}/voice/sessions/{config.voice_session_id}"
        )
        self.headers = {"Authorization": f"Bearer {config.engine_token}"}
        self.http: aiohttp.ClientSession | None = None

    @contextlib.asynccontextmanager
    async def _request(self, method: str, path: str, timeout: aiohttp.ClientTimeout, **kwargs):
        if self.http is None:
            self.http = aiohttp.ClientSession()
        try:
            async with self.http.request(
                method, f"{self.base}/{path}", headers=self.headers, timeout=timeout, **kwargs
            ) as response:
                if response.status != 200:
                    detail = rejected_detail(await response.text())
                    message = f"The Engine refused the turn ({response.status})"
                    raise EngineError(
                        "turn_rejected",
                        f"{message}: {detail}" if detail else message,
                        response.status >= 500,
                    )
                yield response
        except (aiohttp.ClientError, OSError, TimeoutError) as exc:
            raise EngineError("engine_unreachable", type(exc).__name__, True) from exc

    async def send(self, body: dict) -> None:
        """Hand the agent one line of the user, or the request for a greeting."""
        async with self._request(
            "POST", "turns", aiohttp.ClientTimeout(total=60, sock_connect=5), json=body
        ):
            pass

    async def speech(self) -> AsyncIterator[dict]:
        """What the agent says and whether it works, until the stream ends."""
        timeout = aiohttp.ClientTimeout(
            total=None, sock_connect=5, sock_read=SPEECH_SILENT_S
        )
        async with self._request("GET", "speech", timeout) as response:
            async for raw in response.content:
                if raw.strip():
                    yield json.loads(raw)

    async def link(self) -> str:
        """The local socket of a new link to the computer that hears and speaks (FarSpeech)."""
        self.http = self.http or aiohttp.ClientSession()
        timeout = aiohttp.ClientTimeout(total=LINK_TIMEOUT_S, sock_connect=5)
        try:
            async with self.http.post(f"{self.base}/link", headers=self.headers, timeout=timeout) as response:
                answer = await response.json()
        except (aiohttp.ClientError, OSError, TimeoutError, ValueError) as exc:
            raise AdapterError("engine_unreachable", type(exc).__name__, True) from exc
        if response.status != 200:
            raise AdapterError(answer["code"], answer["message"], answer["retryable"])
        return answer["path"]

    async def close(self) -> None:
        if self.http is not None:
            await self.http.close()
            self.http = None


# -- livekit-agents pieces -----------------------------------------------------------


@dataclass(frozen=True)
class Models:
    vad: object
    turn_detection: object


def load_models() -> Models:
    """Load everything the session needs before the first word.

    Silero ships in its wheel and the v1-mini turn detector runs in
    livekit-local-inference, so this only warms them: nothing downloads or
    loads at the first call.
    """
    vad = silero.VAD.load()
    local_inference.init_eot()
    local_inference.init_vad()
    return Models(vad, inference.TurnDetector(version="v1-mini"))


def turn_handling(turn_detection, endpointing: dict = ENDPOINTING) -> dict:
    return {
        "turn_detection": turn_detection,
        "endpointing": endpointing,
        # The demo's talk-over (LiveKit's defaults): half a second of speech
        # pauses the voice. Words in it commit a user turn, which cuts the line;
        # no words within 2 s (a cough) and the voice picks up where it left off.
        # Words said over a line that cannot be cut yet (_guard) are still heard.
        "interruption": {"mode": "vad", "discard_audio_if_uninterruptible": False},
        # Nothing answers in here: the agent does, in a turn of its own.
        "preemptive_generation": {"enabled": False},
    }


class SpeechSTT(stt.STT):
    """Non-streaming STT: AgentSession's VAD cuts the utterance, Parakeet reads it."""

    def __init__(self, worker: "Worker"):
        super().__init__(
            capabilities=stt.STTCapabilities(streaming=False, interim_results=False)
        )
        self.worker = worker

    async def _recognize_impl(
        self, buffer, *, language=NOT_GIVEN, conn_options
    ) -> stt.SpeechEvent:
        frame = utils.merge_frames(buffer)
        pcm = np.frombuffer(frame.data, dtype=np.int16).astype(np.float32) / 32768.0
        if frame.num_channels > 1:
            pcm = pcm.reshape(-1, frame.num_channels).mean(axis=1)
        text, lang = await self.worker.transcribe(
            resample(pcm, frame.sample_rate, STT_RATE)
        )
        return stt.SpeechEvent(
            type=stt.SpeechEventType.FINAL_TRANSCRIPT,
            alternatives=[
                stt.SpeechData(language=LanguageCode(lang or "en"), text=text)
            ],
        )


# VibeVoice opens every clip with 0.5-1 s of silence, and a clip is one
# sentence, so replies paused about a second between sentences. A breath of
# silence stays at each end of a clip.
SILENCE = 0.01  # |sample| at or below this is silence, about -40 dBFS
LEAD_KEEP = round(0.1 * PLAY_RATE)
TAIL_KEEP = round(0.2 * PLAY_RATE)


class _EdgeTrim:
    """Cuts a clip's leading and trailing silence down to a breath."""

    def __init__(self):
        self.started = False
        self.quiet = np.zeros(0, np.float32)  # silence since the last sound

    def push(self, audio):
        loud = np.flatnonzero(np.abs(audio) > SILENCE)
        if not loud.size:
            self.quiet = np.concatenate([self.quiet, audio])
            if not self.started:
                self.quiet = self.quiet[-LEAD_KEEP:]
            return audio[:0]
        before = np.concatenate([self.quiet, audio[: loud[0]]])
        if not self.started:
            before = before[-LEAD_KEEP:]
        self.started, self.quiet = True, audio[loud[-1] + 1 :]
        return np.concatenate([before, audio[loud[0] : loud[-1] + 1]])

    def end(self):
        # a silent clip still sends its breath, so the stream is never empty
        return self.quiet[:TAIL_KEEP] if self.started else self.quiet


def _pcm16(audio) -> bytes:
    return (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16).tobytes()


class SpeechTTS(tts.TTS):
    """One ChunkedStream per sentence over the shared VibeVoice owner."""

    def __init__(self, worker: "Worker"):
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=False),
            sample_rate=PLAY_RATE,
            num_channels=1,
        )
        self.worker = worker

    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return _SpeechAudio(tts=self, input_text=text, conn_options=conn_options)


class _SpeechAudio(tts.ChunkedStream):
    async def _run(self, output_emitter: tts.AudioEmitter) -> None:
        worker = self._tts.worker
        output_emitter.initialize(
            request_id=uuid.uuid4().hex,
            sample_rate=PLAY_RATE,
            num_channels=1,
            mime_type="audio/pcm",
            frame_size_ms=40,
        )
        cancel = asyncio.Event()
        frames = worker.adapter.synthesize(worker.binding, self.input_text, cancel)
        trim = _EdgeTrim()
        try:
            async with contextlib.aclosing(frames):
                async for frame in frames:
                    audio = resample(frame.samples, frame.sample_rate_hz, PLAY_RATE)
                    if (audio := trim.push(audio)).size:
                        output_emitter.push(_pcm16(audio))
            if (tail := trim.end()).size:
                output_emitter.push(_pcm16(tail))
            output_emitter.flush()
        except AdapterError as exc:
            # TTS failure changes state only; the display transcript stays.
            worker.error(exc.code, str(exc), exc.retryable)
            raise APIError(str(exc), retryable=False) from exc
        finally:
            cancel.set()  # the service drains its VibeVoice generator on cancel


@dataclass
class Turn:
    """The user's last words, until the agent's first line after them was said."""

    id: str
    started: float
    answered: bool = False
    heard_audio: bool = False

    def elapsed_ms(self) -> float:
        return (time.monotonic() - self.started) * 1000


@dataclass
class Line:
    """One thing the agent says, a sentence at a time."""

    sentences: list[str]
    handle: object = None  # its SpeechHandle, once LiveKit has it
    dropped: bool = False  # the user's words came first: it is not said any more

    async def text(self) -> AsyncIterator[str]:
        for index, sentence in enumerate(self.sentences):
            yield f" {sentence}" if index else sentence  # LiveKit joins played text as sent

    def split(self) -> tuple[str, str]:
        """(what the user heard of it, what they did not)."""
        whole = " ".join(self.sentences)
        if self.handle is None or not self.handle.done():
            return "", whole
        if not self.handle.interrupted:
            return whole, ""
        # LiveKit adds no message when nothing was played.
        played = [item for item in self.handle.chat_items if item.type == "message"]
        heard = (played[-1].text_content or "").strip() if played else ""
        return heard, " ".join(whole.split()[len(heard.split()) :])


class KollabAgent(Agent):
    """The room's side of the Kollab agent: no model, no tools and no history here."""

    def __init__(self, worker: "Worker"):
        super().__init__(instructions="")
        self.worker = worker

    async def on_user_turn_completed(self, turn_ctx, new_message) -> None:
        words = (new_message.text_content or "").strip()
        await self.worker.user_said(await self.worker.whole_turn(words))

    async def tts_node(self, text, model_settings):
        # Each sentence is one utterance. The default node re-splits the text and
        # holds a sentence back until the next one starts, which delays first audio.
        # (One clip per several sentences is worse: VibeVoice pauses 0.7-1.3 s
        # between the sentences of a clip.)
        async for sentence in text:
            line = await plain(sentence)
            if not line:
                continue
            async with self.session.tts.synthesize(line) as stream:
                async for event in stream:
                    self.worker.first_audio()
                    yield event.frame


# -- room ---------------------------------------------------------------------------


class LiveKitRoom:
    """The only code that touches `rtc.Room`; RoomIO does the audio."""

    def __init__(self):
        self.room = rtc.Room()
        self.closed = asyncio.Event()

    async def connect(self, url: str, token: str) -> None:
        @self.room.on("disconnected")
        def disconnected(*_):
            self.closed.set()

        await self.room.connect(url, token)

    async def attach(self, session: AgentSession, agent: Agent) -> None:
        await session.start(
            agent=agent,
            room=self.room,
            room_options=room_io.RoomOptions(
                audio_input=room_io.AudioInputOptions(
                    sample_rate=STT_RATE, num_channels=1
                ),
                audio_output=room_io.AudioOutputOptions(
                    sample_rate=PLAY_RATE, num_channels=1
                ),
                text_input=False,
                # A user who leaves may be reloading the page: the Engine ends a room
                # its user has not come back to in time (wait_abandoned).
                close_on_disconnect=False,
            ),
        )

    async def wait_participant(self) -> None:
        arrived = asyncio.Event()
        self.room.on("participant_connected", lambda *_: arrived.set())
        if not self.room.remote_participants:
            await arrived.wait()

    def on_join(self, callback) -> None:
        self.room.on("participant_connected", lambda *_: callback())

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self.room.disconnect()


# -- worker -------------------------------------------------------------------------


class Worker:
    def __init__(
        self,
        config: WorkerConfig,
        room,
        adapter: SpeechAdapter,
        poster,
        kollab: AgentClient | None = None,
        models: Models | None = None,
    ):
        self.config, self.room, self.adapter, self.poster = (
            config,
            room,
            adapter,
            poster,
        )
        self.kollab = kollab or AgentClient(config)
        self.models = models
        self.generation = config.generation
        self.binding = RoomBinding(
            config.voice_session_id, config.voice_session_id, config.generation
        )
        self.stopping = asyncio.Event()
        self.endpointing: dict = ENDPOINTING  # tests shorten it
        self.session = self.agent = self.greeting_task = self.pump = None
        self.listener = self.talker = None
        self.outbox: asyncio.Queue = asyncio.Queue()
        self.stt_ms = self.language = None  # last utterance, joins the next turn
        self.turn: Turn | None = None  # the user's last words
        self.writing = asyncio.Lock()  # held while Parakeet writes an utterance down
        self.wrote = False  # that utterance had words
        self.kept = ""  # words whose turn is not written down whole (whole_turn)
        self.user_speaking, self.agent_state, self.shown = False, "idle", None
        self.away = False  # the computer that hears and speaks is looked for
        self.spoke_over = False  # the user started over the agent: their next words are a talk-over
        self.echoing = True  # the page's browser does not cancel the agent's voice yet
        self.echo_timer: asyncio.TimerHandle | None = None
        self.echo = ""  # the line it may have heard at the start of the user's last utterance
        self.listening = asyncio.Event()  # the agent is in voice mode: words may go to it
        self.busy = False  # the agent works
        self.lines: asyncio.Queue[Line] = asyncio.Queue()  # what the agent said, not yet played
        self.unheard: list[Line] = []  # the line being said, or cut and not yet told to the agent
        self.left_out: list[str] = []  # what somebody else said since the user's last words (Only My Voice)
        self.preparing = False  # a line is on its way to the speaker, not heard yet
        self.floor = asyncio.Event()  # the user is quiet and their turn is over: a line may play
        self.floor.set()
        self.floor_timer: asyncio.TimerHandle | None = None

    # -- events: one ordered queue to the Engine ------------------------------------

    def event(self, event: str, payload: dict, turn_id: str | None = None) -> None:
        self.send(
            "events",
            {
                "event": event,
                "generation": self.generation,
                "turn_id": turn_id,
                "payload": payload,
            },
        )

    def send(self, path: str, body: dict) -> None:
        self.outbox.put_nowait((path, body))
        if self.pump is None:
            self.pump = asyncio.create_task(self._pump(), name="voice-events")

    async def _pump(self) -> None:
        while True:
            path, body = await self.outbox.get()
            try:
                await self.poster.post(path, body)
            finally:
                self.outbox.task_done()

    async def drain(self, timeout: float = 5.0) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self.outbox.join(), timeout)

    def state(self, state: str, detail: str = "", **extra) -> None:
        self.event("voice.state", {"state": state, "detail": detail, **extra})

    def metric(self, stage: str, ms, turn_id: str | None = None) -> None:
        if ms is not None:
            self.event("voice.metrics", {"stage": stage, "ms": round(ms)}, turn_id)

    def error(self, code, message, retryable=False, turn_id=None) -> None:
        self.event(
            "voice.error",
            {"code": code, "message": message, "retryable": retryable},
            turn_id,
        )

    # -- startup --------------------------------------------------------------------

    async def wait_ready(self) -> None:
        """Mirror the service's one readiness snapshot until models are ready."""
        last = None
        deadline = time.monotonic() + READY_TIMEOUT_S
        while time.monotonic() < deadline and not self.stopping.is_set():
            ready = await self.adapter.readiness(self.binding.owner_id)
            if ready.state == "ready":
                return
            if ready.state == "resource_shortage":  # a model ran out of memory
                self.state("resource_shortage", ready.detail, retryable=ready.retryable)
                raise AdapterError("resource_shortage", ready.detail, ready.retryable)
            if ready.state == "error":  # includes "Parakeet is not selected"
                self.error("models_not_ready", ready.detail, ready.retryable)
                raise AdapterError("models_not_ready", ready.detail, ready.retryable)
            key = (ready.state, ready.bytes_done, ready.detail)
            if key != last:
                last, deadline = key, time.monotonic() + READY_TIMEOUT_S
                print("WORKER_WAITING", flush=True)  # the engine waits on
                if ready.state == "downloading":
                    self.state(
                        "downloading",
                        ready.detail,
                        model=ready.model,
                        bytes_done=ready.bytes_done,
                        bytes_total=ready.bytes_total,
                    )
                else:
                    self.state("starting", ready.detail)
            await asyncio.sleep(READINESS_POLL_S)
        raise AdapterError(
            "models_not_ready", "Voice models did not become ready", True
        )

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        signals = (signal.SIGTERM, signal.SIGINT)
        for sig in signals:
            loop.add_signal_handler(sig, self.stopping.set)  # SIGTERM is the stop path
        orphaned = asyncio.create_task(self._stop_when_orphaned(os.getppid()))
        try:
            await self._run()
        finally:
            orphaned.cancel()
            for sig in signals:
                loop.remove_signal_handler(sig)

    async def _stop_when_orphaned(self, engine_pid: int) -> None:
        # An Engine that dies without stopping us (crash, SIGKILL) never sends the
        # SIGTERM: we are handed to launchd or init instead, and stop the same way.
        while os.getppid() == engine_pid:
            await asyncio.sleep(PARENT_POLL_S)
        self.stopping.set()

    async def _run(self) -> None:
        cfg = self.config
        try:
            self.state("starting", "Preparing voice models")
            await self.wait_ready()
            self.state("starting", "Loading turn detection")
            self.models = self.models or await asyncio.to_thread(load_models)
            self.adapter.on_lost, self.adapter.on_away = self._lost, self._away
            await self.adapter.acquire(cfg.voice_session_id)
            await self.room.connect(cfg.livekit_url, cfg.worker_token)
            self.agent = KollabAgent(self)
            self.session = self.build_session()
            await self.room.attach(self.session, self.agent)
            print("WORKER_READY -", flush=True)
            self.state("listening")
            self.listener = asyncio.create_task(self._listen(), name="voice-listener")
            self.talker = asyncio.create_task(self._talk(), name="voice-talker")
            self.greeting_task = asyncio.create_task(
                self.greet(), name="voice-greeting"
            )
            self.room.on_join(self._joined)
            waits = [
                asyncio.create_task(self.stopping.wait()),
                asyncio.create_task(self.room.closed.wait()),
            ]
            try:
                await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in waits:
                    task.cancel()
        except AdapterError:
            raise  # already reported as voice.error
        except Exception as exc:
            self.error("worker_failed", f"{type(exc).__name__}: {exc}")
            raise
        finally:
            await self.shutdown()

    def _lost(self, code: str = "not_owner", message: str = "Voice is active in another chat") -> None:
        """Another chat took voice: end here, or this page goes on showing that Kollab hears it (#3627).

        Or the computer that hears and speaks is gone (#904)."""
        self.error(code, message, code != "not_owner")
        self.stopping.set()

    def _away(self, detail: str | None) -> None:
        """The computer that hears and speaks is out of reach, or it is back."""
        self.away, self.shown = detail is not None, None
        if detail:
            self.state("starting", detail)
        else:
            self._show()

    def build_session(self) -> AgentSession:
        session = AgentSession(
            vad=self.models.vad,
            stt=SpeechSTT(self),
            llm=None,
            tts=SpeechTTS(self),
            turn_handling=turn_handling(self.models.turn_detection, self.endpointing),
            tts_text_transforms=[],  # the Engine already speech-formats each sentence
            # LiveKit's own guard hands Parakeet silence for 3 s, so words said over the
            # first line are lost. _guard keeps the line up without that.
            aec_warmup_duration=None,
        )
        session.on("user_state_changed", self._user_state)
        session.on("agent_state_changed", self._agent_state)
        session.on("close", lambda *_: self.stopping.set())
        return session

    async def greet(self) -> None:
        await self.room.wait_participant()
        await self.listening.wait()
        try:
            await self.kollab.send(self._body(str(uuid.uuid4()), "", kind="greeting"))
        except EngineError as exc:
            log.warning("Greeting failed: %s", exc.code)
            self.error("greeting_failed", str(exc), True)

    # -- session state -> Engine ----------------------------------------------------

    def _user_state(self, event) -> None:
        self.user_speaking = event.new_state == "speaking"
        if self.floor_timer is not None:
            self.floor_timer.cancel()
            self.floor_timer = None
        if self.user_speaking:
            self.floor.clear()
            self.echo = ""
            if self.agent_state == "speaking":
                # Also while the line cannot be cut (_guard): a yes in it never answers
                # what the line asks (it was not heard whole).
                self.spoke_over = True
                if self.echoing and self.unheard:
                    self.echo = " ".join(self.unheard[-1].sentences)
        elif not self.floor.is_set():
            # Their words give the floor back (user_said). A cough has none.
            self.floor_timer = asyncio.get_running_loop().call_later(
                self.endpointing["max_delay"] + 0.5, self._no_words
            )
        self._show()

    def _no_words(self) -> None:
        self.spoke_over = False
        self.floor.set()

    def _agent_state(self, event) -> None:
        self.agent_state = event.new_state
        if self.agent_state == "speaking":
            self.preparing = False
        self._guard()
        self._show()

    def _guard(self) -> None:
        """Noise does not cut a line while the agent's voice still comes back; words do."""
        if self.echoing and self.agent_state == "speaking":
            self._may_cut(False)
            if self.echo_timer is None:
                self.echo_timer = asyncio.get_running_loop().call_later(ECHO_S, self._learned)

    def _learned(self) -> None:
        self.echoing = False
        if self.echo_timer is not None:
            self.echo_timer.cancel()
            self.echo_timer = None
        self._may_cut(True)

    def _may_cut(self, value: bool) -> None:
        """Whether the line being said can be interrupted."""
        handle = self.unheard[-1].handle if self.unheard else None
        if handle is not None and not handle.interrupted:
            handle.allow_interruptions = value

    def _joined(self) -> None:
        self._learned()
        self.echoing = True  # a new page: its browser has not heard the agent
        self._guard()
        # A page that comes back (a reload) shows "Connecting" until it hears the
        # room's state, which its joining does not change; the first join's greeting does.
        if self.greeting_task is not None and self.greeting_task.done():
            self.shown = None
            self._show()

    def _show(self) -> None:
        if self.away:
            return
        if self.user_speaking:
            now = "hearing"
        elif self.agent_state == "speaking":
            now = "speaking"
        elif self.busy or self.preparing or not self.lines.empty():
            now = "thinking"
        else:
            now = "listening"
        if now != self.shown:
            self.shown = now
            self.state(now)

    # -- nodes call these -----------------------------------------------------------

    async def transcribe(self, samples) -> tuple[str, str | None]:
        """One utterance to the single Parakeet owner."""
        echo, self.echo = self.echo, ""
        async with self.writing:
            text, language = await self._transcribe(samples, echo)
            self.wrote = bool(text)
        if text:
            self._may_cut(True)
        return text, language

    async def whole_turn(self, words: str) -> str:
        """The user's turn, once all of it is written down; "" while more of it comes.

        LiveKit ends a turn on the words it has. After a pause the second half can still be
        with Parakeet (a busy computer): it ends a turn of its own, which takes these words
        along, so one sentence stays one message (#3501).
        """
        self.kept = " ".join(filter(None, (self.kept, words)))
        if self.writing.locked():
            async with self.writing:
                if self.wrote:
                    return ""
        words, self.kept = self.kept, ""
        return words

    async def _transcribe(self, samples, echo: str = "") -> tuple[str, str | None]:
        if self.stopping.is_set():
            return "", None
        pieces, language, stt_ms = [], None, 0
        frames = rebatch(_single(AudioFrame(1, STT_RATE, samples)))
        try:
            async for event in self.adapter.transcribe(self.binding, frames):
                if event.kind == "speaker_rejected":
                    if not echo:  # else it most likely was the agent's own voice
                        self.left_out = [*self.left_out, event.text][-event.keep :]
                        self.error("speaker_rejected", "Kollab left out a line that did not sound like you.")
                elif event.kind == "transcript" and event.text:
                    if echo and echoes(event.text, echo):
                        continue
                    pieces.append(event.text)
                    language = event.language or language
                    stt_ms += event.stt_ms or 0
        except AdapterError as exc:
            if not self.stopping.is_set():
                self.error(exc.code, str(exc), exc.retryable)
            return "", None
        self.stt_ms, self.language = stt_ms or None, language
        return " ".join(pieces), language

    def first_audio(self) -> None:
        turn = self.turn
        if turn is not None and turn.answered and not turn.heard_audio:
            turn.heard_audio = True
            self.metric("first_audio", turn.elapsed_ms(), turn.id)

    # -- the user's words -> the agent ------------------------------------------------

    async def user_said(self, text: str) -> None:
        """The user's turn is over: their words go to the agent, with what they talked over."""
        if not text or self.stopping.is_set():
            return
        heard, missed = self._talked_over()
        talk_over, self.spoke_over = self.spoke_over or bool(missed), False
        left_out, self.left_out = self.left_out, []
        turn = self.turn = Turn(str(uuid.uuid4()), time.monotonic())
        self.metric("stt", self.stt_ms, turn.id)
        self.stt_ms = None
        try:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.listening.wait(), AGENT_AWAY_S)
            if not self.listening.is_set():
                raise EngineError("agent_away", "The agent is not running.", True)
            await self.kollab.send(
                self._body(turn.id, text, talk_over=talk_over, heard=heard, missed=missed, left_out=left_out)
            )
        except EngineError as exc:
            if not self.stopping.is_set():
                self.error(exc.code, str(exc), exc.retryable, turn.id)
        finally:
            if not self.user_speaking:
                self.floor.set()
            self._show()

    def _talked_over(self) -> tuple[str, str]:
        """What the user heard of the line they cut, and all that they did not hear: its
        rest, and every line waiting behind it. None of that is said later: the agent is
        told, and says again what still matters."""
        while not self.lines.empty():
            self.unheard.append(self.lines.get_nowait())
        heard, missed = "", []
        for line in self.unheard:
            line.dropped = True
            if line.handle is not None and not line.handle.done():
                line.handle.interrupt(force=True)
            part, rest = line.split()
            heard = heard or part
            missed.append(rest)
        self.unheard.clear()
        return heard, " ".join(filter(None, missed))

    def _body(self, turn_id: str, text: str, **how) -> dict:
        return {
            "transcript_id": str(uuid.uuid4()),
            "voice_session_id": self.config.voice_session_id,
            "turn_id": turn_id,  # the Engine takes canonical UUIDs only
            "generation": self.generation,
            "speaker": "user",
            "revision": 1,
            "final": True,
            "display_text": text,
            "spoken_text": None,
            "language": self.language if text else None,
            "observed_at_utc_ms": int(time.time() * 1000),
            **how,
        }

    # -- the agent's lines -> the user ------------------------------------------------

    async def _listen(self) -> None:
        """Read what the agent says for as long as the room lives."""
        while True:
            try:
                async with contextlib.aclosing(self.kollab.speech()) as said:
                    async for item in said:
                        self.listening.set()
                        self._heard_from_agent(item)
            except EngineError as exc:  # the user is told when they talk to nobody (user_said)
                log.warning("The agent's line broke: %s", exc)
            self.listening.clear()
            self.busy = False
            self._show()
            await asyncio.sleep(RECONNECT_S)

    def _heard_from_agent(self, item: dict) -> None:
        if "busy" in item:
            self.busy = bool(item["busy"])
            self._show()
        if sentences := item.get("say"):
            turn = self.turn
            if turn is not None and not turn.answered:
                turn.answered = True
                self.metric("llm_first_token", turn.elapsed_ms(), turn.id)
            self.lines.put_nowait(Line(sentences))

    async def _talk(self) -> None:
        """Say the agent's lines one at a time, whenever the floor is ours."""
        while True:
            await self.floor.wait()
            line = await self.lines.get()
            self.unheard.append(line)
            await self.floor.wait()  # the user may have started while no line was there
            if line.dropped:
                continue
            turn = self.turn
            self.preparing = True
            try:
                line.handle = self.session.say(line.text(), allow_interruptions=True)
                await line.handle.wait_for_playout()
            except Exception as exc:
                log.warning("A line was not said: %s", type(exc).__name__)
                continue
            finally:
                self.preparing = False
                self._show()
            if turn is not None and turn is self.turn and turn.heard_audio:
                self.metric("total_turn", turn.elapsed_ms(), turn.id)
                self.turn = None  # answered: later lines are no measure of it
            if not line.handle.interrupted and line in self.unheard:
                self.unheard.remove(line)

    async def shutdown(self) -> None:
        self.stopping.set()
        # The listener's stream closes here: the agent's voice mode ends, its work goes on.
        tasks = [t for t in (self.greeting_task, self.listener, self.talker) if t is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        # The service first: fence so no older stream of this room listens or speaks
        # past this point, then give the lease back. The Engine sends SIGKILL 3 s after
        # SIGTERM and LiveKit's own teardown can take 2 s, so it goes last and bounded.
        await self.adapter.fence(
            RoomBinding(
                self.binding.owner_id,
                self.binding.voice_session_id,
                self.generation + 1,
            )
        )
        await self.adapter.cancel(self.binding)
        await self.adapter.release()
        if self.session:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.session.aclose(), 2)
        await self.kollab.close()
        await self.room.close()
        await self.drain(1.0)
        if self.pump:
            self.pump.cancel()


def speech_for(config: WorkerConfig, kollab: AgentClient):
    """Who hears and speaks: a server, another computer, or the voice service of this one."""
    if config.server:
        return ServerSpeech(SpeechServer(**config.server))
    return FarSpeech(kollab.link, config.computer) if config.computer else SpeechAdapter()


async def amain() -> None:
    logging.basicConfig(level=logging.INFO)
    config = WorkerConfig.from_json(sys.stdin.buffer.read())
    kollab = AgentClient(config)
    worker = Worker(config, LiveKitRoom(), speech_for(config, kollab), EnginePoster(config), kollab)
    await worker.run()


def main() -> None:
    try:
        asyncio.run(amain())
    except AdapterError as exc:
        # Already reported to the Engine (voice.error, or the resource_shortage state);
        # this line is the reason a start that never joined gives (voice_livekit._read_ready).
        kind = "WORKER_SHORTAGE" if exc.code == "resource_shortage" else "WORKER_ERROR"
        print(f"{kind} {exc}", flush=True)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
