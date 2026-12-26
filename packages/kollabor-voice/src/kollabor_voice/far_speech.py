"""Hearing and speaking on another of the person's computers (#904), with the methods of SpeechAdapter.

The other end is speech_link.py, which also says what the messages are. One WebSocket carries the whole talk. When it
breaks, a new link is asked for: a line that was not written down yet is sent again, and a sentence that was being
spoken ends there.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
from collections.abc import AsyncIterator, Awaitable, Callable

import aiohttp
import numpy as np

from .audio_ipc import STT_RATE
from .control import VOICE_STARTING
from .opus import Unpacker, pack
from .speech_adapter import (
    AdapterError,
    AudioFrame,
    RoomBinding,
    SpeechReadiness,
    SpeechStats,
    SttEvent,
)
from .speech_link import BEAT_S, NUMBER

log = logging.getLogger(__name__)

HEAR_BITS = 16_000  # enough for Parakeet and for the match of a voice, and four seconds cross in one piece
SPEAK_RATE = 24_000
AWAY_S = 2.0  # the person reads nothing about a shorter break
GONE_S = 20.0  # that computer does not come back: the talk ends
AGAIN_S = 1.0


class _LinkBroke(Exception):
    pass


class FarSpeech:
    def __init__(self, link: Callable[[], Awaitable[str]], computer: str):
        self.link, self.computer = link, computer  # link() is the path of the socket of a new link, or an AdapterError
        self.ready = SpeechReadiness("starting", f"Connecting to {computer}")
        self.stats = SpeechStats()
        self.on_lost: Callable[..., None] | None = None  # voice is over: (code, message), or a newer talk took it
        self.on_away: Callable[[str | None], None] | None = None  # what to show during a break, and None after it
        self.session: str | None = None
        self.since: float | None = None  # when this talk began, by the other computer's clock
        self.away: str | None = None
        self.until = 0.0  # when it counts as gone, unless something comes from there
        self.ws: aiohttp.ClientWebSocketResponse | None = None
        self.linked, self.over = asyncio.Event(), asyncio.Event()
        self.problem: AdapterError | None = None  # why it is over
        self.answers: dict[int, asyncio.Queue] = {}  # a line or a sentence -> what came for it
        self.talking: asyncio.Future | None = None
        self.numbers = itertools.count(1)
        self.keeper: asyncio.Task | None = None

    # --- the link ---

    async def _keep_linked(self) -> None:
        loop, notice, off = asyncio.get_running_loop(), None, 0
        self.until = loop.time() + GONE_S
        while loop.time() < self.until:
            notice = notice or loop.call_later(AWAY_S, self._away, f"Looking for {self.computer}")
            try:
                async with asyncio.timeout_at(self.until):
                    path = await self.link()
                async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=path)) as http:
                    async with asyncio.timeout_at(self.until):
                        ws = await http.ws_connect("http://voice/link", heartbeat=BEAT_S, max_msg_size=0)
                    async with ws:
                        notice = notice.cancel()
                        self._away(None)
                        await self._follow(ws)
            except AdapterError as exc:
                if exc.code == VOICE_STARTING:
                    self.until = loop.time() + GONE_S
                    self.ready = SpeechReadiness("starting", str(exc))
                elif not exc.retryable or (off and not self.session):
                    return self._end(exc)  # nobody talks yet, so nobody waits for a computer that is off
                off += exc.code == "computer_away"  # once can be old news: the engine looks for it again after that
            except (aiohttp.ClientError, OSError, TimeoutError) as exc:
                log.info("The link to the other computer broke: %s", type(exc).__name__)
            await asyncio.sleep(AGAIN_S)
        again = " any more" if self.session else ""
        self._end(AdapterError("computer_gone", f"{self.computer} does not answer{again}.", True))

    def _away(self, detail: str | None) -> None:
        """What the person reads during a break of a talk, and that it is over."""
        if self.session and self.on_away and detail != self.away:
            self.on_away(detail)
        self.away = detail

    async def _follow(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        """Take what comes, until the link breaks."""
        self.ws = ws
        try:
            if self.session:
                await self._ask_to_talk()
            else:
                self.linked.set()
            async for message in ws:
                self.until = asyncio.get_running_loop().time() + GONE_S
                if message.type is aiohttp.WSMsgType.BINARY:
                    self._answer(NUMBER.unpack_from(message.data)[0], ("sound", message.data[NUMBER.size :]))
                elif message.type is aiohttp.WSMsgType.TEXT:
                    self._take(message.json())
        finally:
            self.ws = None
            self.linked.clear()
            for queue in self.answers.values():
                queue.put_nowait(None)

    def _take(self, message: dict) -> None:
        kind, number = message.pop("type"), message.pop("id", None)
        if number is not None:
            self._answer(number, (kind, message))
        elif kind == "state":
            self.ready = SpeechReadiness(**message)
        elif kind == "talking":
            self.since = message["since"]
            self.linked.set()
            if self.talking and not self.talking.done():
                self.talking.set_result(None)
        elif kind == "lost":
            self._end(None)
        elif kind == "error" and self.talking and not self.talking.done():
            self.talking.set_exception(AdapterError(**message))
        elif kind == "error" and message["code"] == "superseded":
            self._end(None)  # somebody else started a talk during the break

    def _answer(self, number: int, what) -> None:
        if queue := self.answers.get(number):
            queue.put_nowait(what)

    def _end(self, problem: AdapterError | None) -> None:
        """No more voice from that computer. Without a problem: a newer talk has it."""
        self.problem = problem or AdapterError("not_owner", "Voice is active in another chat")
        self.ready = SpeechReadiness("error", str(self.problem), retryable=self.problem.retryable)
        self.over.set()
        if self.talking and not self.talking.done():
            self.talking.set_exception(self.problem)
        if self.session and self.on_lost:
            self.on_lost(self.problem.code, str(self.problem))

    async def _until_linked(self) -> aiohttp.ClientWebSocketResponse:
        waits = [asyncio.ensure_future(event.wait()) for event in (self.linked, self.over)]
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in waits:
                task.cancel()
        if self.over.is_set():
            raise AdapterError(self.problem.code, str(self.problem), self.problem.retryable)
        return self.ws

    async def _ask_to_talk(self) -> None:
        await self.ws.send_json({"type": "talk", "session": self.session, "since": self.since})

    @contextlib.asynccontextmanager
    async def _asked(self, send):
        """Send something with a number of its own, and follow what comes back for it."""
        number, queue = next(self.numbers), asyncio.Queue()
        self.answers[number] = queue
        try:
            ws = await self._until_linked()
            try:
                await send(ws, number)
            except (ConnectionError, AttributeError) as exc:  # it broke just now
                raise _LinkBroke from exc
            yield number, queue
        finally:
            del self.answers[number]

    # --- what a room asks for ---

    async def readiness(self, owner_id: str = "") -> SpeechReadiness:
        if self.keeper is None:
            self.keeper = asyncio.create_task(self._keep_linked(), name="voice-far-link")
        return self.ready

    async def acquire(self, voice_session_id: str) -> None:
        self.session, self.talking = voice_session_id, asyncio.get_running_loop().create_future()
        if self.ws is not None:
            with contextlib.suppress(ConnectionError):
                await self._ask_to_talk()  # else the next link asks
        await self.talking

    async def release(self) -> None:
        self.session = None
        if self.keeper:
            self.keeper.cancel()
            await asyncio.gather(self.keeper, return_exceptions=True)

    async def fence(self, binding: RoomBinding) -> None:
        await self.cancel(binding)

    async def cancel(self, binding: RoomBinding, stream_id: int | None = None) -> None:
        for number in [stream_id] if stream_id else list(self.answers):
            if self.ws is not None:
                with contextlib.suppress(ConnectionError):
                    await self.ws.send_json({"type": "stop", "id": number})

    async def transcribe(self, binding: RoomBinding, frames: AsyncIterator[AudioFrame]) -> AsyncIterator[SttEvent]:
        samples = np.concatenate([frame.samples async for frame in frames])
        packed = await asyncio.to_thread(pack, samples, STT_RATE, HEAR_BITS)

        def send(ws, number):
            return ws.send_bytes(NUMBER.pack(number) + packed)

        while True:
            try:
                async with self._asked(send) as (_, queue):
                    events = await self._written_down(queue)
            except _LinkBroke:
                continue
            for event in events:
                yield event
            return

    async def _written_down(self, queue: asyncio.Queue) -> list[SttEvent]:
        """All of a line, or nothing: half of it would come twice when the line is sent again."""
        events = []
        while (answer := await queue.get()) is not None:
            kind, body = answer
            if kind == "heard":
                events.append(SttEvent("transcript", body["text"], body["language"], stt_ms=body["stt_ms"]))
            elif kind == "left_out":
                events.append(SttEvent("speaker_rejected", body["text"], keep=body["keep"]))
            elif kind == "error":
                raise AdapterError(**body)
            else:
                return events
        raise _LinkBroke

    async def synthesize(self, binding: RoomBinding, text: str, cancel: asyncio.Event) -> AsyncIterator[AudioFrame]:
        self.stats, sequence = SpeechStats(), 0

        def say(ws, number):
            return ws.send_json({"type": "speak", "id": number, "text": text})

        while not cancel.is_set():
            unpacker = Unpacker(SPEAK_RATE)
            try:
                async with self._asked(say) as (number, queue):
                    while answer := await self._next(queue, cancel):
                        kind, body = answer
                        if kind == "error":
                            raise AdapterError(**body)
                        samples = await asyncio.to_thread(unpacker.push, body) if kind == "sound" else unpacker.end()
                        if len(samples):
                            sequence += 1
                            yield AudioFrame(sequence, SPEAK_RATE, samples)
                        if kind == "end":
                            self.stats = SpeechStats(**body)
                            return
                    await self.cancel(binding, number)
            except _LinkBroke:
                if sequence:
                    return  # some of it was heard: it ends here

    async def _next(self, queue: asyncio.Queue, cancel: asyncio.Event) -> tuple | None:
        """What comes next for a sentence, or None when nobody listens to it any more."""
        item, stop = asyncio.ensure_future(queue.get()), asyncio.ensure_future(cancel.wait())
        try:
            await asyncio.wait({item, stop}, return_when=asyncio.FIRST_COMPLETED)
            if stop.done():
                return None
            if item.result() is None:
                raise _LinkBroke
            return item.result()
        finally:
            item.cancel()
            stop.cancel()
