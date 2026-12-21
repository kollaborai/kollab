"""Agent identity pool routes for the web UI."""

import asyncio
import hashlib
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response  # type: ignore[import-not-found]

from kollabor_agent.agent_types import AgentTypeStore
from kollabor_config.file_lock import locked_file

from ..agent_presence import running_bundle, session_rows
from ..folders import agents_in_folder, hub_folder
from ..gem_appearance import _KEY as _LOOK_KEY
from ..gem_appearance import _SLUG as _SEASON
from ..gem_appearance import (
    AppearanceConflict,
    AppearanceInvalid,
    AppearanceTooLarge,
    AppearanceUnreadable,
    appearance_revision,
    load_appearance,
    record_births,
    save_appearance,
    validate_appearance_bounds,
)
from ..gem_appearance import normalize as normalize_appearance
from ..hub_bridge import HubBridge
from ..workspace_folder import folder_or_400
from .rosters import avatar_descriptor, persona_dict

# plugins.hub.models.COORDINATOR_IDENTITY; kept here so the route imports no plugin.
COORDINATOR_IDENTITY = "koordinator"

router = APIRouter(prefix="/agents", tags=["agents"])

_MASCOT_ID = re.compile(r"^[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)+$")


class MascotReferenceInvalid(AppearanceInvalid):
    """A deliberate new mascot or attachment is unavailable or incompatible."""
skills_router = APIRouter(tags=["agents"])
_bridge = HubBridge()
logger = logging.getLogger(__name__)


def _agent_name(name: str) -> str:
    """Reject agent names that could escape a tier directory."""
    if (
        not name
        or name in {".", ".."}
        or ".." in name
        or any(char in name for char in ("/", "\\", "\0"))
    ):
        raise HTTPException(status_code=400, detail="Invalid agent name")
    return name


def _within(path: Path, root: Path, label: str) -> Path:
    """Resolve a path and ensure it remains under its designated tier root."""
    base = os.path.join(os.path.realpath(root), "")
    candidate = os.path.realpath(path)
    if not candidate.startswith(base):
        raise HTTPException(status_code=400, detail=f"Invalid {label} path")
    return Path(candidate)


def _workspace_path(workspace: Optional[str]) -> Path:
    return Path(folder_or_400(workspace))


def _agent_manager(workspace: Optional[str]):
    from kollabor_agent.agent_manager import AgentManager

    return AgentManager(project_path=_workspace_path(workspace))


def _resolved_agent(name: str, workspace: Optional[str]):
    name = _agent_name(name)
    manager = _agent_manager(workspace)
    result = manager.find_agent_dir(name)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Unknown agent: {name}")
    agent_dir, tier = result
    tier_root = dict(manager.agent_tiers()).get(tier)
    if tier_root is None:
        raise HTTPException(status_code=404, detail=f"Unknown agent: {name}")
    agent_dir = _within(agent_dir, tier_root, "agent")
    return name, agent_dir, tier, tier_root, manager


def _read_agent_metadata(path: Path) -> dict[str, Any]:
    import json

    try:
        metadata = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail="Could not read agent metadata") from exc
    if not isinstance(metadata, dict):
        raise HTTPException(status_code=500, detail="Agent metadata must be a JSON object")
    return metadata


def _type_snapshot(slug: Optional[str]) -> Optional[dict[str, Any]]:
    if slug is None:
        return None
    store = AgentTypeStore()
    if not store.valid_identifier(slug):
        raise HTTPException(status_code=500, detail="Agent type slug is invalid")
    try:
        lock_path = store.lock_path(slug)
        if lock_path is None:
            # A bundled role type has no user snapshot to lock against (#2972).
            return store.get(slug)
        with locked_file(lock_path, "a+", private=True):
            return store.get(slug)
    except FileNotFoundError:
        return None


def _type_fields(metadata: dict[str, Any], type_data: Optional[dict[str, Any]]) -> dict[str, Any]:
    assigned = metadata.get("type")
    selected = metadata.get("sections")
    effective = []
    if type_data is not None:
        enabled = selected if selected is not None else type_data.get("enabled_sections", [])
        selected_ids = set(enabled)
        effective = [item for item in type_data.get("section_order", []) if item in selected_ids]
    fields: dict[str, Any] = {
        "type": assigned,
        "sections": selected,
        "effective_sections": effective,
    }
    if assigned is not None and type_data is None:
        fields["type_missing"] = True
    return fields


