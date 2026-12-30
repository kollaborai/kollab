"""HTTP entry points for the local opt-out and authenticated settings transport."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from plugins.hub.relay_owner import RelayOwnerError, local_relay_rpc

from ..agent_settings_operations import OPERATIONS
from ..auth import get_token, read_token_from_disk, validate_token
from ..device_edit_policy import remote_edits_allowed, set_remote_edits_allowed
from .panels import _failure, _json_body, _live_session

router = APIRouter(tags=["device settings"])
_NO_STORE = {"Cache-Control": "no-store"}


@router.get("/device-settings/remote-edits")
async def get_remote_edits():
    return JSONResponse({"remote_edits": remote_edits_allowed()}, headers=_NO_STORE)


@router.put("/device-settings/remote-edits")
async def put_remote_edits(request: Request):
    # The policy can be changed from this device's local Web UI only.
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    if (
        request.client is None or request.client.host not in {"127.0.0.1", "::1"}
        or not validate_token(token)
    ):
        raise HTTPException(403, "Change remote editing on this device")
    try:
        body = await _json_body(request)
    except Exception as exc:
        return _failure("device settings", exc)
    allowed = body.get("remote_edits")
    if type(allowed) is not bool:
        raise HTTPException(400, "Remote editing must be on or off")
    set_remote_edits_allowed(allowed)
    return JSONResponse({"remote_edits": allowed}, headers=_NO_STORE)


@router.post("/sessions/{session_id}/agent-settings/{operation}")
async def remote_agent_settings(session_id: str, operation: str, request: Request):
    if operation not in OPERATIONS:
        raise HTTPException(404, "Unknown agent settings operation")
    session = await _live_session(session_id)
    try:
        data = await _json_body(request)
    except Exception as exc:
        return _failure(session_id, exc)
    return JSONResponse(await request_device_settings(session, operation, data), headers=_NO_STORE)


async def request_device_settings(session, operation: str, data: dict) -> dict:
    binding = getattr(session, "remote_settings_binding", None)
    if not session.device or binding is None:
        raise HTTPException(409, "Reopen the remote agent to load its settings")
    socket, peer, agent_id = binding
    return await ask_device(socket, session.session_id, operation, data, peer=peer, agent_id=agent_id)


async def ask_device(socket: str, handle: str, operation: str, data: dict, **agent: str) -> dict:
    """One operation on the computer that runs the agent `handle`, through the agent here that listens on `socket`."""
    try:
        reply = await local_relay_rpc(
            socket, "relay.agent_settings",
            {
                "engine_token": get_token() or read_token_from_disk(),
                "handle": handle,
                **agent,
                "operation": operation,
                "data": data,
            },
            timeout=32,
        )
    except RelayOwnerError:
        raise HTTPException(503, "The selected device is unavailable for settings") from None
    if isinstance(reply.get("result"), dict):
        return reply["result"]
    status = reply.get("status")
    if type(status) is not int or not 400 <= status <= 599:
        raise HTTPException(502, "The selected device returned an invalid settings response")
    raise HTTPException(status, reply.get("error") or "The device could not complete the operation")
