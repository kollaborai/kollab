"""Session lifecycle routes."""

import asyncio
import json
import logging
import os
import re
import socket
import threading
import time
from contextlib import aclosing
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException, Request  # type: ignore[import-not-found]
from fastapi.responses import JSONResponse  # type: ignore[import-not-found]
from pydantic import BaseModel, Field

from kollabor_agent.mcp_connection_lease import MCPConnectionOwnershipChanged
from kollabor_ai import LLMProfile
from kollabor_ai.session_naming import generate_session_name
from kollabor_config.atomic_write import write_text_atomic

from .. import agent_models, hidden_agents, sidebar_dock, sidebar_order
from ..daemon_pool import get_daemon_pool
from ..folders import hub_folder
from ..history_paging import (
    HistoryPageTooLarge,
    InvalidHistoryCursor,
    StaleHistoryCursor,
    build_history_page,
    resolve_history_metadata,
    resolve_history_output,
)
from ..hub_bridge import HubBridge, network_daemons
from ..mcp_remote_authorization import RemoteMCPCallbackMismatch
from ..media_store import attach_media_to_rows, count_image_tokens, slot_count
from ..network_aggregate import merge_view_and_memberships
from ..plugin_agent_runs import plugin_names_by_pid
from ..server import get_session_registry, open_named_session
from ..session import INLINE_PROFILE, EngineSession
from ..session_context import SESSION_READ_CONTEXT_SCOPE_KEY, SessionReadContext
from ..workspace_folder import folder_or_400
from .media import _conversations_dir
from .rosters import apply_persona
from .workspaces import remember_workspace

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/sessions", tags=["sessions"])


async def _restore_mcp_settings(
    session: EngineSession, previous_settings: Dict[str, Dict[str, bool | None]]
) -> tuple[List[str], bool]:
    """Restore session overrides without letting cancellation abort rollback.

    Returns failed restore names and whether the request was canceled while the
    rollback was running. Callers propagate that cancellation after cleanup.
    """

    async def restore() -> List[str]:
        failures: List[str] = []
        try:
            await session.state.restore_mcp_overrides(previous_settings)
        except asyncio.CancelledError:
            failures.append("session settings")
            logger.error("session %s: canceled while restoring MCP session settings", session.session_id)
        except Exception:
            failures.append("session settings")
            logger.error("session %s: failed to restore MCP session settings", session.session_id)

        return failures

    rollback_task = asyncio.create_task(restore(), name=f"mcp-rollback-{session.session_id}")
    cancellation_during_rollback = False
    while not rollback_task.done():
        try:
            await asyncio.shield(rollback_task)
        except asyncio.CancelledError:
            # Shield keeps the rollback task alive; defer propagation until all
            # best-effort state restoration has finished.
            cancellation_during_rollback = True

    if rollback_task.cancelled():
        logger.error(
            "session %s: MCP rollback task was canceled before completion",
            session.session_id,
        )
        return ["rollback"], cancellation_during_rollback
    try:
        return rollback_task.result(), cancellation_during_rollback
    except Exception as error:
        logger.exception(
            "session %s: MCP rollback task failed unexpectedly: %s",
            session.session_id,
            error,
        )
        return ["rollback"], cancellation_during_rollback


async def _wait_for_owned_mcp_cleanup(awaitable: Any) -> tuple[Any, bool]:
    """Finish one owned operation even if the HTTP request is cancelled."""
    task = asyncio.create_task(awaitable)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    if task.cancelled():
        raise RuntimeError("MCP attach cleanup was canceled")
    return task.result(), cancelled


async def _confirm_owned_mcp_attach(state: Any, operation: str) -> tuple[bool, bool]:
    """Confirm an attach or recover an acknowledgement lost after commit."""
    try:
        await state.finish_mcp_attach(operation)
        return True, False
    except Exception:
        try:
            status = await state.get_mcp_attach_status(operation)
        except Exception:
            return False, False
        confirmed = isinstance(status, dict) and status.get("status") == "confirmed"
        return confirmed, confirmed


async def _rollback_owned_mcp_attach(state: Any, operation: str) -> tuple[list[str], bool]:
    """Restore owned work, or recognize a commit that won a delayed race."""
    try:
        result = await state.rollback_mcp_attach(operation)
        conflicts = result.get("conflicts") if isinstance(result, dict) else None
        if not isinstance(conflicts, list) or any(not isinstance(name, str) for name in conflicts):
            return ["rollback"], False
        return conflicts, False
    except Exception:
        try:
            status = await state.get_mcp_attach_status(operation)
        except Exception:
            return ["rollback"], False
        if not isinstance(status, dict):
            return ["rollback"], False
        if status.get("status") == "confirmed":
            return [], True
        if status.get("status") == "rolled_back" and isinstance(status.get("conflicts"), list):
            return status["conflicts"], False
        return ["rollback"], False


async def _owned_mcp_servers_connected(state: Any, names: list[str]) -> bool:
    """A recovered commit receipt is historical; check current connectivity."""
    try:
        snapshot = await state.get_mcp_state()
        connected = {item.name for item in snapshot.servers if item.connected}
        return all(name in connected for name in names)
    except Exception:
        return False


# The engine is a singleton process with a module-level session registry; its
# active per-port store is configured by the server lifespan for route cleanup.
_handover_store: Any = None


def set_handover_store(store: Any) -> None:
    global _handover_store
    _handover_store = store



def _request_handover_store(request: Request) -> Any:
    try:
        return getattr(request.app.state, "handover_store", _handover_store)
    except (AttributeError, KeyError):
        # Direct route-unit invocations may construct a minimal Starlette
        # Request without an ASGI app in scope.
        return _handover_store

_session_reservation_lock = threading.Lock()
_pending_session_ids: set[str] = set()

# Pattern to detect <trender> tags (security: block user-controlled dynamic content)
# Matches: <trender>...</trender> and <trender type="..." ... />
TRENDER_PATTERN = re.compile(
    r"<trender\b[^>]*>.*?</trender>|<trender\b[^>]*/?>", re.DOTALL | re.IGNORECASE
)


def _reserve_session_id(
    registry: Dict[str, EngineSession], requested_id: Optional[str]
) -> str:
    """Reserve an ID before any daemon work can begin.

    A generated name ends in a random token, so two members of one team launch
    should never draw the same; if they do, redraw. A requested ID is the
    caller's to fix. An id with "@" names an agent on another computer: one
    that did not open there is never made a local session (#2311).
    """
    if requested_id and "@" in requested_id:
        raise HTTPException(status_code=400, detail=f"{requested_id} is not an agent@computer name")
    with _session_reservation_lock:
        for _ in range(1 if requested_id else 20):
            session_id = requested_id or generate_session_name()
            if session_id not in registry and session_id not in _pending_session_ids:
                _pending_session_ids.add(session_id)
                return session_id
    raise HTTPException(
        status_code=409,
        detail=f"Session '{session_id}' is already in use",
    )


def _release_session_id(session_id: str) -> None:
    with _session_reservation_lock:
        _pending_session_ids.discard(session_id)


async def _shutdown_failed_session(session: EngineSession, session_id: str) -> None:
    """Best-effort cleanup for a session that never registered."""
    try:
        await session.shutdown()
    except asyncio.CancelledError:
        logger.warning("Session %s cleanup was cancelled", session_id)
    except Exception:
        logger.exception("Session %s cleanup failed", session_id)


class Credentials(BaseModel):
    """Raw API credentials - used when caller manages its own LLM profiles."""

    provider: str = "anthropic"
    api_key: str
    model: str
    base_url: str = ""
    max_tokens: Optional[int] = None


class CreateSessionRequest(BaseModel):
    # None (or the placeholder "default") names no profile: the persona's or the
    # agent's applies, else the active profile, which New Session also starts on.
    profile: Optional[str] = None
    # The Launch sheet's explicit Default choice also overrides an agent Profile;
    # its explicit False makes ``profile`` a choice, even a Profile named "default".
    use_default_profile: Optional[bool] = None
    agent: Optional[str] = None
    identity: Optional[str] = None
    # Start the agent on the model and effort last picked for it (#2312). The reply's
    # ``pick_restore`` says what was asked and, when it did not apply, why.
    restore_pick: bool = False
    # A model and effort chosen for this start (New Session's form or its folder default). They go on the daemon's
    # launch like a saved pick, so no turn can reach it on the profile's own first (#2312). ``remember`` keeps them as
    # the agent's own pick, for a choice the user made by hand; a default is never kept.
    model: Optional[str] = None
    effort: Optional[str] = None
    remember: bool = False
    system_prompt: Optional[str] = None
    # Instructions for this agent from whoever launched it (a team seat: role,
    # reporting chain). The daemon adds them to its hub context
    # (KOLLAB_LAUNCH_BRIEF); a bundle's own prompt is untouched.
    launch_brief: Optional[str] = None
    workspace: Optional[str] = None
    # Internal launch override: keep a member in its team's project Hub while
    # the daemon works in a different workspace.
    hub_project_root: Optional[str] = None
    # Omission keeps the daemon's configured mode; callers can still pin one for this session.
    approval_mode: Optional[str] = None
    mcp_servers: List[str] = []
    metadata: dict = {}
    credentials: Optional[Credentials] = None
    user_token: Optional[str] = None
    session_id: Optional[str] = (
        None  # caller-supplied ID (proxy pre-generates to enable token injection)
    )
    resume_conversation_id: Optional[str] = None


class SetProfileRequest(BaseModel):
    name: str
    model: Optional[str] = None
    effort: Optional[str] = None
    # False: the client applied a default or a retry, not a choice, so the agent is not pinned to it (#2312).
    remember: bool = True


def _sanitize_system_prompt(prompt: Optional[str]) -> Optional[str]:
    """Sanitize user-provided system prompt to block command injection.

    Blocks <trender> tags which could execute arbitrary shell commands.
    Replaces them with a safe placeholder string.

    Args:
        prompt: User-provided system prompt string

    Returns:
        Sanitized prompt with trender tags replaced, or None if input is None
    """
    if not prompt:
        return prompt

    # Check for trender tags and replace with safe placeholder
    if TRENDER_PATTERN.search(prompt):
        logger.warning(
            "Blocked <trender> tags in user-provided system prompt (command injection prevention)"
        )
        return TRENDER_PATTERN.sub("[dynamic content removed for security]", prompt)

    return prompt


def _resolve_agent(
    name: str,
    workspace: Optional[str] = None,
    *,
    provider_id: Optional[str] = None,
) -> Optional[dict]:
    """Load agent definition by name: local, then global, then bundled (AgentManager's order).

    The local tier is ``workspace``'s own ``.kollab/agents``, the folder the
    daemon will run in (the engine's folder when none is given), never the
    engine's cwd when the chat is elsewhere.

    Returns a dict with resolved keys:
      system_prompt: str - fully rendered (trender includes resolved)
      profile: str|None  - agent's preferred profile (may be None)
      mcp_servers: list  - MCP servers declared in agent.json
      tools: list        - native tools declared in agent.json

    Returns None if the agent is not found.
    """
    try:
        from kollabor_agent.agent_manager import Agent, AgentManager
    except ImportError:
        logger.warning("kollabor_agent not available — cannot resolve agent")
        return None

    try:
        project = Path(workspace).expanduser().resolve() if workspace else None
        am = AgentManager(project_path=project)
        found = am.find_agent_dir(name)
        agent_obj = Agent.from_directory(found[0], source=found[1]) if found else None
        if not agent_obj:
            return None

        system_prompt = agent_obj.get_full_system_prompt(
            agent_manager=am, provider_id=provider_id
        )

        # Read mcp_servers from agent.json directly (not parsed by Agent.from_directory)
        mcp_servers: list = []
        hub = True
        config_file = (
            agent_obj.directory / "agent.json" if agent_obj.directory else None
        )
        if config_file and config_file.exists():
            try:
                import json as _json

                cfg = _json.loads(config_file.read_text())
                mcp_servers = list(cfg.get("mcp_servers", []) or [])
                hub = cfg.get("hub", True) is not False
            except Exception:
                pass

        return {
            "system_prompt": system_prompt,
            "profile": getattr(agent_obj, "profile", None),
            "mcp_servers": mcp_servers,
            "tools": list(getattr(agent_obj, "tools", []) or []),
            "hub": hub,
            "_agent_object": agent_obj,
            "_agent_manager": am,
        }
    except Exception as e:
        logger.warning(f"Failed to resolve agent '{name}': {e}")
        return None


