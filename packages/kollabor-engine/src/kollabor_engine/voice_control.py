"""Voice session control: events, routing glue and speech output for LiveKit rooms.

Wires EngineRuntimeHost and EngineSessionRouter into the live engine. A final
transcript enters the selected session through the router (ordinary admission
and PermissionManager) as a /turns call. What the agent says back, it says with
its speak tool: while a room's /speech stream is open the agent is in voice mode,
and each line it says goes down that stream as speech-ready sentences (#3506).
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import logging
import re
import time
from collections import deque
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlparse
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, ValidationError

from kollabor_agent.voice_admission import add_voice_admission_revoke_listener
from kollabor_rpc.errors import RpcError

from .voice_livekit import LiveKitRuntime
from .voice_runtime_host import EngineRuntimeHost, ResolvedVoiceTarget, RuntimeHostError
from .voice_session_router import EngineSessionRouter
from .voice_types import (
    CreateVoiceSessionRequest,
    JoinVoiceSessionRequest,
    StopVoiceSessionRequest,
    VoiceSessionBinding,
    VoiceSessionTicket,
    VoiceSessionView,
    VoiceTranscriptSnapshot,
)

logger = logging.getLogger(__name__)

OWNER_ID = "engine"
REPLAY_RING = 100
TERMINAL_SESSION_TTL_S = 60.0
MAX_TERMINAL_SESSIONS = 128
CHUNK_BYTES = 1500
VOICE_MODE_RENEW_S = 20.0  # the agent's voice mode ends by itself after 60 s (VoiceMode.LEASE_S)
SPEECH_KEEPALIVE_S = 15.0
SPEECH_GAP_S = 15.0  # a worker whose connection broke has this long to come back, and misses nothing
MAX_SPOKEN_CHARS = 600
MAX_NOTE_CHARS = 1000  # of a line the user talked over, heard and not heard
TERMINAL_STATES = {"stopped", "error", "resource_shortage"}
GREETING_INSTRUCTION = (
    "The user just turned voice on. Greet them briefly with the speak tool "
    "and ask what they want to talk about."
)
PROBLEM_LINE = "I ran into a problem. Please look at the screen."
_LOCAL_PROVIDERS = {"ollama", "lmstudio", "local", "mlx", "llamacpp"}


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


# --- speech ------------------------------------------------------------------


def format_for_speech(text: str) -> str:
    """Deterministic speakable form of visible text; display_text is untouched.

    The voice service applies the same spoken_form before any engine speaks,
    so the transcript's spoken_text is exactly what is heard.
    """
    from kollabor_voice.spoken_form import spoken_form

    out = spoken_form(text)
    if len(out) > MAX_SPOKEN_CHARS:
        cut = out[:MAX_SPOKEN_CHARS]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        out = cut[: end + 1] if end > 0 else cut
    return out


# A sentence ends at . ! ? (plus closing quotes) before whitespace, or at a blank line.
# ponytail: "Dr. Smith" cuts too; a pause there is harmless, a abbreviation list is not worth it.
_BOUNDARY = re.compile(r"(?<=[.!?])[\"')\]]*(?=\s)|\n\s*\n")


def spoken_sentences(line: str) -> list[str]:
    """What the voice says of one line, a sentence at a time; [] when nothing is left to say."""
    cuts = [0, *(match.end() for match in _BOUNDARY.finditer(line)), len(line)]
    spoken = (format_for_speech(line[start:end]) for start, end in zip(cuts, cuts[1:]))
    return [sentence for sentence in spoken if any(ch.isalnum() for ch in sentence)]


# --- disclosure ---------------------------------------------------------------


def llm_disclosure(profile: Any) -> tuple[bool, str | None]:
    """Whether the selected session's LLM sits behind a non-local URL."""
    provider = str(getattr(profile, "provider", "") or "").lower()
    url = next(
        (
            str(getattr(profile, n, "") or "")
            for n in ("base_url", "api_url", "endpoint", "url")
            if getattr(profile, n, "")
        ),
        "",
    )
    host = urlparse(url).hostname if url else None
    if host:
        if host == "localhost" or host.endswith(".localhost"):
            return False, host
        try:
            ip = ipaddress.ip_address(host)
            return not (ip.is_loopback or ip.is_private), host
        except ValueError:
            return True, host
    return provider not in _LOCAL_PROVIDERS, None


