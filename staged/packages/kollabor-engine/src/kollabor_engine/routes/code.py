"""Code editor routes: files, git and a terminal, served by the daemon of the session being used (#987).

Every route names a session, and the engine only passes the request on (``session.state.code_call``): the files,
the git repository and the shell belong to that session's daemon, so a session opened from another computer shows
that computer's. The daemon resolves the selected folder on its own computer; the engine's folder rule does not
apply (it guards folders the engine itself opens).

Success is ``{"success": true, "data": ...}``; a failure is a non-2xx ``{"success": false, "error": {"code",
"message"}}`` (docs/specs/floating-code-shell.md). Bodies and terminal input are never logged. Every answer carries
``Cache-Control: no-store``: it holds file contents.

``/sessions/{id}/code/terminal`` is outside the HTTP bearer middleware (WebSockets do not pass through it), so it
checks its own token: the first message must be ``{"type": "auth", "token": ...}`` within ``AUTH_TIMEOUT_SECONDS``,
else the socket closes with 4401. The socket is a bridge: each client message goes to the daemon, and the daemon's
output comes back through short polls.
"""

import asyncio
import contextlib
import json
import logging
import secrets
import time
from typing import Any

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect  # type: ignore[import-not-found]
from fastapi.responses import JSONResponse  # type: ignore[import-not-found]

from ..auth import validate_token
from ..server import get_session_registry
from ..session import EngineSession

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/sessions/{session_id}/code", tags=["code"])

_NO_STORE = {"Cache-Control": "no-store"}
MAX_BODY_BYTES = 16 * 1024 * 1024  # a default-size 2 MiB file can expand to 12 MiB when JSON-escaped
AUTH_TIMEOUT_SECONDS = 5.0
CLOSE_UNAUTHORIZED = 4401
CLOSE_NO_SESSION = 4404
CLOSE_DAEMON_LOST = 1011
OUTDATED_MESSAGE = "This agent runs older code. Restart it to use Code, Git and Terminal."
TERMINAL_LINK_IDLE_SECONDS = 60.0
TERMINAL_LINKS_PER_SESSION = 8
TERMINAL_HTTP_POLL_SECONDS = 10.0
TERMINAL_LINK_NOT_FOUND = "That terminal link is not available."
_terminal_clock = time.monotonic
# What GET /git answers: read-only, no body.
GET_GIT_ACTIONS = ("status", "current_branch", "list_branches")


class TerminalLinkManager:
    """Own the terminal links and expiry tasks for one engine app lifecycle."""

    def __init__(self) -> None:
        self.links: dict[str, tuple[str, float]] = {}
        self.expiry_tasks: dict[str, asyncio.Task[None]] = {}


def _terminal_manager(request: Request) -> TerminalLinkManager:
    manager = getattr(request.app.state, "terminal_link_manager", None)
    if manager is None:
        manager = TerminalLinkManager()
        request.app.state.terminal_link_manager = manager
    return manager


def _terminal_state(request: Request) -> tuple[dict[str, tuple[str, float]], dict[str, asyncio.Task[None]]]:
    """The terminal link registry and expiry tasks owned by this engine app."""
    manager = _terminal_manager(request)
    return manager.links, manager.expiry_tasks


async def close_terminal_links_for_session(request: Request, session_id: str) -> None:
    """Wake pending polls, cancel expiry work, and detach links owned by a deleted session."""
    links, tasks = _terminal_state(request)
    owned = [link for link, (owner, _) in links.items() if owner == session_id]
    for link in owned:
        links.pop(link, None)
        task = tasks.pop(link, None)
        if task is not None and task is not asyncio.current_task():
            task.cancel()
    await asyncio.gather(*(_detach_terminal_link(link, session_id) for link in owned))


