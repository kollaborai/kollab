"""Explicit Profile records and the app's model jobs."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from kollabor_ai.jobs import JOBS, get_jobs, set_job
from kollabor_ai.loadout_manager import Loadout, LoadoutManager

router = APIRouter(tags=["loadouts"])
_LOADOUT_FIELDS = (
    "provider_profile",
    "model",
    "effort",
    "temperature",
    "max_tokens",
    "description",
    "compaction_threshold_k",
)


def _get_config() -> Any:
    """Read and write the engine's shared configuration without a poller."""
    from kollabor_config.config_utils import get_global_config_path
    from kollabor_config.service import ConfigService

    config = ConfigService(get_global_config_path(), fast_mode=True, initialize=False)
    config.reload()
    return config


def _get_profile_manager() -> Any:
    from kollabor_ai.profile_manager import ProfileManager

    return ProfileManager()


def _services() -> tuple[Any, Any, LoadoutManager]:
    config = _get_config()
    profile_manager = _get_profile_manager()
    return config, profile_manager, LoadoutManager(profile_manager, config=config)


def _view(loadout: Loadout) -> dict[str, Any]:
    return {
        "name": loadout.name,
        "provider_profile": loadout.provider_profile,
        "model": loadout.model,
        "effort": loadout.effort,
        "temperature": loadout.temperature,
        "max_tokens": loadout.max_tokens,
        "compaction_threshold_k": loadout.compaction_threshold_k,
        "description": loadout.description,
    }


def _body_object(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail={"body": "Expected an object"})
    return body


def _field_error(field: str, message: str) -> HTTPException:
    return HTTPException(status_code=400, detail={field: message})


def _config_save_error(config: Any, fallback: str) -> str:
    get_config_error = getattr(config, "get_config_error", None)
    if callable(get_config_error):
        error = get_config_error()
        if isinstance(error, str) and error.strip():
            return error
    return fallback


