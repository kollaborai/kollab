"""The voice service's end of a talk whose room is on another of the person's computers (#904).

The other end is far_speech.py. One WebSocket on link.sock carries the whole talk. Kollab's network brings it here,
sealed, and only for computers that may (plugins/hub/network_attach.py). It can do what a room on this computer can:
have a line written down and a sentence spoken, while it holds the service's one lease.
docs/specs/issue-904-voice-runs-on.md

Sound is a binary message: the number of the line or the sentence in four bytes, then what opus.py made of it. The rest
is JSON:

  room  {"type": "talk", "session", "since"}  this talk hears and speaks from now on. Answer: "talking" with "since"
  room  number, sound                         a line to write down. Answers: "heard" and "left_out", then "end"
  room  {"type": "speak", "id", "text"}       Answers: number, sound, as it is made, then "end"
  room  {"type": "stop", "id"}                nobody listens to this sentence any more
  here  {"type": "state", ...}                how far the models are, until they are ready
  here  {"type": "error", "id", "code", "message", "retryable"}
  here  {"type": "lost"}                      a newer talk hears and speaks here
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import struct
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from aiohttp import WSCloseCode, WSMsgType, web

from .audio_ipc import STT_RATE
from .client import VoiceClient
from .control import VoiceError, link_socket_path, want_setup
from .opus import Packer, unpack
from .speech_adapter import AdapterError, AudioFrame, RoomBinding, SpeechAdapter

log = logging.getLogger(__name__)

NUMBER = struct.Struct(">I")
SPEAK_BITS = 40_000
MAX_MESSAGE = 1024 * 1024  # about five minutes of one spoken line
STATE_POLL_S = 1.0
BEAT_S = 10.0  # an end that does not answer this often is gone


class SpeechLink:
    def __init__(self, root: Path, adapter: Callable[[], SpeechAdapter] | None = None):
        self.root, self.runner, self.talks = root, None, set()
        self.adapter = adapter or (lambda: SpeechAdapter(VoiceClient(root)))

    async def start(self) -> None:
        path = link_socket_path(self.root)
        path.unlink(missing_ok=True)
        app = web.Application()
        app.router.add_get("/link", self.handle)
        self.runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
        await self.runner.setup()
        await web.UnixSite(self.runner, str(path)).start()
        os.chmod(path, 0o600)

    async def close(self) -> None:
        for ws in list(self.talks):
            await ws.close(code=WSCloseCode.GOING_AWAY)
        if self.runner:
            await self.runner.cleanup()
        link_socket_path(self.root).unlink(missing_ok=True)

    async def handle(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=BEAT_S, max_msg_size=MAX_MESSAGE)
        await ws.prepare(request)
        self.talks.add(ws)
        try:
            await _Talk(ws, self.adapter()).run()
        finally:
            self.talks.discard(ws)
        return ws


class _Talk:
    def __init__(self, ws: web.WebSocketResponse, speech: SpeechAdapter):
        self.ws, self.speech = ws, speech
        self.binding = RoomBinding("link", "", 1)
        self.jobs: set[asyncio.Task] = set()
        self.stops: dict[int, asyncio.Event] = {}  # one for each sentence that is being spoken

    async def run(self) -> None:
        self.job(None, self.states())
        try:
            async for message in self.ws:
                if message.type is WSMsgType.BINARY and len(message.data) > NUMBER.size:
                    number = NUMBER.unpack_from(message.data)[0]
                    self.job(number, self.hear(number, message.data[NUMBER.size :]))
                elif message.type is WSMsgType.TEXT:
                    self.asked(message.json())
        finally:
            for task in self.jobs:
                task.cancel()
            await asyncio.gather(*self.jobs, return_exceptions=True)
            await self.speech.release()

    def asked(self, message: dict) -> None:
        kind, number = message.get("type"), message.get("id")
        if kind == "talk":
            self.job(None, self.talk(str(message["session"]), message.get("since")))
        elif kind == "speak":
            self.stops[number] = asyncio.Event()
            self.job(number, self.speak(number, str(message["text"])))
        elif kind == "stop" and number in self.stops:
            self.stops[number].set()

    def job(self, number: int | None, work) -> None:
        task = asyncio.create_task(self.answer(number, work))
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)

    async def answer(self, number: int | None, work) -> None:
        try:
            return await work
        except (AdapterError, VoiceError) as exc:
            problem = {"code": exc.code, "message": str(exc), "retryable": getattr(exc, "retryable", False)}
        except ConnectionError:
            return  # the room is gone, and run() ends
        except Exception:
            log.exception("A talk from another computer failed")
            problem = {"code": "internal_error", "message": "Voice failed on this computer.", "retryable": True}
        await self.tell("error", number, **problem)

    async def tell(self, kind: str, number: int | None = None, **body) -> None:
        with contextlib.suppress(ConnectionError):
            await self.ws.send_json({"type": kind, **({} if number is None else {"id": number}), **body})

    async def states(self) -> None:
        last = None
        while last is None or last.state != "ready":
            want_setup(self.speech.client.root)  # a service that nobody waits for ends while it loads its models
            now = await self.speech.readiness()
            if now != last:
                last = now
                await self.tell("state", **asdict(now))
            await asyncio.sleep(STATE_POLL_S)

    async def talk(self, session: str, since: float | None) -> None:
        """`since`: when this talk began, by this computer's clock. After a break it must not win from a newer talk."""
        since = since or time.time()
        self.binding = RoomBinding("link", session, 1)
        self.speech.on_lost = lambda: self.job(None, self.tell("lost"))
        await self.speech.acquire(session, since)
        await self.tell("talking", since=since)

    async def hear(self, number: int, packed: bytes) -> None:
        try:
            samples = await asyncio.to_thread(unpack, packed, STT_RATE)
        except ValueError as exc:
            raise AdapterError("invalid_audio", str(exc)) from exc

        async def line():
            yield AudioFrame(1, STT_RATE, samples)

        async for event in self.speech.transcribe(self.binding, line()):
            if event.kind == "transcript":
                await self.tell("heard", number, text=event.text, language=event.language, stt_ms=event.stt_ms)
            elif event.kind == "speaker_rejected":
                await self.tell("left_out", number, text=event.text, keep=event.keep)
        await self.tell("end", number)

    async def speak(self, number: int, text: str) -> None:
        packer, stop = None, self.stops[number]
        try:
            async with contextlib.aclosing(self.speech.synthesize(self.binding, text, stop)) as sound:
                async for frame in sound:
                    packer = packer or Packer(frame.sample_rate_hz, SPEAK_BITS)
                    await self.sound(number, packer.push(frame.samples))
            if packer:
                await self.sound(number, packer.end())
            await self.tell("end", number, **asdict(self.speech.stats))
        finally:
            del self.stops[number]

    async def sound(self, number: int, packed: bytes) -> None:
        if packed:
            await self.ws.send_bytes(NUMBER.pack(number) + packed)