@router.post("")
async def create_session(body: CreateSessionRequest, request: Request):
    registry = get_session_registry()
    is_webui_launch = request.headers.get("x-kollab-session-source") == "webui"
    handover_store = _request_handover_store(request) if is_webui_launch else None

    # Resolve user_token: body takes priority, header is fallback (proxy injects it)
    user_token = body.user_token or request.headers.get("x-mentiko-session-token")

    # The one folder rule (workspace_folder.py) runs before anything starts. Everything below reads the
    # checked folder, never the request's own text.
    workspace = (
        await asyncio.to_thread(folder_or_400, body.workspace)
        if body.workspace
        else None
    )
    hub_project_root = (
        await asyncio.to_thread(folder_or_400, body.hub_project_root)
        if body.hub_project_root
        else None
    )

    if body.resume_conversation_id:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", body.resume_conversation_id):
            raise HTTPException(status_code=400, detail="Invalid conversation id")
        from kollabor_config.config_utils import get_project_data_dir

        conversation_dir = get_project_data_dir(Path(workspace or os.getcwd())) / "conversations"
        conversation_id = body.resume_conversation_id
        if not (
            (conversation_dir / f"{conversation_id}.jsonl").is_file()
            or (conversation_dir / "snapshots" / f"{conversation_id}_snapshot.json").is_file()
        ):
            raise HTTPException(status_code=404, detail="Saved conversation not found")

    # A persona names its own bundle and profile; what the caller set wins.
    await asyncio.to_thread(apply_persona, body, workspace)

    # Resolve agent definition if requested
    agent_data = None
    if body.agent:
        agent_data = await asyncio.to_thread(_resolve_agent, body.agent, workspace)
        if agent_data is None:
            raise HTTPException(
                status_code=404, detail=f"Agent '{body.agent}' not found"
            )

    # Determine effective system prompt:
    # agent system_prompt wins over caller-supplied (already rendered, safe to use as-is)
    if agent_data:
        effective_system_prompt = agent_data["system_prompt"] or _sanitize_system_prompt(body.system_prompt)
    else:
        # Sanitize user-provided system prompt to block command injection
        effective_system_prompt = _sanitize_system_prompt(body.system_prompt)

    safe_system_prompt = effective_system_prompt

    # Determine effective profile:
    # caller's profile wins; agent profile used only when the caller names none.
    # "default" in a bundle's agent.json (coder has it) is no preference, only the
    # built-in auto-detect profile's own name.
    effective_profile = None if body.use_default_profile else body.profile
    agent_profile = agent_data.get("profile") if agent_data else None
    chose_profile = body.use_default_profile is False and bool(body.profile)
    if (
        not body.use_default_profile
        and not chose_profile
        and agent_profile not in (None, "", "default")
        and body.profile in (None, "default")
    ):
        effective_profile = agent_profile

    # An agent started from the sidebar runs on what it last ran on. Resolved before the daemon exists, so
    # its first turn is on that model; a pick that cannot be honored stops the start instead of running a default.
    saved_pick = None
    if body.restore_pick and body.identity:
        try:
            saved_pick = agent_models.recall(body.identity, workspace)
        except agent_models.StoreUnreadable as exc:
            raise HTTPException(
                status_code=409,
                detail=f"The saved model choice for {body.identity} could not be read, so it was not started on a "
                f"default: {exc}. Repair or remove that file, or pick a model in New Session.",
            ) from exc
        if saved_pick:
            effective_profile = saved_pick["profile"]

    # Merge MCP servers: deduplicate, agent's list appended to caller's
    effective_mcp_servers = list(body.mcp_servers)
    if agent_data:
        for s in agent_data.get("mcp_servers", []):
            if s not in effective_mcp_servers:
                effective_mcp_servers.append(s)

    # Proxy clients may supply the ID for an existing hub-spawned session.
    # Resume it through the same adoption path as session-scoped web requests;
    # never initialize a second daemon against the existing conversation log.
    if body.session_id:
        attached_session = await open_named_session(request, session_id=body.session_id)
        if attached_session is not None:
            if user_token:
                attached_session.user_token = user_token

            async with attached_session._mcp_lock:
                existing_mcp_servers = list(attached_session.mcp_server_names or [])
                new_mcp_servers = list(
                    dict.fromkeys(name for name in effective_mcp_servers if name not in existing_mcp_servers)
                )
                if new_mcp_servers:
                    state = attached_session.state
                    available_mcp_servers = []
                    try:
                        for name in new_mcp_servers:
                            try:
                                await state.test_mcp_server(name)
                            except ValueError:
                                # Unconfigured servers are ignored during session creation.
                                continue
                            available_mcp_servers.append(name)
                    except Exception as snapshot_error:
                        logger.exception(
                            "session %s: could not snapshot MCP settings before attaching %s",
                            attached_session.session_id,
                            new_mcp_servers,
                        )
                        raise HTTPException(
                            status_code=503,
                            detail=(
                                "Existing session resumed, but current MCP server settings "
                                "could not be read; retry the attach."
                            ),
                        ) from snapshot_error

                    if available_mcp_servers:
                        try:
                            supported = await state.mcp_attach_capabilities()
                        except (AttributeError, NotImplementedError):
                            supported = False
                        except Exception as error:
                            raise HTTPException(
                                status_code=503, detail="MCP attach capability is unavailable."
                            ) from error
                        if supported is not True:
                            raise HTTPException(
                                status_code=409, detail="Restart this agent before changing its MCP servers"
                            )
                        try:
                            operation = await state.reserve_mcp_attach(available_mcp_servers)
                            if not isinstance(operation, str) or re.fullmatch(r"[0-9a-f]{64}", operation) is None:
                                raise ValueError("Invalid MCP attach operation")
                        except Exception as error:
                            raise HTTPException(
                                status_code=503, detail="MCP attach could not be reserved; retry the attach."
                            ) from error

                        recovered = False
                        interrupted = False
                        try:
                            if await state.begin_reserved_mcp_attach(operation, available_mcp_servers) != operation:
                                raise ValueError("MCP attach begin was not confirmed")
                            for name in available_mcp_servers:
                                await state.attach_mcp_server(operation, name)
                            (confirmed, recovered), interrupted = await _wait_for_owned_mcp_cleanup(
                                _confirm_owned_mcp_attach(state, operation)
                            )
                            if not confirmed:
                                raise RuntimeError("MCP attach confirmation is unavailable")
                        except asyncio.CancelledError:
                            (_conflicts, committed), _ = await _wait_for_owned_mcp_cleanup(
                                _rollback_owned_mcp_attach(state, operation)
                            )
                            if committed:
                                attached_session.mcp_server_names = existing_mcp_servers + available_mcp_servers
                            raise
                        except Exception as error:
                            (conflicts, committed), cancelled = await _wait_for_owned_mcp_cleanup(
                                _rollback_owned_mcp_attach(state, operation)
                            )
                            if committed:
                                recovered = True
                                interrupted = cancelled
                            else:
                                if cancelled:
                                    raise asyncio.CancelledError from error
                                detail = (
                                    "Existing session resumed, but requested MCP server attachment failed; "
                                    "MCP rollback was incomplete. Check the agent before retrying."
                                    if conflicts else
                                    "Existing session resumed, but requested MCP server attachment failed; "
                                    "retry the attach."
                                )
                                raise HTTPException(status_code=503, detail=detail) from error

                        attached_session.mcp_server_names = existing_mcp_servers + available_mcp_servers
                        if interrupted:
                            raise asyncio.CancelledError
                        if recovered and not await _owned_mcp_servers_connected(state, available_mcp_servers):
                            raise HTTPException(
                                status_code=503,
                                detail=(
                                    "MCP attachment was confirmed, but its current connection could not be verified. "
                                    "Check the agent's MCP settings before retrying."
                                ),
                            )
            return await asyncio.to_thread(attached_session.to_dict)

    # Load profile from credentials or ProfileManager. Provider connections
    # take precedence over Profiles (loadouts) with the same name.
    profile: Optional[LLMProfile] = None
    selected_loadout: Any = None

    if body.credentials:

        creds = body.credentials

        # For custom provider, send the URL as-is (user provides full path)
        # For openai/anthropic, strip /chat/completions since SDK appends it
        base_url = creds.base_url or ""

        profile = LLMProfile(
            name=INLINE_PROFILE,
            provider=creds.provider,
            model=creds.model,
            api_key=creds.api_key,
            base_url=base_url,
            max_tokens=creds.max_tokens,
            streaming=True,
            supports_tools=True,
        )
    else:
        from kollabor_ai import ProfileManager

        # A named workspace starts on its own folder's profiles, the same
        # folder-scoped read GET /profiles uses; the engine's own folder only
        # when none was named (#972).
        pm = ProfileManager(local_folder=Path(workspace)) if workspace else ProfileManager()
        if not effective_profile:
            # No profile from the caller or the agent: the Profile marked
            # Default in Settings > Providers, else the active connection.
            selected_loadout = _default_job_loadout(pm)
            if selected_loadout is not None:
                effective_profile = selected_loadout.provider_profile
        effective_profile = effective_profile or pm.active_profile_name
        profile = pm.get_profile(effective_profile)
        if profile is None:
            from kollabor_ai.loadout_manager import LoadoutManager

            from .loadouts import _get_config

            selected_loadout = LoadoutManager(pm, config=_get_config()).get(effective_profile)
            if selected_loadout is not None:
                profile = pm.get_profile(selected_loadout.provider_profile)
        if not profile and saved_pick:
            raise HTTPException(
                status_code=409,
                detail=f"{body.identity} last ran on profile '{effective_profile}', which no longer exists, so it "
                "was not started on a default. Add that profile back, or pick a model for it in New Session.",
            )
        if not profile:
            raise HTTPException(
                status_code=404, detail=f"Profile '{effective_profile}' not found"
            )
        assert profile is not None  # narrowed by raise above
        if saved_pick and _retired_model(profile, saved_pick["model"]):
            raise HTTPException(
                status_code=409,
                detail=f"{body.identity} last ran on {saved_pick['model']}, which the model catalog has retired for "
                f"profile '{effective_profile}', so it was not started on a default. Pick another in New Session.",
            )

    # A pick chosen just now that the engine can name as unlaunchable is refused before any daemon exists, marked so
    # the client may start once more on the profile's own. A launch that merely fails is never marked: it may be
    # about anything, and a second create would hide it.
    if saved_pick is None and (body.model or body.effort) and not body.credentials:
        why = _unlaunchable_pick(profile, effective_profile, body.model or "", body.effort or "")
        if why:
            return _pick_refused(409, why)

    # Provider variants use the canonical engine provider id from the resolved
    # profile, never a display label or the profile's user-facing name.
    if body.agent and agent_data and agent_data.get("_agent_object"):
        from kollabor_ai.prompt_renderer import canonical_provider_id

        agent_data["system_prompt"] = await asyncio.to_thread(
            agent_data["_agent_object"].get_full_system_prompt,
            agent_manager=agent_data["_agent_manager"],
            provider_id=canonical_provider_id(getattr(profile, "provider", None)),
        )
        safe_system_prompt = agent_data["system_prompt"] or _sanitize_system_prompt(body.system_prompt)

    # Match the normal CLI's memorable session IDs. Reserve both caller-supplied
    # and generated IDs before constructing or spawning a daemon so concurrent
    # requests cannot replace an owned registry entry.
    session_id = _reserve_session_id(registry, body.session_id)
    try:
        try:
            session = await asyncio.to_thread(
                EngineSession,
                session_id=session_id,
                profile=profile,
                approval_mode=body.approval_mode or "",
                workspace=workspace,
                system_prompt=safe_system_prompt,
                mcp_server_names=effective_mcp_servers,
                user_token=user_token,
                agent=body.agent,
                identity=body.identity,
                launch_brief=body.launch_brief,
                # Bundles with "hub": false (product assistants) get a solo
                # daemon: attachable by this engine, invisible to the mesh.
                solo=bool(agent_data) and agent_data.get("hub") is False,
                webui_owned=handover_store is not None,
                hub_project_root=hub_project_root,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        # A harness (ACP) refuses --model/--effort: its daemon takes the pick from the environment, before it is ready.
        acp = getattr(profile, "provider", "") == "acp"
        launch = saved_pick
        if launch is None and (body.model or body.effort) and not body.credentials:
            launch = {
                "profile": getattr(profile, "name", None) or effective_profile or "",
                "model": body.model or "",
                "effort": body.effort or "",
            }
        if launch:
            session.launch_pick = {"model": launch["model"], "effort": launch["effort"]}
            session.launch_pick_profile = launch["profile"]

        if handover_store is not None:
            session.on_persistence_changed = handover_store.register_session


        # Spawning the daemon is the slow part of session creation (plugin
        # discovery plus the hub join). Every failure after construction must
        # stop the candidate daemon before the error leaves this route.
        async def persist_spawned(candidate: EngineSession) -> None:
            if handover_store is not None:
                await asyncio.to_thread(handover_store.register_session, candidate)

        try:
            if handover_store is None:
                if body.resume_conversation_id:
                    await session.initialize(
                        resume_conversation_id=body.resume_conversation_id
                    )
                else:
                    await session.initialize()
            else:
                if body.resume_conversation_id:
                    await session.initialize(
                        on_spawned=persist_spawned,
                        resume_conversation_id=body.resume_conversation_id,
                    )
                else:
                    await session.initialize(on_spawned=persist_spawned)
            # Refresh metadata once initialization has a conversation ID and
            # the daemon has had time to publish its session-log path. The first
            # callback above remains the crash-safe early registration.
            if handover_store is not None:
                await asyncio.to_thread(handover_store.register_session, session)
        except asyncio.CancelledError:
            await _shutdown_failed_session(session, session_id)
            if handover_store is not None and session.daemon is None:
                handover_store.remove_session(session_id)
            raise
        except ValueError as e:
            await _shutdown_failed_session(session, session_id)
            if handover_store is not None and session.daemon is None:
                handover_store.remove_session(session_id)
            raise HTTPException(status_code=409, detail=str(e)) from e
        except Exception as e:
            logger.exception("Session %s daemon failed to start", session_id)
            await _shutdown_failed_session(session, session_id)
            if handover_store is not None and session.daemon is None:
                handover_store.remove_session(session_id)
            raise HTTPException(
                status_code=503,
                detail=f"daemon failed to start: {e}",
            ) from e

        registry[session_id] = session

        if selected_loadout is not None:
            try:
                await apply_profile_loadout(session, selected_loadout)
            except Exception as exc:
                registry.pop(session_id, None)
                await _shutdown_failed_session(session, session_id)
                if handover_store is not None:
                    handover_store.remove_session(session_id)
                raise HTTPException(
                    status_code=502,
                    detail=f"Profile '{selected_loadout.name}' could not be applied: {exc}",
                ) from exc

        logger.info("Session %s created", session_id)
        remember_workspace(getattr(session, "workspace", None))
        restore = save_warning = None
        if launch:
            # a pick sent to be kept is one the user chose; a folder default or Learn launch is only requested
            which = "saved" if saved_pick else ("chosen" if body.remember else "requested")
            restore = await _check_restored(session, launch, acp, which=which)
            if saved_pick is None and body.remember and "error" not in restore:
                save_warning = await _remember_confirmed(session, launch["profile"])
        session_data = await asyncio.to_thread(session.to_dict)
        return {
            **session_data,
            **({"pick_restore": restore} if restore else {}),
            **({"pick_save_warning": save_warning} if save_warning else {}),
        }
    finally:
        _release_session_id(session_id)


def _unlaunchable_pick(profile: Any, name: Any, model: str, effort: str) -> str:
    """Why a chosen model/effort can never launch on the profile, or "". Only what the catalog states for sure."""
    if getattr(profile, "provider", "") == "acp":
        return ""  # a harness's models are its own
    if model and _retired_model(profile, model):
        return f"{model} is retired from the model catalog for profile '{name}'."
    if getattr(profile, "provider", "") == "custom":
        return ""  # a custom endpoint's effort support is not described by the shared model catalog
    from kollabor_ai.model_registry import effort_levels

    # No model named: the launch model is not known here (a loadout may change it), so an effort alone is not judged.
    levels = effort_levels(model) if model else None
    if effort and levels is not None and effort not in levels:
        taken = ", ".join(levels) or "none"
        return f"{model} takes no reasoning effort '{effort}' (it takes: {taken})."
    return ""


def _pick_refused(status: int, detail: str) -> JSONResponse:
    """A launch carrying a chosen pick failed and its daemon is already stopped: no session exists, so the client may
    start the agent once more on the profile's own. Any other failure carries no such mark and is never retried."""
    return JSONResponse(status_code=status, content={"detail": detail, "pick_refused": True})


def _remember_snapshot(session: Any, snapshot: Any, fallback_name: str) -> Optional[str]:
    """Keep what the daemon reports as the agent's pick, never the requested value. Returns why it was not saved."""
    confirmed = _live_model(snapshot)
    if confirmed is None:
        return "The agent did not confirm its model, so the pick was not kept for a restart."
    return remember_pick(
        session,
        getattr(snapshot, "name", None) or fallback_name,
        confirmed,
        getattr(snapshot, "effort", None) or "",
    )


async def _remember_confirmed(session: Any, profile: str) -> Optional[str]:
    """Read back what the daemon runs after a start on a chosen pick and keep it."""
    try:
        snapshot = await session.state.get_active_profile()
    except Exception as exc:
        return f"What {profile} runs could not be read back, so the pick was not kept for a restart: {exc}"
    return _remember_snapshot(session, snapshot, profile)


def remember_pick(session: Any, profile: str, model: str, effort: str) -> Optional[str]:
    """Keep what a user picked as its agent's last pick (#2312). The values are the daemon's answer to the
    switch, never the session's mirror. Returns why it was not saved, else None."""
    identity = getattr(getattr(session, "daemon", None), "identity", "") or getattr(session, "requested_identity", None)
    if not identity or not profile:
        return "This chat has no agent identity or profile, so its model pick cannot be kept for a restart."
    session.launch_pick = {"model": model, "effort": effort}  # a respawn of this agent starts on it
    session.launch_pick_profile = profile
    return agent_models.remember(identity, getattr(session, "workspace", None), profile, model, effort)


def _retired_model(profile: Any, model: str) -> bool:
    """True when the catalog lists ``model`` for the profile's provider only as retired. A model the catalog
    does not know (a custom endpoint's own) is not retired: it cannot be judged."""
    if not model:
        return False
    from kollabor_ai.model_registry import list_models_for_provider

    provider = getattr(profile, "provider", "")
    live = {name for name, _ in list_models_for_provider(provider)}
    return model not in live and model in {name for name, _ in list_models_for_provider(provider, True)}


async def _check_restored(
    session: Any, pick: Dict[str, str], harness: bool = False, which: str = "saved"
) -> Dict[str, str]:
    """A daemon started on the saved pick (a native one on its command line, a harness one from its environment,
    applied before it was ready for a turn): read back what it runs. ``error`` says where it does not match, so
    the client shows it.

    A blank saved effort is the model's own default: the picker's "no level" row, which clears a profile's
    configured effort. A native daemon that still reports one gets it cleared here. A harness keeps its own level
    (its blank row means "the harness's"), so a blank effort is not compared there."""
    try:
        snapshot = await session.state.get_active_profile()
    except Exception as exc:
        return {**pick, "error": f"What {pick['profile']} runs could not be read back: {exc}"}
    apply_profile_mirror(
        session,
        getattr(snapshot, "name", None) or pick["profile"],
        _live_model(snapshot, pick["model"] or None),
        getattr(snapshot, "effort", None),
        snapshot=snapshot,
    )
    if not harness and not pick["effort"] and getattr(snapshot, "effort", ""):
        logger.warning(
            "session %s: its launch did not clear the profile's configured effort; clearing it now",
            getattr(session, "session_id", "?"),
        )
        try:
            snapshot = await session.state.set_active_profile(pick["profile"], model=pick["model"] or None, effort="")
        except Exception as exc:
            return {**pick, "error": f"{pick['profile']} could not clear its configured effort: {exc}"}
        apply_profile_mirror(
            session,
            getattr(snapshot, "name", None) or pick["profile"],
            _live_model(snapshot, pick["model"] or None),
            getattr(snapshot, "effort", None),
            snapshot=snapshot,
        )
    model = _live_model(snapshot) or ""
    effort = getattr(snapshot, "effort", "") or ""
    wrong = [
        f"{name} {have}"
        for name, saved, have in (("model", pick["model"], model), ("effort", pick["effort"], effort))
        if (saved and saved != have) or (name == "effort" and not saved and have and not harness)
    ]
    if wrong:
        return {**pick, "error": f"{pick['profile']} kept " + " and ".join(wrong) + f" instead of the {which} pick."}
    return pick


def _replacing_agent(session: Any) -> bool:
    """An old agent's Restart Agent is starting its replacement, or waits for Try Again."""
    task = getattr(session, "_restart_task", None)
    in_flight = task is not None and not task.done()
    return in_flight or getattr(session, "_outdated_restart_pending", False) is True


async def _reap_dead_sessions(handover_store: Any = None) -> None:
    """Drop sessions whose daemon is gone.

    Nothing noticed daemons exiting, so the registry kept serving rows for
    processes that had been dead for hours. A client that reused one got
    HTTP 409 "Session daemon is not running" on its first turn. A session
    whose daemon is dead is not a session — stop reporting it as one.
    """
    registry = get_session_registry()
    dead_session_ids = []
    for sid, session in registry.items():
        if not await asyncio.to_thread(lambda: session.alive) and not _replacing_agent(session):
            dead_session_ids.append(sid)
    for session_id in dead_session_ids:
        session = registry.pop(session_id, None)
        if session is None:
            continue
        try:
            await session.shutdown()
            if handover_store is not None and session.webui_owned:
                handover_store.archive_session(session_id)
                handover_store.remove_session(session_id)
        except Exception as e:
            logger.warning("reaping dead session %s: %s", session_id, e)


# A knock summary (plugins/hub/knocks.py KnockService.summary) as the sidebar
# shows it: a few device names, the missed count, the latest outcome lines.
_KNOCK_ROWS = 5
_KNOCK_NAME_CHARS = 64
_KNOCK_LINE_CHARS = 300


def _knock_summary(value: Any) -> Optional[Dict[str, Any]]:
    """An agent's knock summary, trimmed to what the sidebar shows; None when absent."""
    if not isinstance(value, dict):
        return None
    ringing = [
        name[:_KNOCK_NAME_CHARS]
        for name in value.get("ringing") or []
        if isinstance(name, str) and name
    ][:_KNOCK_ROWS]
    missed = value.get("missed")
    notices = [
        {"at": row["at"], "text": row["text"][:_KNOCK_LINE_CHARS]}
        for row in value.get("notices") or []
        if isinstance(row, dict)
        and type(row.get("at")) is int
        and isinstance(row.get("text"), str)
        and row["text"]
    ][-_KNOCK_ROWS:]
    return {
        "ringing": ringing,
        "missed": missed if type(missed) is int and missed > 0 else 0,
        "notices": notices,
    }


async def _network_snapshot(
    registry: Dict[str, EngineSession],
    sessions: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Every network this computer is on, asked of the agents running here.

    Folders can be on different networks, so every live agent on this computer
    is asked over its hub socket, this engine's chats too (hub_bridge.network_daemons,
    this engine's folder first): after a restart no chat runs here yet, and the
    networks must still show and open. The first agent to answer for a network
    speaks for it. A solo chat is off the mesh, and an agent opened on another
    computer answers for that computer, so neither is asked.

    ``networks`` holds one answer per network: ``network`` (its name), ``device``
    (this computer's name on it), ``trust``, ``remote`` and ``folder`` (where the
    answering agent runs, the folder whose network it is). The flat ``device``
    and ``folder`` are the first answer's, ``remote`` every answer's rows. No
    answer means no network to show: no remote rows.
    """
    fallback = socket.gethostname().split(".")[0]
    here = await asyncio.to_thread(lambda: os.path.realpath(os.getcwd()))
    skip = {
        key
        for session in registry.values()
        if getattr(session, "solo", False) or getattr(session, "device", "")
        for key in (
            session.session_id,
            getattr(getattr(session, "daemon", None), "pid", 0),
        )
        if key
    }
    answers: List[Dict[str, Any]] = []
    try:
        async with aclosing(network_daemons(skip, sessions=sessions)) as found:
            async for row, status in found:
                # Named for people (relay_commands.network_label: "home-net  via
                # kollabor.ai"); the memberships on disk know it as "home-net".
                name = str(status.get("network") or "").split("  via ", 1)[0]
                device = status.get("device") or fallback
                key = name or device
                answer = next(
                    (
                        answer
                        for answer in answers
                        if (answer["network"] or answer["device"]) == key
                    ),
                    None,
                )
                knocks = _knock_summary(status.get("knocks"))
                if answer is not None:
                    # The first local agent may not own this network's relay.
                    # Still inspect every same-network response so its owner can
                    # provide the live knock summary.
                    if knocks is not None:
                        answer["knocks"] = knocks
                    continue  # another agent here answered for this network
                answer = {
                    "network": name,
                    "device": device,
                    "trust": status.get("trust") or "",
                    "remote": status.get("agents") or [],
                    "folder": row.get("workspace") or here,
                }
                if knocks is not None:
                    answer["knocks"] = knocks  # who is knocking on this device (#3037)
                answers.append(answer)
    except Exception as exc:
        logger.debug("Local daemon network read failed: %s", exc)
    if not answers:
        return {"device": fallback, "remote": []}
    return {
        "device": answers[0]["device"],
        "remote": [row for answer in answers for row in answer["remote"]],
        "folder": answers[0]["folder"],
        "networks": answers,
    }


def _mark_local_network_agents(
    network: Dict[str, Any], registry: Dict[str, EngineSession], pool: Any
) -> Dict[str, Any]:
    """Separate an unanswered network probe from the absence of local agents."""
    from plugins.hub.presence import live_agents_on_machine

    folders: set[str] = set()
    uncertain = False

    def add_folder(folder: Any) -> None:
        nonlocal uncertain
        if not folder:
            uncertain = True
            return
        resolved = hub_folder(folder)
        if resolved:
            folders.add(resolved)
        else:
            uncertain = True

    for session in registry.values():
        if (
            getattr(session, "alive", False)
            and not getattr(session, "device", "")
            and not getattr(session, "solo", False)
        ):
            add_folder(getattr(session, "workspace", None))

    try:
        for _hub, row in live_agents_on_machine():
            if not row.get("solo", False):
                add_folder(row.get("project"))
    except Exception:
        # Uncertainty cannot authorize starting another agent.
        uncertain = True
        logger.warning("could not inspect local agent presence", exc_info=True)

    # New launches have not yet reached the session registry. Count them as
    # possible carriers until their final solo/network state is known.
    all_handles = getattr(pool, "all", None)
    if callable(all_handles):
        for handle in all_handles():
            if getattr(handle, "session_id", None) in registry:
                continue
            if getattr(handle, "pid", 0) and getattr(handle, "alive", False):
                add_folder(getattr(handle, "project", None))
    starting_folders = getattr(pool, "starting_folders", None)
    if callable(starting_folders):
        for folder in starting_folders():
            add_folder(folder)

    def present(folder: Any) -> Optional[bool]:
        if not folder:
            return None
        target = hub_folder(folder)
        if not target:
            return None
        return True if target in folders else None if uncertain else False

    network["local_agent_running"] = present(network.get("folder"))
    for group in network.get("networks") or []:
        if isinstance(group, dict):
            group["local_agent_running"] = present(group.get("folder"))
    return network


# Every agent the network has shown, so the sidebar keeps them while they are
# offline or no agent here is on the network (packages/kollabor-webui/README.md).
NETWORK_CACHE = "engine-network.json"
NETWORK_CACHE_DAYS = 30


def _network_cache_path() -> Path:
    from kollabor_config.config_utils import get_config_directory

    return get_config_directory() / NETWORK_CACHE


def _network_view(live: Dict[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
    """The live networks plus every agent seen on them lately.

    ``live`` is ``_network_snapshot``'s answer. On a network an agent here
    answered for, its agents show as they are and the ones it no longer lists
    show with ``state: "offline"``. A network seen within NETWORK_CACHE_DAYS
    that no agent here answers for now shows its last roster with ``live:
    False``: nothing here can tell who is up. A separate local-process check
    decides whether opening one needs an agent in that network's ``folder``.
    Each row keeps
    ``last_seen`` (epoch seconds). ``networks`` lists them, live ones first;
    the flat ``remote`` holds every row once, ``live`` is whether any network
    is live and, with none, ``folder`` is the folder of the one seen last.
    """
    now = time.time() if now is None else now
    month = NETWORK_CACHE_DAYS * 86400
    path = _network_cache_path()
    try:
        cache = json.loads(path.read_text())
    except (OSError, ValueError):
        cache = {}
    saved = (
        cache.get("networks")
        if isinstance(cache, dict) and isinstance(cache.get("networks"), dict)
        else {}
    )

    def last_seen(row: Dict[str, Any]) -> float:
        return float(row.get("last_seen") or 0)

    def by_last_seen(rows: Any) -> List[Dict[str, Any]]:
        return sorted(rows, key=lambda row: -last_seen(row))

    networks: Dict[str, Dict[str, Any]] = {}
    for answer in live.get("networks") or []:
        key = answer["network"] or answer["device"]
        before = saved.get(key) if isinstance(saved.get(key), dict) else {}
        # This computer under another name there: what the old name saw no longer applies.
        same = before.get("device") == answer["device"] and isinstance(
            before.get("agents"), dict
        )
        seen = before["agents"] if same else {}
        current = {}
        for row in answer["remote"]:
            handle = (
                row.get("handle") or f"{row.get('name', '')}@{row.get('device', '')}"
            )
            was = last_seen(seen.get(handle) or {})
            # A minute's precision: the roster is written only when it changes.
            current[handle] = {
                **row,
                "handle": handle,
                "last_seen": was if now - was < 60 else now,
            }
        kept = {
            handle: {**row, "state": "offline"}
            for handle, row in seen.items()
            if handle not in current and now - last_seen(row) < month
        }
        networks[key] = {
            **{
                field: answer[field]
                for field in ("network", "device", "trust", "folder")
            },
            "agents": {
                **kept,
                # A running tool is live-only: the saved roster never keeps one, so
                # a tool change does not rewrite it and an offline row shows none.
                **{
                    handle: {k: v for k, v in row.items() if k != "current_tool"}
                    for handle, row in current.items()
                },
            },
            "remote": list(current.values()) + by_last_seen(kept.values()),
            "live": True,
        }
        if answer.get("knocks") is not None:
            networks[key]["knocks"] = answer["knocks"]  # live only: never saved
    for key, entry in saved.items():
        if (
            key in networks
            or not isinstance(entry, dict)
            or not isinstance(entry.get("agents"), dict)
        ):
            continue
        agents = {
            handle: row
            for handle, row in entry["agents"].items()
            if now - last_seen(row) < month
        }
        if agents and entry.get("folder"):
            networks[key] = {
                **entry,
                "agents": agents,
                "remote": by_last_seen(agents.values()),
                "live": False,
            }

    stored = {
        "networks": {
            key: {
                field: value
                for field, value in entry.items()
                if field not in ("remote", "live", "knocks")
            }
            for key, entry in networks.items()
        }
    }
    try:
        if stored != cache:
            path.parent.mkdir(parents=True, exist_ok=True)
            write_text_atomic(path, json.dumps(stored))
    except OSError as exc:
        logger.debug("Could not save the network roster: %s", exc)

    blocks = [
        {field: value for field, value in entry.items() if field != "agents"}
        for entry in networks.values()
    ]
    if not blocks:
        return {"device": live.get("device", ""), "remote": [], "live": False}
    remote: Dict[str, Dict[str, Any]] = {}
    for block in blocks:
        for row in block["remote"]:
            remote.setdefault(row["handle"], row)
    view = {
        "device": live.get("device") or blocks[0]["device"],
        "remote": list(remote.values()),
        "live": any(block["live"] for block in blocks),
        "networks": blocks,
    }
    if not view["live"]:
        last = max(
            blocks,
            key=lambda block: max(
                (last_seen(row) for row in block["remote"]), default=0
            ),
        )
        view["device"], view["folder"] = last["device"], last["folder"]
    return view


def _offline_agents(
    found: List[Dict[str, Any]], registry: Dict[str, EngineSession]
) -> List[Dict[str, Any]]:
    """Agents that ran in this engine's folder and are not running now.

    The sidebar lists them as offline; opening one starts it again (its vault
    brings back what it knew).
    """
    from ..folders import hub_folder
    from .agents import persona_in, ran_in

    here = os.path.realpath(os.getcwd())

    def in_here(folder: Any) -> bool:
        return bool(folder) and hub_folder(folder) == hub_folder(here)

    running = {
        str(row.get("identity") or "") for row in found if in_here(row.get("workspace"))
    }
    running.update(
        str(
            getattr(getattr(s, "daemon", None), "identity", "")
            or getattr(s, "identity", "")
            or ""
        )
        for s in registry.values()
        if in_here(getattr(s, "workspace", None) or here)
    )
    rows = []
    for name, last_ran in sorted(ran_in(here).items(), key=lambda item: -item[1]):
        if name in running:
            continue
        # A persona of any roster keeps its name, picture and color offline.
        known = persona_in(name, here)
        look = {key: known[key] for key in ("display_name", "avatar", "color", "caste") if known.get(key)}
        conversation_id = (
            _handover_store.last_conversation(name, here)
            if _handover_store is not None
            else ""
        )
        rows.append({
            "identity": name,
            "workspace": here,
            "last_ran": last_ran,
            **({"conversation_id": conversation_id} if conversation_id else {}),
            **look,
        })
    return rows


@router.get("")
async def list_sessions():
    """List this engine's sessions plus every other live agent on this computer.

    The others open on first use (server.open_named_session). This engine's own
    daemons are in presence too, so they are matched by pid and listed once.
    """
    await _reap_dead_sessions(_handover_store)
    registry = get_session_registry()
    found = await asyncio.to_thread(HubBridge().discover_sessions, use_cache=False)
    # A terminal can switch conversations (/new, /resume): keep the name current.
    names = {row.get("session_id"): row.get("name") for row in found}
    for session in registry.values():
        refresh_workspace = getattr(session, "_schedule_remote_workspace_refresh", None)
        if callable(refresh_workspace):
            refresh_workspace()
        if getattr(session, "external", False) and names.get(session.session_id):
            session.display_name = names[session.session_id]
    sessions = await asyncio.gather(
        *(asyncio.to_thread(session.to_dict) for session in registry.values())
    )
    local_ids = {str(item.get("session_id")) for item in sessions}
    local_pids = {item.get("daemon_pid") for item in sessions} - {0, None}
    pool = get_daemon_pool()
    discovered = [
        item
        for item in found
        if item.get("session_id") not in local_ids
        and item.get("daemon_pid") not in local_pids
        and not pool.owns(item)
    ]
    rows = sessions + discovered
    hidden_agents.stamp_instances(rows, found)
    plugin_pids = await asyncio.to_thread(
        plugin_names_by_pid, Path.home() / ".kollab"
    )
    for row in rows:
        if row.get("daemon_pid") in plugin_pids:
            row["plugin"] = plugin_pids[row["daemon_pid"]]
    order_state, dock_revision = await asyncio.gather(
        asyncio.to_thread(sidebar_order.read_order_state), asyncio.to_thread(sidebar_dock.revision)
    )
    live_network = await _network_snapshot(registry, sessions=found)
    network = merge_view_and_memberships(
        await asyncio.to_thread(_network_view, live_network)
    )
    return {
        "sessions": rows,
        "discovered": discovered,
        "active_count": len(sessions) + len(discovered),
        "offline": await asyncio.to_thread(_offline_agents, found, registry),
        # The rows the user hid, for every client of this engine (hidden_agents.py).
        "hidden": hidden_agents.visible({row["instance"] for row in rows}),
        "order": order_state.order,
        "order_revision": order_state.revision,
        "order_warning": order_state.warning,
        "dock_revision": dock_revision,
        "network": await asyncio.to_thread(
            _mark_local_network_agents, network, registry, pool
        ),
    }


@router.get("/{session_id}")
async def get_session(session_id: str):
    await _reap_dead_sessions(_handover_store)
    registry = get_session_registry()
    session = registry.get(session_id)
    if session:
        return await asyncio.to_thread(session.to_dict)
    raise HTTPException(status_code=404, detail="Session not found")


@router.get("/{session_id}/state")
async def get_session_state(session_id: str):
    """Return live daemon state used by the web settings/inspector panels."""
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    async def read(method_name: str, fallback: Any = None) -> Any:
        try:
            snapshot = await getattr(session.state, method_name)()
            to_dict = getattr(snapshot, "to_dict", None)
            return to_dict() if callable(to_dict) else snapshot
        except Exception as exc:
            logger.debug("Session %s state %s failed: %s", session_id, method_name, exc)
            return fallback

    (
        profile,
        agent,
        system,
        hub,
        processing,
        session_stats,
        context_compaction,
    ) = await asyncio.gather(
        read("get_active_profile"),
        read("get_active_agent"),
        read("get_system_info"),
        read("get_hub_state"),
        read("get_processing_state"),
        read("get_session_stats"),
        read("get_context_compaction_snapshot"),
    )
    return {
        "session_id": session_id,
        "profile": profile,
        "agent": agent,
        "system": system,
        "hub": hub,
        "processing": processing,
        "session_stats": session_stats,
        "context_compaction": context_compaction,
    }


@router.get("/{session_id}/context")
async def get_session_context(session_id: str):
    """Return context usage and compaction status for one live session."""
    session = get_session_registry().get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not await asyncio.to_thread(lambda: session.alive):
        raise HTTPException(status_code=409, detail="Session daemon is not running")

    profile = getattr(session, "profile", None)
    if getattr(profile, "provider", "") == "acp":
        usage = getattr(session, "acp_usage", {}) or {}
        used = usage.get("used")
        window = usage.get("size")
        available = used is not None and window is not None
        return {
            "used": used,
            "window": window,
            "hard_cap": None,
            "threshold": None,
            "threshold_source": None,
            "enabled": None,
            "estimated": False,
            "status": "available" if available else "unavailable",
            "source": "acp",
        }

    try:
        state = getattr(session, "state", None) or getattr(
            getattr(session, "daemon", None), "state", None
        )
        snapshot = await state.get_context_compaction_snapshot()
        to_dict = getattr(snapshot, "to_dict", None)
        if callable(to_dict):
            snapshot = to_dict()
        if not isinstance(snapshot, dict):
            raise TypeError("context snapshot must be an object")
    except Exception as exc:
        logger.warning("Session %s context snapshot failed: %s", session_id, exc)
        raise HTTPException(
            status_code=502, detail="Context status unavailable"
        ) from exc

    return {
        "used": snapshot.get("current_prompt_tokens"),
        "window": snapshot.get("model_context_window_tokens"),
        "hard_cap": snapshot.get("hard_cap_tokens"),
        "threshold": snapshot.get("automatic_compaction_threshold_tokens"),
        "threshold_source": snapshot.get("threshold_source"),
        "enabled": (
            snapshot.get("automatic_compaction_enabled")
            if snapshot.get("available", True)
            else None
        ),
        "estimated": snapshot.get("current_prompt_tokens_estimated"),
        "status": (
            snapshot.get("compaction_status")
            if snapshot.get("available", True)
            else "unavailable"
        ),
        "source": "daemon",
    }


@router.put("/{session_id}/context/threshold")
async def set_session_context_threshold(session_id: str, body: Dict[str, Any]):
    """Set a live session or active-loadout context compaction threshold."""
    session = get_session_registry().get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not await asyncio.to_thread(lambda: session.alive):
        raise HTTPException(status_code=409, detail="Session daemon is not running")
    if getattr(getattr(session, "profile", None), "provider", "") == "acp":
        raise HTTPException(status_code=409, detail="ACP sessions manage compaction themselves")

    tokens = body.get("tokens")
    scope = body.get("scope")
    if scope not in {"session", "loadout"}:
        raise HTTPException(status_code=400, detail="scope must be session or loadout")
    if tokens is not None and (isinstance(tokens, bool) or not isinstance(tokens, int)):
        raise HTTPException(status_code=400, detail="tokens must be an integer or null")

    state = getattr(session, "state", None) or getattr(
        getattr(session, "daemon", None), "state", None
    )
    try:
        current = await state.get_context_compaction_snapshot()
        to_dict = getattr(current, "to_dict", None)
        if callable(to_dict):
            current = to_dict()
        if not isinstance(current, dict) or not current.get("available", True):
            raise HTTPException(status_code=409, detail="Context status unavailable")
        window = current.get("model_context_window_tokens")
        if not isinstance(window, int) or window <= 0:
            raise HTTPException(status_code=409, detail="Context window is unknown")
        if current.get("automatic_compaction_enabled") is False:
            raise HTTPException(status_code=409, detail="Automatic compaction is disabled")
        hard_limit = current.get("hard_cap_tokens")
        if not isinstance(hard_limit, int) or hard_limit <= 0:
            hard_limit = min(window, 272_000)
        floor = min(40_000, hard_limit)
        if tokens is not None and not floor <= tokens <= hard_limit:
            raise HTTPException(
                status_code=400,
                detail=f"tokens must be between {floor} and {hard_limit}",
            )
        await state.set_context_threshold(tokens, scope)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("Session %s threshold update failed: %s", session_id, exc)
        raise HTTPException(status_code=502, detail="Context threshold update failed") from exc
    return await get_session_context(session_id)


@router.post("/{session_id}/compact")
async def compact_session(session_id: str):
    """Run Compact Now through the session's daemon."""
    session = get_session_registry().get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not await asyncio.to_thread(lambda: session.alive):
        raise HTTPException(status_code=409, detail="Session daemon is not running")
    try:
        state = getattr(session, "state", None) or getattr(
            getattr(session, "daemon", None), "state", None
        )
        result = await state.compact_command("now")
    except Exception as exc:
        logger.warning("Session %s Compact Now failed: %s", session_id, exc)
        raise HTTPException(status_code=502, detail="Compact Now failed") from exc
    return {"result": result}


@router.get("/{session_id}/goal")
async def get_session_goal(session_id: str):
    """Return the daemon's persisted goal binding for its current conversation."""
    session = get_session_registry().get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        return await session.state.get_goal_state()
    except Exception:
        logger.exception("Session %s goal state unavailable", session_id)
        raise HTTPException(status_code=502, detail="Goal state unavailable")


@router.get("/{session_id}/commands")
async def list_session_commands(session_id: str):
    """Return the daemon-owned visible slash-command catalog."""
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    try:
        commands = await session.state.list_commands()
    except Exception as exc:
        logger.error("Session %s command catalog failed: %s", session_id, exc)
        raise HTTPException(status_code=502, detail=f"daemon unreachable: {exc}")
    return {"session_id": session_id, "commands": commands}


def _live_model(snapshot: Any, fallback: Optional[str] = None) -> Optional[str]:
    """The model a daemon snapshot reports for its session: a harness's own,
    "" when it names none, never the saved one; a native profile's, else
    ``fallback``. None: unreported."""
    model = getattr(snapshot, "model", None)
    if getattr(snapshot, "provider", "") == "acp":
        return model
    return model or fallback


def _default_job_loadout(pm: Any) -> Any:
    """The Default job's Profile record, or None when unset or unresolvable."""
    try:
        from kollabor_ai.jobs import resolve

        from .loadouts import _get_config

        return resolve(_get_config(), pm, "default")
    except Exception as exc:
        logger.warning("Could not read the Default job Profile: %s", exc)
        return None


async def apply_profile_loadout(session: Any, loadout: Any) -> None:
    """Apply a named Profile's model and effort to a started session.

    The session starts on the loadout's provider connection. This second step
    sets the model and effort once the daemon is available, then mirrors the
    daemon's resulting active Profile in the engine session list.
    """
    snapshot = await session.state.set_active_profile(
        loadout.provider_profile,
        model=loadout.model,
        effort=loadout.effort or None,
    )
    apply_profile_mirror(
        session,
        loadout.provider_profile,
        _live_model(snapshot, loadout.model),
        getattr(snapshot, "effort", None) or loadout.effort or None,
        snapshot=snapshot,
    )


def apply_profile_mirror(
    session: Any,
    name: str,
    model: Optional[str] = None,
    effort: Optional[str] = None,
    snapshot: Any = None,
) -> None:
    """Keep the engine list response in sync with the daemon's active profile.

    The profile manager here is only a redacted mirror; the daemon remains the
    authority for the active provider/model. Shared by ``POST /profile`` and the
    panel routes, so a model change made in a panel never leaves the toolbar or
    the session list stale. A profile only the daemon has (its folder's own,
    another computer's) mirrors the daemon's redacted ``snapshot`` (#553).
    Never raises.
    """
    try:
        from kollabor_ai import ProfileManager

        selected = ProfileManager().get_profile(name)
        # ACP capabilities come from the daemon handshake, not the local
        # redacted profile mirror. Keep its snapshot so serialization and
        # later capability events retain the authoritative value.
        if getattr(snapshot, "provider", None) == "acp":
            selected = snapshot
        elif selected is None and getattr(snapshot, "name", None):
            selected = snapshot
        session._model_override_env = getattr(snapshot, "model_override_env", "") or ""
        session._effort_override_env = getattr(snapshot, "effort_override_env", "") or ""
        if selected is not None:
            session.profile = selected
            session._profile_revision = getattr(session, "_profile_revision", 0) + 1
            if model is not None:  # "" is a harness that names no model
                selected.model = model
            if effort is not None:
                selected.effort = effort
    except Exception as exc:
        logger.debug(
            "Session %s profile mirror update failed: %s",
            getattr(session, "session_id", "?"),
            exc,
        )


@router.post("/{session_id}/profile")
async def set_session_profile(session_id: str, body: SetProfileRequest):
    """Switch the live daemon profile/model without restarting the session."""
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not await asyncio.to_thread(lambda: session.alive):
        raise HTTPException(status_code=409, detail="Session daemon is not running")

    try:
        if getattr(session, "device", ""):
            from kollabor.state.snapshots import ProfileSnapshot

            from .device_settings import request_device_settings

            remote = await request_device_settings(session, "session_profile", body.model_dump())
            snapshot = ProfileSnapshot.from_dict(remote)
        else:
            snapshot = await session.state.set_active_profile(
                body.name,
                model=body.model,
                effort=body.effort,
            )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.error("Session %s profile switch failed: %s", session_id, exc)
        raise HTTPException(status_code=502, detail=f"daemon unreachable: {exc}")

    # The daemon's snapshot is the truth: an override applied earlier stays on
    # its in-memory profile, so mirror what it reports, not just this request.
    apply_profile_mirror(
        session,
        # The request may name a loadout, not a profile; mirror the
        # resolved provider profile so the response's session dict
        # cannot clobber it with the pre-switch profile (#605).
        getattr(snapshot, "name", None) or body.name,
        _live_model(snapshot, body.model),
        getattr(snapshot, "effort", None),
        snapshot=snapshot,
    )

    save_warning = None
    if body.remember:
        save_warning = _remember_snapshot(session, snapshot, body.name)
    result = getattr(snapshot, "to_dict", None)
    return {
        **({"pick_save_warning": save_warning} if save_warning else {}),
        "ok": True,
        "session_id": session_id,
        "profile": result() if callable(result) else snapshot,
        **(await asyncio.to_thread(session.to_dict)),
    }


@router.patch("/{session_id}")
async def patch_session(session_id: str, request: Request):
    """Update mutable session fields: user_token, and hub (true puts the
    agent on the hub mesh, false takes it off, live; see HubPlugin.set_solo)."""
    from ..auth import validate_token as validate_engine_token

    auth_header = request.headers.get("authorization", "")
    token = auth_header.removeprefix("Bearer ").strip()
    if not token or not validate_engine_token(token):
        raise HTTPException(status_code=401, detail="Invalid engine token")

    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    body = await request.json()
    if "user_token" in body:
        session.user_token = body["user_token"]
        logger.info(f"Session {session_id}: user_token updated")
    if "hub" in body:
        enabled = body["hub"]
        if not isinstance(enabled, bool):
            raise HTTPException(status_code=400, detail="hub must be true or false")
        if not await asyncio.to_thread(lambda: session.alive):
            raise HTTPException(status_code=409, detail="Session daemon is not running")
        try:
            await session.state.set_hub_participation(enabled)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            # An agent started before the switch existed answers "method not
            # found"; say what failed rather than guess why.
            logger.error("Session %s hub switch failed: %s", session_id, exc)
            raise HTTPException(status_code=502, detail=f"hub switch failed: {exc}")
        session.solo = not enabled
        # Echoed so a client can tell this engine switched it; one that
        # predates the switch answers ok without the field.
        return {"ok": True, "session_id": session_id, "hub": enabled}
    return {"ok": True, "session_id": session_id}


@router.get("/{session_id}/token")
async def get_session_token(session_id: str, request: Request):
    """Refresh and return a current session JWT.

    Called by the MCP subprocess when its in-process token expires (401 from ops routes).
    Auth: engine bearer token (read from ~/.kollab/engine.token by subprocess).

    Flow:
      1. Validates engine bearer token
      2. Verifies stored JWT signature with BETTER_AUTH_SECRET (skips expiry check)
      3. Calls web refresh-token endpoint using INTERNAL_SERVICE_SECRET as internal auth,
         passing the original token as X-Session-Token so web verifies identity server-side
      4. Stores fresh token on session (so next subprocess spawn also gets it)
      5. Returns fresh token to subprocess for in-memory update + retry
    """
    import os

    import httpx  # type: ignore[import-not-found]

    from ..auth import validate_token as validate_engine_token

    auth_header = request.headers.get("authorization", "")
    token = auth_header.removeprefix("Bearer ").strip()
    if not token or not validate_engine_token(token):
        raise HTTPException(status_code=401, detail="Invalid engine token")

    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    web_url = os.environ.get("MENTIKO_WEB_URL", "http://127.0.0.1:3000")

    # Verify JWT signature and extract claims — do NOT trust unsigned/base64 payloads.
    # verify_exp=False because the stored token may be expired (that's exactly why we refresh).
    import jwt as _jwt

    better_auth_secret = os.environ.get("BETTER_AUTH_SECRET", "")
    if not better_auth_secret:
        raise HTTPException(status_code=503, detail="BETTER_AUTH_SECRET not set")

    sub, ns, org = "service", "default", "default"
    if session.user_token:
        try:
            claims = _jwt.decode(
                session.user_token,
                better_auth_secret.encode("utf-8"),
                algorithms=["HS256"],
                options={"verify_exp": False},
                audience="mentiko-mcp-ops",
                issuer="mentiko-web",
            )
            sub = claims.get("sub", sub)
            ns = claims.get("ns", ns)
            org = claims.get("org", org)
        except Exception as e:
            logger.error(
                f"Session {session_id}: JWT decode failed (possible forged token): {e}"
            )
            raise HTTPException(
                status_code=403, detail="Token signature verification failed"
            )

    internal_service_secret = os.environ.get("INTERNAL_SERVICE_SECRET", "")
    if not internal_service_secret:
        raise HTTPException(
            status_code=503, detail="INTERNAL_SERVICE_SECRET not set in engine env"
        )

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{web_url}/api/kollabor/engine/sessions/{session_id}/refresh-token",
                headers={
                    "Authorization": f"Bearer {internal_service_secret}",
                    "X-Session-Token": session.user_token or "",
                },
            )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=(
                    f"Web refresh-token failed: "
                    f"{resp.status_code} {resp.text[:200]}"
                ),
            )
        data = resp.json()
        fresh_token = data.get("session_token")
        if not fresh_token:
            raise HTTPException(status_code=502, detail="Web returned no session_token")
    except httpx.RequestError as e:
        raise HTTPException(status_code=502, detail=f"Could not reach web: {e}")

    # Store on session so next MCP subprocess spawn also gets the fresh token
    session.user_token = fresh_token
    logger.info(f"Session {session_id}: token refreshed via engine endpoint")
    return {"session_token": fresh_token}


