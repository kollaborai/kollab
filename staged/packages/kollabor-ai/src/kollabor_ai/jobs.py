"""The app's Default, Voice, and Utility profile picks."""

from __future__ import annotations

import json
import logging
import os
import stat
from dataclasses import dataclass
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


def _get_path(config: dict[str, Any], path: str, default: Any = None) -> Any:
    node: Any = config
    for segment in path.split("."):
        if not isinstance(node, dict) or segment not in node:
            return default
        node = node[segment]
    return node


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


def migrate_legacy_keys(
    config: Any,
    config_path: str | Path,
    *,
    project_folder: str | Path | None = None,
) -> list[str]:
    """Move former model picks in each owning config file, preserving its contents."""
    if config is None:
        return []
    result: list[str] = []
    existing = _existing_loadout_names(config)
    legacy = (
        ("kollabor.llm.default_loadout", "default", "use"),
        ("plugins.model_fallback.loadout", "default", "fallback"),
        ("kollabor.voice.responder_model", "voice", "use"),
    )
    paths: list[Path] = [Path(config_path)]
    try:
        from kollabor_config.config_utils import get_local_config_directory, get_local_config_path

        local_config_path = (
            get_local_config_path()
            if project_folder is None
            else get_local_config_directory(Path(project_folder)) / "config.json"
        )
        paths.append(Path(local_config_path))
    except (OSError, RuntimeError):
        logger.warning("Could not locate project config for jobs migration", exc_info=True)

    unique_paths: list[Path] = []
    seen: set[Path] = set()
    for path in paths:
        resolved = path.expanduser().resolve()
        if resolved not in seen:
            unique_paths.append(resolved)
            seen.add(resolved)

    from kollabor_config.atomic_write import write_bytes_atomic
    from kollabor_config.file_lock import locked_file

    changed = False
    for path in unique_paths:
        if not path.is_file():
            continue
        try:
            with locked_file(path.with_name(path.name + ".lock"), private=True):
                raw_bytes = path.read_bytes()
                raw = json.loads(raw_bytes)
                if not isinstance(raw, dict):
                    continue
                if _get_path(raw, "kollabor.llm.jobs", _MISSING) is not _MISSING:
                    if any(_get_path(raw, old_key, _MISSING) is not _MISSING for old_key, _, _ in legacy):
                        logger.warning(
                            "Jobs already exist in %s; legacy model picks were left untouched",
                            path,
                        )
                    continue
                owned_keys = [
                    (old_key, job_name, field)
                    for old_key, job_name, field in legacy
                    if _get_path(raw, old_key, _MISSING) is not _MISSING
                ]
                if not owned_keys:
                    continue

                kollabor = raw.get("kollabor")
                if kollabor is None:
                    kollabor = raw["kollabor"] = {}
                if not isinstance(kollabor, dict):
                    logger.error("Could not migrate jobs in %s: kollabor is malformed", path)
                    continue
                llm = kollabor.get("llm")
                if llm is None:
                    llm = kollabor["llm"] = {}
                if not isinstance(llm, dict):
                    logger.error("Could not migrate jobs in %s: kollabor.llm is malformed", path)
                    continue

                backup = path.with_name(path.name + ".bak-1667")
                if not backup.exists():
                    write_bytes_atomic(backup, raw_bytes)
                    result.append("backup")

                migrated: dict[str, dict[str, str]] = {}
                for old_key, job_name, field in owned_keys:
                    candidate = _legacy_name(_get_path(raw, old_key))
                    if candidate:
                        if candidate in existing:
                            migrated.setdefault(job_name, {})[field] = candidate
                            result.append(f"{job_name}.{field}")
                        else:
                            logger.warning(
                                "Skipped %s migration because its Profile no longer exists",
                                old_key,
                            )
                            if old_key == "kollabor.llm.default_loadout":
                                logger.warning(
                                    "Default loadout '%s' matches no saved loadout",
                                    candidate,
                                )
                    _delete_path(raw, old_key)
                    result.append(f"removed:{old_key}")

                llm["jobs"] = migrated
                original_mode = stat.S_IMODE(path.stat().st_mode)
                data = json.dumps(raw, indent=2, ensure_ascii=False).encode("utf-8")
                write_bytes_atomic(path, data)
                os.chmod(path, original_mode)
                changed = True
        except (OSError, ValueError, TypeError) as exc:
            logger.error("Could not migrate jobs in %s (%s)", path, type(exc).__name__)

    if changed:
        reloader = getattr(config, "reload", None)
        if callable(reloader) and not reloader():
            logger.error("Could not reload configuration after jobs migration")

    return result