async def shutdown_terminal_links(app: Any) -> None:
    """Cancel every expiry task and detach links before this app lifecycle ends."""
    manager = getattr(app.state, "terminal_link_manager", None)
    if manager is None:
        return
    links = manager.links
    tasks = manager.expiry_tasks
    manager.links = {}
    manager.expiry_tasks = {}
    for task in tasks.values():
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks.values(), return_exceptions=True)
    await asyncio.gather(
        *(_detach_terminal_link(link, session_id) for link, (session_id, _) in links.items())
    )


def _fail(status: int, code: str, message: str) -> JSONResponse:
    # `detail` repeats the message so the client's generic error path reads it like the engine's other routes.
    body = {"success": False, "error": {"code": code, "message": message}, "detail": message}
    return JSONResponse(body, status_code=status, headers=_NO_STORE)


def _live_session(session_id: str) -> EngineSession | JSONResponse:
    session = get_session_registry().get(session_id)
    if session is None:
        return _fail(404, "session_not_found", "Session not found.")
    if not session.alive:
        return _fail(409, "daemon_not_running", "The session's daemon is not running.")
    return session


def _is_outdated(exc: BaseException) -> bool:
    """A daemon that started before this feature has no ``state.code_call`` method (``RpcMethodNotFound``)."""
    return type(exc).__name__ == "RpcMethodNotFound"


async def _run(session_id: str, op: str, params: dict[str, Any]) -> JSONResponse:
    """Ask the session's daemon to run ``op`` and pass its answer on unchanged."""
    session = await asyncio.to_thread(_live_session, session_id)
    if isinstance(session, JSONResponse):
        return session
    try:
        answer = await session.state.code_call(op, params)
    except Exception as exc:
        # The type name only: the exception text can carry a path or file content.
        logger.error("Session %s code call %s failed: %s", session_id, op, type(exc).__name__)
        if _is_outdated(exc):
            return _fail(502, "daemon_outdated", OUTDATED_MESSAGE)
        return _fail(502, "daemon_unreachable", f"The session's daemon did not answer ({type(exc).__name__}).")
    return JSONResponse(answer["body"], status_code=answer["status"], headers=_NO_STORE)


async def _body(request: Request) -> dict[str, Any] | JSONResponse:
    """The JSON object a POST, PUT or DELETE sends. Its text is never logged."""
    length = request.headers.get("content-length")
    if (
        length and length.isascii() and length.isdecimal()
        and (len(length.lstrip("0")) > 10 or int(length[-10:]) > MAX_BODY_BYTES)
    ):
        return _fail(413, "body_too_large", "The request body is too large.")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BODY_BYTES:
            return _fail(413, "body_too_large", "The request body is too large.")
        raw.extend(chunk)
    try:
        body = json.loads(raw)
    except ValueError:
        return _fail(400, "invalid_json", "The request body must be JSON.")
    if not isinstance(body, dict):
        return _fail(400, "invalid_json", "The request body must be a JSON object.")
    return body


async def _with_body(session_id: str, op: str, request: Request) -> JSONResponse:
    body = await _body(request)
    if isinstance(body, JSONResponse):
        return body
    return await _run(session_id, op, {**dict(request.query_params), **body})


# ----------------------------------------------------------------------------------------------------- files


@router.get("/fs/tree")
async def fs_tree(session_id: str, request: Request) -> JSONResponse:
    return await _run(session_id, "fs.tree", dict(request.query_params))


@router.get("/fs/list")
async def fs_list(session_id: str, request: Request) -> JSONResponse:
    return await _run(session_id, "fs.list", dict(request.query_params))


@router.get("/fs/file")
async def fs_read(session_id: str, request: Request) -> JSONResponse:
    return await _run(session_id, "fs.file", dict(request.query_params))


@router.put("/fs/file")
async def fs_write(session_id: str, request: Request) -> JSONResponse:
    return await _with_body(session_id, "fs.write_file", request)


@router.post("/fs/create")
async def fs_create(session_id: str, request: Request) -> JSONResponse:
    return await _with_body(session_id, "fs.create", request)


