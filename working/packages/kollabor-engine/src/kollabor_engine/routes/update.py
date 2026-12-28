"""Update check, the update notice, and Update Now, for this computer and a paired phone (#3048).

These live on the engine because the phone reaches only engine routes through the relay. The same
routes serve the desktop browser through the engine's own address.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping

from fastapi import APIRouter, HTTPException, Request

from ..update_notice import dismiss, notice_snapshot, remind_later

router = APIRouter(tags=["updates"])
_NO_STORE = {"Cache-Control": "no-store"}
_RELEASE_VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,63}")
_BODY_LIMIT = 4096
_SETTING_DEFAULTS: dict[str, object] = {
    "kollabor.updates.check_enabled": True,
    "kollabor.updates.check_interval_hours": 24,
    "kollabor.updates.github_repo": "kollaborai/kollab",
    "kollabor.updates.timeout_seconds": 5,
    "kollabor.updates.include_prereleases": False,
}


class UpdateCheckConfig:
    """In-memory update-check settings for one engine process; the check cache lives on the service."""

    SETTING_DEFAULTS = _SETTING_DEFAULTS
    SETTING_KEYS = tuple(_SETTING_DEFAULTS)

    def __init__(self, settings: Mapping[str, object] | None = None):
        self.values: dict[str, object] = {}
        self.settings = {
            key: settings[key] for key in self.SETTING_KEYS if settings is not None and key in settings
        }

    def get(self, key: str, default=None):
        return self.values.get(key, self.settings.get(key, default))

    def save_key(self, key: str, value, **_kwargs) -> bool:
        self.values[key] = value
        return True


class _UpdateRuntime:
    def __init__(self, settings: Mapping[str, object] | None):
        self.config = UpdateCheckConfig(settings)
        self.lock = asyncio.Lock()
        self.service = None


def _load_settings() -> dict[str, object]:
    from kollabor_config.config_utils import get_global_config_path
    from kollabor_config.service import ConfigService

    config = ConfigService(get_global_config_path(), fast_mode=True, initialize=False)
    config.reload()
    return {key: config.get(key, default) for key, default in _SETTING_DEFAULTS.items()}


def attach_update_settings(app, settings: Mapping[str, object] | None) -> None:
    """Seed the update settings for this app instead of reading the global config (tests use this)."""
    app.state.update_runtime = _UpdateRuntime(settings)


async def _runtime(request: Request) -> _UpdateRuntime:
    runtime = getattr(request.app.state, "update_runtime", None)
    if runtime is None:
        settings = await asyncio.to_thread(_load_settings)
        # Another request may have finished loading while this one read the file.
        runtime = getattr(request.app.state, "update_runtime", None) or _UpdateRuntime(settings)
        request.app.state.update_runtime = runtime
    return runtime


async def shutdown_update_service(app) -> None:
    runtime = getattr(app.state, "update_runtime", None)
    if runtime is not None and runtime.service is not None:
        await runtime.service.shutdown()


async def _release_version(request: Request) -> str:
    raw = await request.body()
    if len(raw) > _BODY_LIMIT:
        raise HTTPException(413, "The request is too large.", headers=_NO_STORE)
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        body = None
    version = body.get("version") if isinstance(body, dict) else None
    if not isinstance(version, str) or not _RELEASE_VERSION.fullmatch(version):
        raise HTTPException(400, "A release version is required.", headers=_NO_STORE)
    return version


@router.get("/update/check")
async def check_update(request: Request, refresh: bool = False):
    """The latest release, the notice state, and the newest release notes."""
    from kollabor.updates import VersionCheckService
    from kollabor.updates.release_notes import load_recent_release_notes
    from kollabor.version import __version__

    runtime = await _runtime(request)
    async with runtime.lock:
        if runtime.service is None:
            runtime.service = VersionCheckService(runtime.config, __version__)
        service = runtime.service
    result = await service.check_status(force=refresh)
    release = result.release
    closed, put_off, put_off_until = await asyncio.to_thread(notice_snapshot)
    payload = {
        "current_version": __version__,
        "status": result.status,
        "available": result.status == "available",
        "release": ({
            "version": release.version,
            "tag_name": release.tag_name,
            "name": release.name,
            "url": release.url,
            "is_prerelease": release.is_prerelease,
        } if release else None),
        "checked_at": result.checked_at,
        "last_successful_check": result.last_successful_check,
        "retry_after_seconds": result.retry_after_seconds,
        "retry_at": result.retry_at,
        "retry_reason": result.retry_reason,
        "dismissed_version": closed,
        "snoozed_version": put_off,
        "snoozed_until": put_off_until,
        "notes": [
            {"version": item.version, "date": item.date,
             "sections": [{"title": s.title, "items": s.items} for s in item.sections]}
            for item in load_recent_release_notes(limit=1)
        ],
    }
    return payload


@router.post("/update/dismiss")
async def dismiss_update(request: Request):
    """Keep the notice closed for one release, on every browser and phone of this computer."""
    version = await _release_version(request)
    await asyncio.to_thread(dismiss, version)
    return {"dismissed_version": version}


@router.post("/update/remind-later")
async def remind_update_later(request: Request):
    """Hide the notice for one release for a day, then show it again."""
    version = await _release_version(request)
    await asyncio.to_thread(remind_later, version)
    return {"snoozed_version": version}


@router.post("/update/apply")
async def apply_update():
    """Run the existing safe updater for this install, from any device that can reach the engine."""
    from kollabor.updates import run_auto_update

    result = await asyncio.to_thread(run_auto_update)
    return {"success": result.success, "changed": result.changed,
            "message": result.message, "method": result.method}
