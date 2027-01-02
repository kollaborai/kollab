"""Engine access to the shared plugin inventory."""

import asyncio
import hashlib
import importlib.abc
import importlib.machinery
import inspect
import ipaddress
import json
import logging
import os
import secrets
import stat
import sys
import threading
import time
import types
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, WebSocketException
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from sse_starlette.sse import EventSourceResponse

from kollabor_config.atomic_write import write_text_atomic
from kollabor_config.file_lock import locked_file
from kollabor_plugins.context import PluginWorkspaceSessionError, WorkspaceSessionScope
from kollabor_plugins.redaction import redact_sensitive_text
from kollabor_plugins.tokens import PluginTokenFiles

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/plugins", tags=["plugins"])


def remote_plugin_route_allowed(method: str, path: str) -> bool:
    """Allow only the explicitly remote-readable plugin surface.

    Plugin API methods need a second endpoint-level local-only check in the
    engine; callers must mark the request as remote when forwarding them.
    """
    parts = path.strip("/").split("/")
    if not parts or parts[0] != "plugins":
        return True
    if "\\" in path or "\x00" in path or "%" in path or any(part in {"", ".", ".."} for part in parts):
        return False
    method = method.upper()
    if len(parts) == 1:
        return method == "GET"
    if len(parts) == 2:
        return method == "GET" and parts[1] == "events"
    if parts[1] == "jobs" and (len(parts) == 3 or (len(parts) == 4 and parts[3] == "confirm")):
        return False
    tail = parts[2:]
    if tail[0] == "api" and len(tail) >= 2:
        return True
    if tail == ["events"]:
        return method in {"GET", "POST"}
    if tail == ["agents"]:
        return method == "POST"
    if len(tail) == 2 and tail[0] == "agents":
        return method in {"GET", "DELETE"}
    if method != "GET":
        return False
    return tail in (["settings"], ["usage"]) or (
        len(tail) == 3 and tail[0] == "services" and tail[2] == "log"
    )


class PluginEventHub:
    """Bounded, per-engine in-memory streams; disconnected subscribers are removed."""

    def __init__(self):
        self._lock = threading.Lock()
        self._subscribers: dict[str | None, dict[asyncio.Queue, asyncio.AbstractEventLoop]] = {}
        self._heartbeats: dict[tuple[str, str], float] = {}
        self.heartbeat_monitor_since = time.time()

    def subscribe(self, plugin_id: str | None) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        loop = asyncio.get_running_loop()
        with self._lock:
            self._subscribers.setdefault(plugin_id, {})[queue] = loop
        return queue

    def unsubscribe(self, plugin_id: str | None, queue: asyncio.Queue) -> None:
        with self._lock:
            subscribers = self._subscribers.get(plugin_id, {})
            subscribers.pop(queue, None)
            if not subscribers:
                self._subscribers.pop(plugin_id, None)

    def subscriber_count(self, plugin_id: str | None) -> int:
        with self._lock:
            return len(self._subscribers.get(plugin_id, {}))

    @staticmethod
    def _enqueue(queue: asyncio.Queue, event: dict) -> None:
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(event)

    def publish(self, plugin_id: str | None, topic: str, data: Any) -> dict:
        event = {"topic": topic, "data": data, "ts": time.time()}
        with self._lock:
            if plugin_id is not None and topic == "heartbeat" and isinstance(data, dict):
                service = data.get("service")
                if isinstance(service, str):
                    self._heartbeats[(plugin_id, service)] = event["ts"]
            subscribers = tuple(self._subscribers.get(plugin_id, {}).items())
        for queue, loop in subscribers:
            try:
                loop.call_soon_threadsafe(self._enqueue, queue, event)
            except RuntimeError:
                self.unsubscribe(plugin_id, queue)
                logger.debug("Removed plugin event subscriber with a closed loop")
        return event

    def publish_change(self) -> dict:
        return self.publish(None, "plugins-changed", {})

    def heartbeat(self, plugin_id: str, service: str) -> float | None:
        with self._lock:
            return self._heartbeats.get((plugin_id, service))


def _event_response(hub: PluginEventHub, plugin_id: str | None) -> EventSourceResponse:
    async def events():
        queue = hub.subscribe(plugin_id)
        try:
            while True:
                yield {"data": json.dumps(await queue.get(), ensure_ascii=False)}
        finally:
            hub.unsubscribe(plugin_id, queue)

    return EventSourceResponse(events())


@router.get("")
def list_plugins(request: Request):
    from kollabor_plugins.registry import _finite_service_number, _normalize_plugin_entry, plugin_entries

    entries = plugin_entries()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        plugin_id = entry.get("id")
        error = request.app.state.plugin_dispatcher.errors.get(plugin_id)
        if error and entry.get("state") == "ok":
            entry["state"] = "error"
            entry["error"] = "Python entry failed while loading; see the process log for details."
        for service in entry.get("services", []):
            if isinstance(service, dict) and isinstance(service.get("name"), str):
                service["heartbeat"] = _finite_service_number(
                    request.app.state.plugin_events.heartbeat(plugin_id, service["name"])
                )
                service["heartbeat_monitor_since"] = _finite_service_number(
                    request.app.state.plugin_events.heartbeat_monitor_since
                )
    normalized = [_normalize_plugin_entry(entry) for entry in entries]
    server_time = _finite_service_number(time.time())
    return {"schema": 1, "plugins": [entry for entry in normalized if entry is not None], "server_time": server_time}


@router.get("/events")
async def plugin_changes(request: Request):
    return _event_response(request.app.state.plugin_events, None)


class InstallPluginRequest(BaseModel):
    source: str = Field(min_length=1, max_length=4096)


class ConfirmPluginJobRequest(BaseModel):
    commit: str = Field(min_length=40, max_length=64)
    files_sha256: str = Field(min_length=64, max_length=64)


@router.post("/install", status_code=202)
async def install_plugin(request: Request, body: InstallPluginRequest):
    return request.app.state.plugin_jobs.start_install(body.source)


class AddMadePluginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    files_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


@router.post("/made/{made_id}/install", status_code=202)
async def install_made_plugin(request: Request, made_id: str, body: AddMadePluginRequest):
    """Stage a plugin made by Create Plugin; the job is then reviewed and confirmed like any other install."""
    if not _full_local_user(request.scope):
        raise HTTPException(status_code=403, detail="Adding a made plugin requires local user authorization")
    return request.app.state.plugin_jobs.start_made(made_id, body.files_sha256)


@router.get("/jobs/{job_id}")
async def get_plugin_job(request: Request, job_id: str):
    return request.app.state.plugin_jobs.get(job_id)


@router.delete("/jobs/{job_id}")
async def cancel_plugin_job(request: Request, job_id: str):
    return await request.app.state.plugin_jobs.cancel(job_id)


@router.post("/jobs/{job_id}/confirm")
async def confirm_plugin_job(request: Request, job_id: str, body: ConfirmPluginJobRequest):
    return await request.app.state.plugin_jobs.confirm(job_id, body.commit, body.files_sha256)


class PluginEvent(BaseModel):
    topic: str = Field(min_length=1, max_length=200)
    data: Any


@router.get("/{plugin_id}/events")
async def plugin_events(request: Request, plugin_id: str):
    if _package_context(plugin_id) is None:
        raise HTTPException(status_code=404, detail="Plugin not found")
    return _event_response(request.app.state.plugin_events, plugin_id)


@router.post("/{plugin_id}/events")
async def post_plugin_event(request: Request, plugin_id: str, event: PluginEvent):
    context = _package_context(plugin_id)
    if context is None:
        raise HTTPException(status_code=404, detail="Plugin not found")
    try:
        _validate_plugin_event(context.manifest, event.topic, event.data)
    except OverflowError as exc:
        raise HTTPException(status_code=413, detail="Plugin event data is too large") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    request.app.state.plugin_events.publish(plugin_id, event.topic, event.data)
    return {"ok": True}