@router.post("/fs/mkdir")
async def fs_mkdir(session_id: str, request: Request) -> JSONResponse:
    return await _with_body(session_id, "fs.mkdir", request)


@router.post("/fs/rename")
async def fs_rename(session_id: str, request: Request) -> JSONResponse:
    return await _with_body(session_id, "fs.rename", request)


@router.delete("/fs/delete")
@router.post("/fs/delete")
async def fs_delete(session_id: str, request: Request) -> JSONResponse:
    # mentiko's route is a POST; both verbs reach this one handler so the ported callers keep working.
    return await _with_body(session_id, "fs.delete", request)


@router.get("/fs/search")
async def fs_search(session_id: str, request: Request) -> JSONResponse:
    return await _run(session_id, "fs.search", dict(request.query_params))


@router.post("/fs/resolve")
async def fs_resolve(session_id: str, request: Request) -> JSONResponse:
    """Which file names from the chat the editor can open: ``{"names": [...]}`` (#3304)."""
    return await _with_body(session_id, "fs.resolve", request)


@router.get("/fs/git-status")
async def fs_git_status(session_id: str, request: Request) -> JSONResponse:
    return await _run(session_id, "fs.git-status", dict(request.query_params))


# ------------------------------------------------------------------------------------------------------- git


@router.post("/git")
async def git_action(session_id: str, request: Request) -> JSONResponse:
    """Run one git action: ``{"action": ..., ...}``; the other fields belong to the action."""
    return await _with_body(session_id, "git", request)


@router.get("/git")
async def git_read(session_id: str, request: Request) -> JSONResponse:
    """The read actions that take no body."""
    params = dict(request.query_params)
    params.setdefault("action", "status")
    if params["action"] not in GET_GIT_ACTIONS:
        return _fail(400, "unknown_action", "That git action is not available here.")
    return await _run(session_id, "git", params)


# ---------------------------------------------------------------------------------------------------- settings


@router.get("/folders")
async def code_folders(session_id: str) -> JSONResponse:
    """Folders the daemon has discovered for its code editor."""
    return await _run(session_id, "folders", {})


@router.get("/folders/browse")
async def browse_folders(session_id: str, request: Request) -> JSONResponse:
    return await _run(session_id, "folders.browse", dict(request.query_params))


@router.get("/settings")
async def code_settings(session_id: str) -> JSONResponse:
    """The Code, Git and Terminal settings in effect on the session's daemon (``env_set`` shows names only)."""
    return await _run(session_id, "settings", {})


@router.get("/terminal/env")
async def terminal_env(session_id: str) -> JSONResponse:
    """The variable names a new shell on the session's daemon would not get, by reason. Names only."""
    return await _run(session_id, "terminal.env_report", {})


# -------------------------------------------------------------------------------------------------- terminal


async def _authenticated(ws: WebSocket) -> bool:
    try:
        raw = await asyncio.wait_for(ws.receive_text(), timeout=AUTH_TIMEOUT_SECONDS)
    except TimeoutError, WebSocketDisconnect:
        return False
    try:
        message = json.loads(raw)
    except ValueError:
        return False
    if not isinstance(message, dict) or message.get("type") != "auth":
        return False
    token = message.get("token")
    if not isinstance(token, str):
        return False
    try:
        return validate_token(token)
    except TypeError:  # secrets.compare_digest refuses text with non-ASCII characters
        return False


class _DaemonLost(Exception):
    """The session's daemon failed or refused a terminal call. Carries no text: that could hold shell output.

    ``outdated`` is set when the daemon has no ``state.code_call`` at all: it needs a restart, not a retry.
    """

    def __init__(self, outdated: bool = False, message: str | None = None) -> None:
        super().__init__()
        self.outdated = outdated
        self.message = message  # the daemon's own refusal text when a setting said no, else None


