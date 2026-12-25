"""Single-process, explicitly hosted mailbox for remote MCP OAuth callbacks.

This application is not mounted by the Kollab engine or PhoneLink relay. The
operator must deploy it behind trusted HTTPS infrastructure with query, header,
and request-body logging disabled before the experimental handoff can use it.
All state is bounded, ephemeral, and lost on restart. Do not run multiple
workers without an atomic shared-store implementation.
"""

import asyncio
import base64
import hashlib
import json
import math
import re
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator, Callable, TypeGuard
from urllib.parse import parse_qsl

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

_OPAQUE = re.compile(r"[A-Za-z0-9_-]{43,128}\Z")
_MAX_BODY = 32768
_NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_SCRIPT = 'history.replaceState(null,"",location.pathname);'
_SCRIPT_HASH = base64.b64encode(hashlib.sha256(_SCRIPT.encode()).digest()).decode()
_PAGE = (
    f"<!doctype html><html><head><script>{_SCRIPT}</script></head>"
    "<body>Return to Kollab to finish sign-in.</body></html>"
)
_PAGE_HEADERS = {
    **_NO_STORE,
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'none'; "
        f"script-src 'sha256-{_SCRIPT_HASH}'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}


@dataclass(slots=True, repr=False)
class _Mailbox:
    secret: bytes
    expires: float
    status: str = "pending"
    response: dict[str, str | None] | None = None
    timer: asyncio.TimerHandle | None = None


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("ascii")).digest()


def _opaque(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and _OPAQUE.fullmatch(value) is not None


def _json(status: int, body: dict[str, Any]) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers=_NO_STORE)


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