def _package_context(plugin_id: str):
    """Resolve an installed or attached package without importing its code."""
    from kollabor_plugins.context import PluginContext
    from kollabor_plugins.packages import _read_registry
    from kollabor_plugins.settings import _valid_data_id

    if not _valid_data_id(plugin_id):
        return None
    home = Path.home() / ".kollab"
    try:
        registry = _read_registry(home / "plugins.json")
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="Cannot read plugin registry") from exc
    if plugin_id.endswith("@dev"):
        folder = registry["dev"].get(plugin_id.removesuffix("@dev"))
        if not isinstance(folder, str):
            return None
        root = Path(folder)
    else:
        if not isinstance(registry["plugins"].get(plugin_id), dict):
            return None
        root = home / "plugins" / plugin_id
    try:
        manifest = json.loads((root / "kollab-plugin.json").read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("id") != plugin_id.removesuffix("@dev"):
            raise ValueError("Invalid plugin manifest")
    except (OSError, UnicodeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail="Cannot read plugin manifest") from exc
    return PluginContext(plugin_id, root, home / "plugin-data" / plugin_id, manifest)


def _validate_plugin_event(manifest: dict, topic: str, data: Any) -> None:
    if not isinstance(topic, str) or not 1 <= len(topic) <= 200:
        raise ValueError("Invalid plugin event topic")
    if topic == "heartbeat":
        services = manifest.get("services", {})
        service = data.get("service") if isinstance(data, dict) else None
        if not isinstance(services, dict) or not isinstance(service, str) or service not in services:
            raise ValueError("Unknown heartbeat service")
    try:
        serialized = json.dumps(data, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid plugin event data") from exc
    if len(serialized.encode("utf-8")) > 65536:
        raise OverflowError("Plugin event data is too large")


_remote_plugin_request: ContextVar[str | None] = ContextVar("remote_plugin_request", default=None)
# A retained-run start/answer is accepted only during the matching local user
# POST, not a plugin-token call or a task inheriting a completed request.
_interactive_agent_request: ContextVar[dict | None] = ContextVar("interactive_agent_request", default=None)


def _interactive_scope(scope, plugin_id: str, remote: bool) -> dict | None:
    # The selected-view capability is for reads, never for admitting agent work.
    if remote or scope["type"] != "http" or scope.get("method") != "POST":
        return None
    if any(key.lower() == b"x-kollab-workspace-view" for key, _ in scope.get("headers", [])):
        return None
    return {"plugin_id": plugin_id, "active": True} if _full_local_user(scope) else None


def _require_interactive_agent_request(plugin_id: str, root: Path):
    from kollabor_plugins.agent_runs import Refused

    scope = _interactive_agent_request.get()
    if not scope or not scope.get("active") or scope.get("plugin_id") != plugin_id:
        raise Refused("Resumable runs require a local user request")
    from kollabor_plugins.packages import _read_registry
    from kollabor_plugins.services import _approved_service_root

    home = Path.home() / ".kollab"
    try:
        registry = _read_registry(home / "plugins.json")
        approved_root, record = _approved_service_root(home, registry, plugin_id)
        if approved_root.resolve() != root.resolve() or "agents" not in record.get("granted", []):
            raise ValueError("Grant or root changed")
        if not plugin_id.endswith("@dev") and (record.get("enabled") is not True or plugin_id in registry["dev"]):
            raise ValueError("Plugin is disabled or shadowed")
    except (OSError, TypeError, ValueError) as exc:
        raise Refused("Plugin approval changed", 409) from exc



def _local_guard(endpoint):
    def check():
        remote = _remote_plugin_request.get()
        if remote == "websocket":
            raise WebSocketException(code=1008, reason="Plugin route is local only")
        if remote:
            raise HTTPException(status_code=403, detail="Plugin route is local only")

    if inspect.iscoroutinefunction(endpoint):
        @wraps(endpoint)
        async def async_guarded(*args, **kwargs):
            check()
            return await endpoint(*args, **kwargs)

        return async_guarded

    @wraps(endpoint)
    def guarded(*args, **kwargs):
        check()
        return endpoint(*args, **kwargs)

    return guarded



@dataclass
class _WorkspaceViewLease:
    plugin_id: str
    view_id: str
    session_id: str
    session: Any
    workspace: Path
    revision: str
    method: str
    path: str
    query: bytes
    expires: float
    active: bool = True
    consumed: bool = False
    capability: str = "workspace:read"
    body_sha256: str | None = None


_workspace_view_request: ContextVar[_WorkspaceViewLease | None] = ContextVar(
    "workspace_view_request", default=None
)
_WORKSPACE_VIEW_TTL = 15.0
_WORKSPACE_VIEW_MAX = 128
_REVIEW_ACTIONS = frozenset({"review/start", "review/answer", "review/apply", "review/cancel"})
_REVIEW_AGENT_ACTIONS = frozenset({"review/start", "review/answer"})
_REVIEW_PLUGIN_IDS = frozenset({"manucraft", "manucraft@dev"})
_REVIEW_MAX_BODY = 32000


def _full_local_user(scope) -> bool:
    from ..server import validate_token
    headers = scope.get("headers", [])
    if any(key.lower() == b"x-kollab-plugin-remote" and value.strip() == b"1" for key, value in headers):
        return False
    auth_headers = [value for key, value in headers if key.lower() == b"authorization"]
    if len(auth_headers) != 1:
        return False
    try:
        peer = scope.get("client")
        if not peer or not ipaddress.ip_address(peer[0].split("%")[0]).is_loopback:
            return False
        auth = auth_headers[0].decode("latin-1")
        return auth.startswith("Bearer ") and validate_token(auth[7:])
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def _workspace_revision(context):
    from kollabor_plugins.packages import files_sha256
    return files_sha256(context.root)


class _WorkspaceSessions:
    """Resolve only live local sessions and never trust a browser workspace path."""

    def __init__(self, plugin_id, manifest, current_grants, session_registry):
        self._plugin_id = plugin_id
        self._manifest = manifest
        self._current_grants = current_grants
        self._session_registry = session_registry

    def review_granted(self) -> bool:
        try:
            return {"workspace:read", "workspace:review", "agents"} <= set(
                self._manifest.get("uses", [])
            ) and {"workspace:read", "workspace:review", "agents"} <= set(
                self._current_grants()
            )
        except Exception:
            return False

    def resolve(self, session_id: str | None = None) -> WorkspaceSessionScope:
        return self._resolve("workspace:read", session_id)

    def resolve_draft(self, body: bytes) -> WorkspaceSessionScope:
        lease = _workspace_view_request.get()
        if (
            not lease
            or lease.capability != "workspace:draft"
            or not isinstance(body, bytes)
            or len(body) > 3 * 1024 * 1024
            or hashlib.sha256(body).hexdigest() != lease.body_sha256
        ):
            raise PluginWorkspaceSessionError(
                403,
                "draft_body_scope_required",
                "Exact authorized draft request required.",
            )
        return self._resolve("workspace:draft")

    def resolve_review(self) -> WorkspaceSessionScope:
        if not self.review_granted():
            raise PluginWorkspaceSessionError(
                403,
                "review_not_granted",
                "Chapter review requires explicit workspace:review and agents approval.",
            )
        return self._resolve("workspace:review")

    def _resolve(self, capability: str, session_id: str | None = None) -> WorkspaceSessionScope:
        lease = _workspace_view_request.get()
        if (
            not lease or not lease.active or not lease.consumed
            or time.monotonic() >= lease.expires or lease.plugin_id != self._plugin_id
            or lease.capability != capability
            or (session_id is not None and session_id != lease.session_id)
        ):
            raise PluginWorkspaceSessionError(
                403, "workspace_view_scope_required",
                "Open the selected folder's plugin view to read its workspace.",
            )
        scope = self._resolve_local(lease.session_id, capability)
        if (
            self._session_registry().get(lease.session_id) is not lease.session
            or scope.workspace_root != lease.workspace
        ):
            raise PluginWorkspaceSessionError(
                409, "workspace_view_changed", "The selected workspace session changed."
            )
        return scope

    def _resolve_local(self, session_id: str, capability: str = "workspace:read") -> WorkspaceSessionScope:
        if _remote_plugin_request.get() is not None:
            raise PluginWorkspaceSessionError(
                403,
                "plugin_route_local_only",
                "Workspace access is available only to local plugin requests.",
            )
        uses = self._manifest.get("uses", ())
        if not isinstance(uses, list) or capability not in uses:
            raise PluginWorkspaceSessionError(
                403,
                f"{capability.replace(':', '_')}_not_declared",
                f"Plugin has not declared the {capability} capability.",
            )
        try:
            grants = self._current_grants()
        except Exception:
            raise PluginWorkspaceSessionError(
                409,
                "plugin_approval_changed",
                "Plugin approval or files changed.",
            ) from None
        if capability not in grants:
            raise PluginWorkspaceSessionError(
                403,
                f"{capability.replace(':', '_')}_not_granted",
                f"Plugin does not have the {capability} grant.",
            )
        if not isinstance(session_id, str) or not session_id or len(session_id) > 256:
            raise PluginWorkspaceSessionError(
                400, "invalid_session_id", "A valid session ID is required."
            )
        try:
            sessions = self._session_registry()
            if not isinstance(sessions, dict):
                raise TypeError("Session registry is unavailable")
            session = sessions.get(session_id)
        except Exception:
            raise PluginWorkspaceSessionError(
                503,
                "session_registry_unavailable",
                "The workspace session registry is unavailable.",
            ) from None
        try:
            registered_id = session.session_id if session is not None else None
        except Exception:
            registered_id = None
        if registered_id != session_id:
            raise PluginWorkspaceSessionError(
                404, "session_not_found", "The selected session was not found."
            )
        try:
            device = session.device
        except Exception:
            device = None
        if device != "":
            raise PluginWorkspaceSessionError(
                403,
                "remote_session",
                "Workspace access is available only for local sessions.",
            )
        try:
            alive = bool(session.alive)
        except Exception:
            alive = False
        if not alive:
            raise PluginWorkspaceSessionError(
                409,
                "session_not_live",
                "The selected session is no longer live.",
            )
        try:
            workspace = session.workspace
        except Exception:
            workspace = None
        if workspace is None:
            raise PluginWorkspaceSessionError(
                409,
                "session_has_no_workspace",
                "The selected session has no workspace.",
            )
        try:
            workspace_root = Path(workspace).expanduser().resolve(strict=True)
        except (OSError, RuntimeError, TypeError, ValueError):
            raise PluginWorkspaceSessionError(
                409,
                "session_has_no_workspace",
                "The selected session has no workspace.",
            ) from None
        if not workspace_root.is_dir():
            raise PluginWorkspaceSessionError(
                409,
                "session_has_no_workspace",
                "The selected session has no workspace.",
            )
        return WorkspaceSessionScope(self._plugin_id, session_id, workspace_root)


def _workspace_session_error_response(
    request: Request, exc: PluginWorkspaceSessionError
):
    return JSONResponse(
        {
            "error": {
                "code": exc.code,
                "message": exc.message,
            }
        },
        status_code=exc.status_code,
    )


def _engine_context(plugin_id: str, hub: PluginEventHub):
    """Create capabilities only for an enabled, still-approved package."""
    from kollabor_plugins.context import PluginContext
    from kollabor_plugins.packages import _read_registry
    from kollabor_plugins.services import _approved_service_root

    from ..server import get_session_registry

    context = _package_context(plugin_id)
    home = Path.home() / ".kollab"
    if context is None:
        from kollabor_plugins.bundled_approval import CREATOR_ID, review_bundle
        if plugin_id != CREATOR_ID:
            raise HTTPException(status_code=404, detail="Plugin not found")
        try:
            root, manifest, _ = review_bundle(home, _read_registry(home / "plugins.json"), plugin_id)
            context = PluginContext(plugin_id, root, home / "plugin-data" / plugin_id, manifest)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=404, detail="Bundled plugin unavailable") from exc
    try:
        registry = _read_registry(home / "plugins.json")
        root, record = _approved_service_root(home, registry, plugin_id)
        if not plugin_id.endswith("@dev") and record.get("enabled") is not True:
            raise HTTPException(status_code=403, detail="Plugin is disabled")
        granted = record.get("granted", [])
        if not isinstance(granted, list) or any(not isinstance(grant, str) for grant in granted):
            raise ValueError("Invalid plugin grants")
        if root.resolve() != context.root.resolve():
            raise ValueError("Plugin root changed")
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=409, detail="Plugin approval or files changed") from exc

    def publish(own_id, topic, data):
        _validate_plugin_event(context.manifest, topic, data)
        return hub.publish(own_id, topic, data)

    def notify(own_id, text, button):
        if not isinstance(text, str) or not text.strip() or "\n" in text or "\r" in text:
            raise ValueError("Invalid plugin notice text")
        payload = {"plugin_id": own_id, "text": text, "button": button}
        _validate_plugin_event(context.manifest, "notice", payload)
        return hub.publish(None, "notice", payload)

    approved_revision = (
        _workspace_revision(context)
        if any(
            grant in granted
            for grant in ("workspace:read", "workspace:draft", "workspace:review")
        )
        else None
    )

    def current_grants():
        latest_registry = _read_registry(home / "plugins.json")
        latest_root, latest_record = _approved_service_root(
            home, latest_registry, plugin_id
        )
        if not plugin_id.endswith("@dev") and latest_record.get("enabled") is not True:
            return frozenset()
        if latest_root.resolve() != root.resolve():
            return frozenset()
        if approved_revision is not None and _workspace_revision(context) != approved_revision:
            return frozenset()
        latest_grants = latest_record.get("granted", [])
        if not isinstance(latest_grants, list) or any(
            not isinstance(item, str) for item in latest_grants
        ):
            return frozenset()
        return frozenset(latest_grants)

    workspace_sessions = _WorkspaceSessions(
        plugin_id, context.manifest, current_grants, get_session_registry
    )
    built = PluginContext(
        plugin_id,
        root,
        context.data,
        context.manifest,
        grants=granted,
        publish=publish,
        notify=notify,
        heartbeat=hub.heartbeat,
        local_guard=_local_guard,
        workspace_sessions=workspace_sessions,
    )
    built.agents = type(built.agents)(_AgentRunner(built))
    return built


class WorkspaceViewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=256)
    view_id: str = Field(min_length=1, max_length=256)
    method: str
    path: str = Field(min_length=1, max_length=2048)
    capability: str = "workspace:read"
    body_sha256: str | None = None


_DRAFT_ROUTES = {"draft/base", "draft/open", "draft/revisions", "draft/start", "draft/save", "draft/restore"}


class WorkspaceReviewRequest(WorkspaceViewRequest):
    body_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


@router.post("/{plugin_id}/workspace-view")
async def mint_workspace_view(request: Request, plugin_id: str, body: WorkspaceViewRequest):
    """A first-party local view may request exactly one scoped read."""
    return await _mint_workspace_lease(request, plugin_id, body, review=False)


@router.post("/{plugin_id}/workspace-review")
async def mint_workspace_review(request: Request, plugin_id: str, body: WorkspaceReviewRequest):
    """A host-confirmed ManuCraft action, distinct from read authorization."""
    return await _mint_workspace_lease(request, plugin_id, body, review=True)


async def _mint_workspace_lease(request, plugin_id, body, *, review):
    if not _full_local_user(request.scope):
        raise HTTPException(403, "Workspace views require local user authorization")
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(body.path)
    except ValueError:
        raise HTTPException(422, "Invalid plugin workspace read route") from None
    if (
        body.method not in {"GET", "POST"} or parts.scheme or parts.netloc or parts.fragment
        or not parts.path or parts.path.startswith("/") or "%" in parts.path
        or "\\" in parts.path or any(part in {"", ".", ".."} for part in parts.path.split("/"))
        or any(not (char.isascii() and (char.isalnum() or char in "/_.-")) for char in parts.path)
        or not parts.query.isascii()
    ):
        raise HTTPException(422, "Invalid plugin workspace read route")
    if review:
        if (
            body.capability != "workspace:read"
            or plugin_id not in _REVIEW_PLUGIN_IDS
            or body.view_id != "book-workspace"
            or body.method != "POST"
            or parts.path not in _REVIEW_ACTIONS
            or parts.query
        ):
            raise HTTPException(403, "Unsupported chapter review action")
        capability = "workspace:review"
    else:
        capability = body.capability
        if plugin_id in _REVIEW_PLUGIN_IDS and parts.path in _REVIEW_ACTIONS:
            raise HTTPException(403, "Read authorization cannot perform chapter review actions")
        if capability == "workspace:draft":
            if (
                body.method != "POST"
                or body.path not in _DRAFT_ROUTES
                or not body.body_sha256
                or len(body.body_sha256) != 64
                or any(c not in "0123456789abcdef" for c in body.body_sha256)
            ):
                raise HTTPException(422, "Invalid draft operation or body digest")
        elif capability != "workspace:read" or body.body_sha256 is not None or parts.path in _DRAFT_ROUTES:
            raise HTTPException(422, "Selected-view capability does not permit this route")
    context = _engine_context(plugin_id, request.app.state.plugin_events)
    if review and not context.workspace_sessions.review_granted():
        raise HTTPException(403, "Chapter review requires explicit approval")
    revision = _workspace_revision(context)
    views = context.manifest.get("contributes", {}).get("views", [])
    if not any(isinstance(view, dict) and view.get("id") == body.view_id for view in views):
        raise HTTPException(403, "Workspace access requires a declared session view")
    from kollabor_plugins.packages import _read_registry

    from ..server import get_session_registry
    registry = _read_registry(Path.home() / ".kollab" / "plugins.json")
    if not plugin_id.endswith("@dev") and plugin_id in registry["dev"]:
        raise HTTPException(403, "Plugin is shadowed")
    session = get_session_registry().get(body.session_id)
    try:
        scope = context.workspace_sessions._resolve_local(body.session_id, capability)
    except PluginWorkspaceSessionError as exc:
        return _workspace_session_error_response(request, exc)
    # The canonical session object, root and approved revision are captured,
    # never supplied by the plugin or browser as a path.
    if get_session_registry().get(body.session_id) is not session or _workspace_revision(context) != revision:
        raise HTTPException(409, "Selected session or plugin changed during authorization")
    now = time.monotonic()
    leases = request.app.state.plugin_dispatcher.workspace_views
    for nonce, lease in list(leases.items()):
        if lease.expires <= now:
            lease.active = False
            leases.pop(nonce, None)
    if len(leases) >= _WORKSPACE_VIEW_MAX:
        raise HTTPException(429, "Too many pending workspace reads")
    nonce = secrets.token_urlsafe(32)
    leases[nonce] = _WorkspaceViewLease(
        plugin_id, body.view_id, body.session_id, session, scope.workspace_root,
        revision, body.method, f"/plugins/{plugin_id}/api/{parts.path}",
        parts.query.encode("ascii"), now + _WORKSPACE_VIEW_TTL,
        capability=capability, body_sha256=body.body_sha256,
    )
    return JSONResponse({"nonce": nonce}, headers={"Cache-Control": "no-store"})


@router.delete("/{plugin_id}/workspace-view/{nonce}")
async def revoke_workspace_view(request: Request, plugin_id: str, nonce: str):
    if not _full_local_user(request.scope):
        raise HTTPException(403, "Workspace views require local user authorization")
    leases = request.app.state.plugin_dispatcher.workspace_views
    lease = leases.get(nonce)
    if lease is not None and lease.plugin_id == plugin_id:
        lease.active = False
        leases.pop(nonce, None)
    return {"ok": True}


class _AgentRunner:
    """ctx.agents inside the engine; the routes below use it too."""

    def __init__(self, context):
        self.context = context

    def _manucraft_review(self, action: str | None = None):
        if self.context.id not in _REVIEW_PLUGIN_IDS or "workspace:review" not in (
            self.context.manifest or {}
        ).get("uses", []):
            return False
        from kollabor_plugins.agent_runs import Refused
        lease = _workspace_view_request.get()
        if not lease or not lease.active or not lease.consumed or lease.plugin_id != self.context.id:
            raise Refused("ManuCraft requires a scoped selected-chapter review")
        relative = lease.path.removeprefix(f"/plugins/{self.context.id}/api/")
        if action is not None and (lease.capability != "workspace:review" or relative != action):
            raise Refused("This selected-chapter action is not authorized")
        if action is None and relative not in {"review/status", *_REVIEW_ACTIONS}:
            raise Refused("This selected-chapter status is not authorized")
        if lease.capability == "workspace:review":
            self.context.workspace_sessions.resolve_review()
        else:
            self.context.workspace_sessions.resolve()
            if not self.context.workspace_sessions.review_granted():
                raise Refused("Chapter review requires explicit approval")
        return True

    async def start(self, request: dict) -> dict:
        from ..plugin_agent_runs import start_run

        if self._manucraft_review("review/start"):
            from kollabor_plugins.agent_runs import Refused

            if (
                request.get("allow_resume") is not True
                or request.get("tools") != []
                or request.get("approval") != "ask"
                or request.get("secrets")
                or request.get("env")
                or request.get("agent") != "panel-update"
                or not request.get("loadout")
            ):
                raise Refused("Chapter review requires the isolated no-tool native agent")
            try:
                projects = self.context.data / "panel-agent-projects"
                folder = Path(request["folder"])
                if (
                    self.context.data.is_symlink()
                    or projects.is_symlink()
                    or folder.is_symlink()
                    or folder.resolve(strict=True).parent
                    != projects.resolve(strict=True)
                    or not folder.is_dir()
                ):
                    raise ValueError("Not a disposable project")
            except (OSError, ValueError, TypeError, KeyError) as exc:
                raise Refused("Chapter review requires its own disposable project") from exc

        from kollabor_plugins.agent_runs import Refused
        from kollabor_plugins.bundled_approval import CREATOR_ID
        from kollabor_plugins.registry import bundled_plugin_package_root
        if self.context.id == CREATOR_ID and self.context.root == bundled_plugin_package_root(CREATOR_ID):
            if request.get("allow_resume") is not True:
                raise Refused("Bundled Creator requires an explicitly resumed-capable local user run")
            if request.get("tools") != [] or request.get("approval") != "ask" or request.get("secrets"):
                raise Refused("Bundled Creator requires ask, no tools and no secrets")
            try:
                projects = self.context.data / "creator-projects"
                folder = Path(request["folder"])
                if (self.context.data.is_symlink() or projects.is_symlink() or folder.is_symlink()
                        or folder.resolve(strict=True).parent != projects.resolve(strict=True)
                        or not folder.is_dir()):
                    raise ValueError("Not a direct disposable project")
            except (OSError, ValueError, TypeError, KeyError) as exc:
                raise Refused("Bundled Creator requires its own disposable project") from exc
        if request.get("allow_resume"):
            _require_interactive_agent_request(self.context.id, self.context.root)
        today = datetime.now().astimezone().date().isoformat()
        used = _ingest_plugin_usage(self.context.data / "run", today)
        return await start_run(self.context, request, used_today=used)

    async def resume(self, **request) -> dict:
        from ..plugin_agent_runs import resume_run

        self._manucraft_review("review/answer")
        _require_interactive_agent_request(self.context.id, self.context.root)
        today = datetime.now().astimezone().date().isoformat()
        used = _ingest_plugin_usage(self.context.data / "run", today)
        return await resume_run(self.context, used_today=used, **request)

    def close(self, run_id: str) -> dict:
        from ..plugin_agent_runs import close_run
        self._manucraft_review("review/apply")
        return close_run(self.context, run_id)

    def get(self, run_id: str) -> dict:
        from ..plugin_agent_runs import get_run

        self._manucraft_review()
        return get_run(self.context, run_id)

    def cancel(self, run_id: str) -> dict:
        from ..plugin_agent_runs import cancel_run

        self._manucraft_review("review/cancel")
        return cancel_run(self.context, run_id)