# --- session glue -------------------------------------------------------------


class RegistryTargetResolver:
    def __init__(self, registry: Callable[[], dict[str, Any]], settings: Any = None) -> None:
        self._registry = registry
        self._settings = settings

    async def resolve(
        self, owner_id: str, control_session_id: str, selected_thread_id: str | None
    ) -> ResolvedVoiceTarget:
        session = self._registry().get(control_session_id)
        if session is None:
            raise RuntimeHostError(
                "session_not_found", 404, "Voice session target was not found."
            )
        if not await asyncio.to_thread(lambda: session.alive):
            raise RuntimeHostError(
                "session_busy",
                409,
                "The selected session is not running.",
                retryable=True,
            )
        await session.voice_mode(None)  # an agent from an older Kollab says so before setup starts
        if selected_thread_id is not None and selected_thread_id not in getattr(
            session, "known_thread_ids", ()
        ):
            raise RuntimeHostError(
                "target_mismatch",
                409,
                "The selected thread does not belong to this session.",
            )
        daemon = getattr(session, "daemon", None)
        agent_id = session.agent or getattr(daemon, "agent_name", "") or "default"
        profile = getattr(session, "profile", None)
        settings = self._settings
        return ResolvedVoiceTarget(
            agent_id=agent_id,
            thread_id=selected_thread_id,
            voice_provider_profile_id=str(getattr(profile, "name", "") or "default"),
            voice_prompt_revision=(
                settings.prompt_revision(agent_id) if settings else "default"
            ),
            # ponytail: no lease epoch exists engine-side yet
            service_lease_epoch=0,
        )


class RegistrySessionLookup:
    def __init__(self, registry: Callable[[], dict[str, Any]]) -> None:
        self._registry = registry

    async def get_owned_session(self, owner_id: str, session_id: str) -> Any:
        return self._registry().get(session_id)


# --- events -------------------------------------------------------------------


class VoiceTranscriptChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transcript_id: str
    voice_session_id: str
    turn_id: str
    generation: int
    speaker: Literal["user", "assistant"]
    revision: int
    final: bool
    chunk_index: int
    chunk_count: int
    display_text_chunk: str
    spoken_text_chunk: str | None = None
    language: str | None = None
    observed_at_utc_ms: int


class WorkerEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: Literal["voice.state", "voice.transcript", "voice.metrics", "voice.error"]
    turn_id: str | None = None
    generation: int | None = None
    payload: dict[str, Any] = {}


def _split_bytes(text: str, size: int) -> list[str]:
    parts: list[str] = []
    current = ""
    for ch in text:
        if len((current + ch).encode()) > size:
            parts.append(current)
            current = ch
        else:
            current += ch
    parts.append(current)
    return parts


def transcript_chunks(snap: VoiceTranscriptSnapshot) -> list[dict[str, Any]]:
    display = _split_bytes(snap.display_text, CHUNK_BYTES)
    spoken = (
        _split_bytes(snap.spoken_text, CHUNK_BYTES)
        if snap.spoken_text is not None
        else []
    )
    count = max(len(display), len(spoken))
    return [
        VoiceTranscriptChunk(
            transcript_id=snap.transcript_id,
            voice_session_id=snap.voice_session_id,
            turn_id=snap.turn_id,
            generation=snap.generation,
            speaker=snap.speaker,
            revision=snap.revision,
            final=snap.final,
            chunk_index=i,
            chunk_count=count,
            display_text_chunk=display[i] if i < len(display) else "",
            spoken_text_chunk=(
                (spoken[i] if i < len(spoken) else "")
                if snap.spoken_text is not None
                else None
            ),
            language=snap.language,
            observed_at_utc_ms=snap.observed_at_utc_ms,
        ).model_dump(mode="json")
        for i in range(count)
    ]


def encode_cursor(voice_session_id: str, generation: int, sequence: int) -> str:
    raw = json.dumps(
        {"v": voice_session_id, "g": generation, "s": sequence}, separators=(",", ":")
    )
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(value: str) -> tuple[str, int, int]:
    try:
        data = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
        return str(data["v"]), int(data["g"]), int(data["s"])
    except ValueError, KeyError, TypeError:
        raise RuntimeHostError(
            "invalid_request", 400, "The event cursor is malformed."
        ) from None