class _Refused(_DaemonLost):
    """The daemon answered, and a setting says no (terminal turned off, for one). ``message`` is the daemon's own
    refusal text, which names the setting; it is built from fixed text and never holds shell output."""

    def __init__(self, message: str) -> None:
        super().__init__(message=message)


async def _ask(session: EngineSession, op: str, params: dict[str, Any]) -> dict[str, Any]:
    """One terminal call to the daemon; its data, or ``_DaemonLost`` for any failure (kept apart from socket errors)."""
    try:
        return _data(await session.state.code_call(op, params))
    except _Refused:
        raise
    except Exception as exc:
        raise _DaemonLost(_is_outdated(exc)) from None


def _data(answer: dict[str, Any]) -> dict[str, Any]:
    """The ``data`` of a daemon answer; a refusal or an unknown shape is a lost daemon."""
    body = answer.get("body")
    data = body.get("data") if isinstance(body, dict) else None
    error = body.get("error") if isinstance(body, dict) else None
    if (
        answer.get("status") != 200
        and isinstance(error, dict)
        and isinstance(error.get("setting"), str)
        and isinstance(error.get("message"), str)
    ):
        raise _Refused(error["message"])
    if answer.get("status") != 200 or not isinstance(data, dict):
        raise ValueError("terminal call refused")
    return data


MAX_BATCH_INPUT_BYTES = 32 * 1024  # under the daemon's 64 KiB input cap


def _coalesce(raws: list[str]) -> list[str]:
    """Merge neighbouring ``input`` messages into one, so keys that queued behind a slow call cost one call.

    Order is kept: any other message (resize, close, open) ends the run.
    """
    out: list[str] = []
    merged: dict[str, Any] | None = None
    for raw in raws:
        try:
            msg = json.loads(raw)
        except ValueError:
            msg = None
        is_input = isinstance(msg, dict) and msg.get("type") == "input" and isinstance(msg.get("data"), str)
        combined = merged["data"] + msg["data"] if is_input and merged is not None else ""
        if is_input and merged is not None and len(combined.encode("utf-8", errors="replace")) <= MAX_BATCH_INPUT_BYTES:
            merged["data"] = combined
            out[-1] = json.dumps(merged)
            continue
        merged = msg if is_input else None
        out.append(raw)
    return out


async def _read(ws: WebSocket, queue: asyncio.Queue[str | Exception]) -> None:
    """Client messages into the queue as they arrive, so a slow daemon call never holds up the socket."""
    try:
        while True:
            queue.put_nowait(await ws.receive_text())
    except Exception as exc:  # WebSocketDisconnect once the client has gone
        queue.put_nowait(exc)


async def _forward(ws: WebSocket, session: EngineSession, link: str, wake: asyncio.Event) -> None:
    """Client messages to the daemon in order, typed keys batched; its immediate answers back to the client."""
    queue: asyncio.Queue[str | Exception] = asyncio.Queue()
    reader = asyncio.ensure_future(_read(ws, queue))
    try:
        while True:
            batch = [await queue.get()]
            while not queue.empty():
                batch.append(queue.get_nowait())
            failure = next((item for item in batch if isinstance(item, Exception)), None)
            raws = [item for item in batch if isinstance(item, str)]
            if failure is not None:  # whatever arrived before the disconnect is still sent first
                raws = raws[: batch.index(failure)]
            for raw in _coalesce(raws):
                data = await _ask(session, "terminal.message", {"link": link, "raw": raw})
                wake.set()  # the shell is about to answer: look for output now
                for message in data.get("messages", []):
                    await ws.send_json(message)
            if failure is not None:
                raise failure
    finally:
        reader.cancel()


