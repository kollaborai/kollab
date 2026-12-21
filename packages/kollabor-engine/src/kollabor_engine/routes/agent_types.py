"""Authenticated HTTP routes for reusable agent types (#2050)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from kollabor_agent.agent_types import (
    DEFAULT_TOOLS,
    AgentTypeConflictError,
    AgentTypeStore,
    AgentTypeValidationError,
)

from ..workspace_folder import folder_or_400

router = APIRouter(prefix="/agent-types", tags=["agent-types"])


def _store() -> AgentTypeStore:
    return AgentTypeStore()


def _slug_or_400(slug: str) -> None:
    if not AgentTypeStore.valid_identifier(slug):
        raise HTTPException(status_code=400, detail="Invalid agent type slug")


def _workspace(workspace: str | None) -> Path | None:
    if workspace is None:
        return None
    try:
        return Path(folder_or_400(workspace))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid workspace") from exc


def _http_error(exc: Exception, *, invalid_status: int = 500) -> HTTPException:
    if isinstance(exc, AgentTypeConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, AgentTypeValidationError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, FileNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=invalid_status, detail=str(exc))
    return HTTPException(status_code=500, detail="Agent type storage failure")


def _effective_type_counts(workspace: Path | None) -> dict[str, int]:
    from kollabor_agent.agent_manager import AgentManager
    from plugins.hub.rosters import load_library, saved_agent_slug

    from ..agent_presence import running_bundle, session_rows
    from .agents import _bridge

    folder = workspace or Path(folder_or_400(""))
    manager = AgentManager(project_path=folder)
    types = {item["slug"] for item in _store().list()}
    lib = load_library(folder)
    names: dict[str, str] = {}
    for roster in lib.rosters.values():
        for persona in roster.personas:
            names.setdefault(persona.name, persona.agent or "default")
    for name, persona in lib.inline.items():
        names.setdefault(name, persona.agent or "default")
    sessions = session_rows()
    running = {
        str(row["identity"]): row for row in _bridge.get_agents() if isinstance(row, dict) and row.get("identity")
    }
    for session in sessions:
        running.setdefault(session["identity"], session)
    saved = lib.rosters.get("my-agents")
    saved_names = {persona.name for persona in saved.personas} if saved else set()
    aliases: set[str] = set()
    for saved_name in saved_names:
        matches = [name for name in running if name != saved_name and saved_agent_slug(name) == saved_name]
        if saved_name not in running and len(matches) == 1:
            aliases.add(matches[0])
    for name, row in running.items():
        if name not in names and name not in aliases:
            names[name] = running_bundle(row, sessions) or "default"
    counts: dict[str, int] = {}
    bundle_types: dict[str, str] = {}
    for bundle in names.values():
        if bundle not in bundle_types:
            resolved = manager.find_agent_dir(bundle)
            assigned = None
            if resolved is not None:
                metadata_path = resolved[0] / "agent.json"
                try:
                    metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {}
                except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                    raise HTTPException(status_code=500, detail="Could not read visible agent metadata") from exc
                if not isinstance(metadata, dict):
                    raise HTTPException(status_code=500, detail="Visible agent metadata must be an object")
                assigned = metadata.get("type")
                if assigned is not None and not isinstance(assigned, str):
                    raise HTTPException(status_code=500, detail="Visible agent type must be a string or null")
            bundle_types[bundle] = assigned or (bundle if bundle in types else "")
        slug = bundle_types[bundle]
        if slug:
            counts[slug] = counts.get(slug, 0) + 1
    return counts


def _request_data(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Request body must be an object")
    return body


@router.get("")
async def list_agent_types(workspace: str | None = Query(None)) -> dict[str, Any]:
    selected_workspace = await asyncio.to_thread(_workspace, workspace)
    store = await asyncio.to_thread(_store)
    try:
        types = await asyncio.to_thread(store.list)
        counts = await asyncio.to_thread(_effective_type_counts, selected_workspace)
    except HTTPException:
        raise
    except Exception as exc:
        raise _http_error(exc) from exc
    summary = [
        {key: item[key] for key in ("slug", "name", "description", "version", "updated_at")}
        | {"agents": counts.get(item["slug"], 0)}
        for item in types
    ]
    return {"types": summary, "count": len(summary)}


@router.post("", status_code=201)
async def create_agent_type(body: Any = Body(...)) -> dict[str, Any]:
    body = _request_data(body)
    name, description = body.get("name"), body.get("description", "")
    if not isinstance(name, str) or not name.strip() or not isinstance(description, str):
        raise HTTPException(status_code=400, detail="name and description must be strings")
    store = await asyncio.to_thread(_store)
    source: dict[str, Any] | None = None
    if "copy_from" in body:
        copy_from = body["copy_from"]
        if not isinstance(copy_from, str) or not AgentTypeStore.valid_identifier(copy_from):
            raise HTTPException(status_code=400, detail="Invalid copy_from slug")
        try:
            source = await asyncio.to_thread(store.get, copy_from)
        except Exception as exc:
            raise _http_error(exc) from exc
    fields = {
        key: body[key] for key in ("section_order", "enabled_sections", "tools", "skills", "sections") if key in body
    }
    base = source or {
        "section_order": [],
        "enabled_sections": [],
        "tools": list(DEFAULT_TOOLS),
        "skills": [],
        "sections": [],
    }
    data = {
        key: fields.get(key, base[key]) for key in ("section_order", "enabled_sections", "tools", "skills", "sections")
    }
    try:
        return await asyncio.to_thread(
            store.create, name=name, description=description, **data
        )
    except Exception as exc:
        raise _http_error(exc, invalid_status=400) from exc


@router.get("/{slug}")
async def get_agent_type(slug: str, workspace: str | None = Query(None)) -> dict[str, Any]:
    await asyncio.to_thread(_workspace, workspace)
    _slug_or_400(slug)
    try:
        store = await asyncio.to_thread(_store)
        return await asyncio.to_thread(store.get, slug)
    except FileNotFoundError as exc:
        raise _http_error(exc) from exc
    except Exception as exc:
        raise _http_error(exc) from exc


@router.put("/{slug}")
async def put_agent_type(slug: str, body: Any = Body(...)) -> dict[str, Any]:
    _slug_or_400(slug)
    body = _request_data(body)
    try:
        store = await asyncio.to_thread(_store)
        return await asyncio.to_thread(store.save, slug, body)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/{slug}/versions")
async def list_agent_type_versions(slug: str) -> dict[str, Any]:
    _slug_or_400(slug)
    try:
        store = await asyncio.to_thread(_store)
        versions = await asyncio.to_thread(store.versions, slug)
    except Exception as exc:
        raise _http_error(exc) from exc
    return {"versions": versions, "count": len(versions)}


@router.post("/{slug}/versions/{version}/restore")
async def restore_agent_type_version(slug: str, version: str, body: Any = Body(...)) -> dict[str, Any]:
    _slug_or_400(slug)
    if not version.isdigit() or int(version) < 1:
        raise HTTPException(status_code=400, detail="Invalid version")
    body = _request_data(body)
    base_version = body.get("base_version")
    if not isinstance(base_version, int) or isinstance(base_version, bool) or base_version < 1:
        raise HTTPException(status_code=400, detail="base_version must be a positive integer")
    try:
        store = await asyncio.to_thread(_store)
        return await asyncio.to_thread(store.restore, slug, int(version), base_version)
    except Exception as exc:
        raise _http_error(exc, invalid_status=500) from exc