@router.delete("/{session_id}")
async def delete_session(session_id: str, request: Request):
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    from .code import close_terminal_links_for_session

    await close_terminal_links_for_session(request, session_id)
    registry.pop(session_id, None)
    # A Delete whose owner-record removal failed already stopped the daemon:
    # retry only the durable part, never stop a stopped agent again.
    if not getattr(session, "deletion_pending", False):
        try:
            await session.shutdown()
        except Exception as exc:
            # Keep the live session and manifest discoverable when the PID could not
            # be stopped; the user can retry Delete or send /quit in the agent.
            registry[session_id] = session

            logger.exception("failed to stop deleted session %s", session_id)
            raise HTTPException(
                status_code=503,
                detail=(
                    f"Could not confirm that agent {session_id} stopped. "
                    "Retry Delete or send /quit to the agent."
                ),
            ) from exc
    if _handover_store is not None and session.webui_owned:
        # Delete is an explicit stop: remove the durable owner record only after
        # the pool successfully stopped the daemon.
        try:
            _handover_store.remove_session(session_id)
        except Exception as exc:
            # The agent is stopped but still owns a durable record: keep the
            # row listed so a restart cannot resurrect a zombie, and let the
            # user clear it by retrying Delete.
            session.deletion_pending = True
            session.deletion_warning = (
                "Stopped, but its saved owner record could not be removed. "
                "It stays listed so it is not lost; retry Delete to clear it."
            )
            registry[session_id] = session
            logger.exception(
                "could not remove owner record for stopped session %s", session_id
            )
            raise HTTPException(
                status_code=503,
                detail=(
                    f"Agent {session_id} stopped, but its owner record could not "
                    "be removed. It stays in the list; retry Delete to clear it."
                ),
            ) from exc
    return {"ok": True, "session_id": session_id}


