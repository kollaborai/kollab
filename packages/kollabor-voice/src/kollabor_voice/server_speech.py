"""Hearing and speaking on a server (#3685), with the methods of SpeechAdapter. speech_server.py asks it."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import aiohttp
import numpy as np
from livekit import rtc

from .control import prepare_root, service_root
from .speech_adapter import AdapterError, AudioFrame, RoomBinding, SpeechReadiness, SttEvent
from .speech_server import SPEAK_RATE, ServerError, SpeechServer, hear, session, speak

LOOK_S = 1.0


def _said(problem: ServerError) -> AdapterError:
    return AdapterError("voice_server", str(problem), problem.retryable)


async def _sentence(http: aiohttp.ClientSession, server: SpeechServer, text: str) -> AsyncIterator[bytes]:
    """All of it at SPEAK_RATE, with one resampler: with one for each piece the seams can be heard."""
    steady = None
    async with contextlib.aclosing(speak(http, server, text)) as sounds:
        async for rate, sound in sounds:
            if rate == SPEAK_RATE:
                yield sound
                continue
            steady = steady or rtc.AudioResampler(rate, SPEAK_RATE)
            for frame in steady.push(bytearray(sound)):
                yield bytes(frame.data)
    for frame in steady.flush() if steady else ():
        yield bytes(frame.data)


class ServerSpeech:
    def __init__(self, server: SpeechServer, root: Path | None = None):
        self.server = server
        self.path = (root or service_root()) / "server-talk"
        self.on_lost: Callable[[], None] | None = None  # another chat took voice
        self.on_away: Callable[[str | None], None] | None = None  # never: each line says it when nobody answers
        self.http: aiohttp.ClientSession | None = None
        self.looking: asyncio.Task | None = None

    async def readiness(self, owner_id: str = "") -> SpeechReadiness:
        return SpeechReadiness("ready")

    async def acquire(self, voice_session_id: str) -> None:
        """The newest talk of this computer has voice, as with the voice service. Its name is in a file."""
        prepare_root(self.path.parent)
        self.path.write_text(voice_session_id)
        self.http = session()
        self.looking = asyncio.create_task(self._look(voice_session_id), name="voice-server-newest")

    async def _look(self, mine: str) -> None:
        while self._newest() in (mine, None):
            await asyncio.sleep(LOOK_S)
        if self.on_lost:
            self.on_lost()

    def _newest(self) -> str | None:
        with contextlib.suppress(OSError):
            return self.path.read_text() or None  # empty while another one writes it
        return None

    async def release(self) -> None:
        if self.looking:
            self.looking.cancel()
            await asyncio.gather(self.looking, return_exceptions=True)
        if self.http:
            await self.http.close()

    async def fence(self, binding: RoomBinding) -> None:
        """Nothing to stop there: a line or a sentence is over with its connection, and the room ends those."""

    async def cancel(self, binding: RoomBinding, stream_id: int | None = None) -> None:
        """The same."""

    async def transcribe(self, binding: RoomBinding, frames: AsyncIterator[AudioFrame]) -> AsyncIterator[SttEvent]:
        samples = np.concatenate([frame.samples async for frame in frames])
        sound, start, again = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes(), time.monotonic(), True
        while True:
            try:
                text, language = await hear(self.http, self.server, sound)
                break
            except ServerError as exc:
                if not (again and exc.lost):
                    raise _said(exc) from exc
                again = False  # a connection that was kept for the next line can be closed there by now
        if text:
            yield SttEvent("transcript", text, language, stt_ms=round(1000 * (time.monotonic() - start)))

    async def synthesize(self, binding: RoomBinding, text: str, cancel: asyncio.Event) -> AsyncIterator[AudioFrame]:
        sequence, again = 0, True
        while not cancel.is_set():
            try:
                async with contextlib.aclosing(_sentence(self.http, self.server, text)) as sounds:
                    async for sound in sounds:
                        if cancel.is_set():
                            return
                        sequence += 1
                        yield AudioFrame(sequence, SPEAK_RATE, np.frombuffer(sound, "<i2").astype(np.float32) / 32768)
                return
            except ServerError as exc:
                if sequence or not (again and exc.lost):
                    raise _said(exc) from exc
                again = False