class _Stream:
    def __init__(self, generation: int) -> None:
        self.generation = generation
        self.sequence = 0
        self.ring: deque[dict[str, Any]] = deque(maxlen=REPLAY_RING)


class VoiceEventHub:
    """Per-session replay ring (latest generation only) and live fan-out."""

    def __init__(self) -> None:
        self._streams: dict[str, _Stream] = {}
        self._subs: dict[str, set[asyncio.Queue[dict[str, Any] | None]]] = {}

    def publish(
        self,
        view: VoiceSessionView,
        event: str,
        payload: dict[str, Any],
        *,
        turn_id: str | None = None,
    ) -> dict[str, Any] | None:
        stream = self._streams.get(view.voice_session_id)
        if stream is None or view.generation > stream.generation:
            stream = self._streams[view.voice_session_id] = _Stream(view.generation)
        elif view.generation < stream.generation:
            return None  # stale callback
        stream.sequence += 1
        envelope = {
            "schema_version": 1,
            "event_id": str(uuid4()),
            "event": event,
            "control_session_id": view.control_session_id,
            "conversation_session_id": view.conversation_session_id,
            "voice_session_id": view.voice_session_id,
            "turn_id": turn_id,
            "generation": view.generation,
            "sequence": stream.sequence,
            "occurred_at_utc_ms": _now_ms(),
            "payload": payload,
        }
        stream.ring.append(envelope)
        for queue in list(self._subs.get(view.voice_session_id, ())):
            if queue.qsize() >= REPLAY_RING:
                # Slow reader: drop it; it reconnects with its cursor.
                self._subs[view.voice_session_id].discard(queue)
                queue.put_nowait(None)
            else:
                queue.put_nowait(envelope)
        return envelope

    def close(self, voice_session_id: str) -> None:
        for queue in self._subs.pop(voice_session_id, set()):
            queue.put_nowait(None)

    def forget(self, voice_session_id: str) -> None:
        self.close(voice_session_id)
        self._streams.pop(voice_session_id, None)

    def attach(
        self, view: VoiceSessionView, cursor: tuple[str, int, int] | None
    ) -> tuple[list[dict[str, Any]], asyncio.Queue[dict[str, Any] | None]]:
        """Backlog + live queue registered atomically (no await in between)."""
        stream = self._streams.get(view.voice_session_id)
        last = stream.sequence if stream and stream.generation == view.generation else 0
        backlog: list[dict[str, Any]] = []

        def reset(reason: str) -> dict[str, Any]:
            return {
                "schema_version": 1,
                "event_id": str(uuid4()),
                "event": "voice.cursor_reset",
                "control_session_id": view.control_session_id,
                "conversation_session_id": view.conversation_session_id,
                "voice_session_id": view.voice_session_id,
                "turn_id": None,
                "generation": view.generation,
                "sequence": last,
                "occurred_at_utc_ms": _now_ms(),
                "payload": {
                    "reason": reason,
                    "current_generation": view.generation,
                    "next_sequence": last + 1,
                    "snapshot": view.model_dump(mode="json"),
                },
            }

        if cursor is None:
            backlog.append(self._snapshot(view, last))
        elif cursor[1] != view.generation:
            backlog.append(reset("generation_changed"))
        else:
            ring = stream.ring if stream else deque()
            oldest = ring[0]["sequence"] if ring else last + 1
            if cursor[2] + 1 < oldest or cursor[2] > last:
                backlog.append(reset("expired"))
            else:
                backlog.extend(e for e in ring if e["sequence"] > cursor[2])
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._subs.setdefault(view.voice_session_id, set()).add(queue)
        return backlog, queue

    def detach(
        self, voice_session_id: str, queue: asyncio.Queue[dict[str, Any] | None]
    ) -> None:
        subscribers = self._subs.get(voice_session_id)
        if subscribers is None:
            return
        subscribers.discard(queue)
        if not subscribers:
            self._subs.pop(voice_session_id, None)

    @staticmethod
    def _snapshot(view: VoiceSessionView, last: int) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "event_id": str(uuid4()),
            "event": "voice.state",
            "control_session_id": view.control_session_id,
            "conversation_session_id": view.conversation_session_id,
            "voice_session_id": view.voice_session_id,
            "turn_id": None,
            "generation": view.generation,
            "sequence": last,
            "occurred_at_utc_ms": _now_ms(),
            "payload": {
                "state": view.state,
                "detail": view.detail,
                "retryable": view.retryable,
                "snapshot": view.model_dump(mode="json"),
            },
        }