async def _pump(ws: WebSocket, session: EngineSession, link: str) -> None:
    """Forward pushed terminal frames from the daemon's persistent attach stream."""
    queue = session.subscribe_terminal(link)
    try:
        while True:
            event = await queue.get()
            if isinstance(event, dict) and event.get("type") == "daemon_closed":
                raise _DaemonLost(bool(event.get("outdated")))
            if not isinstance(event, dict) or event.get("link") != link:
                continue
            if event.get("type") == "terminal_output":
                for message in event.get("messages", []):
                    if isinstance(message, dict):
                        await ws.send_json(message)
                        if message.get("type") == "exit":
                            return
            elif event.get("type") == "terminal_exit":
                await ws.send_json({"type": "exit", "code": event.get("code")})
                return
    finally:
        session.unsubscribe_terminal(link, queue)


async def _lost(ws: WebSocket, session_id: str, outdated: bool = False, refusal: str | None = None) -> None:
    """The daemon stopped answering, or a setting refused the terminal: say so on the socket and close it."""
    if refusal is None:
        logger.error("Session %s terminal bridge lost its daemon", session_id)
    message = refusal or (OUTDATED_MESSAGE if outdated else "The session's daemon stopped answering.")
    with contextlib.suppress(WebSocketDisconnect, RuntimeError):
        await ws.send_json({"type": "error", "message": message, **({"code": "daemon_outdated"} if outdated else {})})
        await ws.close(code=CLOSE_DAEMON_LOST)


def _terminal_closed(
    request: Request, session_id: str, link: str, lost: _DaemonLost, messages: list[dict[str, Any]]
) -> JSONResponse:
    """What the WebSocket does by closing: the daemon is gone or refused, so the link ends and the answer says so."""
    if lost.message is None:
        logger.error("Session %s terminal bridge lost its daemon", session_id)
    text = lost.message or (OUTDATED_MESSAGE if lost.outdated else "The session's daemon stopped answering.")
    error = {"type": "error", "message": text, **({"code": "daemon_outdated"} if lost.outdated else {})}
    links, _ = _terminal_state(request)
    links.pop(link, None)
    _cancel_terminal_link_expiry(request, link)
    session = get_session_registry().get(session_id)
    if session is not None:
        session.discard_terminal_history(link)
    return JSONResponse({"messages": [*messages, error], "closed": True}, headers=_NO_STORE)


async def _detach_terminal_link(link: str, session_id: str) -> None:
    session = get_session_registry().get(session_id)
    if session is not None and await asyncio.to_thread(lambda: session.alive):
        with contextlib.suppress(Exception):
            await asyncio.wait_for(_ask(session, "terminal.detach", {"link": link}), timeout=5.0)
    if session is not None:
        session.discard_terminal_history(link)


def _cancel_terminal_link_expiry(request: Request, link: str) -> None:
    _, expiry_tasks = _terminal_state(request)
    task = expiry_tasks.pop(link, None)
    if task is not None and task is not asyncio.current_task():
        task.cancel()


async def _expire_terminal_link(request: Request, link: str, touched: float) -> None:
    links, expiry_tasks = _terminal_state(request)
    task = asyncio.current_task()
    try:
        while True:
            record = links.get(link)
            if record is None or record[1] != touched:
                return
            remaining = touched + TERMINAL_LINK_IDLE_SECONDS - _terminal_clock()
            if remaining > 0:
                await asyncio.sleep(remaining)
                continue
            record = links.pop(link, None)
            if record is not None and record[1] == touched:
                _cancel_terminal_link_expiry(request, link)
                await _detach_terminal_link(link, record[0])
            return
    finally:
        if expiry_tasks.get(link) is task:
            expiry_tasks.pop(link, None)


def _schedule_terminal_link_expiry(request: Request, link: str, touched: float) -> None:
    _, expiry_tasks = _terminal_state(request)
    _cancel_terminal_link_expiry(request, link)
    task = asyncio.create_task(_expire_terminal_link(request, link, touched))
    expiry_tasks[link] = task

    def discard(completed: asyncio.Task[None]) -> None:
        if expiry_tasks.get(link) is completed:
            expiry_tasks.pop(link, None)

    task.add_done_callback(discard)


