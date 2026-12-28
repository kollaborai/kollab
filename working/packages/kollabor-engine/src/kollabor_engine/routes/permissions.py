"""Permission response endpoint."""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException  # type: ignore[import-not-found]
from pydantic import BaseModel, Field

from ..server import get_session_registry

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/sessions", tags=["permissions"])


class PermissionResponseRequest(BaseModel):
    tool_id: str
    permission_id: str = Field(min_length=1)
    decision: str  # "approve" | "deny"
    option_id: str | None = None
    scope: str = (
        "once"  # "once" | "session" | "project" | "always_edits" | "trust_tool"
    )


@router.post("/{session_id}/permission")
async def respond_to_permission(session_id: str, body: PermissionResponseRequest):
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    if body.decision not in ("approve", "deny"):
        raise HTTPException(
            status_code=400, detail="decision must be 'approve' or 'deny'"
        )

    resolved = await session.resolve_permission(
        tool_id=body.tool_id,
        decision=body.decision,
        scope=body.scope,
        option_id=body.option_id,
        permission_id=body.permission_id,
    )
    if not resolved:
        raise HTTPException(
            status_code=409,
            detail=f"Permission owner is stale or no longer pending for tool_id '{body.tool_id}'",
        )

    return {"ok": True, "tool_id": body.tool_id, "decision": body.decision}


@router.get("/{session_id}/permissions")
async def get_permissions(session_id: str):
    """What the engine holds for this chat, without asking its agent.

    Opening a chat reads this, and a busy agent, or one on another computer
    whose replies queue behind its live events in the network tunnel, cannot
    answer in time. Prompts come from the events the agent pushed
    (``EngineSession._pending_permissions``), the mode is the one the engine
    last set or read.
    """
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    return {
        "session_id": session_id,
        "approval_mode": session.approval_mode,
        "pending": list(dict.fromkeys(prompt.get("tool_id") for prompt in session._pending_permissions.values())),
        # Full prompt payloads so a client that reloaded mid-prompt can
        # re-render it. The daemon is still blocked waiting for an answer and
        # will not re-send the request.
        "pending_prompts": list(session._pending_permissions.values()),
    }


class SetModeRequest(BaseModel):
    mode: str


@router.post("/{session_id}/permissions/mode")
async def set_permissions_mode(session_id: str, body: SetModeRequest):
    from ..session import _APPROVAL_MODE_MAP

    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    mode = _APPROVAL_MODE_MAP.get(body.mode)
    if not mode:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown mode '{body.mode}'. Valid: confirm_all, default, auto_approve_edits, trust_all",
        )

    # The daemon owns the permission manager; state.set_approval_mode takes the
    # canonical enum name.
    snapshot = await session.state.set_approval_mode(mode.name)
    session.approval_mode = body.mode
    return {"ok": True, "mode": body.mode, "approval_mode": snapshot.approval_mode}


@router.put("/{session_id}/spend-limit")
async def set_spend_limit(session_id: str, body: dict[str, Any]):
    """The most this agent may spend in one chat: whole dollars from 1 to 1000, or null for no limit (#2168)."""
    session = get_session_registry().get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    limit_usd = body.get("limit_usd", 0)
    if limit_usd is not None and (type(limit_usd) is not int or not 1 <= limit_usd <= 1000):
        raise HTTPException(status_code=400, detail="limit_usd must be a whole number from 1 to 1000, or null")
    try:
        session.spend_limit = await session.state.set_spend_limit(limit_usd)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return session.spend_limit
