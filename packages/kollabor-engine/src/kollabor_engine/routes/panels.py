"""Panel routes: describe one daemon panel and run its actions.

Spec: ``docs/specs/webui-unified-config.md`` ("rpc + routes"). Every response,
errors included, carries ``Cache-Control: no-store``: a panel body can hold a
one-time join code. Nothing from a request body or a daemon error is logged
or echoed in a 502; payloads can hold secrets.
"""

import asyncio
import json
import logging
import os
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, HTTPException, Request  # type: ignore[import-not-found]
from fastapi.responses import JSONResponse  # type: ignore[import-not-found]

from kollabor.panels import PanelError
from kollabor.panels.base import error_result, ok_result
from kollabor.user_input_source import UserInputSource

from ..server import get_session_registry
from ..session import EngineSession
from ..workspace_folder import FolderError, checked_folder
from .sessions import _live_model, apply_profile_mirror, remember_pick

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/sessions", tags=["panels"])

_NO_STORE = {"Cache-Control": "no-store"}
_MAX_PARAMS = 16
_MAX_PARAM_CHARS = 256
_MAX_BODY_BYTES = 256 * 1024


async def _live_session(session_id: str) -> EngineSession:
    session = get_session_registry().get(session_id)
    if not session:
        raise HTTPException(
            status_code=404, detail="Session not found", headers=_NO_STORE
        )
    if not await asyncio.to_thread(lambda: session.alive):
        raise HTTPException(
            status_code=409, detail="Session daemon is not running", headers=_NO_STORE
        )
    return session


def _http_status(status: int) -> int:
    """PanelError.status as an HTTP code. 409 is reserved for a stopped daemon."""
    if status == 503 or (400 <= status < 500 and status != 409):
        return status
    return 502


def _failure(session_id: str, exc: Exception) -> JSONResponse:
    if isinstance(exc, PanelError):
        status, message, errors = _http_status(exc.status), exc.message, exc.errors
    else:
        # type name only: the exception text can carry a payload value
        logger.error("Session %s panel call failed: %s", session_id, type(exc).__name__)
        status, message, errors = 502, f"daemon unreachable ({type(exc).__name__})", {}
    # `message`+`errors` feed the form; `detail` is what the client shows for any
    # non-400 failure.
    body = {"ok": False, "message": message, "errors": errors, "detail": message}
    return JSONResponse(body, status_code=status, headers=_NO_STORE)


def _query_params(request: Request) -> Dict[str, str]:
    params = dict(request.query_params)
    if len(params) > _MAX_PARAMS or any(
        len(value) > _MAX_PARAM_CHARS for value in params.values()
    ):
        raise PanelError(
            f"at most {_MAX_PARAMS} query parameters of {_MAX_PARAM_CHARS} characters"
        )
    return params


async def _json_body(request: Request) -> Dict[str, Any]:
    raw = await request.body()
    if len(raw) > _MAX_BODY_BYTES:
        raise PanelError("request body too large", status=413)
    if not raw.strip():
        return {}
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        raise PanelError("request body must be a JSON object")
    return payload


async def _refresh_profile_mirror(session: EngineSession) -> None:
    """Best effort: a model or profile change must not leave the list stale.
    A switch or profile event that lands while it reads is newer, and stays (#553)."""
    try:
        revision = getattr(session, "_profile_revision", 0)
        snap = await session.state.get_active_profile()
        if snap.name and getattr(session, "_profile_revision", 0) == revision:
            apply_profile_mirror(
                session, snap.name, _live_model(snap), getattr(snap, "effort", None), snapshot=snap
            )
    except Exception as exc:
        logger.debug(
            "Session %s profile mirror refresh failed: %s",
            session.session_id,
            type(exc).__name__,
        )


def _network_panel(name: str) -> bool:
    """`connect` and `connect-*`: the network's screens (kollabor/panels/connect.py)."""
    return name == "connect" or name.startswith("connect-")


def _folder(session: EngineSession) -> str:
    return getattr(session, "workspace", None) or os.getcwd()  # the daemon's cwd


async def _network_owner(
    session: EngineSession,
) -> Optional[Tuple[EngineSession, Dict[str, Any]]]:
    """The live session in this one's folder whose daemon runs the network, with
    its Network panel.

    One process per folder holds the network (the workspace lock); every other
    chat in that folder only gets a read-only Network panel. None when none of
    this engine's sessions runs it (a terminal window does, or an agent an
    earlier engine left running): the chat keeps its read-only panel. An agent
    opened on another computer shows that computer's network, so it neither
    asks this computer's chats nor answers for them.
    """
    peers = [] if getattr(session, "device", "") else [
        other
        for other in get_session_registry().values()
        if other is not session
        and await asyncio.to_thread(lambda: other.alive)
        and not getattr(other, "device", "")
        and _folder(other) == _folder(session)
    ]
    for candidate in (session, *peers):
        try:
            panel = await candidate.state.get_panel("connect", {})
        except Exception:
            continue
        if panel.get("read_only"):
            continue
        # A peer that shows no network (still starting, no hub) does not run it.
        if candidate is session or panel.get("summary"):
            return candidate, panel
    return None


