"""Voice session control API, voice-session SSE and the worker routes (/turns, /speech, /events)."""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from kollabor_voice import voice_file
from pydantic import BaseModel, ValidationError
from sse_starlette.sse import EventSourceResponse

from kollabor.state.remote import ReloadNeededError

from ..voice_computers import VoiceComputers
from ..voice_control import VoiceControl, WorkerEvent, encode_cursor
from ..voice_page import VoicePage
from ..voice_runtime_host import RuntimeHostError
from ..voice_session_router import MAX_FINAL_TRANSCRIPT_BYTES
from ..voice_types import (
    CreateVoiceSessionRequest,
    JoinVoiceSessionRequest,
    StopVoiceSessionRequest,
    VoiceTranscriptSnapshot,
    VoiceTurnRequest,
)

router = APIRouter(tags=["voice"])

MAX_SOUND_BYTES = 64 * 1024  # two seconds of a reading; the page sends half a second at a time


class _VoiceEventsBody:
    """Close the eagerly attached subscription even before iteration begins."""

    def __init__(self, control: VoiceControl, voice_session_id: str, stream: Any) -> None:
        self._control = control
        self._voice_session_id = voice_session_id
        self._stream = stream
        self._opened = False
        self._closed = False

    def __aiter__(self) -> _VoiceEventsBody:
        return self

    async def __anext__(self) -> dict[str, str]:
        if self._closed:
            raise StopAsyncIteration
        try:
            if not self._opened:
                self._opened = True
                await self._control.listener_opened(self._voice_session_id)
            envelope = await anext(self._stream)
        except StopAsyncIteration:
            await self.aclose()
            raise
        except BaseException:
            await self.aclose()
            raise
        return {
            "id": encode_cursor(
                envelope["voice_session_id"],
                envelope["generation"],
                envelope["sequence"],
            ),
            "data": json.dumps(envelope, ensure_ascii=False),
        }

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            await self._stream.aclose()
        finally:
            if self._opened:
                await self._control.listener_closed(self._voice_session_id)


class PickedVoice(BaseModel):
    voice: str


class WantedModel(BaseModel):
    use: bool = False


class PickedComputer(BaseModel):
    id: str  # empty: Kollab picks


def _control(request: Request) -> VoiceControl:
    control = getattr(request.app.state, "voice", None)
    if control is None:
        raise RuntimeHostError(
            "runtime_unavailable", 503, "Voice is not available in this engine."
        )
    return control


def error_response(exc: RuntimeHostError) -> JSONResponse:
    headers = {"Retry-After": "2"} if exc.status_code == 409 and exc.retryable else None
    return JSONResponse(
        status_code=exc.status_code,
        headers=headers,
        content={
            "detail": exc.detail,
            "code": exc.code,
            "message": exc.detail,
            "retryable": exc.retryable,
            "next_action": None,
        },
    )


async def _guard(fn):
    try:
        return await fn()
    except ReloadNeededError as exc:
        # The agent's code changed on disk after it started (#571): say so
        # instead of letting this fall through as an opaque 500.
        return error_response(RuntimeHostError("reload_needed", 409, str(exc)))
    except RuntimeHostError as exc:
        return error_response(exc)


def _settings(request: Request):
    settings = _control(request).settings
    if settings is None:
        raise RuntimeHostError(
            "runtime_unavailable", 503, "Voice settings are not available in this engine."
        )
    return settings


def _computers(request: Request) -> VoiceComputers:
    computers = getattr(request.app.state, "voice_computers", None)
    if computers is None:
        raise RuntimeHostError("runtime_unavailable", 503, "Voice is not available in this engine.")
    return computers


def _page(request: Request) -> VoicePage:
    page = getattr(request.app.state, "voice_page", None)
    if page is None:
        raise RuntimeHostError("runtime_unavailable", 503, "Voice is not available in this engine.")
    return page


async def _body(request: Request, limit: int) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > limit:
            raise RuntimeHostError("too_large", 413, "This file is too large.")
    return bytes(data)


def _prompt_agent(request: Request, session_id: str | None, thread_id: str | None):
    """Agent whose voice prompt is addressed; None addresses the default prompt."""
    if session_id is None:
        return None
    session = _control(request)._registry().get(session_id)  # noqa: SLF001
    if session is None:
        raise RuntimeHostError("session_not_found", 404, "Session was not found.")
    if thread_id is not None and thread_id not in getattr(session, "known_thread_ids", ()):
        raise RuntimeHostError(
            "target_mismatch", 409, "The selected thread does not belong to this session."
        )
    daemon = getattr(session, "daemon", None)
    return session.agent or getattr(daemon, "agent_name", "") or "default"


