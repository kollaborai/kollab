"""Profiles picker operations for the terminal and shared panel contract."""

from __future__ import annotations

from typing import Any

from kollabor_ai.jobs import JOBS, get_jobs, set_job

from .base import error_result, ok_result, unknown_action
from .llm import _manager as _loadout_manager


def _config(ctx: Any) -> Any:
    service = getattr(ctx, "_llm_service", None)
    return (
        getattr(ctx, "config_service", None)
        or getattr(service, "config", None)
        or getattr(ctx, "_config", None)
    )


def _profile_manager(ctx: Any) -> Any:
    return getattr(ctx, "_profile_manager", None)


def ensure_voice_direct_connection(name: str, profile_manager: Any) -> None:
    """Reject harness Profiles where the Voice job requires a direct provider."""
    if profile_manager is None:
        return
    profile = profile_manager.get_profile(name)
    if profile is None:
        from kollabor_ai.loadout_manager import LoadoutManager

        selected = LoadoutManager(
            profile_manager, config=getattr(profile_manager, "config", None)
        ).get(name)
        if selected is not None:
            profile = profile_manager.get_profile(selected.provider_profile)
    if profile is not None and str(getattr(profile, "provider", "")).lower() == "acp":
        raise ValueError("Voice needs a direct connection")


def cycle_job(config: Any, job: str, name: str, profile_manager: Any = None) -> str:
    """Advance a Profile's job cell through Use, Fallback, and off."""
    if job not in JOBS:
        raise ValueError(f"Unknown job: {job}")
    if not name:
        raise ValueError("Choose a Profile first")
    if job == "voice":
        ensure_voice_direct_connection(name, profile_manager)
    current = get_jobs(config)[job]
    if current.use == name:
        set_job(config, job, use="", fallback=name, level="global")
        return "fallback"
    if current.fallback == name:
        set_job(config, job, fallback="", level="global")
        return "off"
    set_job(config, job, use=name, level="global")
    return "use"


class ProfilesPanel:
    """Read job marks and update the shared ``kollabor.llm.jobs`` block."""

    name = "profiles"
    kind = "picker"

    async def describe(self, ctx: Any, params: dict[str, Any]) -> dict[str, Any]:
        try:
            manager = _loadout_manager(ctx)
        except Exception:
            manager = None
        config = _config(ctx)
        jobs = get_jobs(config)
        rows = []
        for item in manager.list_loadouts() if manager is not None else []:
            rows.append(
                {
                    "id": item.name,
                    "label": item.name,
                    "detail": f"{item.model} · {item.provider_profile} · {item.effort or 'Default effort'}",
                    "jobs": {
                        job: (
                            "use"
                            if getattr(jobs[job], "use") == item.name
                            else (
                                "fallback"
                                if getattr(jobs[job], "fallback") == item.name
                                else ""
                            )
                        )
                        for job in JOBS
                    },
                }
            )
        return {
            "panel": self.name,
            "kind": self.kind,
            "title": "Profiles",
            "rows": rows,
            "row_actions": [
                {"id": "default", "label": "Default"},
                {"id": "voice", "label": "Voice"},
                {"id": "utility", "label": "Utility"},
            ],
            "toolbar_actions": [],
        }

    async def act(
        self, ctx: Any, action: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        if action not in {"default", "voice", "utility"}:
            raise unknown_action(self.name, action)
        try:
            mark = cycle_job(
                _config(ctx),
                action,
                str(payload.get("name") or payload.get("id") or ""),
                _profile_manager(ctx),
            )
        except ValueError as exc:
            return error_result(str(exc))
        return ok_result(
            f"{action.title()}: {mark or 'off'}", panel=await self.describe(ctx, {})
        )


PANELS = {"profiles": ProfilesPanel()}