@router.get("/{session_id}/history")
async def get_history(
    session_id: str,
    limit: Optional[int] = None,
    before: Optional[str] = None,
    after: Optional[str] = None,
    tool_output: Literal["full", "preview"] = "full",
):
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Never waits on the daemon: the warm mirror, or a disk seed, answers at
    # once; the reconciling refresh runs in the background and its result
    # arrives as a history_updated event. source says where the history came
    # from and stale whether it is still the disk seed (every answer before
    # the daemon's replaces it, not only the first).
    snapshot = await session.get_history_nonblocking()
    history = snapshot.get("history", [])
    base_payload = {key: value for key, value in snapshot.items() if key != "history"}
    try:
        page = build_history_page(
            session_id,
            history,
            limit=limit,
            before=before,
            after=after,
            base_payload=base_payload,
            tool_output_preview=tool_output == "preview",
        )
    except StaleHistoryCursor as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except InvalidHistoryCursor as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except HistoryPageTooLarge as error:
        raise HTTPException(status_code=413, detail=str(error)) from error

    # Durable copies of the images this session sent (#1088): bind the
    # stored refs onto the page's user rows. Older pages skip the images
    # bound to rows before start_index so each page binds its own sends.
    page_rows = page.get("history")
    if isinstance(page_rows, list) and page_rows:
        start = page.get("start_index")
        history_image_count = sum(
            count_image_tokens(row.get("content"))
            for row in history
            if isinstance(row, dict) and row.get("role") == "user"
        )
        # A compaction can drop old sender rows while the durable media index
        # still contains their refs. Align the surviving history with the
        # matching suffix; otherwise its first image would inherit a dropped
        # message's ref.
        # Count the raw slots, tombstones included: attach walks the raw
        # index, so skip and walk must read the same sequence (#1124 review).
        skip = max(0, slot_count(_conversations_dir(), session_id) - history_image_count)
        if isinstance(start, int) and not isinstance(start, bool) and start > 0:
            skip += sum(
                count_image_tokens(row.get("content"))
                for row in history[:start]
                if isinstance(row, dict) and row.get("role") == "user"
            )
        attach_media_to_rows(_conversations_dir(), session_id, page_rows, skip=skip)

    # Preserve the existing turn-error offset semantics, now relative to the
    # bounded page. An error outside an older page is not duplicated there.
    turn_error = page.get("last_turn_error")
    if isinstance(turn_error, dict):
        error_position = turn_error.get("history_length")
        if isinstance(error_position, int) and not isinstance(error_position, bool):
            if not page["start_index"] <= error_position <= page["end_index"]:
                page["last_turn_error"] = None
            else:
                page["last_turn_error"] = {
                    **turn_error,
                    "history_length": error_position - page["start_index"],
                }
    return page