def _atomic_agent_write(
    path: Path,
    root: Path,
    data: bytes | Callable[[], bytes],
    *,
    lock_dir: Optional[Path] = None,
) -> None:
    """Lock an agent directory and atomically replace one file within its tier."""
    path = _within(path, root, "agent")
    path.parent.mkdir(parents=True, exist_ok=True)
    path = _within(path.parent, root, "agent") / path.name
    lock_path = (lock_dir or path.parent) / ".agent-definition.lock"
    lock_path = _within(lock_path, root, "agent lock")
    temporary: Optional[Path] = None
    try:
        with locked_file(lock_path, "a+", private=True):
            path = _within(path, root, "agent")
            contents = data() if callable(data) else data
            with tempfile.NamedTemporaryFile(
                dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
            ) as temp:
                temporary = Path(temp.name)
                temp.write(contents)
                temp.flush()
                os.fsync(temp.fileno())
            temporary = _within(temporary, root, "agent temporary")
            os.replace(temporary, path)
            temporary = None
    except HTTPException:
        raise
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=500, detail="Could not save agent definition") from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _copy_agent_definition(source: Path, source_root: Path, target: Path, target_root: Path) -> None:
    """Copy an effective agent into a writable tier without following paths outside its root."""
    source_root = source_root.resolve()
    source = _within(source, source_root, "agent")
    target = _within(target, target_root, "agent")
    target.mkdir(parents=True, exist_ok=True)
    target = _within(target, target_root, "agent")
    for current, directories, files in os.walk(source, followlinks=False):
        directories[:] = [dirname for dirname in directories if dirname != "__pycache__"]
        source_dir = _within(Path(current), source_root, "agent")
        relative_dir = source_dir.relative_to(source.resolve())
        target_dir = _within(target / relative_dir, target_root, "agent")
        target_dir.mkdir(parents=True, exist_ok=True)
        for index, dirname in enumerate(directories[:]):
            child = source_dir / dirname
            if child.is_symlink():
                directories.remove(dirname)
                continue
            child = _within(child, source_root, "agent directory")
            directories[index] = child.name
        for filename in files:
            if filename in {".agent-definition.lock", "__init__.py"}:
                continue
            source_file = _within(source_dir / filename, source_root, "agent file")
            destination = _within(target_dir / filename, target_root, "agent file")
            if destination.exists():
                continue
            try:
                contents = source_file.read_bytes()
            except OSError as exc:
                raise HTTPException(status_code=500, detail="Could not copy agent definition") from exc
            _atomic_agent_write(destination, target_root, contents, lock_dir=target)


def _write_scope(scope: Any, workspace: Optional[str]) -> tuple[Path, Path, str]:
    """Return the validated tier root, folder used to resolve source, and layer."""
    if not isinstance(scope, str) or scope not in {"global", "project"}:
        raise HTTPException(status_code=400, detail="scope must be 'global' or 'project'")
    if workspace is not None and not isinstance(workspace, str):
        raise HTTPException(status_code=400, detail="workspace must be a folder path")
    from kollabor_config.config_utils import get_global_agents_dir, get_local_agents_path

    source_workspace = _workspace_path(workspace) if workspace else Path(os.getcwd())
    if scope == "global":
        root = get_global_agents_dir()
        layer = "global"
    else:
        if not workspace:
            raise HTTPException(status_code=400, detail="workspace is required for project scope")
        root = get_local_agents_path(source_workspace)
        layer = "project"
    return root, source_workspace, layer


