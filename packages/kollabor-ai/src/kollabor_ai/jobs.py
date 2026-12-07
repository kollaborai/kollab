"""The app's Default, Voice, and Utility profile picks."""

from __future__ import annotations

import copy
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

JOBS = ("default", "voice", "utility")
_FIELDS = ("use", "fallback")
_MISSING = object()


@dataclass
class Job:
    use: str = ""
    fallback: str = ""


def get_jobs(config: Any) -> dict[str, Job]:
    """Read every job, treating absent or malformed entries as empty."""
    raw = config.get("kollabor.llm.jobs", {}) if config is not None else {}
    if not isinstance(raw, dict):
        raw = {}
    result: dict[str, Job] = {}
    for name in JOBS:
        entry = raw.get(name)
        if not isinstance(entry, dict):
            result[name] = Job()
            continue
        values = {
            field: entry.get(field, "").strip()
            if isinstance(entry.get(field, ""), str)
            else ""
            for field in _FIELDS
        }
        result[name] = Job(**values)
    return result


def _save_fields(config: Any, changes: dict[str, Any], *, level: str | None = None) -> bool:
    if not changes:
        return True
    target = None if level is None else ("local" if level == "project" else "global")
    save_keys = getattr(config, "save_keys", None)
    if callable(save_keys):
        return bool(save_keys(changes, save_target=target))
    save_key = getattr(config, "save_key", None)
    if not callable(save_key):
        return False
    return all(save_key(key, value, save_target=target) for key, value in changes.items())


def set_job(
    config: Any,
    job: str,
    *,
    use: str | None = None,
    fallback: str | None = None,
    level: str = "global",
) -> None:
    """Persist only the supplied job fields at the selected config level."""
    if job not in JOBS:
        raise ValueError(f"Unknown job: {job}")
    if level not in {"global", "project"}:
        raise ValueError("level must be 'global' or 'project'")
    changes: dict[str, str] = {}
    if use is not None:
        changes[f"kollabor.llm.jobs.{job}.use"] = str(use).strip()
    if fallback is not None:
        changes[f"kollabor.llm.jobs.{job}.fallback"] = str(fallback).strip()
    if not _save_fields(config, changes, level=level):
        raise RuntimeError(f"Could not save {job} job settings")


def resolve(
    config: Any,
    profile_manager: Any,
    job: str,
    *,
    fallback: bool = False,
) -> Any:
    """Resolve a job's exact Profile name to its Loadout record."""
    if job not in JOBS or profile_manager is None:
        return None
    jobs = get_jobs(config)
    name = getattr(jobs[job], "fallback" if fallback else "use")
    if not fallback and job in {"voice", "utility"} and not name:
        name = jobs["default"].use
    if not name:
        return None
    from .loadout_manager import LoadoutManager

    return LoadoutManager(profile_manager, config=config).get(name)


def clear_profile(config: Any, name: str) -> list[str]:
    """Clear a Profile name from every job and return the changed job fields."""
    if not name:
        return []
    jobs = get_jobs(config)
    changes: dict[str, str] = {}
    cleared: list[str] = []
    for job_name in JOBS:
        for field in _FIELDS:
            if getattr(jobs[job_name], field) == name:
                cleared.append(f"{job_name}.{field}")
                changes[f"kollabor.llm.jobs.{job_name}.{field}"] = ""
    if not _save_fields(config, changes):
        logger.error("Could not clear %s from jobs configuration", name)
        return []
    return cleared


def _delete_path(config: dict[str, Any], path: str) -> bool:
    node: Any = config
    segments = path.split(".")
    for segment in segments[:-1]:
        if not isinstance(node, dict) or segment not in node:
            return False
        node = node[segment]
    if not isinstance(node, dict) or segments[-1] not in node:
        return False
    del node[segments[-1]]
    return True


def _legacy_name(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("name", "")
    return value.strip() if isinstance(value, str) else ""


def _existing_loadout_names(config: Any) -> set[str]:
    """Names stored as explicit loadouts or as a configured profile's model."""
    names: set[str] = set()
    raw_loadouts = config.get("kollabor.llm.loadouts", {}) if config is not None else {}
    if isinstance(raw_loadouts, dict):
        names.update(name for name in raw_loadouts if isinstance(name, str))
    raw_profiles = config.get("kollabor.llm.profiles", {}) if config is not None else {}
    if isinstance(raw_profiles, dict):
        for profile in raw_profiles.values():
            if isinstance(profile, dict):
                model = profile.get("model")
                if isinstance(model, str) and model.strip():
                    names.add(model.strip())
    return names


def migrate_legacy_keys(config: Any, config_path: str | Path) -> list[str]:
    """Move the three former model picks into jobs once, preserving a backup."""
    if config is None:
        return []
    if config.get("kollabor.llm.jobs", _MISSING) is not _MISSING:
        if any(
            config.get(path, _MISSING) is not _MISSING
            for path in (
                "kollabor.llm.default_loadout",
                "plugins.model_fallback.loadout",
                "kollabor.voice.responder_model",
            )
        ):
            logger.warning("Jobs already exist; legacy model picks were left untouched")
        return []

    path = Path(config_path)
    backup = path.with_name(path.name + ".bak-1667")
    result: list[str] = []
    if path.exists() and not backup.exists():
        from kollabor_config.atomic_write import write_bytes_atomic
        from kollabor_config.file_lock import locked_file

        path.parent.mkdir(parents=True, exist_ok=True)
        with locked_file(path.with_name(path.name + ".lock"), private=True):
            if not backup.exists() and path.exists():
                with path.open("rb") as stream:
                    original = stream.read()
                write_bytes_atomic(backup, original)
                result.append("backup")

    existing = _existing_loadout_names(config)
    jobs = {name: asdict(Job()) for name in JOBS}
    legacy = (
        ("kollabor.llm.default_loadout", "default", "use"),
        ("plugins.model_fallback.loadout", "default", "fallback"),
        ("kollabor.voice.responder_model", "voice", "use"),
    )
    for old_key, job_name, field in legacy:
        candidate = _legacy_name(config.get(old_key))
        if not candidate:
            continue
        if candidate not in existing:
            logger.warning("Skipped %s migration because its Profile no longer exists", old_key)
            continue
        jobs[job_name][field] = candidate
        result.append(f"{job_name}.{field}")

    manager = getattr(config, "config_manager", None)
    root = getattr(manager, "config", None)
    if not isinstance(root, dict):
        logger.error("Could not migrate jobs: config service has no mutable config tree")
        return []
    previous = copy.deepcopy(root)
    from kollabor_events.dict_utils import safe_set

    if not safe_set(root, "kollabor.llm.jobs", jobs):
        logger.error("Could not create jobs configuration")
        return []
    for old_key, _job_name, _field in legacy:
        if _delete_path(root, old_key):
            result.append(f"removed:{old_key}")

    save_target: str | None = None
    try:
        from kollabor_config.config_utils import get_global_config_path, get_local_config_path

        resolved_path = path.expanduser().resolve()
        if resolved_path == Path(get_global_config_path()).expanduser().resolve():
            save_target = "global"
        elif resolved_path == Path(get_local_config_path()).expanduser().resolve():
            save_target = "local"
    except (OSError, RuntimeError):
        pass
    saver = getattr(config, "save_config", None)
    if not callable(saver) or not saver(save_target=save_target):
        manager.config = previous
        logger.error("Could not save migrated jobs configuration")
        return []

    return result