@router.get("/{session_id}/history/output")
async def get_history_output(session_id: str, ref: str):
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    snapshot = await session.get_history_nonblocking()
    try:
        content = resolve_history_output(session_id, snapshot.get("history", []), ref)
    except StaleHistoryCursor as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except InvalidHistoryCursor as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"session_id": session_id, "content": content}


@router.get("/{session_id}/history/metadata")
async def get_history_metadata(session_id: str, ref: str):
    """Serve a slimmed history entry's full metadata (issue #522)."""
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    snapshot = await session.get_history_nonblocking()
    try:
        metadata = resolve_history_metadata(
            session_id, snapshot.get("history", []), ref
        )
    except StaleHistoryCursor as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except InvalidHistoryCursor as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"session_id": session_id, "metadata": metadata}


@router.delete("/{session_id}/history")
async def clear_history(session_id: str):
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # state.restart_session clears the conversation and rebuilds the system
    # prompt, which is what "clear history but keep the prompt" means here.
    try:
        await session.state.restart_session()
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.refresh_history()
    session.last_turn_error = None
    return {"ok": True, "session_id": session_id}


@router.post("/{session_id}/restart-agent")
async def restart_agent(session_id: str):
    """Restart this chat's detached agent on the installed code, keeping its conversation (#968).

    Answers at once: the agent lets the turn in progress end, saves its state and
    replaces its process image. The chat's socket path stays the same, so the
    engine reattaches on its own and the open page needs no reload.
    """
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        pending_replacement = getattr(session, "_outdated_restart_pending", False)
        if pending_replacement:
            outcome = await session.restart_outdated_agent()
        else:
            outcome = await session.state.restart_agent()
    except ValueError as exc:
        if pending_replacement or str(exc) != "this agent is too old to restart itself: quit it and start it again":
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        try:
            outcome = await session.restart_outdated_agent()
        except ValueError as restart_error:
            raise HTTPException(status_code=409, detail=str(restart_error)) from restart_error
        except Exception as restart_error:
            logger.exception("session %s could not restart its older agent", session_id)
            raise HTTPException(
                status_code=503,
                detail="The agent could not be restarted by this engine.",
            ) from restart_error
    return {"ok": True, "session_id": session_id, **outcome}


