"""Agent identity pool routes for the web UI."""

import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response  # type: ignore[import-not-found]

from ..folders import agents_in_folder, hub_folder
from ..gem_appearance import (
    AppearanceConflict,
    AppearanceInvalid,
    appearance_revision,
    load_appearance,
    record_births,
    save_appearance,
    validate_appearance_bounds,
)
from ..gem_appearance import (
    normalize as normalize_appearance,
)
from ..hub_bridge import HubBridge
from ..workspace_folder import folder_or_400
from .rosters import avatar_descriptor, persona_dict

# plugins.hub.models.COORDINATOR_IDENTITY; kept here so the route imports no plugin.
COORDINATOR_IDENTITY = "koordinator"
_MASCOT_ID = re.compile(r"^[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)+$")


class MascotReferenceInvalid(AppearanceInvalid):
    """A deliberate new mascot or attachment is unavailable or incompatible."""

router = APIRouter(prefix="/agents", tags=["agents"])
_bridge = HubBridge()


def _hub_dir(folder: str) -> Path:
    """The hub (presence, vaults) an agent started in ``folder`` joins.

    Looked up, never created: the New Session picker asks about folders nobody
    has run in. This engine's own folder is the hub the rest of the engine reads.
    """
    from plugins.hub.presence import get_hub_dir

    if hub_folder(folder) == hub_folder(os.getcwd()):
        return get_hub_dir()
    from kollabor_config.config_utils import get_project_data_dir
    from plugins.hub.project_scope import resolve_project_root

    return get_project_data_dir(resolve_project_root(folder)) / "hub"


def ran_in(folder: str) -> Dict[str, float]:
    """Every agent that ran in ``folder`` -> when it last did (epoch seconds).

    An agent's vault stream (hub/vaults/<name>/stream.jsonl) gets a line
    every session, so its mtime is the last time it ran there. ``_shared`` and
    ``_archived`` are not agents.
    """
    try:
        from plugins.hub.vault import find_active_stream

        vaults = list((_hub_dir(folder) / "vaults").iterdir())
    except Exception:
        return {}
    ran: Dict[str, float] = {}
    for vault in vaults:
        if vault.name.startswith((".", "_")) or not vault.is_dir():
            continue
        try:
            stat = find_active_stream(vault).stat()
        except OSError:
            continue
        if stat.st_size:
            ran[vault.name] = stat.st_mtime
    return ran


def pool_identities(folder: Optional[str] = None) -> List[Any]:
    """The personas of ``folder``'s roster (name, color, caste, ...); none if the hub is unavailable."""
    try:
        from plugins.hub.rosters import roster_personas

        return list(roster_personas(folder))
    except Exception:
        return []


def crew_names(folder: Optional[str] = None) -> set:
    """Names of non-gem personas and inline team members visible from ``folder``."""
    try:
        from plugins.hub.rosters import DEFAULT_ROSTER, load_library

        lib = load_library(folder)
    except Exception:
        return set()
    names = {
        persona.name for key, roster in lib.rosters.items() if key != DEFAULT_ROSTER for persona in roster.personas
    }
    return names | set(lib.inline)  # team members written inline in a team file


def persona_in(name: str, folder: str) -> Dict[str, Any]:
    """A name's persona (any roster, a numbered ``lapis-2`` wears ``lapis``) as the UI reads it; {} if none."""
    try:
        from plugins.hub.rosters import find_persona

        persona = find_persona(name, folder)
    except Exception:
        return {}
    return persona_dict(persona) if persona else {}


def _pool_entry(
    name: str, current: Optional[Dict[str, Any]], last_ran: Optional[float], **who: Any
) -> Dict[str, Any]:
    """One launchable name: who it is, and the agent of that name that is live (if any)."""
    live = current or {}
    return {
        "name": name,
        "identity": name,
        **who,
        "available": current is None,
        "active": current is not None,
        "pool": True,
        "state": live.get("state") if current else "available",
        "current_task": live.get("current_task", ""),
        # The live hub agent, for /hub/agents/{agent_id}/output.
        "agent_id": live.get("agent_id", ""),
        # Live but off the hub mesh (its presence says so).
        "solo": bool(live.get("solo")),
        # The folder it runs in (presence covers every project here).
        "project": str(live.get("project") or ""),
        "last_ran": last_ran,
    }