async def _reload_definition_in_running_sessions(
    name: str, scope: str, workspace: Path
) -> tuple[bool, int]:
    """Reload definitions and recompose matching local chats' engine prompts."""
    from ..server import get_session_registry

    failed = False
    skipped = 0
    target_folder = await asyncio.to_thread(os.path.realpath, workspace)
    for session in get_session_registry().values():
        if not await asyncio.to_thread(lambda: getattr(session, "alive", False)):
            continue
        daemon = getattr(session, "daemon", None)
        session_agent = getattr(session, "agent", None) or getattr(
            daemon, "agent_name", ""
        )
        if session_agent != name:
            continue
        session_folder = getattr(session, "workspace", None) or ""
        if scope == "project" and await asyncio.to_thread(
            os.path.realpath, session_folder
        ) != target_folder:
            continue
        try:
            if scope == "global":
                active = await session.state.get_active_agent()
                if getattr(active, "source", "") == "local":
                    continue
            if getattr(session, "device", ""):
                skipped += 1
                continue
            await session.state.reload_agent(name)
            from .sessions import _rebuild_agent_session_prompt

            result = await _rebuild_agent_session_prompt(
                session, getattr(session, "session_id", "?")
            )
            if result is not None and result.get("warning"):
                failed = True
        except Exception as exc:
            failed = True
            logger.warning(
                "Session %s agent definition reload failed: %s",
                getattr(session, "session_id", "?"),
                type(exc).__name__,
            )
    return failed, skipped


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
        from plugins.hub.rosters import load_library, roster_personas

        pool = list(roster_personas(folder))
        saved = load_library(folder).rosters.get("my-agents")
        names = {p.name for p in pool}
        return pool + [p for p in (saved.personas if saved else []) if p.name not in names]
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