@router.get("/{session_id}/system-prompt")
async def get_system_prompt(session_id: str):
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # The daemon's rendered prompt is the live one; fall back to what the
    # session was created with if the daemon can't answer.
    try:
        snapshot = await session.state.get_system_prompt()
        prompt = snapshot.content
    except Exception as e:
        logger.debug(f"Session {session_id}: system prompt read failed: {e}")
        prompt = session.system_prompt

    return {"session_id": session_id, "system_prompt": prompt or ""}


@router.post("/{session_id}/system-prompt/rebuild")
async def rebuild_system_prompt(session_id: str):
    """Rebuild system prompt by rendering <trender> tags.

    A session started for an agent is composed again from the agent's current
    files, as create_session built it: the role prompt rendered, an agent
    type's current sections inserted raw (#2050). Other sessions re-render the
    prompt they were created with.

    Security note: Only renders prompts that were set at session creation time
    (which have already been sanitized). User-provided trender tags are blocked.
    """
    registry = get_session_registry()
    session = registry.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    rebuilt = await _rebuild_agent_session_prompt(session, session_id)
    if rebuilt is not None:
        return rebuilt

    # Get raw prompt - what the session was created with, falling back to
    # whatever the daemon currently has installed.
    raw_prompt = session.system_prompt or ""
    if not raw_prompt:
        try:
            raw_prompt = (await session.state.get_system_prompt()).content
        except Exception as e:
            logger.debug(f"Session {session_id}: system prompt read failed: {e}")

    if not raw_prompt:
        return {"session_id": session_id, "system_prompt": ""}

    # Render using prompt_renderer if available with comprehensive exception handling
    rendered = raw_prompt  # Fallback to original if rendering fails
    try:
        from kollabor_ai.prompt_renderer import render_system_prompt

        # Wrap render in try/except for all possible exceptions
        rendered = await asyncio.to_thread(render_system_prompt, raw_prompt, timeout=5)

    except ImportError:
        # Fallback: simple regex replacement for <trender> tags
        import re

        rendered = re.sub(
            r"<trender>.*?</trender>", "[command output]", raw_prompt, flags=re.DOTALL
        )
        rendered = re.sub(
            r'<trender\s+type="[^"]*"[^>]*/>', "[included content]", rendered
        )
        logger.info(
            f"Session {session_id}: prompt_renderer not available, used regex fallback"
        )

    except Exception as e:
        # Log error but don't crash - return original prompt
        logger.error(
            f"Session {session_id}: failed to render system prompt: {type(e).__name__}: {e}"
        )
        # Keep original prompt, don't update storage/history
        return {
            "session_id": session_id,
            "system_prompt": raw_prompt,
            "warning": f"Rendering failed: {type(e).__name__}",
        }

    return await _install_rebuilt_prompt(session, session_id, rendered)