def _live_row(agent: Dict[str, Any]) -> Dict[str, Any]:
    """One running hub agent: a name can run in several folders at once, so only its ``agent_id`` tells two apart.

    ``current_tool`` is the tool it runs now ({name, type}; None between
    tools), so its sidebar gem acts the tool out with no chat open.
    """
    tool = agent.get("current_tool")
    return {
        "name": str(agent["identity"]),
        "agent_id": str(agent.get("agent_id") or ""),
        "state": str(agent.get("state") or ""),
        "current_task": str(agent.get("current_task") or ""),
        "current_tool": (
            {"name": str(tool.get("name") or ""), "type": str(tool.get("type") or "")}
            if isinstance(tool, dict) and tool.get("name")
            else None
        ),
        "solo": bool(agent.get("solo")),
        "project": str(agent.get("project") or ""),
        # What it runs, as it published it: empty from an agent older than this field (#968).
        "version": str(agent.get("version") or ""),
        "build": str(agent.get("build") or ""),
    }


def restart_agents_enabled() -> bool:
    """``kollabor.updates.restart_agents`` from the global config file, off when unreadable.

    A plain read: building a ConfigService here would write defaults over a
    missing file, and this runs on every poll of the sidebar.
    """
    import json
    from pathlib import Path

    from kollabor_config.config_utils import get_global_config_path

    try:
        data = json.loads(Path(get_global_config_path()).read_text())
        return data["kollabor"]["updates"]["restart_agents"] is True
    except (OSError, ValueError, KeyError, TypeError):
        return False