def _live_row(agent: Dict[str, Any], sessions: list[dict[str, str]], fallback: str = "") -> Dict[str, Any]:
    """One running hub agent: a name can run in several folders at once, so only its ``agent_id`` tells two apart.

    ``current_tool`` is the tool it runs now ({name, type}; None between
    tools), so its sidebar gem acts the tool out with no chat open.
    """
    tool = agent.get("current_tool")
    bundle = running_bundle(agent, sessions) or fallback
    return {
        "name": str(agent["identity"]),
        "agent": bundle,
        "agent_type": bundle,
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
    folder = await asyncio.to_thread(folder_or_400, workspace)
    pool = await asyncio.to_thread(pool_identities, folder)
    live_agents = await asyncio.to_thread(_bridge.get_agents, use_cache=not refresh)
    live = [
        agent
        for agent in live_agents
        if isinstance(agent, dict) and agent.get("identity")
    ]
    sessions = await asyncio.to_thread(session_rows)
    in_folder = agents_in_folder(live, folder)
    live_by_identity = {str(agent["identity"]): agent for agent in in_folder}
    if scope == "computer":
        live_by_identity = {**{str(agent["identity"]): agent for agent in live}, **live_by_identity}

    # The first agent in a folder is its koordinator, as with a plain `kollab`
    # (the hub's flock winner): offer it first while this folder has none.
    ran_history = await asyncio.to_thread(ran_in, folder)
    last_ran = ran_history.get
    agents = [
        _pool_entry(
            COORDINATOR_IDENTITY,
            live_by_identity.get(COORDINATOR_IDENTITY),
            last_ran(COORDINATOR_IDENTITY),
            agent_type=running_bundle(live_by_identity.get(COORDINATOR_IDENTITY), sessions) or COORDINATOR_IDENTITY,
            agent=running_bundle(live_by_identity.get(COORDINATOR_IDENTITY), sessions) or COORDINATOR_IDENTITY,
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
    from plugins.hub.rosters import saved_agent_slug

    saved_aliases: dict[str, str] = {}
    for identity in pool:
        name = str(getattr(identity, "name", "") or "")
        if not name:
            continue
        persona_name = name
        if getattr(identity, "roster", "") == "my-agents" and name not in live_by_identity:
            aliases = [live_name for live_name in live_by_identity if saved_agent_slug(live_name) == name]
            if len(aliases) == 1:
                name = aliases[0]
                saved_aliases[name] = persona_name
        bundle = running_bundle(live_by_identity.get(name), sessions) or str(getattr(identity, "agent", "") or "")
        # A saved agent's type is the one saved for it; a new one applies from its next start.
        saved_type = str(getattr(identity, "agent", "") or "") if getattr(identity, "roster", "") == "my-agents" else ""
        agents.append(
            _pool_entry(
                name,
                live_by_identity.get(name),
                last_ran(name),
                agent_type=saved_type or bundle,
                agent=bundle,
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
        crew = await asyncio.to_thread(crew_names, folder)
        await asyncio.to_thread(record_births, alive, crew=crew)

    # Live agents the pool does not name (numbered gems like lapis-2, a persona
    # of another roster) are listed too, so the sidebar shows every agent.
    # "pool": False keeps them out of the launch list; a numbered gem wears its
    # base's look, a persona of another roster its own.
    by_name = {agent["name"]: agent for agent in agents}
    other_persona_bundles: dict[str, str] = {}
    for name, current in sorted(live_by_identity.items()):
        if name in by_name:
            continue
        base = by_name.get(name.rsplit("-", 1)[0], {})
        known = await asyncio.to_thread(persona_in, name, folder)
        other_persona_bundles[name] = str(known.get("agent") or "")
        agents.append(
            {
                "name": name,
                "identity": name,
                "agent_type": running_bundle(current, sessions) or known.get("agent", ""),
                "agent": running_bundle(current, sessions) or known.get("agent", ""),
                "roster": known.get("roster", ""),
                "display_name": known.get("display_name") or base.get("display_name") or name,
                "avatar": known.get("avatar") or base.get("avatar") or {"kind": "gem"},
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
    persona_bundles = {str(getattr(persona, "name", "")): str(getattr(persona, "agent", "") or "") for persona in pool}
    persona_bundles.update({alias: persona_bundles.get(name, "") for alias, name in saved_aliases.items()})
    persona_bundles.update(other_persona_bundles)
    persona_bundles.setdefault(COORDINATOR_IDENTITY, COORDINATOR_IDENTITY)
    running = sorted(
        (_live_row(agent, sessions, persona_bundles.get(str(agent["identity"]), ""))
         for agent in (live if scope == "computer" else in_folder)),
        key=lambda row: (row["project"], row["name"], row["agent_id"]),
    )
    return {
        "agents": agents,
        "available": [agent["name"] for agent in agents if agent["available"]],
        "active": [agent["name"] for agent in agents if agent["active"]],
        "count": len(agents),
        "live": running,
        # The configured preference; the user-requested restart route accepts clicks either way.
        "restart_agents": await asyncio.to_thread(restart_agents_enabled),
    }


@router.put("/mine/{name}")
async def put_my_agent(name: str, body: Any = Body(...), workspace: str = Query("")) -> Dict[str, Any]:
    from ..saved_agents import AgentNameConflict, save_agent

    folder = await asyncio.to_thread(folder_or_400, workspace)
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Request body must be an object.")
    try:
        persona = await asyncio.to_thread(save_agent, name, body.get("display_name"), body.get("agent"), Path(folder))
    except AgentNameConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Could not save agent.") from exc
    return {**persona_dict(persona), "ref": f"my-agents/{name}"}


@router.get("/appearance")
async def get_gem_appearance() -> Dict[str, Any]:
    """Every gem's look: the season, the looks gems were born with, the user's picks.

    ``home`` is this engine's folder: a bare gem name is the agent there.
    """
    appearance, home, crew = await asyncio.gather(
        asyncio.to_thread(load_appearance),
        asyncio.to_thread(os.path.realpath, os.getcwd()),
        asyncio.to_thread(crew_names),
    )
    return {**appearance, "revision": appearance_revision(appearance), "home": home, "crew": sorted(crew)}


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
        old_parts = old.get("partsByCharacter", {})
        for character_id, slots in look.get("partsByCharacter", {}).items():
            old_slots = old_parts.get(character_id, {})
            character = items.get(character_id)
            # A new character key is a reference even when every slot in it is empty.
            if character_id not in old_parts and character_id != "kollab.gem" and (
                character is None or character.get("kind") != "character"
            ):
                raise MascotReferenceInvalid(f"partsByCharacter.{character_id}")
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
        mascot_avatar = isinstance(avatar, dict) and avatar.get("kind") == "mascot"
        if "partsByCharacter" in raw_look and not isinstance(raw_look["partsByCharacter"], dict):
            raise AppearanceInvalid(f"gems.{look_key}.partsByCharacter")
        # Normalization drops a look under an invalid key; mascot picks in it are refused instead of lost.
        if (mascot_avatar or "partsByCharacter" in raw_look) and not (
            isinstance(look_key, str) and _LOOK_KEY.fullmatch(look_key)
        ):
            raise AppearanceInvalid(f"gems.{look_key}")
        if mascot_avatar:
            normalized = clean_gems.get(look_key, {}).get("avatar")
            if normalized is None or normalized.get("kind") != "mascot":
                raise AppearanceInvalid(f"gems.{look_key}.avatar.id")
        if "partsByCharacter" not in raw_look:
            continue
        raw_parts = raw_look["partsByCharacter"]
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
    """Save editable appearance fields if the caller has the current revision (409 otherwise)."""
    revision = body.get("revision") if isinstance(body, dict) else None
    if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{64}", revision):
        raise HTTPException(status_code=400, detail={"code": "invalid_revision"})
    # Normalization drops what is malformed, so a malformed field would erase what is saved; refuse it instead.
    bad_field = None
    if "season" in body and not (isinstance(body["season"], str) and _SEASON.fullmatch(body["season"])):
        bad_field = "season"
    elif "gems" in body and not isinstance(body["gems"], dict):
        bad_field = "gems"
    elif "gems" in body:
        bad_field = next((f"gems.{key}" for key, look in body["gems"].items() if not isinstance(look, dict)), None)
    if bad_field:
        raise HTTPException(status_code=422, detail={"code": "invalid_appearance", "field": bad_field})
    try:
        validate_appearance_bounds(body)
    except AppearanceInvalid as exc:
        raise HTTPException(status_code=422, detail={"code": "appearance_too_large", "field": str(exc)}) from exc
    clean = normalize_appearance(body)
    try:
        _validate_mascot_reference_shape(body, clean)
    except AppearanceInvalid as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_mascot_reference", "field": str(exc)}) from exc
    from ..mascots import refresh_catalog

    catalog = await asyncio.to_thread(refresh_catalog)
    try:
        stored = await asyncio.to_thread(
            save_appearance,
            body,
            expected_revision=revision,
            validate=lambda submitted, current: _validate_new_mascot_references(submitted, current, catalog),
        )
    except AppearanceConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "appearance_conflict"}) from exc
    except MascotReferenceInvalid as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_mascot_reference", "field": str(exc)}) from exc
    except AppearanceTooLarge as exc:
        raise HTTPException(status_code=422, detail={"code": "appearance_too_large", "field": str(exc)}) from exc
    except AppearanceUnreadable as exc:
        raise HTTPException(status_code=409, detail={"code": "appearance_unreadable", "field": str(exc)}) from exc
    except AppearanceInvalid as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_appearance", "field": str(exc)}) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not save gem appearance: {exc}") from exc
    home, crew = await asyncio.gather(
        asyncio.to_thread(os.path.realpath, os.getcwd()),
        asyncio.to_thread(crew_names),
    )
    return {**stored, "revision": appearance_revision(stored), "home": home, "crew": sorted(crew)}


@router.get("/mascots")
async def list_mascots() -> Dict[str, Any]:
    """The installed mascot library (#2628): characters, parts and the files that failed validation."""
    from ..mascots import refresh_catalog

    catalog = await asyncio.to_thread(refresh_catalog)
    return {"catalogRevision": catalog.revision, "items": list(catalog.items), "errors": list(catalog.errors)}


@router.get("/mascots/{item_id}/{revision}/{role}")
async def get_mascot_asset(item_id: str, revision: str, role: str) -> Response:
    """One validated model or poster from the catalog snapshot it was listed in; 404 once that revision is gone."""
    from ..mascots import read_asset

    try:
        data, media_type = await asyncio.to_thread(read_asset, item_id, revision, role)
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
        path = _headshot_path(key)
        data = await asyncio.to_thread(path.read_bytes)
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
    def write_headshot() -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            try:
                temp.write(data)
                temp.close()
                os.replace(temp_path, path)
            finally:
                temp_path.unlink(missing_ok=True)

    await asyncio.to_thread(write_headshot)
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
        from kollabor_agent.agent_manager import AgentManager, default_display_name
    except ImportError:
        return {"bundles": [], "count": 0}

    folder = await asyncio.to_thread(folder_or_400, workspace) if workspace else None
    bundles: list = []
    try:
        listed_agents = await asyncio.to_thread(
            lambda: AgentManager(project_path=Path(folder) if folder else None).list_agents()
        )
        for agent in listed_agents:
            name = str(getattr(agent, "name", "") or "")
            description = str(getattr(agent, "description", "") or "")
            profile = getattr(agent, "profile", None)
            bundles.append(
                {
                    "name": name,
                    "description": description,
                    "display_name": str(getattr(agent, "display_name", "") or default_display_name(name)),
                    "division": str(getattr(agent, "division", "") or ""),
                    "profile": profile,
                    "skills": list(getattr(agent, "default_skills", []) or []),
                }
            )
    except Exception:
        bundles = []

    bundles.sort(key=lambda bundle: bundle["name"])
    return {"bundles": bundles, "count": len(bundles)}


@router.get("/bundles/{name}")
async def get_agent_definition(
    name: str,
    workspace: Optional[str] = Query(None, description="Workspace whose project-local agent takes precedence"),
) -> Dict[str, Any]:
    """Return the effective prompt and editable metadata for one bundle."""
    name, agent_dir, tier, tier_root, _manager = await asyncio.to_thread(
        _resolved_agent, name, workspace
    )
    metadata_path = await asyncio.to_thread(
        _within, agent_dir / "agent.json", tier_root, "agent metadata"
    )
    metadata = await asyncio.to_thread(_read_agent_metadata, metadata_path)
    description = metadata.get("description")
    tools = metadata.get("tools")
    skills = metadata.get("skills", [])
    assigned_type = metadata.get("type")
    if assigned_type is not None and not isinstance(assigned_type, str):
        raise HTTPException(status_code=500, detail="Agent type must be a string or null")
    type_data = await asyncio.to_thread(_type_snapshot, assigned_type)
    if description is not None and not isinstance(description, str):
        raise HTTPException(status_code=500, detail="Agent description must be a string")
    if tools is not None and (not isinstance(tools, list) or not all(isinstance(item, str) for item in tools)):
        raise HTTPException(status_code=500, detail="Agent tools must be a list of strings")
    if not isinstance(skills, list) or not all(isinstance(item, str) for item in skills):
        raise HTTPException(status_code=500, detail="Agent skills must be a list of strings")
    prompt_path = await asyncio.to_thread(
        _within, agent_dir / "system_prompt.md", tier_root, "agent prompt"
    )
    try:
        prompt = await asyncio.to_thread(prompt_path.read_text, encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise HTTPException(status_code=500, detail="Could not read agent prompt") from exc
    layer = {"local": "project", "global": "global", "bundled": "bundled"}[tier]
    return {
        "name": name,
        "system_prompt": prompt,
        "description": description,
        "tools": tools,
        "skills": skills,
        **_type_fields(metadata, type_data),
        "layer": layer,
    }


@router.put("/bundles/{name}/prompt")
async def put_agent_prompt(name: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Copy the effective prompt into the selected writable tier and replace it."""
    name = _agent_name(name)
    text = body.get("text")
    if not isinstance(text, str):
        raise HTTPException(status_code=400, detail="text must be a string")
    root, workspace, layer = await asyncio.to_thread(
        _write_scope, body.get("scope"), body.get("workspace")
    )
    source_name, source_dir, _source_tier, source_root, _manager = await asyncio.to_thread(
        _resolved_agent, name, str(workspace)
    )
    source_prompt = await asyncio.to_thread(
        _within, source_dir / "system_prompt.md", source_root, "agent prompt"
    )
    try:
        await asyncio.to_thread(source_prompt.read_text, encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise HTTPException(status_code=500, detail="Could not read agent prompt") from exc
    target_prompt = await asyncio.to_thread(
        _within, root / source_name / "system_prompt.md", root, "agent prompt"
    )

    def write_prompt() -> None:
        if not target_prompt.exists():
            _copy_agent_definition(source_dir, source_root, target_prompt.parent, root)
        _atomic_agent_write(
            target_prompt, root, text.encode("utf-8"), lock_dir=target_prompt.parent
        )

    await asyncio.to_thread(write_prompt)
    return {"name": source_name, "system_prompt": text, "layer": layer}


@router.put("/bundles/{name}/definition")
async def put_agent_definition(name: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Merge editable metadata into the selected tier, preserving unknown keys."""
    import json

    name = _agent_name(name)
    editable = ("description", "tools", "skills")
    changes = {key: body[key] for key in editable if key in body}
    if not any(key in body for key in (*editable, "type", "sections")):
        raise HTTPException(status_code=400, detail="At least one definition field is required")
    if "description" in changes and not isinstance(changes["description"], str):
        raise HTTPException(status_code=400, detail="description must be a string")
    for key in ("tools", "skills"):
        if key in changes and (
            not isinstance(changes[key], list)
            or not all(isinstance(item, str) for item in changes[key])
        ):
            raise HTTPException(status_code=400, detail=f"{key} must be a list of strings")
    if "type" in body and body["type"] is not None and (
        not isinstance(body["type"], str) or not AgentTypeStore.valid_identifier(body["type"])
    ):
        raise HTTPException(status_code=400, detail="type must be a valid slug or null")
    requested_sections = body.get("sections")
    if requested_sections is not None and (
        not isinstance(requested_sections, list)
        or not all(AgentTypeStore.valid_identifier(item) for item in requested_sections)
        or len(set(requested_sections)) != len(requested_sections)
    ):
        raise HTTPException(status_code=400, detail="sections must contain unique valid section IDs")

    root, workspace, layer = await asyncio.to_thread(
        _write_scope, body.get("scope"), body.get("workspace")
    )
    source_name, source_dir, _source_tier, source_root, _manager = await asyncio.to_thread(
        _resolved_agent, name, str(workspace)
    )
    target_dir = await asyncio.to_thread(_within, root / source_name, root, "agent")
    target_metadata = await asyncio.to_thread(
        _within, target_dir / "agent.json", root, "agent metadata"
    )
    merged: Dict[str, Any] = {}

    source_metadata = await asyncio.to_thread(
        _within, source_dir / "agent.json", source_root, "agent metadata"
    )
    target_exists = await asyncio.to_thread(target_metadata.exists)
    current_metadata = await asyncio.to_thread(
        _read_agent_metadata, target_metadata if target_exists else source_metadata
    )
    assigned_type = body.get("type", current_metadata.get("type"))
    if assigned_type is not None and not isinstance(assigned_type, str):
        raise HTTPException(status_code=500, detail="Agent type must be a string or null")
    type_data = None
    type_lock = None
    if assigned_type is not None:
        if not AgentTypeStore.valid_identifier(assigned_type):
            raise HTTPException(status_code=400, detail="type must be a valid slug or null")
        store = AgentTypeStore()
        try:
            type_lock = await asyncio.to_thread(store.lock_path, assigned_type)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=400, detail="Unknown agent type") from exc
    elif requested_sections is not None:
        raise HTTPException(status_code=400, detail="sections require an assigned type")

    sections_override = requested_sections

    def serialize_metadata() -> bytes:
        metadata_path = (
            _within(target_metadata, root, "agent metadata")
            if target_metadata.exists()
            else source_metadata
        )
        metadata = _read_agent_metadata(metadata_path)
        current_assignment = body.get("type", metadata.get("type"))
        if current_assignment != assigned_type:
            raise HTTPException(status_code=409, detail="Agent type changed concurrently; retry")
        if assigned_type is not None:
            # The outer type lock (when the type has a user snapshot) is held
            # before _atomic_agent_write takes the per-agent definition lock.
            type_data_holder = type_data
        else:
            type_data_holder = None
        if sections_override is not None:
            if type_data_holder is None:
                raise HTTPException(status_code=400, detail="sections require an assigned type")
            available = set(type_data_holder.get("section_order", []))
            if any(section_id not in available for section_id in sections_override):
                raise HTTPException(status_code=400, detail="sections reference an unknown type section")
        metadata.update(changes)
        if "type" in body:
            if body["type"] is None:
                metadata.pop("type", None)
            else:
                metadata["type"] = body["type"]
        # Omitted and null both clear the override; [] remains a stored value.
        if sections_override is None:
            metadata.pop("sections", None)
        else:
            metadata["sections"] = sections_override
        merged.update(metadata)
        try:
            return (json.dumps(metadata, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Invalid agent metadata") from exc

    def write_definition() -> Optional[dict[str, Any]]:
        nonlocal type_data
        if type_lock is not None:
            with locked_file(type_lock, "a+", private=True):
                type_data = store.get(assigned_type)
                if not (target_dir / "system_prompt.md").exists():
                    _copy_agent_definition(source_dir, source_root, target_dir, root)
                _atomic_agent_write(
                    target_metadata, root, serialize_metadata, lock_dir=target_dir
                )
                return type_data
        if assigned_type is not None:
            # A bundled role type has no user snapshot to lock against (#2972).
            assert isinstance(assigned_type, str)
            type_data = store.get(assigned_type)
        if not (target_dir / "system_prompt.md").exists():
            _copy_agent_definition(source_dir, source_root, target_dir, root)
        _atomic_agent_write(
            target_metadata, root, serialize_metadata, lock_dir=target_dir
        )
        return type_data

    try:
        type_data = await asyncio.to_thread(write_definition)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail="Unknown agent type") from exc
    metadata = merged
    response = {
        "name": source_name,
        **{key: metadata.get(key) for key in editable},
        **_type_fields(metadata, type_data),
        "layer": layer,
    }
    reload_failed, reload_skipped = await _reload_definition_in_running_sessions(
        source_name, body["scope"], workspace
    )
    response["reload_skipped"] = reload_skipped
    if reload_failed:
        response["reload_warning"] = (
            "Some running chats could not be updated; start a new chat or retry."
        )
    return response


@skills_router.get("/skills")
async def list_skills(
    workspace: Optional[str] = Query(None, description="Workspace whose project-local skills take precedence"),
) -> Dict[str, Any]:
    """List validated skills from the bundled, global and project libraries."""
    from kollabor_agent.agent_manager import Skill
    from kollabor_config.config_utils import (
        get_bundled_skills_dir,
        get_global_skills_dir,
        get_local_skills_dir,
    )

    project = await asyncio.to_thread(_workspace_path, workspace)
    def scan_skills() -> Dict[str, Dict[str, str]]:
        tiers = [
            ("bundled", get_bundled_skills_dir()),
            ("global", get_global_skills_dir()),
            ("project", get_local_skills_dir(project)),
        ]
        skills: Dict[str, Dict[str, str]] = {}
        for layer, root in tiers:
            if root is None or not root.is_dir():
                continue
            try:
                resolved_root = root.resolve()
                directories = sorted(root.iterdir(), key=lambda entry: entry.name)
            except OSError:
                continue
            for directory in directories:
                if directory.name.startswith(".") or not directory.is_dir():
                    continue
                try:
                    checked_directory = _within(directory, resolved_root, "skill")
                    skill_file = _within(
                        checked_directory / "SKILL.md", resolved_root, "skill file"
                    )
                    if not skill_file.is_file():
                        continue
                    skill = Skill.from_file(skill_file, source=layer)
                except (OSError, ValueError, HTTPException):
                    continue
                if skill is None:
                    continue
                skills[skill.name] = {
                    "name": skill.name,
                    "description": skill.description,
                    "layer": layer,
                }
        return skills

    skills = await asyncio.to_thread(scan_skills)
    result = sorted(skills.values(), key=lambda item: item["name"])
    return {"skills": result, "count": len(result)}


@skills_router.get("/tools")
async def list_tools() -> Dict[str, Any]:
    """List every built-in tool definition available to agent bundles."""
    from kollabor_agent.tool_registry import get_registry

    tools = [
        {"name": tool.name, "description": tool.description, "category": tool.category}
        for tool in get_registry().list()
    ]
    return {"tools": tools, "count": len(tools)}