async def _rebuild_agent_session_prompt(session, session_id: str) -> Optional[dict]:
    """Resolve and install an agent prompt through the engine's composition path."""
    if not getattr(session, "agent", None):
        return None

    from kollabor_ai.prompt_renderer import canonical_provider_id

    agent_data = await asyncio.to_thread(
        _resolve_agent,
        session.agent,
        session.workspace,
        provider_id=canonical_provider_id(getattr(session.profile, "provider", None)),
    )
    if agent_data and agent_data.get("system_prompt"):
        return await _install_rebuilt_prompt(
            session, session_id, agent_data["system_prompt"]
        )
    return None


async def _install_rebuilt_prompt(session, session_id: str, rendered: str) -> dict:
    # Install the rendered prompt on the daemon, which owns the conversation
    session.system_prompt = rendered
    try:
        await session.state.set_system_prompt(rendered, source="engine")
    except Exception as e:
        logger.error(f"Session {session_id}: failed to install system prompt: {e}")
        return {
            "session_id": session_id,
            "system_prompt": rendered,
            "warning": f"Rendered but not installed: {type(e).__name__}",
        }

    return {"session_id": session_id, "system_prompt": rendered}


# Session-specific MCP endpoints
# These are in the sessions router (not mcp router) to avoid double /mcp prefix.
# MCP lives in the session's daemon, so these read and write through state.*
# rather than owning an MCPIntegration of their own.


async def _mcp_snapshot(session):
    try:
        return await session.state.get_mcp_state()
    except Exception as e:
        logger.error(f"Session {session.session_id}: MCP state read failed: {e}")
        raise HTTPException(status_code=502, detail=f"daemon unreachable: {e}")


def _find_server(snapshot, server_name: str):
    for server in snapshot.servers:
        if server.name == server_name:
            return server
    return None


async def _mcp_server_details(session) -> dict[str, Any]:
    get_details = getattr(session.state, "get_mcp_server_details", None)
    if not callable(get_details):
        return {}
    try:
        result = await get_details()
        return result if isinstance(result, dict) else {}
    except Exception:
        # An attached older daemon may not have this optional RPC.
        logger.debug("MCP server details are unavailable")
        return {}


def _matching_mcp_details(server, details: dict[str, Any]) -> dict[str, Any]:
    detail = details.get(getattr(server, "name", ""))
    if (
        isinstance(detail, dict)
        and detail.get("connected") is server.connected
        and detail.get("tool_ids") == server.tools
    ):
        return detail
    # A local state snapshot carries its own consistent details; the wire form
    # deliberately omits them for older attached clients.
    return {
        "error_code": getattr(server, "error_code", ""),
        "capabilities": getattr(server, "capabilities", []),
        "protocol_version": getattr(server, "protocol_version", None),
        "tool_details": getattr(server, "tool_details", []),
        "content_revision": getattr(server, "content_revision", ""),
        "content_notifications_available": getattr(server, "content_notifications_available", None),
        "resource_notifications_available": getattr(server, "resource_notifications_available", None),
    }


@router.get("/{session_id}/mcp")
async def get_session_mcp(session_id: str):
    """Get MCP connection status for a specific session."""
    registry = get_session_registry()
    session = registry.get(session_id)

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    snapshot = await _mcp_snapshot(session)
    details = await _mcp_server_details(session)

    result: Dict[str, Any] = {"session_id": session_id, "servers": {}}
    for server in snapshot.servers:
        extra = _matching_mcp_details(server, details)
        if server.connected:
            result["servers"][server.name] = {
                "status": "connected",
                "tool_count": server.tool_count,
                "tools": server.tools,
                "capabilities": extra.get("capabilities", []),
                "protocol_version": extra.get("protocol_version"),
                "tool_details": extra.get("tool_details", []),
            }
            content_revision = extra.get("content_revision")
            if isinstance(content_revision, str) and content_revision:
                result["servers"][server.name]["content_revision"] = content_revision
            content_monitoring = extra.get("content_notifications_available")
            if isinstance(content_monitoring, bool):
                result["servers"][server.name]["content_notifications_available"] = content_monitoring
            resource_monitoring = extra.get("resource_notifications_available")
            if isinstance(resource_monitoring, bool):
                result["servers"][server.name]["resource_notifications_available"] = resource_monitoring
        elif server.enabled:
            result["servers"][server.name] = {
                "status": "disconnected",
                "error": "Connection not attempted or failed",
                "error_code": extra.get("error_code", ""),
            }
        else:
            result["servers"][server.name] = {
                "status": "disconnected",
                "error": "Server disabled in configuration",
            }
        error_code = extra.get("error_code")
        if isinstance(error_code, str) and error_code:
            result["servers"][server.name]["error_code"] = error_code

    result["total_tools"] = snapshot.total_tools
    return result


@router.post("/{session_id}/mcp/{server_name}/connect")
async def connect_server(session_id: str, server_name: str):
    """Enable an MCP server for a session's daemon."""
    registry = get_session_registry()
    session = registry.get(session_id)

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    async with session._mcp_lock:
        snapshot = await _mcp_snapshot(session)
        server = _find_server(snapshot, server_name)
        if server and server.connected:
            raise HTTPException(
                status_code=409, detail=f"Server '{server_name}' is already connected"
            )

        try:
            from kollabor_rpc.errors import RpcMethodNotFound

            await session.state.connect_mcp_server(server_name)
        except RpcMethodNotFound:
            raise HTTPException(
                status_code=409,
                detail="Restart this agent to connect an MCP server without interrupting its other connections",
            ) from None
        except ValueError as exc:
            raise HTTPException(
                status_code=404,
                detail=f"MCP server '{server_name}' not found in configuration",
            ) from exc
        names = list(session.mcp_server_names or [])
        if server_name not in names:
            names.append(server_name)
        session.mcp_server_names = names

        updated = await _mcp_snapshot(session)
        server = _find_server(updated, server_name)
        details = await _mcp_server_details(session)
        extra = _matching_mcp_details(server, details) if server else details.get(server_name, {})

        return {
            "ok": True,
            "server_name": server_name,
            "status": "connected" if server and server.connected else (
                "auth_required" if extra.get("error_code") == "auth_required" else "enabled"
            ),
            "error": extra.get("start_error", ""),
            "error_code": extra.get("error_code", "") if isinstance(extra.get("error_code", ""), str) else "",
            "tool_count": server.tool_count if server else 0,
            "tools": server.tools if server else [],
            "session_id": session_id,
        }


_mcp_authorization_cleanup_tasks: set[asyncio.Task] = set()


def _track_mcp_authorization_cleanup(task: asyncio.Task) -> None:
    _mcp_authorization_cleanup_tasks.add(task)
    task.add_done_callback(_mcp_authorization_cleanup_tasks.discard)


async def _cancel_started_mcp_authorization(session: EngineSession, server_name: str, result: Any) -> None:
    attempt_id = result.get("attempt_id") if isinstance(result, dict) else None
    if isinstance(attempt_id, str) and attempt_id:
        try:
            await session.state.abandon_mcp_authorization_start(server_name, attempt_id)
        except Exception:
            logger.warning("Could not cancel a stale MCP authorization attempt")


async def _cleanup_cancelled_mcp_start(
    start: asyncio.Task, session: EngineSession, server_name: str,
) -> None:
    try:
        result = await start
        await _cancel_started_mcp_authorization(session, server_name, result)
    except Exception:
        logger.warning("Could not finish cleanup of an MCP authorization attempt")


@router.post("/{session_id}/mcp/{server_name}/authorization")
async def begin_mcp_authorization(session_id: str, server_name: str, request: Request):
    """Start a loopback browser sign-in for a session on this computer."""
    session = get_session_registry().get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    scope_state = request.scope.get("state", {})
    owner = scope_state.get(SESSION_READ_CONTEXT_SCOPE_KEY) if isinstance(scope_state, dict) else None
    if isinstance(owner, SessionReadContext):
        broker = getattr(request.app.state, "mcp_remote_authorization", None)
        if not owner.revoked and broker is not None and broker.mailbox_enabled:
            return await begin_remote_mcp_authorization(session_id, server_name, request)
        raise HTTPException(status_code=403, detail="Start this sign-in on the computer running the agent")
    if getattr(session, "device", None) or request.headers.get("x-kollab-plugin-remote") == "1":
        raise HTTPException(status_code=403, detail="Start this sign-in on the computer running the agent")
    try:
        async with session._mcp_lock:
            start = asyncio.create_task(session.state.begin_mcp_authorization(server_name))
            try:
                result = await asyncio.shield(start)
            except asyncio.CancelledError:
                cleanup = asyncio.create_task(_cleanup_cancelled_mcp_start(start, session, server_name))
                _track_mcp_authorization_cleanup(cleanup)
                raise
    except MCPConnectionOwnershipChanged:
        raise HTTPException(status_code=409, detail={"code": "mcp_ownership_changed"}) from None
    except Exception:
        raise HTTPException(status_code=502, detail="MCP authorization could not start") from None
    if get_session_registry().get(session_id) is not session:
        cleanup = asyncio.create_task(_cancel_started_mcp_authorization(session, server_name, result))
        _track_mcp_authorization_cleanup(cleanup)
        await asyncio.shield(cleanup)
        raise HTTPException(status_code=409, detail="Session changed; reopen it and try again")
    if isinstance(result, dict) and result.get("status") == "connected":
        result = {key: value for key, value in result.items() if key != "attempt_id"}
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