def _refusal(exc: Exception) -> HTTPException:
    from kollabor_plugins.agent_runs import Refused

    if isinstance(exc, Refused):
        return HTTPException(status_code=exc.status, detail=str(exc))
    logger.warning("plugin agent run request failed: %s", type(exc).__name__)
    return HTTPException(status_code=409, detail="Invalid plugin run data")


@router.post("/{plugin_id}/agents")
async def start_plugin_agent(request: Request, plugin_id: str, body: dict):
    context = _engine_context(plugin_id, request.app.state.plugin_events)
    try:
        return await context.agents.run(**body)
    except (OSError, ValueError) as exc:
        raise _refusal(exc) from exc


@router.get("/{plugin_id}/agents/{run_id}")
def get_plugin_agent(request: Request, plugin_id: str, run_id: str):
    context = _engine_context(plugin_id, request.app.state.plugin_events)
    try:
        return context.agents.get(run_id)
    except (OSError, ValueError) as exc:
        raise _refusal(exc) from exc


@router.delete("/{plugin_id}/agents/{run_id}")
def cancel_plugin_agent(request: Request, plugin_id: str, run_id: str):
    context = _engine_context(plugin_id, request.app.state.plugin_events)
    try:
        return context.agents.cancel(run_id)
    except (OSError, ValueError) as exc:
        raise _refusal(exc) from exc



@router.get("/{plugin_id}/settings")
def get_plugin_settings(plugin_id: str, kind: str | None = None):
    """Read package settings or the public fields of a built-in plugin."""
    if kind not in {None, "built-in", "installed", "dev"}:
        raise HTTPException(status_code=422, detail="Invalid plugin kind")
    if kind == "dev" and not plugin_id.endswith("@dev"):
        raise HTTPException(status_code=404, detail="Plugin not found")
    if kind in {"installed", "built-in"} and plugin_id.endswith("@dev"):
        raise HTTPException(status_code=404, detail="Plugin not found")
    context = None if kind == "built-in" else _package_context(plugin_id)
    if kind in {"installed", "dev"} and context is None:
        raise HTTPException(status_code=404, detail="Plugin not found")
    if context is not None:
        try:
            return context.settings.get()
        except (OSError, UnicodeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail="Cannot read plugin settings") from exc

    if kind in {"installed", "dev"}:
        raise HTTPException(status_code=404, detail="Plugin not found")

    from kollabor_plugins.registry import plugin_entries

    for entry in plugin_entries():
        if entry.get("id") != plugin_id or entry.get("kind") != "built-in":
            continue
        return {
            field["path"]: field.get("value")
            for field in entry.get("settings", [])
            if isinstance(field, dict)
            and isinstance(field.get("path"), str)
            and not field["path"].endswith(".enabled")
            and not field.get("secret")
            and field.get("type") != "label"
        }
    raise HTTPException(status_code=404, detail="Plugin not found")


@router.put("/{plugin_id}/settings")
def put_plugin_settings(
    request: Request,
    plugin_id: str,
    values: dict[str, Any],
    kind: str | None = None,
):
    if kind not in {None, "built-in", "installed", "dev"}:
        raise HTTPException(status_code=422, detail="Invalid plugin kind")
    if kind == "dev" and not plugin_id.endswith("@dev"):
        raise HTTPException(status_code=404, detail="Plugin not found")
    if kind in {"installed", "built-in"} and plugin_id.endswith("@dev"):
        raise HTTPException(status_code=404, detail="Plugin not found")
    context = None if kind == "built-in" else _package_context(plugin_id)
    if context is None:
        # Verify that this is an actual built-in before invoking the shared writer.
        get_plugin_settings(plugin_id, kind=kind)
        if kind in {"installed", "dev"}:
            raise HTTPException(status_code=404, detail="Plugin not found")
    try:
        if context is None:
            from kollabor_plugins.settings import save

            save(plugin_id, values, kind=kind, allow_secrets=True)
            saved = get_plugin_settings(plugin_id, kind=kind)
        else:
            context.settings.save(values)
            saved = context.settings.get()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        logger.warning("Cannot save plugin settings for %s: %s", plugin_id, type(exc).__name__)
        raise HTTPException(status_code=503, detail="Cannot save plugin settings") from exc
    request.app.state.plugin_events.publish_change()
    return saved



def _secret_home(plugin_id: str) -> Path:
    if _package_context(plugin_id) is None or plugin_id.endswith("@dev"):
        raise HTTPException(status_code=404, detail="Plugin not found")
    return Path.home() / ".kollab"


@router.get("/{plugin_id}/secrets")
def get_plugin_secrets(plugin_id: str):
    """Granted secret names and whether each is saved; never a value (#2590)."""
    from kollabor_ai.profile_manager import _keyring_get
    from kollabor_plugins.packages import secret_key
    from kollabor_plugins.services import granted_secret_names

    home = _secret_home(plugin_id)
    try:
        names = granted_secret_names(home, plugin_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="Plugin is not approved") from exc
    return [{"name": name, "saved": _keyring_get(secret_key(plugin_id, name)) is not None} for name in names]


@router.put("/{plugin_id}/secrets/{name}")
def put_plugin_secret(request: Request, plugin_id: str, name: str, body: dict[str, Any]):
    """Save one granted secret into the plugin's own slot; the reply never carries it (#2590)."""
    from kollabor_plugins.services import store_secret

    home = _secret_home(plugin_id)
    value = body.get("value")
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail="value must be text")
    try:
        store_secret(home, plugin_id, name, value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    request.app.state.plugin_events.publish_change()
    return {"name": name, "saved": True}


def _service_context(plugin_id: str, service_name: str):
    from kollabor_plugins.packages import _SERVICE

    context = _package_context(plugin_id)
    if context is None or not _SERVICE.fullmatch(service_name):
        raise HTTPException(status_code=404, detail="Plugin service not found")
    services = context.manifest.get("services", {})
    if not isinstance(services, dict) or not isinstance(services.get(service_name), dict):
        raise HTTPException(status_code=404, detail="Plugin service not found")
    return context


@router.post("/{plugin_id}/services/{service_name}/{action}")
async def plugin_service_action(request: Request, plugin_id: str, service_name: str, action: str):
    from kollabor_plugins.services import ServiceSignalError

    if action not in {"start", "stop", "restart"}:
        raise HTTPException(status_code=404, detail="Plugin service action not found")
    context = _service_context(plugin_id, service_name)
    try:
        pending = await request.app.state.plugin_service_controls.control(context, service_name, action)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="Cannot change plugin service state") from exc
    except ServiceSignalError as exc:
        request.app.state.plugin_events.publish_change()
        logger.warning("Cannot signal plugin service %s/%s: %s", plugin_id, service_name, type(exc).__name__)
        raise HTTPException(status_code=503, detail="Cannot stop plugin service; check its status and retry") from exc
    except OSError as exc:
        logger.warning("Cannot control plugin service %s/%s: %s", plugin_id, service_name, type(exc).__name__)
        raise HTTPException(status_code=503, detail="Cannot control plugin service") from exc
    return JSONResponse({"accepted": True}, status_code=202 if pending else 200)