# ------------------------------------------- Use This Computer's Network (#1844)
# Spec: docs/specs/computer-network-membership.md. A folder with no network
# joins a network another folder on this computer runs, through the ordinary
# one-device code: that folder makes the offer, this folder submits it, and
# that folder accepts the one request made with that offer. The code stays in
# this process: never in a response, a log or an event.

USE_COMPUTER_NETWORK = "use_computer_network"
_POLL_SECONDS = 0.5
_REQUEST_WAIT_SECONDS = 20.0
_APPROVAL_WAIT_SECONDS = 30.0
_joining: set[str] = set()


def _no_network(panel: Dict[str, Any]) -> bool:
    """The connect panel of a folder with no network: it offers to start one."""
    return any(
        isinstance(action, dict) and action.get("id") == "new_network"
        for action in panel.get("toolbar_actions") or []
    )


def _network_label(panel: Dict[str, Any]) -> str:
    for row in panel.get("summary") or []:
        if isinstance(row, dict) and row.get("label") == "Network":
            return str(row.get("value") or "").strip()
    return ""


async def _computer_networks(session: EngineSession) -> list:
    """(owner session, network name, label) for each network on this computer."""
    if getattr(session, "device", ""):
        return []
    here, found, seen = _folder(session), [], set()
    for other in list(get_session_registry().values()):
        if (
            other is session
            or not await asyncio.to_thread(lambda: other.alive)
            or getattr(other, "device", "")
            or _folder(other) == here
        ):
            continue
        try:
            panel = await other.state.get_panel("connect", {})
        except Exception:
            continue
        label = "" if panel.get("read_only") else _network_label(panel)
        name = label.split("  via ", 1)[0].strip()
        if not name or label in seen:
            continue
        if not await _network_owner_counts(other):
            continue
        seen.add(label)
        found.append((other, name, label))
    return found


async def _network_owner_counts(session: EngineSession) -> bool:
    """Whether this folder's live network owner can admit another member."""
    try:
        from plugins.hub.halt_context import HaltContext

        snapshot = await HaltContext(os.path.realpath(_folder(session))).hub_halt_snapshot()
    except Exception:
        return False
    return isinstance(snapshot, dict) and snapshot.get("counts") is True


async def _with_computer_networks(
    session: EngineSession, panel: Dict[str, Any]
) -> Dict[str, Any]:
    """A no-network connect panel, plus one Use button per computer network."""
    if not isinstance(panel, dict) or not _no_network(panel):
        return panel
    networks = await _computer_networks(session)
    if not networks:
        return panel
    one = len(networks) == 1
    name_counts = {
        name: sum(1 for _, other_name, _ in networks if other_name == name)
        for _, name, _ in networks
    }

    def visible_name(name: str, label: str) -> str:
        if name_counts[name] == 1:
            return name
        _, separator, domain = label.partition("  via ")
        return f"{name} ({domain})" if separator else label

    shown = [visible_name(name, label) for _, name, label in networks]
    uses = [
        {
            "id": f"{USE_COMPUTER_NETWORK}:{owner.session_id}",
            "label": "Use This Computer's Network" if one else f"Use {shown_name}",
        }
        for (owner, _, _), shown_name in zip(networks, shown)
    ]
    on = ", ".join(shown)
    notice = f"{panel.get('notice') or ''} This computer is on {on}.".strip()
    return {**panel, "notice": notice, "toolbar_actions": uses + list(panel["toolbar_actions"])}


async def _poll(check, limit: float):
    """``check()`` until it answers something, or once more after ``limit`` s."""
    deadline = asyncio.get_running_loop().time() + limit
    while True:
        found = await check()
        if found is not None or asyncio.get_running_loop().time() >= deadline:
            return found
        await asyncio.sleep(_POLL_SECONDS)


async def _use_computer_network(session: EngineSession, owner_id: str) -> Dict[str, Any]:
    folder = await asyncio.to_thread(os.path.realpath, _folder(session))
    if folder in _joining:
        return error_result("This folder is already joining a network.")
    _joining.add(folder)
    try:
        return await _join_computer_network(session, owner_id)
    finally:
        _joining.discard(folder)