async def _body(request: Request, *, digest_only: bool = False) -> tuple[dict[str, str] | None, int]:
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > _MAX_BODY:
            return None, 413
        raw.extend(chunk)
    try:
        value = json.loads(raw, object_pairs_hook=_unique_pairs)
        if not isinstance(value, dict):
            raise ValueError
        if digest_only:
            if (set(value) != {"state_digest"} or not isinstance(value["state_digest"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", value["state_digest"])):
                raise ValueError
        elif set(value) != {"state", "secret"} or not _opaque(value["state"]) or not _opaque(value["secret"]):
            raise ValueError
        return value, 200
    except ValueError, UnicodeError, RecursionError:
        return None, 400


def _callback_values(raw: bytes) -> tuple[str, dict[str, str | None]] | None:
    if len(raw) > _MAX_BODY:
        return None
    try:
        pairs = parse_qsl(
            raw.decode("ascii"), keep_blank_values=True, strict_parsing=True, max_num_fields=32, errors="strict"
        )
        values: dict[str, str] = {}
        for key, value in pairs:
            if key in {"state", "code", "error", "iss"}:
                if key in values:
                    raise ValueError
                values[key] = value
        state, code, error, issuer = (values.get(key) for key in ("state", "code", "error", "iss"))
        if not _opaque(state) or (code is None) == (error is None):
            raise ValueError
        selected = code if code is not None else error
        if (
            not selected
            or len(selected) > (8192 if code is not None else 256)
            or any(not 32 <= ord(char) <= 126 for char in selected)
        ):
            raise ValueError
        if issuer is not None and (
            not issuer or len(issuer) > 8192 or any(ord(char) < 32 or ord(char) == 127 for char in issuer)
        ):
            raise ValueError
        return state, {"code": code, "issuer": issuer, "error": error}
    except ValueError, UnicodeError:
        return None


def create_callback_app(
    service_secret: str,
    *,
    clock: Callable[[], float] = time.monotonic,
    ttl: float = 300,
    limit: int = 128,
) -> FastAPI:
    """Create an isolated callback application; never enable it implicitly."""
    if (
        not _opaque(service_secret)
        or isinstance(ttl, bool)
        or not isinstance(ttl, (int, float))
        or not math.isfinite(ttl)
        or not 0 < ttl <= 300
        or isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= 10000
    ):
        raise ValueError("Invalid callback mailbox configuration")
    service_digest = _digest(service_secret)
    generation = secrets.token_urlsafe(32)
    entries: dict[bytes, _Mailbox] = {}
    # A delayed arm may arrive arbitrarily late. Retain only its state digest,
    # bounded by the same configured capacity, until this service stops.
    fences: set[bytes] = set()

    def authorized(request: Request) -> bool:
        headers = [value for name, value in request.scope.get("headers", []) if name.lower() == b"authorization"]
        if len(headers) != 1:
            return False
        try:
            text = headers[0].decode("ascii")
            if not text.startswith("Bearer ") or not _opaque(text[7:]):
                return False
            return secrets.compare_digest(_digest(text[7:]), service_digest)
        except UnicodeError:
            return False

    def discard(key: bytes, entry: _Mailbox) -> None:
        if entries.get(key) is entry:
            del entries[key]
            entry.response = None
            if entry.timer is not None:
                entry.timer.cancel()

    def expire_one(key: bytes, entry: _Mailbox) -> None:
        remaining = entry.expires - clock()
        if remaining <= 0:
            discard(key, entry)
        elif entries.get(key) is entry:
            entry.timer = asyncio.get_running_loop().call_later(remaining, expire_one, key, entry)

    def expire() -> None:
        now = clock()
        for key, value in tuple(entries.items()):
            if now >= value.expires:
                discard(key, value)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            for key, value in tuple(entries.items()):
                discard(key, value)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    def reply(status: int, body: dict[str, Any]) -> JSONResponse:
        response = _json(status, body)
        response.headers["X-Kollab-Mailbox-Generation"] = generation
        return response

    def error_response(status: int) -> JSONResponse:
        return reply(status, {"error": "Callback mailbox request unavailable"})

    @app.post("/v1/generation")
    async def get_generation(request: Request) -> JSONResponse:
        if not authorized(request):
            return _json(401, {"error": "Callback mailbox request unavailable"})
        return reply(200, {"generation": generation})

    async def checked_body(
        request: Request, *, digest_only: bool = False
    ) -> tuple[dict[str, str] | None, JSONResponse | None]:
        if not authorized(request):
            return None, _json(401, {"error": "Callback mailbox request unavailable"})
        generations = [value for name, value in request.scope.get("headers", [])
                       if name.lower() == b"x-kollab-mailbox-generation"]
        if len(generations) != 1 or not secrets.compare_digest(generations[0], generation.encode("ascii")):
            return None, error_response(409)
        value, status = await _body(request, digest_only=digest_only)
        if value is None:
            return None, error_response(status)
        return value, None

    @app.post("/v1/arm")
    async def arm(request: Request) -> JSONResponse:
        body, error = await checked_body(request)
        if error is not None or body is None:
            return error if error is not None else error_response(400)
        expire()
        state = _digest(body["state"])
        secret = _digest(body["secret"])
        if (
            secrets.compare_digest(secret, state)
            or secrets.compare_digest(secret, service_digest)
            or secrets.compare_digest(state, service_digest)
        ):
            return error_response(400)
        if state in fences:
            return error_response(409)
        if len(fences) >= limit:
            return error_response(503)
        fences.add(state)
        entry = _Mailbox(secret, clock() + ttl)
        entries[state] = entry
        entry.timer = asyncio.get_running_loop().call_later(ttl, expire_one, state, entry)
        return reply(201, {"status": "armed"})

    @app.post("/v1/poll")
    async def poll(request: Request) -> JSONResponse:
        body, error = await checked_body(request)
        if error is not None or body is None:
            return error if error is not None else error_response(400)
        expire()
        entry = entries.get(_digest(body["state"]))
        if (
            entry is None
            or entry.status == "closed"
            or not secrets.compare_digest(entry.secret, _digest(body["secret"]))
        ):
            return error_response(404)
        if entry.status == "pending":
            return reply(200, {"status": "pending"})
        response = {"status": "complete", "state": body["state"], **(entry.response or {})}
        entry.status, entry.response = "closed", None
        return reply(200, response)

    @app.post("/v1/cancel")
    async def cancel(request: Request) -> JSONResponse:
        body, error = await checked_body(request)
        if error is not None or body is None:
            return error if error is not None else error_response(400)
        expire()
        entry = entries.get(_digest(body["state"]))
        if (
            entry is None
            or entry.status == "closed"
            or not secrets.compare_digest(entry.secret, _digest(body["secret"]))
        ):
            return error_response(404)
        entry.status, entry.response = "closed", None
        return reply(200, {"status": "cancelled"})

    @app.post("/v1/abandon")
    async def abandon(request: Request) -> JSONResponse:
        body, error = await checked_body(request, digest_only=True)
        if error is not None or body is None:
            return error if error is not None else error_response(400)
        expire()
        state = bytes.fromhex(body["state_digest"])
        if state not in fences and len(fences) >= limit:
            return error_response(503)
        fences.add(state)
        entry = entries.get(state)
        if entry is not None:
            discard(state, entry)
        return reply(200, {"status": "abandoned"})

    @app.get("/callback")
    async def callback(request: Request) -> HTMLResponse:
        expire()
        parsed = _callback_values(request.scope.get("query_string", b""))
        if parsed is not None:
            state, response = parsed
            entry = entries.get(_digest(state))
            if entry is not None and entry.status == "pending":
                entry.status, entry.response = "complete", response
        return HTMLResponse(_PAGE, headers=_PAGE_HEADERS)

    return app