@router.get("")
async def list_agent_pool(
    refresh: bool = Query(False, description="Bypass the hub presence cache"),
    workspace: str = Query("", description="Folder to launch in; empty is the engine's own"),
    scope: str = Query(
        "folder",
        pattern="^(folder|computer)$",
        description="folder: only agents in that folder's hub; computer: any folder, that one first",
    ),
) -> Dict[str, Any]:
    """Return the same gem/identity pool used by normal CLI launches, for one folder.

    This is deliberately separate from ``/hub/agents``: that endpoint is the
    live roster, while this endpoint tells a new web session which identities
    it may launch under. Every folder has its own hub (a koordinator and every
    gem each), so ``available`` / ``active`` / ``state`` / ``agent_id`` /
    ``project`` / ``last_ran`` describe ``workspace`` only: a gem running in
    another folder does not take it here. ``scope=computer`` is the sidebar's
    view instead: an agent running in any folder shows its state (this
    folder's wins when a name runs in several). ``live`` lists every running
    agent in that scope, one per process, so a row finds its own by ``agent_id``.
    """
    folder = folder_or_400(workspace)
    pool = pool_identities(folder)
    live = [
        agent
        for agent in _bridge.get_agents(use_cache=not refresh)
        if isinstance(agent, dict) and agent.get("identity")
    ]
    in_folder = agents_in_folder(live, folder)
    live_by_identity = {str(agent["identity"]): agent for agent in in_folder}
    if scope == "computer":
        live_by_identity = {**{str(agent["identity"]): agent for agent in live}, **live_by_identity}

    # The first agent in a folder is its koordinator, as with a plain `kollab`
    # (the hub's flock winner): offer it first while this folder has none.
    last_ran = ran_in(folder).get
    agents = [
        _pool_entry(
            COORDINATOR_IDENTITY,
            live_by_identity.get(COORDINATOR_IDENTITY),
            last_ran(COORDINATOR_IDENTITY),
            agent_type=COORDINATOR_IDENTITY,
            agent=COORDINATOR_IDENTITY,
            roster="",
            display_name="Koordinator",
            avatar={"kind": "gem"},
            role_aliases=[],
            personality="",
            caste="",
            # Not a persona: the web UI gives it a born gem and color.
            color=None,
        )
    ]
    for identity in pool:
        name = str(getattr(identity, "name", "") or "")
        if not name:
            continue
        agents.append(
            _pool_entry(
                name,
                live_by_identity.get(name),
                last_ran(name),
                agent_type=str(getattr(identity, "agent", "") or ""),
                agent=str(getattr(identity, "agent", "") or ""),
                roster=str(getattr(identity, "roster", "") or ""),
                display_name=str(getattr(identity, "display_name", "") or name),
                avatar=avatar_descriptor(
                    getattr(identity, "avatar", None) or {"kind": "initials"},
                    str(getattr(identity, "roster", "") or ""),
                ),
                role_aliases=list(getattr(identity, "role_aliases", []) or []),
                personality=str(getattr(identity, "personality", "") or ""),
                caste=str(getattr(identity, "caste", "") or ""),
                color=list(getattr(identity, "color", None) or (128, 128, 128)),
            )
        )

    # A gem's first time alive is its birth: it gets the random look it keeps.
    alive = [agent["name"] for agent in agents if agent["active"]]
    if alive:
        record_births(alive, crew=crew_names(folder))

    # Live agents the pool does not name (numbered gems like lapis-2, a persona
    # of another roster) are listed too, so the sidebar shows every agent.
    # "pool": False keeps them out of the launch list; a numbered gem wears its
    # base's look, a persona of another roster its own.
    by_name = {agent["name"]: agent for agent in agents}
    for name, current in sorted(live_by_identity.items()):
        if name in by_name:
            continue
        base = by_name.get(name.rsplit("-", 1)[0], {})
        known = persona_in(name, folder)
        agents.append(
            {
                "name": name,
                "identity": name,
                "agent_type": known.get("agent", ""),
                "agent": known.get("agent", ""),
                "roster": known.get("roster", ""),
                "display_name": known.get("display_name") or base.get("display_name") or name,
                "avatar": known.get("avatar") or base.get("avatar") or {"kind": "initials"},
                "role_aliases": [],
                "personality": "",
                "caste": base.get("caste") or known.get("caste", ""),
                # None when no persona is its base: the web UI gives it a born color.
                "color": base.get("color") or known.get("color"),
                "available": False,
                "active": True,
                "pool": False,
                "state": current.get("state") or "",
                "current_task": current.get("current_task", ""),
                "agent_id": current.get("agent_id", ""),
                "solo": bool(current.get("solo")),
                "project": str(current.get("project") or ""),
            }
        )

    # ``agents`` holds one entry per name (this folder's wins a name running in
    # several), so a row that must know *its* agent reads this: one per process.
    running = sorted(
        (_live_row(agent) for agent in (live if scope == "computer" else in_folder)),
        key=lambda row: (row["project"], row["name"], row["agent_id"]),
    )
    return {
        "agents": agents,
        "available": [agent["name"] for agent in agents if agent["available"]],
        "active": [agent["name"] for agent in agents if agent["active"]],
        "count": len(agents),
        "live": running,
        # Whether a chat whose agent runs an older version offers Restart Agent (else it points at /restart).
        "restart_agents": restart_agents_enabled(),
    }


@router.get("/appearance")
async def get_gem_appearance() -> Dict[str, Any]:
    """Every gem's look: the season, the looks gems were born with, the user's picks.

    ``home`` is this engine's folder: a bare gem name is the agent there.
    """
    appearance = load_appearance()
    return {
        **appearance,
        "revision": appearance_revision(appearance),
        "home": os.path.realpath(os.getcwd()),
        "crew": sorted(crew_names()),
    }