def _validate_profile(manager: LoadoutManager, field: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _field_error(field, "A Profile is required")
    name = value.strip()
    if manager.get(name) is None:
        raise _field_error(field, f"Profile {name!r} does not exist")
    return name


def _validate_provider_profile(profile_manager: Any, field: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _field_error(field, "A provider Profile is required")
    name = value.strip()
    if profile_manager.get_profile(name) is None:
        raise _field_error(field, f"Provider Profile {name!r} does not exist")
    return name


def _validate_numbers(data: dict[str, Any]) -> None:
    """Reject a non-numeric temperature, and a max_tokens or compaction_threshold_k below 1."""
    temperature = data.get("temperature")
    if temperature is not None and (isinstance(temperature, bool) or not isinstance(temperature, (int, float))):
        raise _field_error("temperature", "Must be a number")
    for field in ("max_tokens", "compaction_threshold_k"):
        value = data.get(field)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 1):
            raise _field_error(field, "Must be a positive integer")


@router.get("/loadouts")
async def list_loadouts() -> dict[str, Any]:
    _config, _profile_manager, manager = _services()
    explicit = sorted(
        (loadout for loadout in manager.list_loadouts() if not loadout.implicit),
        key=lambda loadout: loadout.name,
    )
    rows = [_view(loadout) for loadout in explicit]
    return {"loadouts": rows, "count": len(rows)}


@router.post("/loadouts", status_code=201)
async def create_loadout(body: Any = Body(...)) -> dict[str, Any]:
    data = _body_object(body)
    config, profile_manager, manager = _services()
    raw_name = data.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise _field_error("name", "Name cannot be empty")
    name = raw_name.strip()
    raw_loadouts = manager._raw_explicit_dict()
    if name in raw_loadouts:
        raise _field_error("name", f"Profile {name!r} already exists")
    provider_profile = _validate_provider_profile(
        profile_manager, "provider_profile", data.get("provider_profile")
    )
    model = data.get("model")
    if not isinstance(model, str) or not model.strip():
        raise _field_error("model", "Model cannot be empty")
    unknown = set(data) - {"name", *_LOADOUT_FIELDS}
    if unknown:
        field = sorted(unknown)[0]
        raise _field_error(field, "Unknown field")
    try:
        _validate_numbers(data)
        temperature = data.get("temperature")
        max_tokens = data.get("max_tokens")
        threshold = data.get("compaction_threshold_k")
        created = manager.create(
            name=name,
            provider_profile=provider_profile,
            model=model.strip(),
            temperature=temperature,
            effort=str(data.get("effort") or "").strip(),
            max_tokens=max_tokens,
            description=str(data.get("description") or ""),
            compaction_threshold_k=threshold,
        )
    except HTTPException:
        raise
    if not created:
        raise HTTPException(
            status_code=500, detail=_config_save_error(config, "Could not save Profile")
        )
    loadout = manager.get(name)
    return _view(loadout) if loadout is not None else {
        "name": name,
        "provider_profile": provider_profile,
        "model": model.strip(),
        "effort": str(data.get("effort") or "").strip(),
        "temperature": temperature,
        "max_tokens": max_tokens,
        "compaction_threshold_k": threshold,
        "description": str(data.get("description") or ""),
    }


@router.put("/loadouts/{name}")
async def update_loadout(name: str, body: Any = Body(...)) -> dict[str, Any]:
    data = _body_object(body)
    config, profile_manager, manager = _services()
    if name not in manager._explicit_loadouts():
        raise HTTPException(status_code=404, detail=f"Profile {name!r} not found")
    unknown = set(data) - set(_LOADOUT_FIELDS) - {"new_name"}
    if unknown:
        field = sorted(unknown)[0]
        raise _field_error(field, "Unknown field")
    fields = dict(data)
    new_name = fields.pop("new_name", None)
    if "provider_profile" in fields:
        fields["provider_profile"] = _validate_provider_profile(
            profile_manager, "provider_profile", fields["provider_profile"]
        )
    if "model" in fields:
        if not isinstance(fields["model"], str) or not fields["model"].strip():
            raise _field_error("model", "Model cannot be empty")
        fields["model"] = fields["model"].strip()
    for field in ("effort", "description"):
        if field in fields and fields[field] is not None and not isinstance(fields[field], str):
            raise _field_error(field, "Must be text")
    _validate_numbers(fields)
    target = name
    if new_name is not None:
        if not isinstance(new_name, str) or not new_name.strip():
            raise _field_error("new_name", "Name cannot be empty")
        target = new_name.strip()
    if target != name:
        if target in manager._raw_explicit_dict():
            raise HTTPException(
                status_code=409,
                detail={"new_name": f"Profile {target!r} already exists"},
            )
        if not manager.rename_and_update(name, target, **fields):
            raise HTTPException(
                status_code=500,
                detail=_config_save_error(config, "Could not rename Profile"),
            )
        name = target
    elif not manager.update(name, **fields):
        raise HTTPException(
            status_code=500,
            detail=_config_save_error(config, "Could not save Profile"),
        )
    updated = manager.get(name)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Profile {name!r} not found")
    return _view(updated)


@router.delete("/loadouts/{name}")
async def delete_loadout(name: str) -> dict[str, Any]:
    config, _profile_manager, manager = _services()
    if name not in manager._explicit_loadouts():
        raise HTTPException(status_code=404, detail=f"Profile {name!r} not found")
    config = manager.config
    jobs = get_jobs(config)
    cleared = [
        f"{job}.{field}"
        for job in JOBS
        for field in ("use", "fallback")
        if getattr(jobs[job], field) == name
    ]
    if not manager.delete(name):
        raise HTTPException(
            status_code=500, detail=_config_save_error(config, "Could not delete Profile")
        )
    return {"deleted": name, "cleared": cleared}


@router.get("/jobs")
async def list_jobs() -> dict[str, dict[str, str]]:
    config, _profile_manager, _manager = _services()
    return {name: vars(job) for name, job in get_jobs(config).items()}


@router.put("/jobs")
async def update_jobs(body: Any = Body(...)) -> dict[str, dict[str, str]]:
    data = _body_object(body)
    config, _profile_manager, manager = _services()
    changes: list[tuple[str, dict[str, str]]] = []
    for job, entry in data.items():
        if job not in JOBS:
            raise _field_error(str(job), "Unknown job")
        if not isinstance(entry, dict):
            raise _field_error(str(job), "Expected an object")
        unknown = set(entry) - {"use", "fallback"}
        if unknown:
            field = sorted(unknown)[0]
            raise _field_error(f"{job}.{field}", "Unknown field")
        normalized: dict[str, str] = {}
        for field, value in entry.items():
            if value is None:
                value = ""
            if not isinstance(value, str):
                raise _field_error(f"{job}.{field}", "Must be a Profile name or empty")
            value = value.strip()
            if value:
                _validate_profile(manager, f"{job}.{field}", value)
            normalized[field] = value
        changes.append((job, normalized))
    for job, fields in changes:
        if fields:
            set_job(config, job, **fields)
    return {name: vars(job) for name, job in get_jobs(config).items()}
