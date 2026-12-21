"""Resolve the bundle a live agent actually runs."""

import os
from typing import Any


def session_rows() -> list[dict[str, str]]:
    from .server import get_session_registry

    rows = []
    for session in get_session_registry().values():
        if not getattr(session, "alive", False) or getattr(session, "device", ""):
            continue
        daemon = getattr(session, "daemon", None)
        identity = (
            getattr(daemon, "identity", "")
            or getattr(session, "identity", "")
            or getattr(session, "requested_identity", "")
            or ""
        )
        bundle = getattr(session, "agent", "") or getattr(daemon, "agent_name", "") or "default"
        if identity:
            rows.append(
                {
                    "identity": str(identity).rsplit("/", 1)[-1],
                    "agent": str(bundle),
                    "project": str(getattr(session, "workspace", "") or ""),
                    "agent_id": str(getattr(daemon, "agent_id", "") or getattr(daemon, "_daemon_image", "") or ""),
                }
            )
    return rows


def running_bundle(presence: dict[str, Any] | None, sessions: list[dict[str, str]]) -> str:
    if not presence:
        return ""
    bundle = presence.get("agent") or presence.get("agent_type") or presence.get("agent_name")
    if isinstance(bundle, str) and bundle:
        return bundle
    identity = str(presence.get("identity") or "")
    folder = str(presence.get("project") or "")
    agent_id = str(presence.get("agent_id") or "")
    candidates = [
        s
        for s in sessions
        if s["identity"] == identity
        and (not folder or not s["project"] or os.path.realpath(folder) == os.path.realpath(s["project"]))
    ]
    matched = next((s for s in candidates if agent_id and s["agent_id"] == agent_id), None)
    if matched is not None:
        return matched["agent"]
    bundles = {candidate["agent"] for candidate in candidates}
    return next(iter(bundles)) if len(bundles) == 1 else ""