async def _reap_terminal_links(request: Request, now: float | None = None) -> None:
    links, _ = _terminal_state(request)
    current = _terminal_clock() if now is None else now
    expired = [
        link
        for link, (_, touched) in links.items()
        if current - touched >= TERMINAL_LINK_IDLE_SECONDS
    ]
    detached: list[tuple[str, str]] = []
    for link in expired:
        record = links.pop(link, None)
        if record is not None:
            _cancel_terminal_link_expiry(request, link)
            detached.append((link, record[0]))
    await asyncio.gather(*(_detach_terminal_link(link, session_id) for link, session_id in detached))


def _link_session(request: Request, link: str, session_id: str) -> bool:
    links, _ = _terminal_state(request)
    record = links.get(link)
    if record is None or record[0] != session_id:
        return False
    touched = _terminal_clock()
    links[link] = (session_id, touched)
    _schedule_terminal_link_expiry(request, link, touched)
    return True


@router.post("/terminal/links")
async def terminal_link_open(session_id: str, request: Request) -> JSONResponse:
    session = await asyncio.to_thread(_live_session, session_id)
    if isinstance(session, JSONResponse):
        return session
    await _reap_terminal_links(request)
    links, _ = _terminal_state(request)
    count = sum(owner == session_id for owner, _ in links.values())
    if count >= TERMINAL_LINKS_PER_SESSION:
        return _fail(409, "terminal_link_limit", "This session already has 8 terminal links open.")
    link = secrets.token_urlsafe(16)
    touched = _terminal_clock()
    links[link] = (session_id, touched)
    _schedule_terminal_link_expiry(request, link, touched)
    return JSONResponse({"ok": True, "data": {"link": link}}, headers=_NO_STORE)


@router.post("/terminal/links/{link}/messages")
async def terminal_link_messages(session_id: str, link: str, request: Request) -> JSONResponse:
    session = await asyncio.to_thread(_live_session, session_id)
    if isinstance(session, JSONResponse):
        return session
    await _reap_terminal_links(request)
    if not _link_session(request, link, session_id):
        return _fail(404, "terminal_link_not_found", TERMINAL_LINK_NOT_FOUND)
    body = await _body(request)
    if isinstance(body, JSONResponse):
        return body
    messages = body.get("messages")
    if not isinstance(messages, list) or any(not isinstance(raw, str) for raw in messages):
        return _fail(400, "invalid_messages", "Messages must be an array of JSON text.")
    for raw in messages:
        try:
            message = json.loads(raw)
        except ValueError:
            continue
        if isinstance(message, dict) and message.get("type") == "auth":
            return _fail(400, "invalid_messages", "Terminal authentication uses the engine bearer token.")
    answers: list[dict[str, Any]] = []
    try:
        for raw in _coalesce(messages):
            data = await _ask(session, "terminal.message", {"link": link, "raw": raw})
            answers.extend(message for message in data.get("messages", []) if isinstance(message, dict))
    except _DaemonLost as lost:
        return _terminal_closed(request, session_id, link, lost, answers)
    return JSONResponse({"messages": answers}, headers=_NO_STORE)