def _redaction_values(context) -> list[str]:
    from kollabor_ai.profile_manager import _keyring_get
    from kollabor_plugins.packages import _read_registry, secret_key

    home = Path.home() / ".kollab"
    registry = _read_registry(home / "plugins.json")
    if context.id.endswith("@dev"):
        approval = _read_usage_json(context.data / "approval.json", {})
        grants = approval.get("granted", [])
    else:
        grants = registry["plugins"].get(context.id, {}).get("granted", [])
    if not isinstance(grants, list) or any(not isinstance(grant, str) for grant in grants):
        raise ValueError("Invalid plugin grants")
    secrets_to_hide = []
    for grant in grants:
        if grant.startswith("secret:"):
            try:
                value = _keyring_get(secret_key(context.id, grant.removeprefix("secret:")))
            except Exception as exc:
                raise ValueError("Cannot safely load log redactions") from exc
            if isinstance(value, str) and value:
                secrets_to_hide.append(value)
    token_path = PluginTokenStore._run(context, create=False) / "token"
    if token_path.exists() or token_path.is_symlink():
        secrets_to_hide.append(PluginTokenStore._read(token_path))
    from ..auth import _token_file, get_token

    current_token = get_token()
    if current_token:
        secrets_to_hide.append(current_token)
    engine_token = _token_file()
    if engine_token.is_symlink():
        raise ValueError("Engine token cannot be a symlink")
    try:
        descriptor = os.open(engine_token, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return secrets_to_hide
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("Invalid engine token")
        value = os.read(descriptor, 512).decode("utf-8").strip()
    finally:
        os.close(descriptor)
    if value:
        secrets_to_hide.append(value)
    return secrets_to_hide


@router.get("/{plugin_id}/services/{service_name}/log", response_class=PlainTextResponse)
def plugin_service_log(plugin_id: str, service_name: str, tail: int = Query(default=200, ge=1, le=1000)):
    from kollabor_plugins.services import redact_log

    context = _service_context(plugin_id, service_name)
    try:
        run = PluginTokenStore._run(context, create=False)
        path = run / f"{service_name}.log"
        if path.is_symlink():
            raise ValueError("Service log cannot be a symlink")
        try:
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except FileNotFoundError:
            return ""
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Invalid service log")
            start = max(0, info.st_size - 262144)
            os.lseek(descriptor, start, os.SEEK_SET)
            raw = os.read(descriptor, 262144)
        finally:
            os.close(descriptor)
        if start:
            _, separator, raw = raw.partition(b"\n")
            if not separator:
                raw = b""
        scrubbed = redact_log(raw.decode("utf-8", errors="replace"), _redaction_values(context))
        return "\n".join(scrubbed.splitlines()[-tail:])
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(status_code=409, detail="Cannot read plugin service log safely") from exc
    except OSError as exc:
        logger.warning("Cannot read plugin service log for %s/%s: %s", plugin_id, service_name, type(exc).__name__)
        raise HTTPException(status_code=503, detail="Cannot read plugin service log") from exc



def _with_inactive_runs(context, operation):
    from kollabor_config.plugin_runs import inactive_agent_runs

    from ..plugin_agent_runs import confirmed_run_exit

    run = PluginTokenStore._run(context, create=True)
    with inactive_agent_runs(run / "runs.json", confirmed_exit=confirmed_run_exit):
        return operation()


def _set_package_enabled(context, enabled: bool) -> None:
    from kollabor_plugins.packages import _read_registry
    from kollabor_plugins.services import _approved_service_root
    from kollabor_plugins.settings import set_enabled

    home = Path.home() / ".kollab"
    if enabled:
        _approved_service_root(home, _read_registry(home / "plugins.json"), context.id)
        set_enabled(context.id, True)
    else:
        _with_inactive_runs(context, lambda: set_enabled(context.id, False))


def _remove_package_checked(context, purge: bool) -> None:
    from kollabor_plugins.cli import _locked_service_files
    from kollabor_plugins.packages import _read_registry, remove_package
    from kollabor_plugins.services import _recorded_process_alive
    from kollabor_plugins.settings import set_enabled

    home = Path.home() / ".kollab"

    def remove_when_stopped():
        registry_path = home / "plugins.json"
        registry = _read_registry(registry_path)
        record = registry["plugins"].get(context.id)
        if not isinstance(record, dict):
            raise ValueError("Plugin is not installed")
        if record.get("enabled") is True:
            set_enabled(context.id, False)
        for service_name in context.manifest.get("services", {}):
            pid = context.data / "run" / f"{service_name}.pid"
            if pid.is_symlink() or _recorded_process_alive(pid):
                raise ValueError("Plugin services are stopping; retry removal when stopped")
        run = context.data / "run"
        if any(pid.is_symlink() for pid in run.glob("*.pid")):
            raise ValueError("Plugin service pid cannot be a symlink")
        services = context.manifest.get("services", {})
        if not isinstance(services, dict):
            raise ValueError("Invalid plugin service declarations")
        with _locked_service_files(home, context.id, services):
            record = _read_registry(registry_path)["plugins"].get(context.id)
            if not isinstance(record, dict):
                raise ValueError("Plugin is not installed")
            remove_package(context.id, expected_record=record, purge=purge)

    _with_inactive_runs(context, remove_when_stopped)


@router.post("/{plugin_id}/update", status_code=202)
async def update_plugin(request: Request, plugin_id: str):
    return request.app.state.plugin_jobs.start_update(plugin_id)


class RemovePluginOptions(BaseModel):
    purge: bool = False
    confirm_purge: bool = False



async def _publish_partial_disable(request: Request, plugin_id: str) -> None:
    """Revoke live resources and notify clients after the registry was disabled."""
    try:
        await request.app.state.plugin_service_controls.cancel_plugin(plugin_id)
    finally:
        try:
            await request.app.state.plugin_dispatcher.invalidate(plugin_id)
        finally:
            request.app.state.plugin_events.publish_change()


class BundledApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    files_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    grants: list[str]


@router.get("/{plugin_id}/builtin-review")
def bundled_plugin_review(request: Request, plugin_id: str):
    from kollabor_plugins.bundled_approval import review_bundle
    from kollabor_plugins.packages import _read_registry

    if not _full_local_user(request.scope):
        raise HTTPException(403, "Bundled review requires local user authorization")
    home = Path.home() / ".kollab"
    try:
        _, manifest, digest = review_bundle(home, _read_registry(home / "plugins.json"), plugin_id)
    except (OSError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc
    return JSONResponse({"files_sha256": digest, "name": manifest["name"], "grants": manifest["uses"]},
                        headers={"Cache-Control": "no-store"})


@router.post("/{plugin_id}/builtin-review")
async def approve_bundled_plugin(request: Request, plugin_id: str, body: BundledApprovalRequest):
    from kollabor_plugins.bundled_approval import set_bundle_approval

    if not _full_local_user(request.scope):
        raise HTTPException(403, "Bundled review requires local user authorization")
    try:
        await asyncio.to_thread(set_bundle_approval, Path.home() / ".kollab", plugin_id,
                                digest=body.files_sha256, grants=body.grants)
    except (OSError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc
    request.app.state.plugin_events.publish_change()
    return {"enabled": True}


@router.post("/{plugin_id}/enable")
@router.post("/{plugin_id}/disable")
async def set_plugin_enabled(request: Request, plugin_id: str, kind: str | None = None):
    from kollabor_plugins.services import ServiceStopError, supervisor_tick

    if kind not in {None, "built-in", "installed", "dev"}:
        raise HTTPException(status_code=422, detail="Invalid plugin kind")
    if kind == "dev" and not plugin_id.endswith("@dev"):
        raise HTTPException(status_code=404, detail="Plugin not found")
    if kind in {"installed", "built-in"} and plugin_id.endswith("@dev"):
        raise HTTPException(status_code=404, detail="Plugin not found")
    context = None if kind == "built-in" else _package_context(plugin_id)
    if context is None:
        get_plugin_settings(plugin_id, kind=kind)  # Reject unknown IDs before changing config.
    enabled = request.scope["path"].rstrip("/").endswith("/enable")
    try:
        if context is None:
            from kollabor_plugins.bundled_approval import CREATOR_ID, set_bundle_approval
            from kollabor_plugins.registry import bundled_plugin_package_root
            if plugin_id == CREATOR_ID and bundled_plugin_package_root(plugin_id) is not None:
                if not _full_local_user(request.scope):
                    raise HTTPException(403, "Bundled review requires local user authorization")
                if enabled:
                    raise ValueError("Review bundled Creator capabilities before activation")
                await asyncio.to_thread(set_bundle_approval, Path.home() / ".kollab", plugin_id,
                                        digest=None, grants=[])
                await request.app.state.plugin_dispatcher.invalidate(plugin_id)
                request.app.state.plugin_events.publish_change()
                return {"enabled": False}
            from kollabor_plugins.settings import set_enabled

            await asyncio.to_thread(set_enabled, plugin_id, enabled, kind=kind)
            request.app.state.plugin_events.publish_change()
            return {"enabled": enabled}
        await asyncio.to_thread(_set_package_enabled, context, enabled)
        if enabled:
            try:
                loaded = await request.app.state.plugin_dispatcher._acquire(plugin_id)
                await request.app.state.plugin_dispatcher._release(plugin_id, loaded)
            except HTTPException as exc:
                if exc.status_code not in {404, 503}:
                    raise
            engine_url = getattr(request.app.state, "plugin_engine_url", None)
            options = {"engine_url": engine_url} if engine_url else {}
            await asyncio.to_thread(supervisor_tick, **options)
        else:
            await request.app.state.plugin_service_controls.cancel_plugin(plugin_id)
            await request.app.state.plugin_dispatcher.invalidate(plugin_id)
    except ServiceStopError as exc:
        await _publish_partial_disable(request, plugin_id)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OSError as exc:
        logger.warning("Cannot change plugin state for %s: %s", plugin_id, type(exc).__name__)
        raise HTTPException(status_code=503, detail="Cannot change plugin state") from exc
    request.app.state.plugin_events.publish_change()
    return {"enabled": enabled}


@router.post("/{plugin_id}/remove")
async def remove_plugin(request: Request, plugin_id: str, options: RemovePluginOptions = RemovePluginOptions()):
    from kollabor_plugins.services import ServiceStopError

    context = _package_context(plugin_id)
    if context is None:
        raise HTTPException(status_code=404, detail="Plugin not found")
    if options.purge and not options.confirm_purge:
        raise HTTPException(status_code=422, detail="Confirm data purge explicitly")
    try:
        await asyncio.to_thread(_set_package_enabled, context, False)
        await request.app.state.plugin_service_controls.cancel_plugin(plugin_id)
        if await request.app.state.plugin_dispatcher.invalidate(plugin_id):
            raise ValueError("Plugin requests are still running; retry removal when they finish")
        await asyncio.to_thread(_remove_package_checked, context, options.purge)
    except ServiceStopError as exc:
        await _publish_partial_disable(request, plugin_id)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        await request.app.state.plugin_dispatcher.invalidate(plugin_id)
        request.app.state.plugin_events.publish_change()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OSError as exc:
        logger.warning("Cannot remove plugin %s: %s", plugin_id, type(exc).__name__)
        raise HTTPException(status_code=503, detail="Cannot remove plugin") from exc
    request.app.state.plugin_events.publish_change()
    return {"removed": True, "purged": options.purge}



def _read_usage_json(path: Path, default: dict) -> dict:
    if path.is_symlink():
        raise ValueError("Usage state cannot be a symlink")
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default
    try:
        result = json.loads(text)
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid usage state") from exc
    if not isinstance(result, dict):
        raise ValueError("Invalid usage state")
    return result


def _write_usage_json(path: Path, value: dict) -> None:
    if path.is_symlink():
        raise ValueError("Usage state cannot be a symlink")
    write_text_atomic(path, json.dumps(value, ensure_ascii=False) + "\n")


def _usage_date(stamp: Any) -> str:
    if isinstance(stamp, bool):
        raise ValueError("Invalid usage timestamp")
    if isinstance(stamp, (int, float)):
        return datetime.fromtimestamp(stamp).astimezone().date().isoformat()
    if isinstance(stamp, str):
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().date().isoformat()
    raise ValueError("Invalid usage timestamp")


def _usage_day_and_tokens(line: bytes) -> tuple[str, int]:
    try:
        item = json.loads(line)
        if not isinstance(item, dict):
            raise ValueError("Usage line must be an object")
        date = _usage_date(item["ts"])
        if not isinstance(item["model"], str) or not isinstance(item["labels"], dict):
            raise ValueError("Invalid usage metadata")
        input_tokens, output_tokens = item["input"], item["output"]
        if any(type(value) is not int or value < 0 for value in (input_tokens, output_tokens)):
            raise ValueError("Invalid usage token count")
        return date, input_tokens + output_tokens
    except (KeyError, TypeError, ValueError, OverflowError, OSError, UnicodeError) as exc:
        raise ValueError("Invalid plugin usage line") from exc


def _daily_usage(run: Path, date: str) -> dict:
    state = _read_usage_json(run / f"usage-{date}.json", {"date": date, "total": 0, "run_ids": []})
    if (
        state.get("date") != date
        or type(state.get("total")) is not int
        or state["total"] < 0
        or not isinstance(state.get("run_ids"), list)
        or any(not isinstance(run_id, str) for run_id in state["run_ids"])
        or len(set(state["run_ids"])) != len(state["run_ids"])
        or not isinstance(state.get("usage_sources", {}), dict)
    ):
        raise ValueError("Invalid daily plugin usage")
    return state


def _reconcile_finished_runs(run: Path) -> None:
    from kollabor_config.plugin_runs import spawning

    from ..daemon_pool import _pid_matches_start_time

    with locked_file(run / "runs.json.lock", private=True):
        state = _read_usage_json(run / "runs.json", {"runs": []})
    rows = state.get("runs")
    if not isinstance(rows, list):
        raise ValueError("Invalid plugin runs")
    seen: set[str] = set()
    by_date: dict[str, list[tuple[str, int]]] = {}
    try:
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Invalid plugin run")
            run_id = row["run_id"]
            status = row["status"]
            if not isinstance(run_id, str) or not run_id or run_id in seen:
                raise ValueError("Invalid or duplicate plugin run id")
            seen.add(run_id)
            # A cancelled run's daemon may still report tokens: count it once it is gone.
            pid = row.get("pid")
            alive = pid and _pid_matches_start_time(pid, row.get("started_at"))
            if status == "running" or spawning(row) or alive:
                continue
            if status not in {"done", "timeout", "capped", "failed", "cancelled"}:
                raise ValueError("Invalid plugin run status")
            date = _usage_date(row["finished_at"])
            usage = row["result"]["usage"]
            input_tokens, output_tokens = usage["input"], usage["output"]
            if any(type(value) is not int or value < 0 for value in (input_tokens, output_tokens)):
                raise ValueError("Invalid plugin run usage")
            by_date.setdefault(date, []).append((run_id, input_tokens + output_tokens))
    except (KeyError, TypeError, ValueError, OverflowError, OSError) as exc:
        raise ValueError("Invalid plugin runs") from exc
    for date, records in by_date.items():
        path = run / f"usage-{date}.json"
        with locked_file(run / f"usage-{date}.json.lock", private=True):
            counter = _daily_usage(run, date)
            counted = set(counter["run_ids"])
            new = [(run_id, amount) for run_id, amount in records if run_id not in counted]
            if new:
                counter["total"] += sum(amount for _, amount in new)
                counter["run_ids"].extend(run_id for run_id, _ in new)
                _write_usage_json(path, counter)



def _usage_anchor(stream, offset: int) -> str:
    stream.seek(max(0, offset - 64))
    return hashlib.sha256(stream.read(min(offset, 64))).hexdigest()


def _ingest_plugin_usage(run: Path, today: str) -> int:
    """Commit daily counters before the offset, retaining replay high-water marks."""
    if run.is_symlink():
        raise ValueError("Usage directory cannot be a symlink")
    run.mkdir(parents=True, exist_ok=True, mode=0o700)
    if run.is_symlink():
        raise ValueError("Usage directory cannot be a symlink")
    with locked_file(run / "usage.offset.lock", private=True):
        offset_path = run / "usage.offset"
        offset_state = _read_usage_json(offset_path, {})
        usage_path = run / "usage.jsonl"
        if usage_path.is_symlink():
            raise ValueError("Usage log cannot be a symlink")
        try:
            descriptor = os.open(usage_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except FileNotFoundError:
            descriptor = None
        if descriptor is not None:
            with os.fdopen(descriptor, "rb") as stream:
                stat = os.fstat(stream.fileno())
                identity = f"{stat.st_dev}:{stat.st_ino}"
                position = offset_state.get("offset", 0)
                generation = offset_state.get("generation", 0)
                if type(position) is not int or position < 0 or type(generation) is not int or generation < 0:
                    raise ValueError("Invalid plugin usage offset")
                if offset_state and not isinstance(offset_state.get("source"), str):
                    raise ValueError("Invalid plugin usage offset")
                if offset_state.get("source") != identity:
                    position, generation = 0, 0
                elif position > stat.st_size or (
                    position and offset_state.get("anchor") != _usage_anchor(stream, position)
                ):
                    position, generation = 0, generation + 1
                source = f"{identity}:{generation}"
                stream.seek(position)
                while True:
                    pending: dict[str, list[tuple[int, int]]] = {}
                    reached_end = False
                    for _ in range(512):
                        remaining = stat.st_size - stream.tell()
                        if remaining <= 0:
                            reached_end = True
                            break
                        line = stream.readline(min(1_048_577, remaining))
                        if not line:
                            reached_end = True
                            break
                        if len(line) > 1_048_576:
                            raise ValueError("Plugin usage line is too large")
                        if not line.endswith(b"\n"):
                            reached_end = True
                            break
                        date, tokens = _usage_day_and_tokens(line)
                        position = stream.tell()
                        pending.setdefault(date, []).append((position, tokens))
                    for date, records in pending.items():
                        counter_path = run / f"usage-{date}.json"
                        with locked_file(run / f"usage-{date}.json.lock", private=True):
                            counter = _daily_usage(run, date)
                            sources = counter.setdefault("usage_sources", {})
                            last = sources.get(source, 0)
                            if type(last) is not int or last < 0:
                                raise ValueError("Invalid daily usage offset")
                            new = [(end, amount) for end, amount in records if end > last]
                            if new:
                                counter["total"] += sum(amount for _, amount in new)
                                sources[source] = new[-1][0]
                                _write_usage_json(counter_path, counter)
                    anchor = _usage_anchor(stream, position)
                    next_offset = {"source": identity, "generation": generation, "offset": position, "anchor": anchor}
                    if next_offset != offset_state:
                        _write_usage_json(offset_path, next_offset)
                        offset_state = next_offset
                    if reached_end:
                        break
        _reconcile_finished_runs(run)
        with locked_file(run / f"usage-{today}.json.lock", private=True):
            return cast(int, _daily_usage(run, today)["total"])


@router.get("/{plugin_id}/usage")
def get_plugin_usage(plugin_id: str):
    context = _package_context(plugin_id)
    if context is None:
        raise HTTPException(status_code=404, detail="Plugin not found")
    try:
        cap = context.settings.get().get("max_tokens_per_day", 2_000_000)
        if type(cap) is not int or cap < 0:
            raise ValueError("Invalid plugin daily token cap")
        today = datetime.now().astimezone().date().isoformat()
        total = _ingest_plugin_usage(context.data / "run", today)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="Invalid plugin usage data") from exc
    except OSError as exc:
        logger.warning(
            "Cannot update plugin usage for %s: %s",
            plugin_id,
            redact_sensitive_text(str(exc)),
        )
        raise HTTPException(status_code=503, detail="Cannot update plugin usage") from exc
    return {"date": today, "total": total, "cap": cap, "remaining": max(0, cap - total)}


def _plugin_token_target(method: str, path: str, query: bytes | str = b"") -> str | None:
    """Return the own-plugin id only for routes that accept a plugin token."""
    from kollabor_plugins.settings import _valid_data_id

    if not path.startswith("/") or "\\" in path or "\x00" in path or "%" in path:
        return None
    parts = path.split("/")[1:]
    if any(part in {"", ".", ".."} for part in parts):
        return None
    if len(parts) < 3 or parts[0] != "plugins" or not _valid_data_id(parts[1]):
        return None
    tail = parts[2:]
    method = method.upper()
    if tail == ["settings"]:
        from urllib.parse import parse_qs

        try:
            query_text = query.decode("ascii") if isinstance(query, bytes) else query
            kinds = parse_qs(query_text, keep_blank_values=True).get("kind", [])
        except (UnicodeDecodeError, ValueError):
            return None
        if len(kinds) > 1 or (kinds and kinds != ["installed"]):
            return None
    allowed = (
        (len(tail) >= 2 and tail[0] == "api")
        or (tail == ["events"] and method in {"GET", "POST"})
        or (tail == ["usage"] and method == "GET")
        or (tail == ["settings"] and method in {"GET", "PUT"})
        or (tail == ["agents"] and method == "POST")
        or (len(tail) == 2 and tail[0] == "agents" and method in {"GET", "DELETE"})
        or (len(tail) == 3 and tail[0] == "services" and tail[2] in {"start", "stop", "restart"} and method == "POST")
        or (len(tail) == 3 and tail[0] == "services" and tail[2] == "log" and method == "GET")
    )
    return parts[1] if allowed else None


class PluginTokenStore(PluginTokenFiles):
    """Authorize scoped engine requests using the shared private token file."""

    def authorize(
        self, token: str, method: str, path: str, hub: PluginEventHub, query: bytes | str = b""
    ) -> bool:
        from kollabor_plugins.packages import _read_registry

        plugin_id = _plugin_token_target(method, path, query)
        if plugin_id is None:
            return False
        try:
            context = _engine_context(plugin_id, hub)
            registry = _read_registry(Path.home() / ".kollab" / "plugins.json")
            if not plugin_id.endswith("@dev") and plugin_id in registry["dev"]:
                return False
            expected = self._read(self._run(context, create=False) / "token")
            return secrets.compare_digest(token, expected)
        except (HTTPException, OSError, TypeError, ValueError):
            return False



class _NoBytecodeLoader(importlib.machinery.SourceFileLoader):
    """Do not mutate approved plugin files when importing vendored Python."""

    def get_code(self, fullname):
        return self.source_to_code(self.get_data(self.path), self.path)


class _VendorFinder(importlib.abc.MetaPathFinder):
    def __init__(self, vendor: Path, names: set[str]):
        self.vendor = vendor
        self.names = names

    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".", 1)[0] not in self.names:
            return None
        search = path if path is not None else [str(self.vendor)]
        spec = importlib.machinery.PathFinder.find_spec(fullname, search, target)
        if spec is None:
            return None
        if spec.origin:
            try:
                inside = Path(spec.origin).resolve().is_relative_to(self.vendor)
            except OSError:
                inside = False
            if not inside or not isinstance(spec.loader, importlib.machinery.SourceFileLoader):
                raise ImportError("Vendored modules must be pure Python inside the plugin")
            spec.loader = _NoBytecodeLoader(fullname, spec.origin)
        elif spec.submodule_search_locations and any(
            not Path(location).resolve().is_relative_to(self.vendor)
            for location in spec.submodule_search_locations
        ):
            raise ImportError("Vendored package escapes the plugin")
        return spec


_vendor_guard = threading.RLock()
_vendor_refs: dict[Path, int] = {}


def _acquire_vendor(root: Path):
    from kollabor_plugins.registry import _prepare_vendor, _vendor_owners

    with _vendor_guard:
        vendor, names = _prepare_vendor(root)
        if vendor is None:
            return None
        finder = _VendorFinder(vendor, names)
        for name in names:
            _vendor_owners[name] = vendor
        _vendor_refs[vendor] = _vendor_refs.get(vendor, 0) + 1
        sys.meta_path.insert(0, finder)
        return vendor, names, finder


def _release_vendor(reservation) -> None:
    from kollabor_plugins.registry import _vendor_owners

    if reservation is None:
        return
    vendor, names, finder = reservation
    with _vendor_guard:
        if finder in sys.meta_path:
            sys.meta_path.remove(finder)
        count = _vendor_refs.get(vendor, 0) - 1
        if count > 0:
            _vendor_refs[vendor] = count
            return
        _vendor_refs.pop(vendor, None)
        for name in names:
            if _vendor_owners.get(name) == vendor:
                _vendor_owners.pop(name, None)
        for name in list(sys.modules):
            if name.split(".", 1)[0] not in names:
                continue
            module = sys.modules.get(name)
            location = getattr(module, "__file__", None)
            paths = getattr(module, "__path__", ())
            try:
                inside = bool(location and Path(location).resolve().is_relative_to(vendor)) or (
                    not location and bool(paths) and all(Path(path).resolve().is_relative_to(vendor) for path in paths)
                )
            except (OSError, TypeError):
                inside = False
            if inside:
                sys.modules.pop(name, None)


class _LoadedPlugin:
    def __init__(self, app, lifecycle, revision, module_name, vendor):
        self.app = app
        self.lifecycle = lifecycle
        self.revision = revision
        self.module_name = module_name
        self.vendor = vendor
        self.active = 0


class PluginServiceControls:
    def __init__(self, hub: PluginEventHub, *, engine_url: str | None = None):
        self.hub = hub
        self.engine_url = engine_url
        self.tasks: dict[tuple[str, str], asyncio.Task] = {}
        self._lock = asyncio.Lock()

    async def control(self, context, service_name: str, action: str) -> bool:
        async with self._lock:
            return await self._control(context, service_name, action)

    async def _control(self, context, service_name: str, action: str) -> bool:
        from kollabor_plugins.services import control_service

        key = (context.id, service_name)
        task = self.tasks.get(key)
        if task is not None and not task.done():
            if action != "stop":
                raise ValueError("Service restart is already pending")
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if action != "restart":
            options = {"engine_url": self.engine_url} if self.engine_url else {}
            await asyncio.to_thread(control_service, context.id, service_name, action, **options)
            self.hub.publish_change()
            return False
        await asyncio.to_thread(control_service, context.id, service_name, "stop")
        self.hub.publish_change()
        task = asyncio.create_task(
            self._finish_restart(context, service_name), name=f"plugin-restart-{context.id}-{service_name}"
        )
        self.tasks[key] = task

        def forget(completed):
            if self.tasks.get(key) is completed:
                self.tasks.pop(key, None)

        task.add_done_callback(forget)
        return True

    async def _finish_restart(self, context, service_name: str) -> None:
        from kollabor_plugins import services
        from kollabor_plugins.packages import stop_timeout

        deadline = time.monotonic() + stop_timeout(context.manifest["services"][service_name]) + 5
        pid = context.data / "run" / f"{service_name}.pid"
        try:
            while await asyncio.to_thread(services._recorded_process_alive, pid):
                if time.monotonic() >= deadline:
                    raise TimeoutError("Service did not stop before the restart deadline")
                await asyncio.sleep(0.25)
            async with self._lock:
                options = {"engine_url": self.engine_url} if self.engine_url else {}
                operation = asyncio.create_task(
                    asyncio.to_thread(services.control_service, context.id, service_name, "start", **options)
                )
                try:
                    await asyncio.shield(operation)
                except asyncio.CancelledError:
                    await operation
                    raise
        except Exception as exc:
            logger.warning("Plugin service restart failed for %s/%s: %s", context.id, service_name, type(exc).__name__)
            self.hub.publish(None, "notice", {
                "plugin_id": context.id, "text": f"Service {service_name} could not restart.", "button": None,
            })
        finally:
            self.hub.publish_change()

    async def cancel_plugin(self, plugin_id: str) -> None:
        async with self._lock:
            tasks = [task for (owner, _), task in self.tasks.items() if owner == plugin_id]
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)


    async def shutdown(self) -> None:
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.tasks.clear()



def _read_engine_entry(context, filename: str) -> tuple[Path, bytes]:
    from kollabor_plugins.packages import _within

    path = _within(context.root.resolve(), filename, "engine")
    if not path.is_file():
        raise ValueError("Engine entry is not a file")
    return path, path.read_bytes()


class PluginDispatcher:
    """A single ASGI mount that resolves approved routers on each request."""

    def __init__(self, hub: PluginEventHub, tokens: PluginTokenStore):
        self.hub = hub
        self.tokens = tokens
        self.errors: dict[str, str] = {}
        self.workspace_views: dict[str, _WorkspaceViewLease] = {}
        self._condition = asyncio.Condition()
        self._loaded: dict[str, _LoadedPlugin] = {}
        self._retired: dict[str, list[_LoadedPlugin]] = {}
        self._changing: set[str] = set()
        self._closing = False

    async def _close(self, loaded: _LoadedPlugin) -> None:
        try:
            await asyncio.wait_for(loaded.lifecycle.__aexit__(None, None, None), timeout=5)
        except Exception as exc:
            logger.warning("Plugin engine shutdown failed: %s", type(exc).__name__)
        finally:
            sys.modules.pop(loaded.module_name, None)
            _release_vendor(loaded.vendor)

    async def _retire(self, plugin_id: str) -> None:
        loaded = self._loaded.pop(plugin_id, None)
        if loaded is None:
            return
        if loaded.active:
            self._retired.setdefault(plugin_id, []).append(loaded)
        else:
            await self._close(loaded)

    async def _load(self, context, revision: str, entrypoint: str) -> _LoadedPlugin:
        from kollabor_plugins.packages import _SYMBOL

        if not isinstance(entrypoint, str) or entrypoint.count(":") != 1:
            raise ValueError("Invalid engine entry")
        filename, symbol = entrypoint.split(":")
        if not _SYMBOL.fullmatch(symbol):
            raise ValueError("Invalid engine symbol")
        path, source = await asyncio.to_thread(_read_engine_entry, context, filename)
        from kollabor_plugins.bundled_approval import CREATOR_ID
        from kollabor_plugins.registry import bundled_plugin_package_root
        if context.root == bundled_plugin_package_root(CREATOR_ID) and context.id == CREATOR_ID:
            from kollabor_plugins.packages import files_sha256_with_asset
            digest, source = await asyncio.to_thread(files_sha256_with_asset, context.root, path)
            if digest != revision:
                raise ValueError("Bundled Creator engine changed during review")
        try:
            vendor = await asyncio.to_thread(_acquire_vendor, context.root)
        except ValueError as exc:
            raise ValueError("Vendored module name clash or invalid vendor") from exc
        module_name = f"_kollab_plugin_engine_{uuid.uuid4().hex}"
        try:
            module = types.ModuleType(module_name)
            module.__file__ = str(path)
            module.__package__ = ""
            sys.modules[module_name] = module
            exec(compile(source, str(path), "exec"), module.__dict__)
            factory = getattr(module, symbol)
            router = factory(context)
            if not isinstance(router, APIRouter):
                raise ValueError("Engine factory must return an APIRouter")
            subapp = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
            subapp.add_exception_handler(
                PluginWorkspaceSessionError, _workspace_session_error_response
            )
            subapp.include_router(router)
            lifecycle = subapp.router.lifespan_context(subapp)
            await lifecycle.__aenter__()
            return _LoadedPlugin(subapp, lifecycle, revision, module_name, vendor)
        except BaseException as exc:
            sys.modules.pop(module_name, None)
            _release_vendor(vendor)
            if isinstance(exc, Exception):
                raise RuntimeError(f"Plugin engine initialization failed ({type(exc).__name__})") from exc
            raise

    async def _acquire(self, plugin_id: str) -> _LoadedPlugin:
        from kollabor_plugins.packages import _read_registry, files_sha256
        from kollabor_plugins.services import redact_log

        async with self._condition:
            while True:
                if self._closing:
                    raise HTTPException(status_code=503, detail="Plugin dispatcher is shutting down")
                if plugin_id in self._changing:
                    raise HTTPException(status_code=409, detail="Plugin is being updated")
                if "--no-plugins" in sys.argv[1:]:
                    raise HTTPException(status_code=404, detail="Plugins are disabled")
                try:
                    context = _engine_context(plugin_id, self.hub)
                    context.token = self.tokens.mint(context)
                    registry = _read_registry(Path.home() / ".kollab" / "plugins.json")
                    if not plugin_id.endswith("@dev") and plugin_id in registry["dev"]:
                        raise HTTPException(status_code=404, detail="Plugin is shadowed")
                    entrypoint = context.manifest.get("engine")
                    if entrypoint is None:
                        raise HTTPException(status_code=404, detail="Plugin has no engine entry")
                    if plugin_id.endswith("@dev"):
                        revision = files_sha256(context.root)
                    elif plugin_id in registry["plugins"]:
                        revision = registry["plugins"][plugin_id]["files_sha256"]
                    else:  # Create Plugin ships with Kollab: its approval is kept apart from the installed plugins
                        from kollabor_plugins.services import _approved_service_root
                        _, approval = _approved_service_root(Path.home() / ".kollab", registry, plugin_id)
                        revision = approval["files_sha256"]
                except HTTPException as exc:
                    await self._retire(plugin_id)
                    if exc.status_code in {403, 404}:
                        self.errors.pop(plugin_id, None)
                        raise HTTPException(status_code=404, detail="Plugin is unavailable") from exc
                    raise
                except (OSError, ValueError, KeyError) as exc:
                    await self._retire(plugin_id)
                    raise HTTPException(status_code=409, detail="Plugin approval or files changed") from exc
                loaded = self._loaded.get(plugin_id)
                if loaded is not None and loaded.revision != revision:
                    await self._retire(plugin_id)
                    loaded = None
                if self._retired.get(plugin_id):
                    await self._condition.wait()
                    continue
                if loaded is None:
                    try:
                        loaded = await self._load(context, revision, entrypoint)
                    except Exception as exc:
                        message = redact_log(str(exc).strip())[:500] or type(exc).__name__
                        self.errors[plugin_id] = message
                        logger.warning("Plugin %s engine failed to load: %s", plugin_id, message)
                        raise HTTPException(status_code=503, detail="Plugin engine failed to load") from exc
                    self._loaded[plugin_id] = loaded
                self.errors.pop(plugin_id, None)
                loaded.active += 1
                return loaded

    async def _release(self, plugin_id: str, loaded: _LoadedPlugin) -> None:
        async with self._condition:
            loaded.active -= 1
            retired = self._retired.get(plugin_id, [])
            if loaded.active == 0 and loaded in retired:
                retired.remove(loaded)
                await self._close(loaded)
                if not retired:
                    self._retired.pop(plugin_id, None)
                self._condition.notify_all()

    async def begin_change(self, plugin_id: str) -> None:
        """Block new router leases while an approved package is replaced."""
        async with self._condition:
            if self._closing or plugin_id in self._changing:
                raise ValueError("Plugin is already changing or shutting down")
            self._changing.add(plugin_id)
            try:
                await self._retire(plugin_id)
                if self._retired.get(plugin_id):
                    raise ValueError("Plugin requests are still running; retry the update")
                self.errors.pop(plugin_id, None)
            except BaseException:
                self._changing.discard(plugin_id)
                self._condition.notify_all()
                raise

    async def end_change(self, plugin_id: str) -> None:
        async with self._condition:
            self._changing.discard(plugin_id)
            self._condition.notify_all()

    async def invalidate(self, plugin_id: str) -> bool:
        async with self._condition:
            await self._retire(plugin_id)
            self.errors.pop(plugin_id, None)
            return bool(self._retired.get(plugin_id))


    async def warm(self) -> None:
        """Load enabled routers so startup failures appear in plugin inventory."""
        from kollabor_plugins.packages import _read_registry

        if "--no-plugins" in sys.argv[1:]:
            return
        try:
            registry = _read_registry(Path.home() / ".kollab" / "plugins.json")
        except ValueError:
            logger.warning("Cannot read plugin registry during engine startup")
            return
        ids = [
            plugin_id for plugin_id, record in registry["plugins"].items()
            if isinstance(record, dict) and record.get("enabled") is True and plugin_id not in registry["dev"]
        ]
        ids.extend(f"{plugin_id}@dev" for plugin_id in registry["dev"] if isinstance(plugin_id, str))
        from kollabor_plugins.bundled_approval import CREATOR_ID, approved_bundle
        try:
            approved_bundle(Path.home() / ".kollab", registry, CREATOR_ID)
            ids.append(CREATOR_ID)
        except (OSError, ValueError):
            pass
        for plugin_id in ids:
            try:
                loaded = await self._acquire(plugin_id)
                await self._release(plugin_id, loaded)
            except HTTPException as exc:
                if exc.status_code not in {404, 503}:
                    self.errors[plugin_id] = str(exc.detail)
                    logger.warning("Cannot load plugin %s engine: %s", plugin_id, exc.detail)

    async def shutdown(self) -> None:
        async with self._condition:
            self._closing = True
            for plugin_id in list(self._loaded):
                await self._retire(plugin_id)
            self._condition.notify_all()

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return
        if scope["type"] == "websocket":
            from ..server import validate_token

            bypass = os.environ.get("KOLLAB_ENGINE_BYPASS_AUTH") == "1" and "pytest" in sys.modules
            header = next((value.decode("latin-1") for key, value in scope.get("headers", [])
                           if key.lower() == b"authorization"), "")
            token = header[7:] if header.startswith("Bearer ") else ""
            try:
                authenticated = bool(token) and (
                    validate_token(token) or self.tokens.authorize(token, "GET", scope["path"], self.hub)
                )
            except (OSError, TypeError, ValueError):
                authenticated = False
            if not bypass and not authenticated:
                await send({"type": "websocket.close", "code": 1008})
                return
        plugin_id = scope.get("path_params", {}).get("plugin_id", "")
        try:
            loaded = await self._acquire(plugin_id)
        except HTTPException as exc:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await JSONResponse({"detail": exc.detail}, status_code=exc.status_code)(scope, receive, send)
            return
        remote = any(
            k.lower() == b"x-kollab-plugin-remote" and v.strip() == b"1"
            for k, v in scope.get("headers", [])
        )
        token = _remote_plugin_request.set(scope["type"] if remote else None)
        lease = None
        nonce = None
        workspace_token = _workspace_view_request.set(None)
        interactive = _interactive_scope(scope, plugin_id, remote)
        interactive_token = _interactive_agent_request.set(interactive)
        try:
            # The Creator export is an explicit local user action, never a
            # background plugin bearer/remote request or workspace read lease.
            import re

            from kollabor_plugins.bundled_approval import CREATOR_ID
            if (
                plugin_id in {CREATOR_ID, f"{CREATOR_ID}@dev"}
                and re.fullmatch(r"/plugins/create-plugin(?:@dev)?/api/made", scope.get("path", ""))
                and scope.get("method") != "GET"
                and interactive is None
            ):
                if scope["type"] == "websocket":
                    await send({"type":"websocket.close","code":1008})
                else:
                    await JSONResponse(
                        {"detail": "Plugin generation requires a local user request"},
                        status_code=403,
                    )(scope, receive, send)
                return
            headers = [value for key, value in scope.get("headers", []) if key.lower() == b"x-kollab-workspace-view"]
            relative = scope.get("path", "").removeprefix(f"/plugins/{plugin_id}/api/")
            review_action = plugin_id in _REVIEW_PLUGIN_IDS and relative in _REVIEW_ACTIONS
            if review_action and not headers:
                await JSONResponse(
                    {"detail": "Selected chapter review authorization required"},
                    status_code=403,
                )(scope, receive, send)
                return
            if headers:
                nonce = headers[0].decode("latin-1")
                lease = self.workspace_views.get(nonce)
                if (
                    scope["type"] != "http" or len(headers) != 1 or not _full_local_user(scope) or not lease
                    or not lease.active or lease.consumed or lease.expires <= time.monotonic()
                    or lease.plugin_id != plugin_id or lease.revision != loaded.revision
                    or lease.method != scope.get("method") or lease.path != scope.get("path")
                    or lease.query != scope.get("query_string", b"")
                    or (lease.capability == "workspace:review") is not review_action
                ):
                    error = JSONResponse({"detail": "Invalid or expired workspace view authorization"}, status_code=403)
                    await error(scope, receive, send)
                    lease = None
                    return
                lease.consumed = True
                _workspace_view_request.set(lease)
                if lease.capability == "workspace:review":
                    # Consume bounded exact bytes under one-use grant, then replay
                    # those bytes to the actual route without accepting a new body.
                    raw = bytearray()
                    while True:
                        event = await receive()
                        if event.get("type") != "http.request":
                            return
                        chunk = event.get("body", b"")
                        if len(raw) + len(chunk) > _REVIEW_MAX_BODY:
                            await JSONResponse(
                                {"detail": "Review request too large"}, status_code=413
                            )(scope, receive, send)
                            return
                        raw.extend(chunk)
                        if not event.get("more_body", False):
                            break
                    if hashlib.sha256(raw).hexdigest() != lease.body_sha256:
                        await JSONResponse(
                            {"detail": "Review request changed after confirmation"},
                            status_code=403,
                        )(scope, receive, send)
                        return
                    # Verify exact live session/grants again after receiving body.
                    context = _engine_context(plugin_id, self.hub)
                    try:
                        context.workspace_sessions.resolve_review()
                    except PluginWorkspaceSessionError as exc:
                        await JSONResponse({"detail":exc.message},status_code=exc.status_code)(scope,receive,send)
                        return
                    original_receive = receive
                    replayed = False
                    async def replay():
                        nonlocal replayed
                        if not replayed:
                            replayed = True
                            return {"type":"http.request", "body":bytes(raw), "more_body":False}
                        return await original_receive()
                    receive = replay
                    if relative in _REVIEW_AGENT_ACTIONS:
                        interactive = {"plugin_id":plugin_id,"active":True}
                        _interactive_agent_request.set(interactive)
            await loaded.app(scope, receive, send)
        finally:
            if lease is not None:
                lease.active = False
                self.workspace_views.pop(nonce, None)
            _workspace_view_request.reset(workspace_token)
            if interactive is not None:
                interactive["active"] = False
            _interactive_agent_request.reset(interactive_token)
            _remote_plugin_request.reset(token)
            await self._release(plugin_id, loaded)