def _validate_new_mascot_references(
    clean: Dict[str, Any], current: Dict[str, Any], catalog: Any = None
) -> None:
    """Validate deliberate new selections while preserving unchanged missing IDs."""
    if catalog is None:
        from ..mascots import get_catalog

        catalog = get_catalog()
    items = {item["id"]: item for item in catalog.items}
    current_gems = current.get("gems", {})
    for look_key, look in clean.get("gems", {}).items():
        old = current_gems.get(look_key, {})
        avatar = look.get("avatar")
        old_avatar = old.get("avatar")
        if avatar and avatar.get("kind") == "mascot":
            if avatar != old_avatar:
                item = items.get(avatar["id"])
                if item is None or item.get("kind") != "character":
                    raise MascotReferenceInvalid("avatar.id")
        for character_id, slots in look.get("partsByCharacter", {}).items():
            old_slots = old.get("partsByCharacter", {}).get(character_id, {})
            character = items.get(character_id)
            for slot, part_id in slots.items():
                if part_id is None or part_id == old_slots.get(slot):
                    continue
                part = items.get(part_id)
                if part is None or part.get("kind") != "part" or part.get("slot") != slot:
                    raise MascotReferenceInvalid(f"partsByCharacter.{character_id}.{slot}")
                if character_id == "kollab.gem":
                    gem_slot_profiles = {
                        "headwear": ("gem.crown.v1", "overlay2d"),
                        "face": ("gem.face.v1", "overlay2d"),
                        "eyes": ("gem.face.v1", "overlay2d"),
                        "eyewear": ("gem.face.v1", "overlay2d"),
                        "hair": ("gem.coat.v1", "coat"),
                        "fur": ("gem.coat.v1", "coat"),
                    }
                    expected = gem_slot_profiles.get(slot)
                    if expected is None or (
                        part.get("profile"), part.get("visual", {}).get("format")
                    ) != expected:
                        raise MascotReferenceInvalid(f"partsByCharacter.{character_id}.{slot}")
                elif character is None or character.get("kind") != "character":
                    raise MascotReferenceInvalid(f"partsByCharacter.{character_id}.{slot}")
                else:
                    supported = character.get("slots", {}).get(slot)
                    if not supported or (part.get("profile"), part.get("visual", {}).get("format")) != (
                        supported.get("profile"), supported.get("format")
                    ):
                        raise MascotReferenceInvalid(f"partsByCharacter.{character_id}.{slot}")
                    if supported.get("format") == "skinnedMesh3d":
                        from ..mascots import compatible_skin

                        if not compatible_skin(
                            catalog.contracts.get(part_id, {}),
                            catalog.contracts.get(character_id, {}),
                            supported.get("skin", ""),
                        ):
                            raise MascotReferenceInvalid(f"partsByCharacter.{character_id}.{slot}")


def _validate_mascot_reference_shape(body: Dict[str, Any], clean: Dict[str, Any]) -> None:
    """Reject malformed explicit mascot references before normalization can drop them."""
    raw_gems = body.get("gems")
    if not isinstance(raw_gems, dict):
        return
    clean_gems = clean.get("gems", {})
    slots = {"face", "eyes", "hair", "fur", "headwear", "eyewear", "clothing", "hands"}
    for look_key, raw_look in raw_gems.items():
        if not isinstance(raw_look, dict):
            continue
        avatar = raw_look.get("avatar")
        if isinstance(avatar, dict) and avatar.get("kind") == "mascot":
            normalized = clean_gems.get(look_key, {}).get("avatar")
            if normalized is None or normalized.get("kind") != "mascot":
                raise AppearanceInvalid(f"gems.{look_key}.avatar.id")
        raw_parts = raw_look.get("partsByCharacter")
        if not isinstance(raw_parts, dict):
            continue
        for character_id, raw_slots in raw_parts.items():
            if not isinstance(character_id, str) or len(character_id) > 64 or not _MASCOT_ID.fullmatch(character_id):
                raise AppearanceInvalid(f"gems.{look_key}.partsByCharacter")
            if not isinstance(raw_slots, dict):
                raise AppearanceInvalid(f"gems.{look_key}.partsByCharacter.{character_id}")
            for slot, item_id in raw_slots.items():
                if slot not in slots:
                    raise AppearanceInvalid(f"gems.{look_key}.partsByCharacter.{character_id}.{slot}")
                if item_id is not None and (
                    not isinstance(item_id, str)
                    or len(item_id) > 64
                    or not _MASCOT_ID.fullmatch(item_id)
                ):
                    raise AppearanceInvalid(f"gems.{look_key}.partsByCharacter.{character_id}.{slot}")