@router.post("/terminal/links/{link}/poll")
async def terminal_link_poll(session_id: str, link: str, request: Request) -> JSONResponse:
    session = await asyncio.to_thread(_live_session, session_id)
    if isinstance(session, JSONResponse):
        return session
    await _reap_terminal_links(request)
    if not _link_session(request, link, session_id):
        return _fail(404, "terminal_link_not_found", TERMINAL_LINK_NOT_FOUND)
    body = await _body(request)
    if isinstance(body, JSONResponse):
        return body
    ack = body.get("ack")
    if ack is not None and (type(ack) is not int or ack < 0):
        return _fail(400, "invalid_ack", "The terminal acknowledgement must be an integer or null.")
    deadline = _terminal_clock() + TERMINAL_HTTP_POLL_SECONDS
    queue = session.subscribe_terminal(link, after_seq=ack)
    try:
        while True:
            links, _ = _terminal_state(request)
            if await request.is_disconnected() or link not in links:
                break
            remaining = deadline - _terminal_clock()
            if remaining <= 0:
                break
            try:
                event = await asyncio.wait_for(queue.get(), min(0.25, remaining))
            except TimeoutError:
                continue
            if isinstance(event, dict) and event.get("type") == "daemon_closed":
                return _terminal_closed(request, session_id, link, _DaemonLost(bool(event.get("outdated"))), [])
            if not isinstance(event, dict) or event.get("link") != link:
                continue
            if event.get("type") == "terminal_output":
                messages = [item for item in event.get("messages", []) if isinstance(item, dict)]
                next_ack = event.get("ack") if type(event.get("ack")) is int else ack
                return JSONResponse({"ack": next_ack, "messages": messages}, headers=_NO_STORE)
            if event.get("type") == "terminal_exit":
                return JSONResponse(
                    {
                        "ack": event.get("ack") if type(event.get("ack")) is int else ack,
                        "messages": [{"type": "exit", "code": event.get("code")}],
                    },
                    headers=_NO_STORE,
                )
    except _DaemonLost as lost:
        return _terminal_closed(request, session_id, link, lost, [])
    finally:
        session.unsubscribe_terminal(link, queue)
    return JSONResponse({"ack": ack, "messages": []}, headers=_NO_STORE)


@router.delete("/terminal/links/{link}")
async def terminal_link_close(session_id: str, link: str, request: Request) -> JSONResponse:
    session = await asyncio.to_thread(_live_session, session_id)
    if isinstance(session, JSONResponse):
        return session
    await _reap_terminal_links(request)
    if not _link_session(request, link, session_id):
        return _fail(404, "terminal_link_not_found", TERMINAL_LINK_NOT_FOUND)
    links, _ = _terminal_state(request)
    links.pop(link, None)
    _cancel_terminal_link_expiry(request, link)
    try:
        await _ask(session, "terminal.detach", {"link": link})
    except _DaemonLost as lost:
        return _terminal_closed(request, session_id, link, lost, [])
    session.discard_terminal_history(link)
    return JSONResponse({"ok": True}, headers=_NO_STORE)


async def _guarded_pump(
    ws: WebSocket, session: EngineSession, link: str, session_id: str, wake: asyncio.Event
) -> None:
    try:
        await _pump(ws, session, link)
    except _DaemonLost as lost:
        await _lost(ws, session_id, lost.outdated, lost.message)  # closing the socket ends the forwarder too
    except (WebSocketDisconnect, RuntimeError):
        pass  # the client has gone


@router.websocket("/terminal")
async def code_terminal_ws(ws: WebSocket, session_id: str) -> None:
    """Terminal socket. Send ``auth`` first, then ``open``, ``input``, ``resize`` or ``close``.

    The server answers ``ready`` (with the ``sessionId`` to reattach by), ``output``, ``exit`` and ``error``.
    """
    await ws.accept()
    if not await _authenticated(ws):
        await ws.close(code=CLOSE_UNAUTHORIZED)
        return
    session = get_session_registry().get(session_id)
    if session is None or not await asyncio.to_thread(lambda: session.alive):
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            await ws.send_json({"type": "error", "message": "That session is not running."})
        await ws.close(code=CLOSE_NO_SESSION)
        return
    link = secrets.token_urlsafe(16)
    wake = asyncio.Event()
    pump = asyncio.ensure_future(_guarded_pump(ws, session, link, session_id, wake))
    try:
        # The socket stays open after a shell exits, until the client closes it.
        await _forward(ws, session, link, wake)
    except _DaemonLost as lost:
        await _lost(ws, session_id, lost.outdated, lost.message)
    except (WebSocketDisconnect, RuntimeError):
        pass  # the client has gone
    finally:
        pump.cancel()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(session.state.code_call("terminal.detach", {"link": link}), timeout=5.0)
        session.discard_terminal_history(link)