async def _join_computer_network(session: EngineSession, owner_id: str) -> Dict[str, Any]:
    match = next(
        (item for item in await _computer_networks(session) if item[0].session_id == owner_id),
        None,
    )
    if match is None:
        return error_result("That network is no longer running on this computer.")
    if not _no_network(await session.state.get_panel("connect", {})):
        return error_result("This folder is already on a network.")
    owner, network, _ = match
    where = os.path.basename(_folder(owner).rstrip("/")) or _folder(owner)
    domain = str((await owner.state.hub_connect_snapshot()).get("domain") or "")
    offer = await owner.state.hub_enrollment_offer(domain)
    if offer.get("status") != "offered":
        reason = offer.get("reason") or "try again"
        return error_result(f"Could not create a join code in {where}: {str(reason).rstrip('.')}.")
    offer_id = offer["offer_id"]
    try:
        sent = await session.state.hub_enroll(domain, offer.pop("code"))
    except Exception as exc:
        logger.warning("Folder join submission failed: %s", type(exc).__name__)
        return error_result("This folder could not send its join request.")
    if sent.get("status") not in ("pending", "approved"):
        return error_result("This folder could not send its join request.")
    if sent["status"] == "pending":
        unmatched = []

        async def ours():
            rows = (await owner.state.hub_connect_snapshot()).get("requests") or []
            unmatched[:] = [row for row in rows if not row.get("offer_id")]
            return next((row for row in rows if row.get("offer_id") == offer_id), None)

        request = await _poll(ours, _REQUEST_WAIT_SECONDS)
        if request is None:
            message = f"{network} did not receive this folder's request. Try again, or use a join code."
            if unmatched:  # a daemon too old to say which offer a request used
                message += f" Update kollab in {where}."
            return error_result(message)
        reason = await owner.state.hub_connect_decide(request["enrollment_id"], "accept")
        if reason:
            return error_result(f"Could not accept this folder in {where}: {str(reason).rstrip('.')}.")

        async def approved():
            status = (await session.state.hub_enroll_status(sent["receipt_id"])).get("status")
            return None if status == "pending" else status

        try:
            status = await _poll(approved, _APPROVAL_WAIT_SECONDS)
        except Exception as exc:
            logger.warning("Folder join status check failed: %s", type(exc).__name__)
            return error_result("Could not check whether this folder connected. Reopen Network for its current status.")
        if status is None:
            return ok_result(
                f"Accepted in {where}. This folder is still connecting; reopen Network in a moment."
            )
        if status != "approved":
            return error_result("The join request was not approved.")
    fresh = await _with_computer_networks(session, await session.state.get_panel("connect", {}))
    return ok_result(f"Joined {network}.", panel=fresh)


@router.get("/{session_id}/panels/{name}")
async def describe_panel(session_id: str, name: str, request: Request):
    session = await _live_session(session_id)
    if getattr(session, "device", "") and name in {"config", "voice", "connect"}:
        from .device_settings import request_device_settings

        panel = await request_device_settings(session, "read_panel", {"panel": name})
        return JSONResponse(panel, headers=_NO_STORE)
    try:
        params = _query_params(request)
        target = session
        if _network_panel(name):
            owner = await _network_owner(session)
            if owner is not None:
                target, probe = owner
                if name == "connect" and not params:
                    probe = await _with_computer_networks(session, probe)
                    return JSONResponse(probe, headers=_NO_STORE)
        panel = await target.state.get_panel(name, params)
        if name == "connect":
            panel = await _with_computer_networks(session, panel)
    except Exception as exc:
        return _failure(session_id, exc)
    return JSONResponse(panel, headers=_NO_STORE)


@router.post("/{session_id}/panels/{name}/actions/{action}")
async def panel_action(session_id: str, name: str, action: str, request: Request):
    session = await _live_session(session_id)
    try:
        payload = await _json_body(request)
        if getattr(session, "device", ""):
            if (name, action) not in {("config", "save"), ("voice", "save"), ("connect", "rename")}:
                raise HTTPException(403, "Open this setting on the target device to continue")
            from .device_settings import request_device_settings

            outcome = await request_device_settings(
                session, "save_panel", {"panel": name, "action": action, "body": payload}
            )
            return JSONResponse(outcome, headers=_NO_STORE)
        if name == "connect-join":
            payload["_kollab_input_source"] = UserInputSource.WEBUI.value
        if name == "connect" and action.startswith(USE_COMPUTER_NETWORK + ":"):
            outcome = await _use_computer_network(
                session, action[len(USE_COMPUTER_NETWORK) + 1 :]
            )
            return JSONResponse(outcome, headers=_NO_STORE)
        target = session
        if _network_panel(name):
            owner = await _network_owner(session)
            if owner is not None:
                target = owner[0]
        remember = payload.pop("_remember", True) is not False  # False: a default or a retry, not a choice (#2312)
        outcome = await target.state.panel_action(name, action, payload)
        if name == "connect" and isinstance(outcome.get("panel"), dict):
            outcome = {**outcome, "panel": await _with_computer_networks(session, outcome["panel"])}
    except HTTPException:
        raise
    except Exception as exc:
        return _failure(session_id, exc)
    await _refresh_profile_mirror(session)
    if name == "model" and action == "pick" and outcome.get("ok") and remember:
        try:
            snap = await session.state.get_active_profile()
            warning = remember_pick(session, snap.name, _live_model(snap) or "", getattr(snap, "effort", None) or "")
        except Exception as exc:
            warning = f"The model pick could not be saved, so a restart will not keep it: {exc}"
        if warning:
            outcome = {**outcome, "pick_save_warning": warning}
    # per-field errors are a rejected request; ok False without errors is an
    # outcome (a failed connection test) and stays 200
    status = 400 if not outcome.get("ok") and outcome.get("errors") else 200
    return JSONResponse(outcome, status_code=status, headers=_NO_STORE)