class _ClosableVoiceEventStream:
    """Async stream whose subscription is detached even if iteration never starts."""

    def __init__(
        self,
        stream: AsyncGenerator[dict[str, Any], None],
        cleanup: Callable[[], None],
    ) -> None:
        self._stream = stream
        self._cleanup = cleanup
        self._closed = False

    def __aiter__(self) -> _ClosableVoiceEventStream:
        return self

    async def __anext__(self) -> dict[str, Any]:
        return await anext(self._stream)

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            await self._stream.aclose()
        finally:
            self._cleanup()


# --- control ------------------------------------------------------------------


@dataclass(eq=False)
class _Speech:
    """What a room is still to hear from its agent."""

    binding: VoiceSessionBinding
    session: Any
    events: asyncio.Queue[dict[str, Any]]
    renewing: asyncio.Task[Any]


class VoiceControl:
    def __init__(
        self,
        *,
        runtime: LiveKitRuntime,
        registry: Callable[[], dict[str, Any]],
        platform_supported: Callable[[], bool] | None = None,
        poll_interval: float = 0.2,
        settings: Any = None,
        computers: Any = None,
    ) -> None:
        self.settings = settings
        self.computers = computers  # VoiceComputers: which one hears and speaks
        self.runtime = runtime
        self._registry = registry
        self.hub = VoiceEventHub()
        self.host = EngineRuntimeHost(
            session_resolver=RegistryTargetResolver(registry, settings),
            runtime=runtime,
            platform_supported=platform_supported,
            join_ticket_signer=runtime,
            livekit_url=runtime.livekit_url,
            state_change_callback=self._state_changed,
        )
        self.router = EngineSessionRouter(
            runtime_host=self.host, session_lookup=RegistrySessionLookup(registry)
        )
        self._disclosure: dict[str, tuple[bool, str | None]] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._terminal_at: dict[str, float] = {}
        self._terminal_eviction_tasks: dict[str, asyncio.Task[None]] = {}
        self._latency: dict[str, dict[str, int]] = {}
        self._speaking: dict[str, _Speech] = {}  # by room
        self._listens: dict[str, str] = {}  # the room that a chat's agent talks to
        # The engine issues voice capabilities; the daemon runs the turn. A revoke
        # here (stop, session switch, barge-in) is mirrored into the daemon.
        self._unlisten = add_voice_admission_revoke_listener(self._mirror_revoke)

    # --- control API ---

    def _decorate(self, view: VoiceSessionView) -> VoiceSessionView:
        remote, host = self._disclosure.get(view.voice_session_id, (False, None))
        return view.model_copy(update={"remote_llm": remote, "remote_llm_host": host})

    def _state_changed(self, view: VoiceSessionView) -> None:
        self.hub.publish(
            view,
            "voice.state",
            {
                "state": view.state,
                "detail": view.detail,
                "retryable": view.retryable,
            },
        )
        if view.state in TERMINAL_STATES:
            self._hang_up(view.voice_session_id)
            self.hub.close(view.voice_session_id)
            self._terminal_at.setdefault(view.voice_session_id, time.monotonic())
            self._schedule_terminal_eviction(view.voice_session_id)
            if len(self._terminal_at) > MAX_TERMINAL_SESSIONS:
                oldest = next(iter(self._terminal_at))
                self._schedule_terminal_eviction(oldest, force=True)
        else:
            self._terminal_at.pop(view.voice_session_id, None)

    def _schedule_terminal_eviction(self, voice_session_id: str, *, force: bool = False) -> None:
        task = self._terminal_eviction_tasks.get(voice_session_id)
        if task is not None and not task.done():
            if not force:
                return
            task.cancel()
        terminal_at = self._terminal_at.get(voice_session_id)
        if terminal_at is None:
            return
        delay = 0.0 if force else max(
            0.0, terminal_at + TERMINAL_SESSION_TTL_S - time.monotonic()
        )
        self._terminal_eviction_tasks[voice_session_id] = self._spawn(
            self._evict_terminal_session(voice_session_id, delay, force=force)
        )

    async def _evict_terminal_session(
        self, voice_session_id: str, delay: float, *, force: bool = False
    ) -> None:
        task = asyncio.current_task()
        try:
            if delay:
                await asyncio.sleep(delay)
            removed = await self.host.forget_terminal_session(
                voice_session_id, force=force
            )
            if removed:
                self.hub.forget(voice_session_id)
                self._disclosure.pop(voice_session_id, None)
                self._terminal_at.pop(voice_session_id, None)
            elif voice_session_id in self._terminal_at and not force:
                # An event listener may still be draining the terminal frame.
                # listener_closed schedules the overdue eviction again.
                return
        finally:
            if self._terminal_eviction_tasks.get(voice_session_id) is task:
                self._terminal_eviction_tasks.pop(voice_session_id, None)

    async def create(
        self, control_session_id: str, request: CreateVoiceSessionRequest
    ) -> VoiceSessionView:
        computer = await self.computers.for_talk() if self.computers else None
        view = await self.host.create_session(OWNER_ID, control_session_id, request, computer)
        if view.voice_session_id not in self._disclosure:
            session = self._registry().get(control_session_id)
            profile = getattr(session, "profile", None)
            # An agent on another computer answers with what is picked there, not with this computer's picks.
            if self.settings is not None and not getattr(session, "device", ""):
                profile = await asyncio.to_thread(self.settings.answering_profile, profile)
            self._disclosure[view.voice_session_id] = llm_disclosure(profile)
        return self._decorate(view)

    async def join(
        self, voice_session_id: str, request: JoinVoiceSessionRequest
    ) -> VoiceSessionTicket:
        return await self.host.issue_join_ticket(OWNER_ID, voice_session_id, request)

    async def link(self, voice_session_id: str) -> str:
        """The local socket of a new link to the computer that hears and speaks for this talk (#904)."""
        binding = await self.host.get_binding(OWNER_ID, voice_session_id)
        if binding.computer is None:
            raise RuntimeHostError("target_mismatch", 409, "This talk is heard on this computer.")
        return await self.computers.link(binding.computer)

    async def open_phone_bridge(self, voice_session_id: str, generation: int):
        from .phone_audio import PhoneCallError

        binding = await self.host.get_binding(OWNER_ID, voice_session_id)
        if binding.generation != generation:
            raise PhoneCallError("call_stale")
        return await self.host.run_if_current(
            binding, lambda: self.runtime.start_phone_bridge(binding)
        )

    async def stop(
        self, voice_session_id: str, request: StopVoiceSessionRequest
    ) -> VoiceSessionView:
        return self._decorate(
            await self.host.stop_session(OWNER_ID, voice_session_id, request)
        )

    async def stop_all(self) -> None:
        """End every talk: the person's voice is needed for something else."""
        for view in await self.host.running():
            with suppress(RuntimeHostError):  # it just ended by itself
                await self.stop(
                    view.voice_session_id, StopVoiceSessionRequest(generation=view.generation, reason="user")
                )

    async def status(self, voice_session_id: str) -> VoiceSessionView:
        view = await self.host.get_status(OWNER_ID, voice_session_id)
        assert isinstance(view, VoiceSessionView)
        return self._decorate(view)

    async def listener_opened(self, voice_session_id: str) -> None:
        """Tell the host an events stream opened (the session is in use)."""
        await self.host.listener_opened(voice_session_id)

    async def listener_closed(self, voice_session_id: str) -> None:
        """Tell the host an events stream closed (the grace starts at the disconnect)."""
        await self.host.listener_closed(voice_session_id)
        self._schedule_terminal_eviction(voice_session_id)

    async def subscribe(
        self, voice_session_id: str, cursor_value: str | None
    ) -> AsyncIterator[dict[str, Any]]:
        """Checks run eagerly (before SSE headers); the returned iterator streams."""
        view = await self.status(voice_session_id)
        cursor = None
        if cursor_value:
            cursor = decode_cursor(cursor_value)
            if cursor[0] != voice_session_id:
                raise RuntimeHostError(
                    "cursor_mismatch",
                    409,
                    "The cursor belongs to another voice session.",
                )
        backlog, queue = self.hub.attach(view, cursor)

        async def stream() -> AsyncIterator[dict[str, Any]]:
            try:
                for envelope in backlog:
                    yield envelope
                if view.state in TERMINAL_STATES:
                    return
                while True:
                    envelope = await queue.get()
                    if envelope is None:
                        return
                    yield envelope
            finally:
                self.hub.detach(voice_session_id, queue)

        return _ClosableVoiceEventStream(
            stream(), lambda: self.hub.detach(voice_session_id, queue)
        )

    # --- worker routes ---

    async def open_turn(
        self,
        voice_session_id: str,
        snapshot: VoiceTranscriptSnapshot,
        *,
        kind: Literal["speech", "greeting"] = "speech",
        talk_over: bool = False,
        heard: str = "",
        missed: str = "",
        left_out: Sequence[str] = (),
    ) -> dict[str, Any]:
        """Hand the user's words to the agent; what it says back comes out of `speech`.

        `heard` and `missed`: the user talked over a line, up to where they heard it.
        `left_out`: what somebody else said since the user's last words. A greeting is a
        hidden instruction turn, and none is due while the agent works. A goodbye turns
        voice off and never reaches the agent.
        """
        from kollabor_voice.responder import is_goodbye

        binding = await self.host.get_binding(OWNER_ID, voice_session_id)
        session = await self.router._get_session(
            binding
        )  # noqa: SLF001 - same lookup the router validates with
        answer = {"accepted": False, "turn_id": snapshot.turn_id, "duplicate": False}
        if kind == "greeting":
            if session.running_turns():
                return answer
            snapshot = snapshot.model_copy(update={"display_text": GREETING_INSTRUCTION})
        elif is_goodbye(snapshot.display_text):
            await self.stop(
                voice_session_id,
                StopVoiceSessionRequest(generation=snapshot.generation, reason="user"),
            )
            return answer
        extra: dict[str, Any] = {}
        if self.settings is not None:
            extra["voice_reasoning"] = self.settings.reasoning()
        if kind == "greeting":
            extra["voice_hidden"] = True
        if talk_over:
            extra["voice_talk_over"] = True  # a yes in it never answers the agent's ask
        if missed:
            extra |= {"voice_heard": heard[-MAX_NOTE_CHARS:], "voice_missed": missed[:MAX_NOTE_CHARS]}
        if left_out:
            extra["voice_left_out"] = [line[:MAX_NOTE_CHARS] for line in left_out]
        receipt = await self.router.admit_final(binding, snapshot, extra_context=extra)
        if receipt.accepted and not receipt.duplicate and kind != "greeting":
            await self._emit(
                voice_session_id,
                snapshot.generation,
                "voice.transcript",
                None,
                turn_id=snapshot.turn_id,
                chunks=transcript_chunks(snapshot),
            )
        return {**answer, "accepted": receipt.accepted, "duplicate": receipt.duplicate}

    async def speech(self, voice_session_id: str) -> AsyncGenerator[dict[str, Any], None]:
        """Everything this room says out loud, for as long as the caller listens.

        The agent is in voice mode from here until the room is over, or the stream closed
        and none came in its place. It yields
        {"say": [sentences]} for each line the agent says, {"busy": bool} as its turns
        start and end, and {} now and then, so a worker that is gone is noticed.
        """
        binding = await self.host.get_binding(OWNER_ID, voice_session_id)
        session = await self.router._get_session(binding)  # noqa: SLF001
        self._listens[binding.control_session_id] = voice_session_id
        try:
            # Before the first line: an agent from an older Kollab answers with a plain error.
            await self._voice_mode(binding, session, on=True)
        except (RuntimeError, RpcError) as exc:  # it exited, or it is on its way out
            raise RuntimeHostError(
                "session_busy", 409, "The selected session is not running.", retryable=True
            ) from exc
        return self._speech(binding, session)

    async def _voice_mode(self, binding: VoiceSessionBinding, session: Any, *, on: bool) -> None:
        style = self.settings.overlay(binding.agent_id) if on and self.settings else ""
        await session.voice_mode(on, style)

    async def _renew_voice_mode(self, binding: VoiceSessionBinding, session: Any) -> None:
        while True:
            await asyncio.sleep(VOICE_MODE_RENEW_S)
            try:
                await self._voice_mode(binding, session, on=True)
            except Exception as exc:  # the next one, or the agent's exit, settles it
                logger.warning("voice mode was not renewed (%s)", type(exc).__name__)

    async def _end_voice_mode(self, binding: VoiceSessionBinding, session: Any) -> None:
        if self._listens.get(binding.control_session_id) != binding.voice_session_id:
            return  # voice was turned off and on again: the new room listens
        del self._listens[binding.control_session_id]
        with suppress(Exception):  # the agent is gone, or its voice mode ends by itself
            await self._voice_mode(binding, session, on=False)

    def _hang_up(self, room: str, speech: _Speech | None = None) -> None:
        """Nobody listens to the agent any more. With `speech`: unless a newer stream does."""
        current = self._speaking.get(room)
        if current is None or speech not in (None, current):
            return
        del self._speaking[room]
        current.renewing.cancel()
        current.session.unsubscribe(current.events)
        self._spawn(self._end_voice_mode(current.binding, current.session))

    async def _wait_for_the_worker(self, room: str, speech: _Speech) -> None:
        await asyncio.sleep(SPEECH_GAP_S)
        self._hang_up(room, speech)

    async def _speech(
        self, binding: VoiceSessionBinding, session: Any
    ) -> AsyncGenerator[dict[str, Any], None]:
        room = binding.voice_session_id
        queue = session.subscribe()
        if before := self._speaking.get(room):
            before.renewing.cancel()
            before.session.unsubscribe(before.events)
            # Said while the connection was broken. An agent that restarted meanwhile starts afresh.
            while before.session is session and not before.events.empty():
                queue.put_nowait(before.events.get_nowait())
        speech = self._speaking[room] = _Speech(
            binding, session, queue, self._spawn(self._renew_voice_mode(binding, session))
        )
        running = set(session.running_turns())
        busy = None
        clock = asyncio.get_running_loop().time
        alive_at = clock()
        try:
            while True:
                if bool(running) != busy:
                    busy = bool(running)
                    yield {"busy": busy}
                try:
                    # An agent at work has events all the time, and most are not for the room.
                    left = alive_at + SPEECH_KEEPALIVE_S - clock()
                    event = await asyncio.wait_for(queue.get(), max(left, 0))
                except TimeoutError:
                    alive_at = clock()
                    yield {}
                    continue
                kind, turn_id = event.get("type"), str(event.get("turn_id") or "")
                if kind == "turn_start":
                    running.add(turn_id)
                elif kind == "turn_complete":
                    running.discard(turn_id)
                elif kind == "voice_say":
                    if said := spoken_sentences(str(event.get("text") or "")):
                        await self._publish_said(binding, " ".join(said))
                        yield {"say": said}
                elif kind == "error":
                    await self._publish_error(
                        binding, "provider_error", "The assistant hit an error.", bool(event.get("retryable"))
                    )
                    yield {"say": [PROBLEM_LINE]}
                elif kind == "daemon_closed":
                    await self._publish_error(binding, "runtime_unavailable", "The agent exited.", True)
                    self._hang_up(room, speech)
                    return  # the worker asks again until the agent is back or the room closes
        finally:
            if self._speaking.get(room) is speech:  # a busy computer, or the worker is gone
                speech.renewing.cancel()
                self._spawn(self._wait_for_the_worker(room, speech))

    async def _publish_error(
        self, binding: VoiceSessionBinding, code: str, message: str, retryable: bool
    ) -> None:
        await self._emit(
            binding.voice_session_id,
            binding.generation,
            "voice.error",
            {"code": code, "message": message, "retryable": retryable, "next_action": None},
        )

    async def _publish_said(self, binding: VoiceSessionBinding, line: str) -> None:
        """One line the agent said out loud, for the pages that follow this room."""
        snap = VoiceTranscriptSnapshot(
            transcript_id=str(uuid4()),
            voice_session_id=binding.voice_session_id,
            turn_id=str(uuid4()),
            generation=binding.generation,
            speaker="assistant",
            revision=1,
            final=True,
            display_text=line,
            spoken_text=line,
            language=None,
            observed_at_utc_ms=_now_ms(),
        )
        await self._emit(
            binding.voice_session_id,
            binding.generation,
            "voice.transcript",
            None,
            turn_id=snap.turn_id,
            chunks=transcript_chunks(snap),
        )

    async def ingest_event(self, voice_session_id: str, body: WorkerEvent) -> None:
        view = await self.status(voice_session_id)
        if body.generation is not None and body.generation != view.generation:
            raise RuntimeHostError(
                "stale_generation", 409, "Voice session generation is stale."
            )
        payload = dict(body.payload)
        if body.event == "voice.transcript":
            chunk = VoiceTranscriptChunk(**payload)
            if (
                chunk.speaker != "user"
                or chunk.final
                or chunk.voice_session_id != voice_session_id
            ):
                raise RuntimeHostError(
                    "invalid_request",
                    400,
                    "Workers post only partial user transcripts here.",
                )
            if (
                len(
                    (
                        chunk.display_text_chunk + (chunk.spoken_text_chunk or "")
                    ).encode()
                )
                > 4096
            ):
                raise RuntimeHostError(
                    "transcript_too_large", 413, "Transcript chunk is too large."
                )
            payload = chunk.model_dump(mode="json")
        elif body.event == "voice.state" and payload.get("state") == "downloading":
            # The web client keys model progress off downloading_models.
            payload = {
                "state": "downloading_models",
                "detail": payload.get("detail"),
                "download": {
                    k: payload.get(k) for k in ("model", "bytes_done", "bytes_total")
                },
            }
        elif body.event == "voice.metrics" and "stage" in payload:
            payload = self._merge_latency(body.turn_id, payload)
        self.hub.publish(view, body.event, payload, turn_id=body.turn_id)

    def _merge_latency(
        self, turn_id: str | None, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """The worker's stages for a turn: its own measures, the only writer.

        A turn's last audio is reported after its reply stream ended, so the
        stages outlive that stream; the newest turns are kept.
        """
        stages = self._latency.setdefault(turn_id or "", {})
        while len(self._latency) > 16:
            self._latency.pop(next(iter(self._latency)))
        key = {
            "stt": "stt_ms",
            "llm_first_token": "llm_first_token_ms",
            "first_audio": "first_audio_ms",
            "total_turn": "total_turn_ms",
        }.get(str(payload.get("stage")))
        if key and isinstance(payload.get("ms"), (int, float)) and payload["ms"] >= 0:
            stages[key] = int(payload["ms"])
        return self._metrics(stages)

    @staticmethod
    def _metrics(stages: dict[str, int]) -> dict[str, Any]:
        return {
            k: stages.get(k)
            for k in ("stt_ms", "llm_first_token_ms", "first_audio_ms", "total_turn_ms")
        }

    # --- internals ---

    def _spawn(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _emit(
        self,
        voice_session_id: str,
        generation: int,
        event: str,
        payload: dict[str, Any] | None,
        *,
        turn_id: str | None = None,
        chunks: list[dict[str, Any]] | None = None,
    ) -> bool:
        """Publish only while the generation is current; late callbacks vanish."""
        try:
            view = await self.status(voice_session_id)
        except RuntimeHostError:
            return False
        if view.generation != generation:
            return False
        for item in chunks if chunks is not None else [payload or {}]:
            self.hub.publish(view, event, item, turn_id=turn_id)
        return True

    def _mirror_revoke(
        self, voice_session_id: str, generation: int, turn_id: str | None
    ) -> None:
        """Registry listener: tell the daemon running the turn that it was revoked."""
        try:
            self._spawn(self._revoke_in_daemon(voice_session_id, generation, turn_id))
        except RuntimeError:  # no running loop: nothing is in flight to stop
            pass

    async def _revoke_in_daemon(
        self, voice_session_id: str, generation: int, turn_id: str | None
    ) -> None:
        try:
            binding = await self.host.get_binding(OWNER_ID, voice_session_id)
            session = await self.router._get_session(binding)  # noqa: SLF001
            revoke = getattr(session, "voice_admission", None)
            if revoke is None:
                return
            params = {"voice_session_id": voice_session_id, "generation": generation}
            if turn_id is None:
                await revoke("revoke_generation", **params)
            else:
                await revoke("revoke_turn", turn_id=turn_id, **params)
        except Exception:
            logger.warning("voice admission revoke did not reach the daemon", exc_info=True)

    async def shutdown(self) -> None:
        self._unlisten()
        try:
            await self.host.shutdown()
        except RuntimeHostError:
            logger.warning("voice runtime shutdown left sessions behind", exc_info=True)
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.runtime.shutdown()


__all__ = ["VoiceControl", "WorkerEvent", "ValidationError"]