@router.put("/appearance")
async def put_gem_appearance(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Save editable appearance fields if the caller has the current revision."""
    revision = body.get("revision") if isinstance(body, dict) else None
    if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{64}", revision):
        raise HTTPException(status_code=400, detail={"code": "invalid_revision"})
    try:
        validate_appearance_bounds(body)
    except AppearanceInvalid as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "appearance_too_large", "field": str(exc)},
        ) from exc
    clean = normalize_appearance(body)
    try:
        _validate_mascot_reference_shape(body, clean)
    except AppearanceInvalid as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_mascot_reference", "field": str(exc)}) from exc
    import asyncio

    from ..mascots import get_catalog

    catalog = await asyncio.to_thread(get_catalog)
    try:
        stored = save_appearance(
            body,
            expected_revision=revision,
            validate=lambda submitted, current: _validate_new_mascot_references(
                submitted, current, catalog
            ),
        )
    except AppearanceConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "appearance_conflict"}) from exc
    except MascotReferenceInvalid as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_mascot_reference", "field": str(exc)},
        ) from exc
    except AppearanceInvalid as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_appearance", "field": str(exc)}) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not save gem appearance: {exc}") from exc
    return {
        **stored,
        "revision": appearance_revision(stored),
        "home": os.path.realpath(os.getcwd()),
        "crew": sorted(crew_names()),
    }


@router.get("/mascots")
async def list_mascots() -> Dict[str, Any]:
    import asyncio

    from ..mascots import refresh_catalog

    catalog = await asyncio.to_thread(refresh_catalog)
    return {
        "catalogRevision": catalog.revision,
        "items": list(catalog.items),
        "errors": list(catalog.errors),
    }


@router.get("/mascots/{item_id}/{revision}/{role}")
async def get_mascot_asset(item_id: str, revision: str, role: str) -> Response:
    from ..mascots import read_asset

    try:
        data, media_type = read_asset(item_id, revision, role)
    except KeyError:
        raise HTTPException(status_code=404, detail="Mascot asset unavailable") from None
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300, immutable",
            "Vary": "Authorization",
        },
    )


def _headshot_path(key: str) -> Path:
    # Look keys can contain folder paths. Hashing preserves their identity without
    # allowing any part of the key to become a filesystem path.
    if not key or len(key.encode("utf-8")) > 4096:
        raise HTTPException(status_code=400, detail="Invalid look key")
    return Path.home() / ".kollab" / "hub" / "headshots" / (hashlib.sha256(key.encode()).hexdigest() + ".png")


@router.get("/headshot")
async def get_gem_headshot(key: str = Query(...)) -> Response:
    try:
        data = _headshot_path(key).read_bytes()
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Headshot not found")
    return Response(content=data, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.put("/headshot")
async def put_gem_headshot(request: Request, key: str = Query(...)) -> Response:
    path = _headshot_path(key)
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 256 * 1024:
            raise HTTPException(status_code=413, detail="Headshot too large")
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(status_code=400, detail="Expected PNG")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            temp.write(data)
            temp.close()
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)
    return Response(status_code=204)


@router.get("/bundles")
async def list_agent_bundles(
    workspace: str = Query("", description="Folder whose project-local agents are listed; empty is the engine's own"),
) -> Dict[str, Any]:
    """List agent bundles the daemon can launch with (``--agent <name>``).

    This is the bundle tier -- system prompts + agent.json metadata -- not the
    gem identity pool above. Session creation accepts ``agent`` for any of
    these names; the web UI needs the same list the CLI's ``/agent`` picker
    shows. Local overrides global, matching AgentManager's resolution order.
    The local tier is ``workspace``'s own ``.kollab/agents``, the folder
    POST /sessions resolves ``agent`` in, so a listed name launches there.
    """
    try:
        from kollabor_agent.agent_manager import AgentManager
    except ImportError:
        return {"bundles": [], "count": 0}

    folder = folder_or_400(workspace) if workspace else None
    bundles: list = []
    try:
        manager = AgentManager(project_path=Path(folder) if folder else None)
        for agent in manager.list_agents():
            description = str(getattr(agent, "description", "") or "")
            profile = getattr(agent, "profile", None)
            bundles.append(
                {
                    "name": str(getattr(agent, "name", "") or ""),
                    "description": description,
                    "profile": profile,
                    "skills": list(getattr(agent, "default_skills", []) or []),
                }
            )
    except Exception:
        bundles = []

    bundles.sort(key=lambda bundle: bundle["name"])
    return {"bundles": bundles, "count": len(bundles)}