# ------------------------------------------------- session-less halt panels
# Spec: docs/specs/network-sync-and-control.md "TUI and Web UI" (R3-F7,
# R4-N7). A halted machine runs no daemon, so these two panels never need an
# engine session: the call goes to halt.sock while the listener holds the
# folder, else to the folder's network owner over its hub socket.

HALT_PANELS = frozenset({"connect-halt", "connect-halt-new"})
network_router = APIRouter(prefix="/network/halt", tags=["panels"])


def _halt_target(name: str, request: Request) -> Tuple[Any, Any]:
    from kollabor.panels import require_panel
    from plugins.hub.halt_context import HaltContext

    if name not in HALT_PANELS:
        raise PanelError(f"unknown panel '{name}'", status=404)
    raw = request.query_params.get("folder", "")
    if not raw:
        raise PanelError("folder must be an existing absolute path")
    try:
        folder = checked_folder(raw)
    except FolderError as exc:
        raise PanelError(str(exc)) from None
    return require_panel(name), HaltContext(folder)


@network_router.get("/{name}")
async def describe_halt_panel(name: str, request: Request):
    try:
        panel, ctx = _halt_target(name, request)
        body = await panel.describe(ctx, {})
    except Exception as exc:
        return _failure("network", exc)
    return JSONResponse(body, headers=_NO_STORE)


@network_router.post("/{name}/actions/{action}")
async def halt_panel_action(name: str, action: str, request: Request):
    try:
        panel, ctx = _halt_target(name, request)
        payload = await _json_body(request)
        payload["_kollab_input_source"] = UserInputSource.WEBUI.value
        outcome = await panel.act(ctx, action, payload)
    except Exception as exc:
        return _failure("network", exc)
    status = 400 if not outcome.get("ok") and outcome.get("errors") else 200
    return JSONResponse(outcome, status_code=status, headers=_NO_STORE)


# ------------------------------------------------- session-less setup panels
# #1114/#1115: the first-run web UI has no session, yet the setup guide's
# Provider and Network steps must still open Settings. The engine serves the
# setup wizard and the connect picker itself: a bare context with a
# ProfileManager over the host's config and no LLM service - the path
# create_and_activate_profile reserves for first-run setups. No hub runs in
# the engine, so connect describes as its unavailable notice, exactly like a
# daemon whose hub is off.

SETUP_PANELS = frozenset({"setup", "connect"})
setup_router = APIRouter(prefix="/setup/panels", tags=["panels"])


def _setup_target(name: str) -> Tuple[Any, Any]:
    from types import SimpleNamespace

    from kollabor.panels import require_panel
    from kollabor_ai import ProfileManager

    if name not in SETUP_PANELS:
        raise PanelError(f"unknown panel '{name}'", status=404)
    return require_panel(name), SimpleNamespace(
        _profile_manager=ProfileManager(), _llm_service=None
    )


@setup_router.get("/{name}")
async def describe_setup_panel(name: str):
    try:
        panel, ctx = _setup_target(name)
        body = await panel.describe(ctx, {})
    except Exception as exc:
        return _failure("setup", exc)
    return JSONResponse(body, headers=_NO_STORE)


@setup_router.post("/{name}/actions/{action}")
async def setup_panel_action(name: str, action: str, request: Request):
    try:
        panel, ctx = _setup_target(name)
        payload = await _json_body(request)
        outcome = await panel.act(ctx, action, payload)
    except Exception as exc:
        return _failure("setup", exc)
    status = 400 if not outcome.get("ok") and outcome.get("errors") else 200
    return JSONResponse(outcome, status_code=status, headers=_NO_STORE)