def _remote_mcp_http_error(status: int, detail: str | dict[str, str]) -> HTTPException:
    return HTTPException(status_code=status, detail=detail, headers={"Cache-Control": "no-store"})


def _remote_mcp_authorization_context(request: Request) -> tuple[Any, SessionReadContext]:
    scope_state = request.scope.get("state", {})
    owner = scope_state.get(SESSION_READ_CONTEXT_SCOPE_KEY) if isinstance(scope_state, dict) else None
    if not isinstance(owner, SessionReadContext) or owner.revoked:
        raise _remote_mcp_http_error(403, "Remote MCP sign-in requires an approved phone")
    broker = getattr(request.app.state, "mcp_remote_authorization", None)
    if broker is None:
        raise _remote_mcp_http_error(503, "Remote MCP sign-in is unavailable")
    return broker, owner


async def _remote_mcp_callback_body(request: Request) -> dict[str, Any]:
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 32768:
            raise _remote_mcp_http_error(413, "Remote MCP authorization response is too large")
        raw.extend(chunk)

    def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    try:
        body = json.loads(raw, object_pairs_hook=unique_pairs)
        if not isinstance(body, dict) or set(body) - {"state", "issuer", "code", "error"}:
            raise ValueError
    except (ValueError, UnicodeError, RecursionError):
        raise _remote_mcp_http_error(400, "Invalid remote MCP authorization response") from None
    return body


@router.post("/{session_id}/mcp/{server_name}/authorization/remote")
async def begin_remote_mcp_authorization(session_id: str, server_name: str, request: Request):
    broker, owner = _remote_mcp_authorization_context(request)
    try:
        result = await broker.start(session_id, server_name, owner)
    except RemoteMCPCallbackMismatch:
        raise _remote_mcp_http_error(409, {
            "code": "mcp_callback_mismatch",
            "message": "The agent could not confirm its sign-in address. Restart the agent and try again.",
        }) from None
    except ValueError:
        raise _remote_mcp_http_error(409, "Remote MCP sign-in could not start") from None
    except Exception:
        raise _remote_mcp_http_error(502, "Remote MCP sign-in is unavailable") from None
    if broker.mailbox_enabled and result.get("status") == "authorization_required":
        result = {**result, "transport": "remote"}
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.post("/{session_id}/mcp/{server_name}/authorization/remote/{attempt_id}/poll")
async def remote_mcp_authorization_status(session_id: str, server_name: str, attempt_id: str, request: Request):
    broker, owner = _remote_mcp_authorization_context(request)
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", attempt_id):
        raise _remote_mcp_http_error(400, "Invalid remote MCP authorization attempt")
    try:
        result = await broker.status(session_id, server_name, attempt_id, owner)
    except ValueError:
        raise _remote_mcp_http_error(409, "Remote MCP sign-in is no longer pending") from None
    except Exception:
        raise _remote_mcp_http_error(502, "Remote MCP sign-in is unavailable") from None
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.post("/{session_id}/mcp/{server_name}/authorization/remote/{attempt_id}/complete")
async def complete_remote_mcp_authorization(session_id: str, server_name: str, attempt_id: str, request: Request):
    broker, owner = _remote_mcp_authorization_context(request)
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", attempt_id):
        raise _remote_mcp_http_error(400, "Invalid remote MCP authorization attempt")
    body = await _remote_mcp_callback_body(request)
    try:
        result = await broker.complete(
            session_id, server_name, attempt_id, owner,
            body.get("state"), body.get("issuer"), body.get("code"), body.get("error"),
        )
    except ValueError:
        raise _remote_mcp_http_error(409, "Remote MCP sign-in was not completed") from None
    except Exception:
        raise _remote_mcp_http_error(502, "Remote MCP sign-in is unavailable") from None
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.delete("/{session_id}/mcp/{server_name}/authorization/remote/{attempt_id}")
async def cancel_remote_mcp_authorization(session_id: str, server_name: str, attempt_id: str, request: Request):
    broker, owner = _remote_mcp_authorization_context(request)
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", attempt_id):
        raise _remote_mcp_http_error(400, "Invalid remote MCP authorization attempt")
    try:
        await broker.cancel(session_id, server_name, attempt_id, owner)
    except ValueError:
        raise _remote_mcp_http_error(409, "Remote MCP sign-in is no longer pending") from None
    except Exception:
        raise _remote_mcp_http_error(502, "Remote MCP sign-in is unavailable") from None
    return JSONResponse({"status": "cancelled"}, headers={"Cache-Control": "no-store"})


class McpPrimitiveRequest(BaseModel):
    action: Literal["list_resources", "list_resource_templates", "read_resource", "list_prompts", "get_prompt"]
    inputs: dict[str, Any] = Field(default_factory=dict)


class McpElicitationResponse(BaseModel):
    action: Literal["accept", "decline", "cancel"]
    content: dict[str, Any] | None = None


@router.get("/{session_id}/mcp/interactions")
async def get_mcp_elicitations(session_id: str):
    """Return pending interactions only for this live session."""
    session = get_session_registry().get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        requests = await session.state.get_mcp_elicitations()
    except Exception:
        raise HTTPException(status_code=502, detail="MCP interactions are unavailable") from None
    if get_session_registry().get(session_id) is not session:
        raise HTTPException(status_code=409, detail="Session changed; reopen it and try again")
    return JSONResponse({"requests": requests}, headers={"Cache-Control": "no-store"})


@router.post("/{session_id}/mcp/{server_name}/interactions/{request_id}")
async def respond_mcp_elicitation(
    session_id: str, server_name: str, request_id: str, body: McpElicitationResponse,
):
    """Answer an unexpired request without returning or logging its content."""
    session = get_session_registry().get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not server_name or len(server_name) > 64 or not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", request_id):
        raise HTTPException(status_code=400, detail="Invalid MCP interaction")
    try:
        encoded = json.dumps(body.content, ensure_ascii=True, allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError):
        raise HTTPException(status_code=400, detail="Invalid MCP interaction response") from None
    if len(encoded) > 65536:
        raise HTTPException(status_code=413, detail="MCP interaction response is too large")
    try:
        accepted = await session.state.respond_mcp_elicitation(server_name, request_id, body.action, body.content)
    except ValueError:
        raise HTTPException(status_code=400, detail="MCP interaction response is invalid") from None
    except Exception:
        raise HTTPException(status_code=502, detail="MCP interaction response could not be sent") from None
    if not accepted or get_session_registry().get(session_id) is not session:
        raise HTTPException(status_code=409, detail="MCP interaction is no longer pending")
    return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})


@router.post("/{session_id}/mcp/{server_name}/access")
async def access_mcp_primitive(session_id: str, server_name: str, body: McpPrimitiveRequest):
    """Access a resource or prompt only after a person selects an operation."""
    session = get_session_registry().get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        from kollabor_rpc.errors import RpcMethodNotFound

        result = await session.state.access_mcp_primitive(server_name, body.action, body.inputs)
    except RpcMethodNotFound:
        raise HTTPException(status_code=409, detail="Restart this agent to use MCP resources and prompts") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception:
        raise HTTPException(status_code=502, detail="MCP request could not be completed") from None
    if get_session_registry().get(session_id) is not session:
        raise HTTPException(status_code=409, detail="Session changed; reopen it and try again")
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.get("/{session_id}/mcp/{server_name}/authorization/{attempt_id}")
async def mcp_authorization_status(session_id: str, server_name: str, attempt_id: str):
    session = get_session_registry().get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", attempt_id):
        raise HTTPException(status_code=400, detail="Invalid authorization attempt")
    status = await session.state.mcp_authorization_status(server_name, attempt_id)
    if get_session_registry().get(session_id) is not session:
        raise HTTPException(status_code=409, detail="Session changed; reopen it and try again")
    return JSONResponse({"status": status}, headers={"Cache-Control": "no-store"})


@router.delete("/{session_id}/mcp/{server_name}/authorization/{attempt_id}")
async def cancel_mcp_authorization(session_id: str, server_name: str, attempt_id: str):
    session = get_session_registry().get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", attempt_id):
        raise HTTPException(status_code=400, detail="Invalid authorization attempt")
    await session.state.cancel_mcp_authorization(server_name, attempt_id)
    return JSONResponse({"status": "cancelled"}, headers={"Cache-Control": "no-store"})


@router.post("/{session_id}/mcp/{server_name}/disconnect")
async def disconnect_server(session_id: str, server_name: str):
    """Disable an MCP server for a session's daemon."""
    registry = get_session_registry()
    session = registry.get(session_id)

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    async with session._mcp_lock:
        snapshot = await _mcp_snapshot(session)
        server = _find_server(snapshot, server_name)
        if server is None:
            raise HTTPException(
                status_code=404, detail=f"No such MCP server '{server_name}'"
            )

        tools_removed = server.tool_count
        try:
            await session.state.disconnect_mcp_server(server_name)
        except ValueError as exc:
            if str(exc) == "MCP server did not stop":
                raise HTTPException(
                    status_code=409, detail="The server did not stop. Try disconnecting again."
                ) from None
            if str(exc) == "Agent could not confirm MCP disconnect":
                raise HTTPException(status_code=409, detail={"code": "mcp_stop_unconfirmed"}) from None
            raise
        session.mcp_server_names = [
            name for name in session.mcp_server_names or [] if name != server_name
        ]

        return {
            "ok": True,
            "server_name": server_name,
            "status": "disconnected",
            "tools_removed": tools_removed,
            "session_id": session_id,
        }


@router.get("/{session_id}/mcp/{server_name}/tools")
async def list_server_tools(session_id: str, server_name: str):
    """List tools provided by a connected MCP server."""
    registry = get_session_registry()
    session = registry.get(session_id)

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    try:
        grouped = await session.state.get_mcp_tools(server_filter=server_name)
    except Exception as e:
        logger.error(f"Session {session_id}: MCP tool list failed: {e}")
        raise HTTPException(status_code=502, detail=f"daemon unreachable: {e}")

    tools = [
        {
            "name": tool.get("name", ""),
            "description": tool.get("description", ""),
            "parameters": tool.get("parameters", tool.get("inputSchema", {})),
        }
        for tool in grouped.get(server_name, [])
    ]

    return {
        "server_name": server_name,
        "status": "connected" if tools else "disconnected",
        "tools": tools,
        "total": len(tools),
    }


@router.get("/{session_id}/mcp/{server_name}/status")
async def get_server_status(session_id: str, server_name: str):
    """Get detailed status of a single MCP server connection."""
    registry = get_session_registry()
    session = registry.get(session_id)

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    snapshot = await _mcp_snapshot(session)
    server = _find_server(snapshot, server_name)

    if server is not None and server.connected:
        return {
            "server_name": server_name,
            "status": "connected",
            "connected_at": None,
            "uptime_seconds": 0,
            "tool_count": server.tool_count,
            "tools": server.tools,
            "process": {"pid": None, "command": ""},
            "error": None,
        }

    return {
        "server_name": server_name,
        "status": "disconnected",
        "error": "Not connected",
        "connected_at": None,
        "uptime_seconds": 0,
        "tool_count": 0,
        "tools": [],
    }