@router.get("/voice/setup")
async def get_voice_setup(request: Request):
    """How far the voice setup is, on this computer or on the one that hears and speaks for it (voice_computers.py)."""

    async def run():
        return JSONResponse(await _computers(request).setup())

    return await _guard(run)


@router.post("/voice/setup/start")
async def start_voice_setup(request: Request):
    async def run():
        return JSONResponse(await _computers(request).start())

    return await _guard(run)


@router.post("/voice/setup/pause")
async def pause_voice_setup(request: Request):
    async def run():
        return JSONResponse(await _computers(request).pause())

    return await _guard(run)


@router.post("/voice/setup/voice")
async def pick_voice(request: Request, body: PickedVoice):
    async def run():
        return JSONResponse(await _computers(request).pick_voice(body.voice))

    return await _guard(run)


@router.get("/voice/computers")
async def get_voice_computers(request: Request):
    """The person's computers, how voice is on each, and which one hears and speaks."""

    async def run():
        return JSONResponse(await _computers(request).list())

    return await _guard(run)


@router.put("/voice/computers")
async def pick_voice_computer(request: Request, body: PickedComputer):
    async def run():
        return JSONResponse(await _page(request).runs_on(body.id))

    return await _guard(run)


@router.post("/voice/servers/{kind}")
async def add_voice_server(request: Request, kind: Literal["server", "online"], payload: dict = Body(...)):
    """Try the person's own server, or an online service. If it hears and speaks, it is saved and used (#3685)."""

    async def run():
        return JSONResponse(await _page(request).add_server(kind, payload))

    return await _guard(run)


@router.delete("/voice/servers/{kind}")
async def forget_voice_server(request: Request, kind: Literal["server", "online"]):
    async def run():
        return JSONResponse(await _page(request).forget_server(kind))

    return await _guard(run)


@router.get("/voice/settings")
async def get_voice_settings(request: Request):
    """Everything that Settings > Voice shows (voice_page.py). Each change below answers with the same."""

    async def run():
        return JSONResponse(await _page(request).state())

    return await _guard(run)


@router.put("/voice/settings")
async def put_voice_settings(request: Request, payload: dict = Body(...)):
    async def run():
        return JSONResponse(await _page(request).save(payload))

    return await _guard(run)


@router.post("/voice/models/{name}")
async def bring_voice_model(request: Request, name: str, body: WantedModel):
    async def run():
        return JSONResponse(await _page(request).bring(name, body.use))

    return await _guard(run)


@router.post("/voice/own-voice")
async def add_own_voice(request: Request, name: str = Query(...)):
    async def run():
        return JSONResponse(await _page(request).own_voice(name, await _body(request, voice_file.MAX_BYTES)))

    return await _guard(run)


@router.delete("/voice/own-voice")
async def forget_own_voice(request: Request):
    async def run():
        return JSONResponse(await _page(request).forget_own_voice())

    return await _guard(run)


@router.post("/voice/voiceprint")
async def record_voiceprint(request: Request):
    """Start a reading for Only My Voice. The page sends its sound to /voice/voiceprint/sound."""

    async def run():
        return JSONResponse(await _page(request).record())

    return await _guard(run)


@router.post("/voice/voiceprint/sound")
async def read_voiceprint(request: Request):
    async def run():
        return JSONResponse(await _page(request).read(await _body(request, MAX_SOUND_BYTES)))

    return await _guard(run)


@router.delete("/voice/voiceprint/reading")
async def cancel_voiceprint(request: Request):
    async def run():
        await _page(request).cancel()
        return JSONResponse({"ok": True})

    return await _guard(run)


@router.delete("/voice/voiceprint")
async def forget_voiceprint(request: Request):
    async def run():
        return JSONResponse(await _page(request).forget())

    return await _guard(run)


@router.get("/voice/settings/prompt")
async def get_voice_prompt(
    request: Request,
    session_id: str | None = Query(default=None),
    thread_id: str | None = Query(default=None),
):
    async def run():
        agent = _prompt_agent(request, session_id, thread_id)
        return JSONResponse(_settings(request).get_prompt(agent))

    return await _guard(run)


