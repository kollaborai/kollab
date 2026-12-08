"""Provider picker operations for configured engine connections."""

from __future__ import annotations

from typing import Any

from kollabor_ai.jobs import JOBS, get_jobs
from kollabor_ai.loadout_manager import LoadoutManager

from .base import error_result, ok_result, unknown_action


def _profile_manager(ctx: Any) -> Any:
    return getattr(ctx, "_profile_manager", None)


def _config(ctx: Any) -> Any:
    return getattr(ctx, "config_service", None) or getattr(ctx, "_config", None)


def _is_hidden_engine_profile(profile_manager: Any, profile: Any) -> bool:
    """Hide built-ins and env-detected profiles using their existing markers."""
    if profile.name in getattr(profile_manager, "DEFAULT_PROFILES", {}):
        return True
    if (
        str(getattr(profile, "description", ""))
        .lower()
        .startswith("auto-detected from ")
    ):
        return True
    if profile.name == "openai-oauth" and getattr(profile, "auth_type", "") == "oauth":
        config = getattr(profile_manager, "config", None)
        saved = config.get("kollabor.llm.profiles", {}) if config is not None else {}
        return not isinstance(saved, dict) or profile.name not in saved
    return False


def provider_profiles(profile_manager: Any) -> list[Any]:
    """User-added connections accepted by the existing provider manager."""
    if profile_manager is None:
        return []
    try:
        return [
            profile
            for profile in LoadoutManager(profile_manager).provider_profiles()
            if not _is_hidden_engine_profile(profile_manager, profile)
        ]
    except Exception:
        return []


def remove_provider(
    config: Any,
    profile_manager: Any,
    name: str,
    *,
    confirm: bool = False,
) -> list[str]:
    """Remove a connection and its dependent Profiles as one confirmed action."""
    profile = profile_manager.get_profile(name) if profile_manager is not None else None
    if profile is None or _is_hidden_engine_profile(profile_manager, profile):
        return []
    manager = LoadoutManager(profile_manager, config=config)
    explicit = [
        entry.name
        for entry in manager.list_loadouts()
        if not entry.implicit and entry.provider_profile == name
    ]
    jobs = get_jobs(config)
    in_use = {
        getattr(jobs[job], field)
        for job in JOBS
        for field in ("use", "fallback")
        if (entry := manager.get(getattr(jobs[job], field))) is not None
        and entry.provider_profile == name
    }
    dependents = sorted(set(explicit) | in_use)
    if not confirm:
        return dependents

    save_keys = getattr(config, "save_keys", None)
    delete_profile = getattr(profile_manager, "delete_profile", None)
    if not callable(delete_profile):
        delete_profile = getattr(profile_manager, "remove_profile", None)
    if (
        not callable(save_keys)
        or not callable(delete_profile)
        or getattr(profile_manager, "active_profile_name", None) == name
        or getattr(profile, "is_provisioned", False)
    ):
        return []

    raw_loadouts = config.get("kollabor.llm.loadouts", {})
    raw_profiles = config.get("kollabor.llm.profiles", {})
    if not isinstance(raw_loadouts, dict) or not isinstance(raw_profiles, dict):
        return []
    next_loadouts = dict(raw_loadouts)
    for loadout_name in explicit:
        next_loadouts.pop(loadout_name, None)
    next_profiles = dict(raw_profiles)
    next_profiles.pop(name, None)

    clear: dict[str, str] = {}
    for job in JOBS:
        for field in ("use", "fallback"):
            value = getattr(jobs[job], field)
            entry = manager.get(value) if value else None
            if value in dependents or (
                entry is not None and entry.provider_profile == name
            ):
                clear[f"kollabor.llm.jobs.{job}.{field}"] = ""

    changes: dict[str, Any] = {
        "kollabor.llm.loadouts": next_loadouts,
        "kollabor.llm.profiles": next_profiles,
        **clear,
    }
    if not save_keys(changes):
        return []
    if not delete_profile(name):
        rollback = {
            "kollabor.llm.loadouts": raw_loadouts,
            "kollabor.llm.profiles": raw_profiles,
            **{
                key: getattr(jobs[job], field)
                for job in JOBS
                for field in ("use", "fallback")
                if (key := f"kollabor.llm.jobs.{job}.{field}") in clear
            },
        }
        if not save_keys(rollback):
            return []
        return []
    return dependents


class ProvidersPanel:
    """Provider list with connection details and explicit removal confirmation."""

    name = "providers"
    kind = "picker"

    async def describe(self, ctx: Any, params: dict[str, Any]) -> dict[str, Any]:
        manager = _profile_manager(ctx)
        jobs = get_jobs(_config(ctx))
        loadouts = LoadoutManager(manager, config=_config(ctx)) if manager else None
        rows = []
        for profile in provider_profiles(manager):
            provider = profile.get_provider() or "unknown"
            models = loadouts.models_for_profile(profile) if loadouts else []
            detail = {
                "kind": "Harness" if provider.lower() == "acp" else "Direct connection",
                "base_url": profile.get_endpoint() or "",
                "command": (
                    " ".join(profile.command) if provider.lower() == "acp" else ""
                ),
                "models": models,
                "api_format": "ACP" if provider.lower() == "acp" else provider,
                "jobs": {
                    job: [
                        field
                        for field in ("use", "fallback")
                        if any(
                            (item := loadouts.get(getattr(jobs[job], field)))
                            is not None
                            and item.provider_profile == profile.name
                            for _ in (0,)
                        )
                    ]
                    for job in JOBS
                },
            }
            rows.append({"id": profile.name, "label": profile.name, "detail": detail})
        return {
            "panel": self.name,
            "kind": self.kind,
            "title": "Providers",
            "rows": rows,
            "row_actions": [
                {"id": "edit", "label": "Edit"},
                {"id": "remove", "label": "Remove"},
            ],
            "toolbar_actions": [{"id": "add", "label": "Add Provider"}],
        }

    async def act(
        self, ctx: Any, action: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        name = str(payload.get("name") or "")
        if action == "remove":
            affected = remove_provider(
                _config(ctx),
                _profile_manager(ctx),
                name,
                confirm=bool(payload.get("confirm")),
            )
            if not payload.get("confirm"):
                if not affected:
                    profile = _profile_manager(ctx).get_profile(name)
                    if profile is None:
                        return error_result("Provider not found.")
                return error_result(
                    "Confirm removal of this provider and its Profiles: "
                    + (", ".join(affected) if affected else "none")
                )
            if not _profile_manager(ctx).get_profile(name):
                return ok_result(
                    "Provider and dependent Profiles removed.",
                    panel=await self.describe(ctx, {}),
                )
            return error_result("Could not remove provider and its Profiles together.")
        if action in {"details", "edit", "add"}:
            return ok_result(
                panel=await self.describe(ctx, {}), open={"panel": "setup"}
            )
        raise unknown_action(self.name, action)


PANELS = {"providers": ProvidersPanel()}