@router.put("/voice/settings/prompt")
async def put_voice_prompt(
    request: Request,
    payload: dict = Body(...),
    session_id: str | None = Query(default=None),
    thread_id: str | None = Query(default=None),
):
    async def run():
        agent = _prompt_agent(request, session_id, thread_id)
        return JSONResponse(_settings(request).update_prompt(agent, payload))

    return await _guard(run)


@router.post("/sessions/{control_session_id}/voice", status_code=202)
async def create_voice_session(
    request: Request,
    control_session_id: str,
    body: CreateVoiceSessionRequest = Body(default_factory=CreateVoiceSessionRequest),
):
    async def run():
        view = await _control(request).create(control_session_id, body)
        return JSONResponse(view.model_dump(mode="json"), status_code=202)

    return await _guard(run)


@router.post("/voice/sessions/{voice_session_id}/join")
async def join_voice_session(
    request: Request, voice_session_id: str, body: JoinVoiceSessionRequest
):
    async def run():
        ticket = await _control(request).join(voice_session_id, body)
        return JSONResponse(
            ticket.model_dump(mode="json"), headers={"Cache-Control": "no-store"}
        )

    return await _guard(run)


@router.get("/voice/sessions/{voice_session_id}")
async def voice_session_status(request: Request, voice_session_id: str):
    async def run():
        return JSONResponse(
            (await _control(request).status(voice_session_id)).model_dump(mode="json")
        )

    return await _guard(run)


@router.delete("/voice/sessions/{voice_session_id}")
async def stop_voice_session(
    request: Request, voice_session_id: str, body: StopVoiceSessionRequest
):
    async def run():
        return JSONResponse(
            (await _control(request).stop(voice_session_id, body)).model_dump(
                mode="json"
            )
        )

    return await _guard(run)


@router.get("/voice/sessions/{voice_session_id}/events")
async def voice_session_events(
    request: Request, voice_session_id: str, cursor: str | None = Query(default=None)
):
    control = _control(request)
    try:
        stream = await control.subscribe(
            voice_session_id, cursor or request.headers.get("last-event-id")
        )
    except RuntimeHostError as exc:
        return error_response(exc)

    return EventSourceResponse(_VoiceEventsBody(control, voice_session_id, stream))


# --- worker -> engine (bearer engine token, same auth middleware) ------------


@router.post("/voice/sessions/{voice_session_id}/turns")
async def worker_turn(request: Request, voice_session_id: str, body: VoiceTurnRequest):
    """Hand the user's words to the agent (see VoiceControl.open_turn)."""

    async def run():
        if body.kind == "speech" and len(body.display_text.encode()) > MAX_FINAL_TRANSCRIPT_BYTES:
            raise RuntimeHostError(
                "transcript_too_large", 413, "Voice transcript exceeds the size limit."
            )
        if body.voice_session_id != voice_session_id:
            raise RuntimeHostError(
                "target_mismatch", 409, "Transcript belongs to another voice session."
            )
        how = {"kind", "talk_over", "heard", "missed", "left_out"}
        return JSONResponse(
            await _control(request).open_turn(
                voice_session_id,
                VoiceTranscriptSnapshot(**body.model_dump(exclude=how)),
                **body.model_dump(include=how),
            )
        )

    return await _guard(run)


@router.get("/voice/sessions/{voice_session_id}/speech")
async def worker_speech(request: Request, voice_session_id: str):
    """What this room says out loud, as NDJSON, until the caller hangs up (see VoiceControl.speech)."""

    async def run():
        speech = await _control(request).speech(voice_session_id)

        async def lines():
            try:
                async for item in speech:
                    yield json.dumps(item, ensure_ascii=False) + "\n"
            finally:
                await speech.aclose()

        return StreamingResponse(lines(), media_type="application/x-ndjson")

    return await _guard(run)


@router.post("/voice/sessions/{voice_session_id}/link")
async def worker_link(request: Request, voice_session_id: str):
    """The room asks for a link to the computer that hears and speaks for it: the path of a socket for one use."""

    async def run():
        return JSONResponse({"path": await _control(request).link(voice_session_id)})

    return await _guard(run)


@router.post("/voice/sessions/{voice_session_id}/events")
async def worker_event(
    request: Request, voice_session_id: str, payload: dict = Body(...)
):
    try:
        body = WorkerEvent(**payload)
    except ValidationError, TypeError:
        raise HTTPException(400, "Invalid voice event") from None

    async def run():
        await _control(request).ingest_event(voice_session_id, body)
        return JSONResponse({"ok": True})

    return await _guard(run)
