"""Daemon-side RPC handlers for StateService.

Every StateService method gets a matching handler registered on the
daemon's RpcServer under the "state.<method>" namespace. Each handler
is a thin wrapper around a LocalStateService method - the daemon's
LocalStateService is the single source of truth for state, and the
RPC handlers just serialize its outputs to dicts.

The attach client's RemoteStateService calls these same method names,
so the whole thing forms a mirror: local and remote see the same
interface, only the transport differs.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import secrets
import time
from typing import Any

from kollabor_agent.mcp_connection_lease import MCPConnectionOwnershipChanged
from kollabor_agent.mcp_oauth import InvalidRemoteMCPCallback, validate_remote_callback_uri
from kollabor_rpc import current_rpc_caller_context

from .chat_stream import register_chat_stream_handlers
from .interface import ProfileActivationError, enrollment_result, offer_failure
from .local import LocalStateService

logger = logging.getLogger(__name__)

CONVERSATION_RPC_PAGE_THRESHOLD_BYTES = 8 * 1024 * 1024
CONVERSATION_RPC_PAGE_BYTES = 8 * 1024 * 1024
_CONVERSATION_RPC_PAGE_TTL_SECONDS = 60.0
_CONVERSATION_RPC_PAGE_CACHE_BYTES = 512 * 1024 * 1024


def _error_result(exc: Exception) -> dict[str, Any]:
    """The daemon's error result, flagging a code-on-disk mismatch (#571).

    A long-lived daemon lazy-imports modules on first use; when such a module
    has left the checkout after the daemon started, the failure repeats on
    every turn until the agent restarts. Flag it so clients can say so
    instead of surfacing a bare error string.
    """
    result: dict[str, Any] = {"error": str(exc)}

    if isinstance(exc, ProfileActivationError):
        result["error_code"] = ProfileActivationError.ERROR_CODE
        result["previous_profile_restored"] = exc.previous_profile_restored
    if isinstance(exc, ModuleNotFoundError):
        result["reload_needed"] = True
    return result


def register_state_handlers(
    rpc_server: Any, state_service: LocalStateService, *, daemon_image: str | None = None,
) -> None:
    """Register all StateService RPC handlers on an RpcServer instance.

    Handlers are idempotent with respect to double-registration: if a
    handler is already registered on the server under the same name,
    the ValueError from RpcServer.register is caught and logged as debug.
    This lets the same wiring code run from multiple call sites
    (application.py init path and hub plugin init path) without risk of
    crashing whichever runs second.

    Args:
        rpc_server: kollabor_rpc.RpcServer instance.
        state_service: LocalStateService instance (the daemon's single
            source of truth).

    Registered methods:
        state.get_conversation
        state.save_conversation
        state.get_session_stats
        state.get_context_compaction_snapshot
        state.get_active_profile
        state.list_profiles
        state.list_model_choices      (#2296: the picker of an engine on another computer)
        state.get_permission_state
        state.get_mcp_state
        state.get_mcp_server_details
        state.get_hub_state
        state.set_hub_participation   (hub on/off without a restart)
        state.get_processing_state
        state.is_provider_available   (first-run setup in an attached window, #3351)
        state.get_system_info
        state.list_commands
        state.open_generated_artifact
        state.set_active_profile      (phase 4 write)
        state.set_approval_mode       (phase 4 write)
        state.get_active_agent        (phase 4.5 read)
        state.list_agents             (phase 4.5 read)
        state.set_agent               (phase 4.5 write)
        state.reload_agent            (definition hot-reload)
        state.clear_agent             (phase 4.5 write)
        state.list_skills             (phase 4.5 read)
        state.activate_skill          (phase 4.5 write)
        state.deactivate_skill        (phase 4.5 write)
        state.get_system_prompt       (phase 4.5 read)
        state.set_system_prompt       (phase 4.5 write)
        state.list_contexts           (phase 4.5 step 6 read)
        state.get_active_context      (phase 4.5 step 6 read)
        state.create_context          (phase 4.5 step 6 write)
        state.attach_to_context       (phase 4.5 step 6 write)
        state.archive_context         (phase 4.5 step 6 write)
        state.restart_session         (phase 4.5 step 7 write)
        state.restart_agent           (#968 write)
        state.enable_mcp_server       (phase 4.5 step 7 write)
        state.disable_mcp_server      (phase 4.5 step 7 write)
        state.test_mcp_server         (phase 4.5 step 7 read)
        state.get_mcp_tools           (phase 4.5 step 7 read)
        state.reload_mcp_servers      (explicit MCP hot-reload)
        state.clear_session_approvals (phase 4.5 step 7 write)
        state.clear_project_approvals (phase 4.5 step 7 write)
        state.list_project_approvals  (phase 4.5 step 7 read)
        state.resume_conversation     (phase 4.5 step 7 write)
        state.branch_conversation     (saved-session branch write)
        state.hub_enroll              (private typed enrollment submission)
        state.hub_enroll_status       (where a submitted join request stands)
        state.hub_connect_snapshot    (Connect screen data for an attached window)
        state.hub_connect_decide      (accept, accept and share the login, or reject)
        state.hub_knocks              (one knock action on the relay's owner)
        state.get_panel               (describe a kollabor.panels panel)
        state.panel_action            (run one panel action)
        state.code_call               (code editor files, git and terminal, #987)
    """

    conversation_pages: dict[str, tuple[float, bytes]] = {}

    def _conversation_page(page_id: str, index: int) -> dict[str, Any]:
        entry = conversation_pages.get(page_id)
        if entry is None:
            raise ValueError("conversation RPC page expired")
        _, payload = entry
        page_count = (len(payload) + CONVERSATION_RPC_PAGE_BYTES - 1) // CONVERSATION_RPC_PAGE_BYTES
        if index < 0 or index >= page_count:
            raise ValueError("invalid conversation RPC page")
        start = index * CONVERSATION_RPC_PAGE_BYTES
        chunk = payload[start : start + CONVERSATION_RPC_PAGE_BYTES]
        if index == page_count - 1:
            conversation_pages.pop(page_id, None)
        else:
            conversation_pages[page_id] = (time.monotonic(), payload)
        return {
            "_rpc_paged": True,
            "page_id": page_id,
            "page_index": index,
            "page_count": page_count,
            "page": base64.b64encode(chunk).decode("ascii"),
        }

    async def _get_conversation(params: dict[str, Any]) -> dict[str, Any]:
        page_id = params.get("_rpc_page_id")
        if page_id is not None:
            if not isinstance(page_id, str):
                raise ValueError("invalid conversation RPC page id")
            index = params.get("_rpc_page_index")
            if isinstance(index, bool) or not isinstance(index, int):
                raise ValueError("invalid conversation RPC page index")
            return _conversation_page(page_id, index)

        now = time.monotonic()
        for key, (created, _) in list(conversation_pages.items()):
            if now - created > _CONVERSATION_RPC_PAGE_TTL_SECONDS:
                conversation_pages.pop(key, None)
        kwargs = {"since": params.get("since"), "anchor": params.get("anchor")}
        if params.get("expected_conversation_uid") is not None:
            kwargs["expected_conversation_uid"] = params["expected_conversation_uid"]
        snapshot = await state_service.get_conversation(**kwargs)
        result = snapshot.to_dict()
        payload = json.dumps(result, default=str, separators=(",", ":")).encode("utf-8")
        if len(payload) <= CONVERSATION_RPC_PAGE_THRESHOLD_BYTES:
            return result
        cached_bytes = sum(len(value) for _, value in conversation_pages.values())
        if (
            len(payload) > _CONVERSATION_RPC_PAGE_CACHE_BYTES
            or cached_bytes + len(payload) > _CONVERSATION_RPC_PAGE_CACHE_BYTES
        ):
            raise ValueError("conversation is too large for RPC paging")
        page_id = secrets.token_urlsafe(24)
        conversation_pages[page_id] = (now, payload)
        return _conversation_page(page_id, 0)

    async def _save_conversation(params: dict[str, Any]) -> dict[str, Any]:
        format_name = params.get("format", "transcript")
        try:
            content = await state_service.save_conversation(format_name)
        except ValueError as e:
            # Surface as a dict with an explicit error so the remote side
            # can distinguish "bad format" (client error) from "handler
            # crashed" (which the RpcServer would turn into error_kind=
            # "handler"). Phase 3+ may refine this with a proper error
            # taxonomy; for phase 2 a dict with an "error" key is enough.
            return {"error": str(e)}
        return {"content": content}

    async def _get_goal_state(params: dict[str, Any]) -> dict[str, Any]:
        return await state_service.get_goal_state()

    async def _get_session_stats(params: dict[str, Any]) -> dict[str, Any]:
        stats = await state_service.get_session_stats()
        return stats.to_dict()

    async def _get_context_compaction_snapshot(
        params: dict[str, Any],
    ) -> dict[str, Any]:
        snapshot = await state_service.get_context_compaction_snapshot()
        return snapshot.to_dict()

    async def _set_context_threshold(params: dict[str, Any]) -> dict[str, Any]:
        tokens = params.get("tokens")
        scope = params.get("scope")
        if tokens is not None and (isinstance(tokens, bool) or not isinstance(tokens, int)):
            return {"error": "tokens must be an integer or null"}
        if not isinstance(scope, str):
            return {"error": "scope must be session or loadout"}
        try:
            snapshot = await state_service.set_context_threshold(tokens, scope)
        except ValueError as exc:
            return {"error": str(exc)}
        except RuntimeError as exc:
            return {
                "error": str(exc),
                "error_code": "context_threshold_save_failed",
            }
        return snapshot.to_dict()

    async def _get_active_profile(params: dict[str, Any]) -> dict[str, Any]:
        profile = await state_service.get_active_profile()
        return profile.to_dict()

    async def _list_profiles(params: dict[str, Any]) -> dict[str, Any]:
        listing = await state_service.list_profiles()
        return listing.to_dict()

    async def _list_model_choices(params: dict[str, Any]) -> dict[str, Any]:
        return await state_service.list_model_choices(refresh=bool(params.get("refresh", False)))

    async def _get_permission_state(params: dict[str, Any]) -> dict[str, Any]:
        snapshot = await state_service.get_permission_state()
        return snapshot.to_dict()

    async def _get_mcp_state(params: dict[str, Any]) -> dict[str, Any]:
        snapshot = await state_service.get_mcp_state()
        return snapshot.to_dict()

    async def _get_mcp_server_details(params: dict[str, Any]) -> dict[str, Any]:
        return {"servers": await state_service.get_mcp_server_details()}

    async def _get_hub_state(params: dict[str, Any]) -> dict[str, Any]:
        snapshot = await state_service.get_hub_state()
        return snapshot.to_dict()

    async def _set_hub_participation(params: dict[str, Any]) -> dict[str, Any]:
        enabled = params.get("enabled")
        if not isinstance(enabled, bool):
            return {"error": "enabled must be true or false"}
        try:
            return await state_service.set_hub_participation(enabled)
        except ValueError as e:
            return {"error": str(e)}

    async def _get_processing_state(params: dict[str, Any]) -> dict[str, Any]:
        snapshot = await state_service.get_processing_state()
        return snapshot.to_dict()

    async def _is_provider_available(params: dict[str, Any]) -> dict[str, Any]:
        return {"available": await state_service.is_provider_available()}

    async def _get_system_info(params: dict[str, Any]) -> dict[str, Any]:
        snapshot = await state_service.get_system_info()
        return snapshot.to_dict()

    async def _list_commands(params: dict[str, Any]) -> dict[str, Any]:
        return {"commands": await state_service.list_commands()}

    async def _open_generated_artifact(params: dict[str, Any]) -> dict[str, Any]:
        media_id = params.get("media_id", "")
        if not isinstance(media_id, str) or not media_id:
            return {"error": "media_id is required"}
        try:
            opened = await state_service.open_generated_artifact(media_id)
        except Exception as exc:
            logger.debug("state.open_generated_artifact failed: %s", exc)
            return {"error": "generated image artifact is unavailable"}
        return {"opened": bool(opened)}

    # === Writes (phase 4) ===
    # Both write handlers catch ValueError and return an {"error": ...}
    # envelope instead of letting the exception bubble up to the
    # RpcServer's generic handler. This keeps "bad input" (unknown
    # profile name, unknown approval mode) on the client-error track
    # so the client can surface a friendly message instead of
    # error_kind="handler".

    async def _set_active_profile(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name", "")
        if not isinstance(name, str) or not name.strip():
            return {"error": "profile name is required"}
        persist = bool(params.get("persist", False))
        persist_local = bool(params.get("persist_local", False))
        reload_profile = bool(params.get("reload_profile", False))
        model = params.get("model") or None
        effort = params.get("effort")  # "" is the model's own default: it clears an earlier pick
        try:
            snapshot = await state_service.set_active_profile(
                name.strip(),
                persist=persist,
                persist_local=persist_local,
                reload_profile=reload_profile,
                model=str(model) if model else None,
                effort=None if effort is None else str(effort),
            )
        except ProfileActivationError as e:
            return _error_result(e)
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _set_approval_mode(params: dict[str, Any]) -> dict[str, Any]:
        mode = params.get("mode", "")
        if not isinstance(mode, str) or not mode.strip():
            return {"error": "approval mode is required"}
        persist = params.get("persist", True)
        if not isinstance(persist, bool):
            return {"error": "persist must be a boolean"}
        try:
            snapshot = await state_service.set_approval_mode(mode.strip(), persist=persist)
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    # === Phase 4.5: agents / skills / system prompt ===

    async def _get_active_agent(params: dict[str, Any]) -> dict[str, Any]:
        snapshot = await state_service.get_active_agent()
        return snapshot.to_dict()

    async def _list_agents(params: dict[str, Any]) -> dict[str, Any]:
        snapshot = await state_service.list_agents()
        return snapshot.to_dict()

    async def _set_agent(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name", "")
        if not isinstance(name, str) or not name.strip():
            return {"error": "agent name is required"}
        try:
            snapshot = await state_service.set_agent(name.strip())
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _reload_agent(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name", "")
        if not isinstance(name, str) or not name.strip():
            return {"error": "agent name is required"}
        try:
            snapshot = await state_service.reload_agent(name.strip())
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _clear_agent(params: dict[str, Any]) -> dict[str, Any]:
        try:
            snapshot = await state_service.clear_agent()
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _list_skills(params: dict[str, Any]) -> dict[str, Any]:
        agent_name = params.get("agent_name", "")
        if not isinstance(agent_name, str):
            agent_name = ""
        snapshot = await state_service.list_skills(agent_name)
        return snapshot.to_dict()

    async def _activate_skill(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name", "")
        if not isinstance(name, str) or not name.strip():
            return {"error": "skill name is required"}
        try:
            snapshot = await state_service.activate_skill(name.strip())
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _deactivate_skill(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name", "")
        if not isinstance(name, str) or not name.strip():
            return {"error": "skill name is required"}
        try:
            snapshot = await state_service.deactivate_skill(name.strip())
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _get_system_prompt(params: dict[str, Any]) -> dict[str, Any]:
        snapshot = await state_service.get_system_prompt()
        return snapshot.to_dict()

    async def _set_system_prompt(params: dict[str, Any]) -> dict[str, Any]:
        content = params.get("content", "")
        source = params.get("source", "file")
        path = params.get("path", "")
        if not isinstance(content, str):
            return {"error": "system prompt content must be a string"}
        if not isinstance(source, str):
            source = "file"
        if not isinstance(path, str):
            path = ""
        try:
            snapshot = await state_service.set_system_prompt(
                content, source=source, path=path
            )
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    # === Phase 4.5 step 6: contexts ===

    async def _list_contexts(params: dict[str, Any]) -> dict[str, Any]:
        include_archived = bool(params.get("include_archived", False))
        snapshot = await state_service.list_contexts(include_archived=include_archived)
        return snapshot.to_dict()

    async def _get_active_context(params: dict[str, Any]) -> dict[str, Any]:
        try:
            snapshot = await state_service.get_active_context()
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _create_context(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name", "")
        if not isinstance(name, str):
            return {"error": "context name must be a string"}
        profile_name = params.get("profile_name", "") or ""
        agent_name = params.get("agent_name", "") or ""
        system_prompt = params.get("system_prompt", "") or ""
        for fname, val in (
            ("profile_name", profile_name),
            ("agent_name", agent_name),
            ("system_prompt", system_prompt),
        ):
            if not isinstance(val, str):
                return {"error": f"{fname} must be a string"}
        try:
            snapshot = await state_service.create_context(
                name,
                profile_name=profile_name,
                agent_name=agent_name,
                system_prompt=system_prompt,
            )
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _attach_to_context(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name", "")
        if not isinstance(name, str) or not name.strip():
            return {"error": "context name is required"}
        try:
            snapshot = await state_service.attach_to_context(name.strip())
        except ValueError as e:
            return {"error": str(e)}
        except RuntimeError as e:
            # Turn-in-progress is a transient "try again in a moment" error.
            # Wrap it in the same envelope so the client can surface a
            # friendly message without crashing.
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _archive_context(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name", "")
        if not isinstance(name, str) or not name.strip():
            return {"error": "context name is required"}
        try:
            snapshot = await state_service.archive_context(name.strip())
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _restart_session(params: dict[str, Any]) -> dict[str, Any]:
        try:
            snapshot = await state_service.restart_session()
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _restart_agent(params: dict[str, Any]) -> dict[str, Any]:
        try:
            return await state_service.restart_agent()
        except ValueError as e:
            return {"error": str(e)}

    async def _enable_mcp_server(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name", "")
        if not isinstance(name, str) or not name.strip():
            return {"error": "server name is required"}
        persist = params.get("persist", True)
        if not isinstance(persist, bool):
            return {"error": "persist must be true or false"}
        try:
            snapshot = await state_service.enable_mcp_server(name.strip(), persist=persist)
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _disable_mcp_server(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name", "")
        if not isinstance(name, str) or not name.strip():
            return {"error": "server name is required"}
        try:
            snapshot = await state_service.disable_mcp_server(name.strip())
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _mcp_stop_capabilities(_params: dict[str, Any]) -> dict[str, Any]:
        return {"verified_stop": True}

    async def _mcp_fenced_authorization_capabilities(_params: dict[str, Any]) -> dict[str, Any]:
        supported = (isinstance(daemon_image, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", daemon_image)
                     is not None and all(callable(getattr(state_service, name, None)) for name in (
                         "begin_fenced_remote_mcp_authorization", "abandon_fenced_remote_mcp_authorization",
                         "fenced_mcp_server_identity", "fenced_mcp_recovery_scope",
                         "complete_fenced_remote_mcp_authorization",
                     )))
        return {"fenced_authorization": supported, "daemon_image_confirmed": daemon_image if supported else None}

    def _matches_fenced_image(params: dict[str, Any]) -> bool:
        return (isinstance(daemon_image, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", daemon_image) is not None
                and params.get("daemon_image") == daemon_image)

    async def _fenced_mcp_recovery_scope(params: dict[str, Any]) -> dict[str, Any]:
        caller = current_rpc_caller_context()
        if (caller is None or not caller.is_local_operator or not caller.principal_id
                or not _matches_fenced_image(params)):
            return {"error": "MCP recovery storage is unavailable"}
        try:
            scope = await state_service.fenced_mcp_recovery_scope()
            if not isinstance(scope, str) or re.fullmatch(r"[0-9]{1,32}:[0-9]{1,32}", scope) is None:
                raise ValueError
            return {"recovery_scope": scope, "daemon_image_confirmed": daemon_image}
        except Exception:
            return {"error": "MCP recovery storage is unavailable"}

    async def _fenced_mcp_server_identity(params: dict[str, Any]) -> dict[str, Any]:
        caller = current_rpc_caller_context()
        name = params.get("name")
        if (caller is None or not caller.is_local_operator or not caller.principal_id
                or not _matches_fenced_image(params) or not isinstance(name, str) or not name or len(name) > 64):
            return {"error": "MCP server identity is unavailable"}
        try:
            identity = await state_service.fenced_mcp_server_identity(name)
            if not isinstance(identity, str) or re.fullmatch(r"[a-f0-9]{64}", identity) is None:
                raise ValueError
            return {"endpoint_identity": identity, "daemon_image_confirmed": daemon_image}
        except Exception:
            return {"error": "MCP server identity is unavailable"}

    async def _disconnect_mcp_server(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name", "")
        if not isinstance(name, str) or not name.strip():
            return {"error": "server name is required"}
        try:
            snapshot = await state_service.disconnect_mcp_server(name.strip())
        except ValueError as e:
            return {"error": str(e)}
        result = snapshot.to_dict()
        if params.get("verify_stop") is True:
            result["stop_confirmed"] = True
        return result

    async def _disconnect_mcp_identity(params: dict[str, Any]) -> dict[str, Any]:
        caller = current_rpc_caller_context()
        if (caller is None or not caller.is_local_operator or not caller.principal_id
                or not _matches_fenced_image(params)):
            return {"error": "MCP connection stop is unavailable"}
        name, identity, scope, operation = (params.get(key) for key in ("name", "identity", "scope", "operation_id"))
        if (not isinstance(name, str) or not name or len(name) > 64
                or not isinstance(identity, str) or re.fullmatch(r"mcp-oauth-[0-9a-f]{64}", identity) is None
                or not isinstance(scope, str) or re.fullmatch(r"[0-9]{1,32}:[0-9]{1,32}", scope) is None
                or not isinstance(operation, str) or re.fullmatch(r"[0-9a-f]{64}", operation) is None):
            return {"error": "MCP connection stop is unavailable"}
        try:
            status = await state_service.disconnect_mcp_identity(name, identity, scope, operation)
            if status not in ("stopped", "unrelated"):
                raise ValueError
            return {"status": status, "operation_id_confirmed": operation, "identity_confirmed": identity,
                    "scope_confirmed": scope, "daemon_image_confirmed": daemon_image}
        except Exception:
            return {"error": "MCP connection stop is unavailable"}

    async def _connect_mcp_server(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 64:
            return {"error": "Invalid MCP server name"}
        try:
            snapshot = await state_service.connect_mcp_server(name.strip())
        except ValueError as exc:
            return {"error": str(exc)}
        return snapshot.to_dict()

    def _owned_attach_allowed(params: dict[str, Any]) -> bool:
        caller = current_rpc_caller_context()
        return bool(caller is not None and caller.is_local_operator and caller.principal_id
                    and _matches_fenced_image(params))

    def _owned_attach_names(value: Any) -> bool:
        return (isinstance(value, list) and bool(value) and len(value) <= 128
                and all(isinstance(name, str) and name and len(name) <= 64 for name in value)
                and len(set(value)) == len(value))

    def _owned_attach_id(value: Any) -> bool:
        return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None

    async def _mcp_attach_capabilities(params: dict[str, Any]) -> dict[str, Any]:
        supported = _owned_attach_allowed(params) and all(
            callable(getattr(state_service, name, None)) for name in (
                "reserve_mcp_attach", "begin_reserved_mcp_attach", "attach_mcp_server",
                "finish_mcp_attach", "rollback_mcp_attach", "get_mcp_attach_status", "mcp_attach_capabilities",
            )
        )
        if supported:
            try:
                supported = await state_service.mcp_attach_capabilities() is True
            except Exception:
                supported = False
        return {"owned_attach": supported, "daemon_image_confirmed": daemon_image if supported else None}

    async def _reserve_mcp_attach(params: dict[str, Any]) -> dict[str, Any]:
        names = params.get("names")
        if not _owned_attach_allowed(params) or not _owned_attach_names(names):
            return {"error": "MCP attach is unavailable"}
        try:
            operation = await state_service.reserve_mcp_attach(names)
            if not _owned_attach_id(operation):
                raise ValueError
            return {"operation_id": operation, "names_confirmed": names, "daemon_image_confirmed": daemon_image}
        except Exception:
            return {"error": "MCP attach reservation is unavailable; retry after earlier attempts expire"}

    async def _begin_reserved_mcp_attach(params: dict[str, Any]) -> dict[str, Any]:
        operation, names = params.get("operation_id"), params.get("names")
        if not _owned_attach_allowed(params) or not _owned_attach_id(operation) or not _owned_attach_names(names):
            return {"error": "MCP attach is unavailable"}
        try:
            if await state_service.begin_reserved_mcp_attach(operation, names) != operation:
                raise ValueError
            return {"operation_id_confirmed": operation, "names_confirmed": names,
                    "daemon_image_confirmed": daemon_image}
        except Exception:
            return {"error": "MCP attach could not begin"}

    async def _attach_mcp_server(params: dict[str, Any]) -> dict[str, Any]:
        operation, name = params.get("operation_id"), params.get("name")
        if (not _owned_attach_allowed(params) or not _owned_attach_id(operation)
                or not isinstance(name, str) or not name or len(name) > 64):
            return {"error": "MCP attach is unavailable"}
        try:
            await state_service.attach_mcp_server(operation, name)
            return {"status": "connected", "operation_id_confirmed": operation, "name_confirmed": name,
                    "daemon_image_confirmed": daemon_image}
        except Exception:
            return {"error": "MCP server could not attach"}

    async def _finish_mcp_attach(params: dict[str, Any]) -> dict[str, Any]:
        operation = params.get("operation_id")
        if not _owned_attach_allowed(params) or not _owned_attach_id(operation):
            return {"error": "MCP attach is unavailable"}
        try:
            await state_service.finish_mcp_attach(operation)
            return {"status": "confirmed", "operation_id_confirmed": operation, "daemon_image_confirmed": daemon_image}
        except Exception:
            return {"error": "MCP attach could not be confirmed"}

    async def _rollback_mcp_attach(params: dict[str, Any]) -> dict[str, Any]:
        operation = params.get("operation_id")
        if not _owned_attach_allowed(params) or not _owned_attach_id(operation):
            return {"error": "MCP attach is unavailable"}
        try:
            result = await state_service.rollback_mcp_attach(operation)
            conflicts = result.get("conflicts") if isinstance(result, dict) else None
            if (not isinstance(conflicts, list) or len(conflicts) > 128
                    or any(not isinstance(name, str) or not name or len(name) > 64 for name in conflicts)
                    or len(set(conflicts)) != len(conflicts)):
                raise ValueError
            return {"conflicts": conflicts, "operation_id_confirmed": operation, "daemon_image_confirmed": daemon_image}
        except Exception:
            return {"error": "MCP attach rollback could not be confirmed"}

    async def _get_mcp_attach_status(params: dict[str, Any]) -> dict[str, Any]:
        operation = params.get("operation_id")
        if not _owned_attach_allowed(params) or not _owned_attach_id(operation):
            return {"error": "MCP attach is unavailable"}
        try:
            result = await state_service.get_mcp_attach_status(operation)
            if not isinstance(result, dict) or result.get("status") not in {
                "reserved", "pending", "cleanup_pending", "confirmed", "rolled_back", "expired", "unknown",
            }:
                raise ValueError
            status = result["status"]
            payload: dict[str, Any] = {"status": status}
            if status in {"rolled_back", "expired"}:
                conflicts = result.get("conflicts")
                if (not isinstance(conflicts, list) or len(conflicts) > 128
                        or any(not isinstance(name, str) or not name or len(name) > 64 for name in conflicts)
                        or len(set(conflicts)) != len(conflicts)):
                    raise ValueError
                payload["conflicts"] = conflicts
            return {**payload, "operation_id_confirmed": operation, "daemon_image_confirmed": daemon_image}
        except Exception:
            return {"error": "MCP attach status is unavailable"}

    async def _capture_mcp_overrides(params: dict[str, Any]) -> dict[str, Any]:
        names = params.get("names")
        if not isinstance(names, list) or len(names) > 128 or any(
            not isinstance(name, str) or not name or len(name) > 64 for name in names
        ):
            return {"error": "Invalid MCP server names"}
        try:
            return {"overrides": await state_service.capture_mcp_overrides(names)}
        except Exception:
            return {"error": "MCP session settings are unavailable"}

    async def _restore_mcp_overrides(params: dict[str, Any]) -> dict[str, Any]:
        overrides = params.get("overrides")
        if not isinstance(overrides, dict) or len(overrides) > 128 or any(
            not isinstance(name, str) or not name or len(name) > 64
            or not isinstance(value, dict) or set(value) != {"override", "connected"}
            or (value["override"] is not None and not isinstance(value["override"], bool))
            or not isinstance(value["connected"], bool)
            for name, value in overrides.items()
        ):
            return {"error": "Invalid MCP session settings"}
        try:
            await state_service.restore_mcp_overrides(overrides)
        except Exception:
            return {"error": "MCP session settings could not be restored"}
        return {"ok": True}

    async def _access_mcp_primitive(params: dict[str, Any]) -> dict[str, Any]:
        name, action, inputs = params.get("name"), params.get("action"), params.get("inputs")
        if (
            not isinstance(name, str) or not name or len(name) > 64
            or not isinstance(action, str) or not isinstance(inputs, dict)
        ):
            return {"error": "Invalid MCP request"}
        try:
            return await state_service.access_mcp_primitive(name, action, inputs)
        except ValueError as exc:
            return {"error": str(exc)}
        except Exception:
            return {"error": "MCP request could not be completed"}

    async def _get_mcp_elicitations(_params: dict[str, Any]) -> dict[str, Any]:
        try:
            return {"requests": await state_service.get_mcp_elicitations()}
        except Exception:
            return {"error": "MCP interaction requests are unavailable"}

    async def _respond_mcp_elicitation(params: dict[str, Any]) -> dict[str, Any]:
        name, request_id, action, content = (
            params.get("name"), params.get("request_id"), params.get("action"), params.get("content")
        )
        if (not isinstance(name, str) or not name or len(name) > 64
                or not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", request_id)
                or action not in ("accept", "decline", "cancel")
                or (content is not None and not isinstance(content, dict))):
            return {"error": "Invalid MCP interaction response"}
        try:
            return {"accepted": await state_service.respond_mcp_elicitation(name, request_id, action, content)}
        except Exception:
            return {"error": "MCP interaction response could not be accepted"}

    async def _begin_mcp_authorization(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or not name or len(name) > 64:
            return {"error": "Invalid MCP server name"}
        try:
            return await state_service.begin_mcp_authorization(name)
        except MCPConnectionOwnershipChanged:
            return {"error": "MCP authorization could not start", "error_code": "mcp_ownership_changed"}
        except Exception:
            return {"error": "MCP authorization could not start"}

    async def _begin_remote_mcp_authorization(params: dict[str, Any]) -> dict[str, Any]:
        caller = current_rpc_caller_context()
        if caller is None or not caller.is_local_operator or not caller.principal_id:
            return {"error": "Remote MCP authorization is unavailable"}
        name = params.get("name")
        if not isinstance(name, str) or not name or len(name) > 64:
            return {"error": "Invalid MCP server name"}
        try:
            callback_uri = validate_remote_callback_uri(params.get("callback_uri"))
            return await state_service.begin_remote_mcp_authorization(name, callback_uri)
        except Exception:
            return {"error": "Remote MCP authorization could not start"}

    async def _begin_fenced_remote_mcp_authorization(params: dict[str, Any]) -> dict[str, Any]:
        caller = current_rpc_caller_context()
        if caller is None or not caller.is_local_operator or not caller.principal_id:
            return {"error": "Remote MCP authorization is unavailable"}
        if not _matches_fenced_image(params):
            return {"error": "Remote MCP authorization is unavailable"}
        name, operation, endpoint, scope = (params.get("name"), params.get("operation_id"),
                                           params.get("endpoint_identity"), params.get("recovery_scope"))
        if (not isinstance(name, str) or not name or len(name) > 64
                or not isinstance(operation, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", operation)
                or not isinstance(endpoint, str) or not re.fullmatch(r"[a-f0-9]{64}", endpoint)
                or not isinstance(scope, str) or not re.fullmatch(r"[0-9]{1,32}:[0-9]{1,32}", scope)):
            return {"error": "Invalid remote MCP authorization operation"}
        try:
            callback = validate_remote_callback_uri(params.get("callback_uri"))
            result = await state_service.begin_fenced_remote_mcp_authorization(
                name, callback, operation, endpoint, scope
            )
            if (not isinstance(result, dict) or result.get("status") not in ("connected", "authorization_required")
                    or result.get("attempt_id") != operation):
                raise ValueError
            return {**result, "operation_id_confirmed": operation, "daemon_image_confirmed": daemon_image,
                    "endpoint_identity_confirmed": endpoint, "recovery_scope_confirmed": scope}
        except Exception:
            return {"error": "Remote MCP authorization could not start"}

    async def _abandon_fenced_remote_mcp_authorization(params: dict[str, Any]) -> dict[str, Any]:
        caller = current_rpc_caller_context()
        if caller is None or not caller.is_local_operator or not caller.principal_id:
            return {"error": "Remote MCP authorization is unavailable"}
        if not _matches_fenced_image(params):
            return {"error": "Remote MCP authorization is unavailable"}
        name, operation = params.get("name"), params.get("operation_id")
        if ((name is not None and (not isinstance(name, str) or not name or len(name) > 64))
                or not isinstance(operation, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", operation)):
            return {"error": "Invalid remote MCP authorization operation"}
        try:
            await state_service.abandon_fenced_remote_mcp_authorization(name, operation)
        except Exception:
            return {"error": "Remote MCP authorization cleanup failed"}
        return {"status": "abandoned", "operation_id_confirmed": operation, "daemon_image_confirmed": daemon_image}

    async def _complete_remote_mcp_authorization(params: dict[str, Any]) -> dict[str, Any]:
        caller = current_rpc_caller_context()
        if caller is None or not caller.is_local_operator or not caller.principal_id:
            return {"error": "Remote MCP authorization is unavailable"}
        name, attempt, state = params.get("name"), params.get("attempt_id"), params.get("state")
        issuer, code, error = params.get("issuer"), params.get("code"), params.get("error")
        if (not isinstance(name, str) or not name or len(name) > 64
                or not isinstance(attempt, str) or not attempt or len(attempt) > 128
                or not isinstance(state, str) or not state or len(state) > 8192
                or any(value is not None and not isinstance(value, str) for value in (issuer, code, error))
                or any(value is not None and len(value) > limit
                       for value, limit in ((issuer, 8192), (code, 8192), (error, 256)))):
            return {"error": "Invalid remote MCP authorization response"}
        try:
            return await state_service.complete_remote_mcp_authorization(name, attempt, state, issuer, code, error)
        except InvalidRemoteMCPCallback:
            return {"error": "Invalid remote MCP authorization response", "error_code": "invalid_mcp_callback"}
        except Exception:
            return {"error": "Remote MCP authorization could not be completed"}

    async def _complete_fenced_remote_mcp_authorization(params: dict[str, Any]) -> dict[str, Any]:
        caller = current_rpc_caller_context()
        name, operation, endpoint, state = (
            params.get("name"), params.get("operation_id"), params.get("endpoint_identity"), params.get("state")
        )
        issuer, code, error = params.get("issuer"), params.get("code"), params.get("error")
        if (caller is None or not caller.is_local_operator or not caller.principal_id
                or not _matches_fenced_image(params) or not isinstance(name, str) or not name or len(name) > 64
                or not isinstance(operation, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", operation)
                or not isinstance(endpoint, str) or not re.fullmatch(r"[a-f0-9]{64}", endpoint)
                or not isinstance(state, str) or not state or len(state) > 8192
                or any(value is not None and not isinstance(value, str) for value in (issuer, code, error))
                or any(value is not None and len(value) > limit
                       for value, limit in ((issuer, 8192), (code, 8192), (error, 256)))):
            return {"error": "Invalid remote MCP authorization response"}
        try:
            result = await state_service.complete_fenced_remote_mcp_authorization(
                name, operation, endpoint, state, issuer, code, error
            )
            if not isinstance(result, dict) or result.get("status") not in ("connected", "denied"):
                raise ValueError
            return {**result, "operation_id_confirmed": operation, "daemon_image_confirmed": daemon_image,
                    "endpoint_identity_confirmed": endpoint}
        except InvalidRemoteMCPCallback:
            return {"error": "Invalid remote MCP authorization response", "error_code": "invalid_mcp_callback"}
        except Exception:
            return {"error": "Remote MCP authorization could not be completed"}

    async def _mcp_authorization_status(params: dict[str, Any]) -> dict[str, Any]:
        attempt, name = params.get("attempt_id"), params.get("name")
        if not isinstance(name, str) or not name or len(name) > 64:
            return {"error": "Invalid MCP server name"}
        if not isinstance(attempt, str) or not attempt or len(attempt) > 128:
            return {"error": "Invalid MCP authorization attempt"}
        try:
            return {"status": await state_service.mcp_authorization_status(name, attempt)}
        except Exception:
            return {"error": "MCP authorization status is unavailable"}

    async def _cancel_mcp_authorization(params: dict[str, Any]) -> dict[str, Any]:
        attempt, name = params.get("attempt_id"), params.get("name")
        if not isinstance(name, str) or not name or len(name) > 64:
            return {"error": "Invalid MCP server name"}
        if not isinstance(attempt, str) or not attempt or len(attempt) > 128:
            return {"error": "Invalid MCP authorization attempt"}
        try:
            await state_service.cancel_mcp_authorization(name, attempt)
        except Exception:
            return {"error": "MCP authorization could not be cancelled"}
        return {"status": "cancelled"}

    async def _abandon_mcp_authorization_start(params: dict[str, Any]) -> dict[str, Any]:
        attempt, name = params.get("attempt_id"), params.get("name")
        if not isinstance(name, str) or not name or len(name) > 64:
            return {"error": "Invalid MCP server name"}
        if not isinstance(attempt, str) or not attempt or len(attempt) > 128:
            return {"error": "Invalid MCP authorization attempt"}
        try:
            await state_service.abandon_mcp_authorization_start(name, attempt)
        except Exception:
            return {"error": "MCP authorization cleanup failed"}
        result: dict[str, Any] = {"status": "abandoned"}
        if params.get("verify_stop") is True:
            result["stop_confirmed"] = True
        return result

    async def _test_mcp_server(params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name", "")
        if not isinstance(name, str) or not name.strip():
            return {"error": "server name is required"}
        try:
            status = await state_service.test_mcp_server(name.strip())
        except ValueError as e:
            return {"error": str(e), "found": False}
        # status is a plain dict already (mirrors MCPManager.get_server_status);
        # return it verbatim.
        return status

    async def _get_mcp_tools(params: dict[str, Any]) -> dict[str, Any]:
        server_filter = params.get("server_filter")
        if server_filter is not None and not isinstance(server_filter, str):
            return {"error": "server_filter must be a string"}
        try:
            tools = await state_service.get_mcp_tools(server_filter)
        except ValueError as e:
            return {"error": str(e)}
        # Wrap under "tools" so the envelope can carry metadata later.
        return {"tools": tools}

    async def _reload_mcp_servers(params: dict[str, Any]) -> dict[str, Any]:
        try:
            return await state_service.reload_mcp_servers()
        except ValueError as e:
            return {"error": str(e)}

    async def _clear_session_approvals(params: dict[str, Any]) -> dict[str, Any]:
        try:
            snapshot = await state_service.clear_session_approvals()
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _clear_project_approvals(params: dict[str, Any]) -> dict[str, Any]:
        try:
            snapshot = await state_service.clear_project_approvals()
        except ValueError as e:
            return {"error": str(e)}
        return snapshot.to_dict()

    async def _list_project_approvals(params: dict[str, Any]) -> dict[str, Any]:
        try:
            approvals = await state_service.list_project_approvals()
        except ValueError as e:
            return {"error": str(e)}
        return {"approvals": approvals}

    async def _resume_conversation(params: dict[str, Any]) -> dict[str, Any]:
        session_id = params.get("session_id", "")
        if not isinstance(session_id, str) or not session_id.strip():
            return {"error": "session_id is required"}
        try:
            return await state_service.resume_conversation(session_id.strip())
        except ValueError as e:
            return {"error": str(e)}

    async def _branch_conversation(params: dict[str, Any]) -> dict[str, Any]:
        session_id = params.get("session_id", "")
        branch_index = params.get("branch_index")
        if not isinstance(session_id, str) or not session_id.strip():
            return {"error": "session_id is required"}
        if isinstance(branch_index, bool) or not isinstance(branch_index, int):
            return {"error": "branch_index must be an integer"}
        try:
            return await state_service.branch_conversation(
                session_id.strip(), branch_index
            )
        except ValueError as e:
            return {"error": str(e)}

    async def _get_hub_status_text(params: dict[str, Any]) -> dict[str, Any]:
        try:
            text = await state_service.get_hub_status_text()
        except ValueError as e:
            return {"error": str(e)}
        return {"text": text}

    async def _get_hub_whoami_text(params: dict[str, Any]) -> dict[str, Any]:
        try:
            text = await state_service.get_hub_whoami_text()
        except ValueError as e:
            return {"error": str(e)}
        return {"text": text}

    async def _get_hub_work_text(params: dict[str, Any]) -> dict[str, Any]:
        try:
            text = await state_service.get_hub_work_text()
        except ValueError as e:
            return {"error": str(e)}
        return {"text": text}

    async def _hub_connect(params: dict[str, Any]) -> dict[str, Any]:
        command = params.get("command", "")
        if not isinstance(command, str) or len(command) > 4096:
            return {"error": "invalid beacon command"}
        try:
            return {"text": await state_service.hub_connect(command)}
        except Exception as exc:
            # Say why it failed, not just that it did: attached windows and
            # pipe output show the reason (e.g. the discovery address_denied
            # hint with the exact config change).
            reason = f"{type(exc).__name__}: {exc}"
            logger.warning("hub connect command failed: %s", reason)
            return {"error": reason}

    async def _hub_enroll(params: dict[str, Any]) -> dict[str, Any]:
        domain = params.get("domain")
        code = params.get("code")
        if (
            set(params) != {"domain", "code"}
            or not isinstance(domain, str)
            or not domain
            or len(domain) > 253
            or any(ord(char) < 32 or ord(char) == 127 for char in domain)
            or not isinstance(code, str)
            or not code
            or len(code) > 128
            or any(ord(char) < 33 or ord(char) == 127 for char in code)
        ):
            return {"error": "invalid connect enrollment request"}
        try:
            result = await state_service.hub_enroll(domain, code)
        except Exception:
            # Never let an exception containing the private code escape the
            # local RPC boundary or reach RpcServer's traceback response.
            return {"error": "connect request could not be submitted"}
        return enrollment_result(result, allow_failed=True) or {
            "error": "connect request could not be submitted"
        }

    async def _hub_enroll_status(params: dict[str, Any]) -> dict[str, Any]:
        receipt_id = params.get("receipt_id")
        if (
            set(params) != {"receipt_id"}
            or not isinstance(receipt_id, str)
            or not 1 <= len(receipt_id) <= 128
        ):
            return {"error": "invalid connect request status"}
        try:
            result = await state_service.hub_enroll_status(receipt_id)
        except Exception:
            return {"error": "connect request status is unavailable"}
        return enrollment_result(result, allow_failed=True) or {
            "error": "connect request status is unavailable"
        }

    async def _hub_connect_snapshot(params: dict[str, Any]) -> dict[str, Any]:
        if params:
            return {"error": "invalid connect snapshot request"}
        try:
            return {"snapshot": await state_service.hub_connect_snapshot()}
        except Exception:
            return {"error": "connect screen is unavailable"}

    async def _hub_connect_decide(params: dict[str, Any]) -> dict[str, Any]:
        enrollment_id = params.get("enrollment_id")
        decision = params.get("decision")
        if (
            set(params) != {"enrollment_id", "decision"}
            or not isinstance(enrollment_id, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._~-]{0,127}", enrollment_id)
            or decision not in {"accept", "share", "reject"}
        ):
            return {"error": "invalid connect decision"}
        try:
            reason = await state_service.hub_connect_decide(enrollment_id, decision)
        except Exception:
            return {"error": "connect decision could not be sent"}
        return {"reason": reason if isinstance(reason, str) else "try again"}

    async def _hub_knocks(params: dict[str, Any]) -> dict[str, Any]:
        action, args = params.get("action"), params.get("args")
        if (
            set(params) != {"action", "args"}
            or not isinstance(action, str)
            or not 0 < len(action) <= 32
            or not isinstance(args, dict)
            or len(json.dumps(args)) > 8192
        ):
            return {"error": "invalid knock request"}
        try:
            result = await state_service.hub_knocks(action, args)
        except Exception:
            return {"error": "knocks are unavailable"}
        if not isinstance(result, dict) or set(result) not in ({"text"}, {"snapshot"}, {"summary"}):
            return {"error": "knocks are unavailable"}
        return result

    async def _hub_enrollment_offer(params: dict[str, Any]) -> dict[str, Any]:
        domain = params.get("domain")
        if (
            set(params) != {"domain"}
            or not isinstance(domain, str)  # "" = the daemon's own network
            or len(domain) > 253
            or any(ord(char) < 32 or ord(char) == 127 for char in domain)
        ):
            return {"error": "invalid connect offer request"}
        try:
            result = await state_service.hub_enrollment_offer(domain)
        except Exception:
            # The offer code is deliberately excluded from errors and logs.
            return {"error": "connect offer could not be created"}
        if not isinstance(result, dict) or result.get("error"):
            return offer_failure(result)
        offer_id = result.get("offer_id")
        expires_at = result.get("expires_at")
        code = result.get("code")
        if (
            set(result) == {"status", "offer_id", "expires_at", "code"}
            and result.get("status") == "offered"
            and isinstance(offer_id, str)
            and re.fullmatch(r"[0-9a-f]{32}", offer_id)
            and isinstance(expires_at, str)
            and expires_at.isdigit()
            and isinstance(code, str)
            and re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}(?:(?:-[0-9A-HJKMNP-TV-Z]{4}){3})?", code)
        ):
            return {
                "status": "offered",
                "offer_id": offer_id,
                "expires_at": expires_at,
                "code": code,
            }
        return {"error": "connect offer could not be created"}

    async def _hub_send_msg(params: dict[str, Any]) -> dict[str, Any]:
        target = params.get("target", "")
        content = params.get("content", "")
        if not target or not content:
            return {"error": "target and content are required"}
        try:
            input_source = params.get("input_source")
            kwargs = {"input_source": input_source} if input_source is not None else {}
            text = await state_service.hub_send_msg(target, content, **kwargs)
        except (ValueError, Exception) as e:
            return _error_result(e)
        return {"text": text}

    async def _list_hub_agents(params: dict[str, Any]) -> dict[str, Any]:
        try:
            agents = await state_service.list_hub_agents()
        except Exception as e:
            return {"error": str(e)}
        return {"agents": agents if isinstance(agents, list) else []}

    async def _send_hub_user_message(params: dict[str, Any]) -> dict[str, Any]:
        target = params.get("target", "")
        content = params.get("content", "")
        if not target or not content:
            return {"error": "target and content are required"}
        try:
            text = await state_service.send_hub_user_message(target, content)
        except Exception as e:
            return _error_result(e)
        return {"text": text}

    async def _hub_broadcast(params: dict[str, Any]) -> dict[str, Any]:
        content = params.get("content", "")
        force = params.get("force", False)
        if not content:
            return {"error": "content is required"}
        try:
            text = await state_service.hub_broadcast(content, force=bool(force))
        except (ValueError, Exception) as e:
            return _error_result(e)
        return {"text": text}

    async def _cancel_current_request(params: dict[str, Any]) -> dict[str, Any]:
        try:
            turn = params.get("voice_turn_id")
            return await state_service.cancel_current_request(voice_turn_id=str(turn) if turn else None)
        except Exception as e:
            return _error_result(e)

    async def _send_message(params: dict[str, Any]) -> dict[str, Any]:
        try:
            from .goal_replies import is_goal_input

            origin = params.get("origin_context")
            voice = isinstance(origin, dict) and origin.get("source") == "livekit_voice"
            if not voice and params.get("private_goal_reply") is not True and is_goal_input(params.get("message", "")):
                # Old RPC clients would receive the reply through the shared
                # display stream, where it can complete a different request.
                return {
                    "accepted": False,
                    "reason": "This client does not support private goal replies; update it and retry.",
                }
            kwargs = {
                "request_id": params.get("request_id"),
                "thread_id": params.get("thread_id"),
                "origin_context": params.get("origin_context"),
            }
            if params.get("prompt_context") is not None:
                kwargs["prompt_context"] = params["prompt_context"]
            if params.get("input_source") is not None:
                kwargs["input_source"] = params["input_source"]
            if params.get("private_goal_reply") is True:
                kwargs["private_goal_reply"] = True
                kwargs["private_goal_reply_id"] = params.get("private_goal_reply_id")
                kwargs["goal_conversation_uid"] = params.get("goal_conversation_uid")
            return await state_service.send_message(params.get("message", ""), **kwargs)
        except Exception as e:
            return _error_result(e)

    async def _send_message_batch(params: dict[str, Any]) -> dict[str, Any]:
        try:
            messages = params.get("messages")
            expected_ids = params.get("expected_active_request_ids")
            if (
                not isinstance(messages, list)
                or not isinstance(expected_ids, list)
                or any(not isinstance(request_id, str) for request_id in expected_ids)
            ):
                return {
                    "accepted": False,
                    "complete": False,
                    "accepted_count": 0,
                    "reason": "invalid_force_batch",
                    "results": [],
                }
            return await state_service.send_message_batch(
                messages,
                expected_active_request_ids=tuple(expected_ids),
                on_attempt=None,
                on_admission=None,
            )
        except Exception as e:
            return _error_result(e)

    async def _poll_goal_reply(params: dict[str, Any]) -> dict[str, Any]:
        reply_id = params.get("reply_id")
        mailbox = getattr(state_service, "_goal_reply_mailbox", None)
        if not isinstance(reply_id, str) or not re.fullmatch(r"goal-[0-9a-f]{32}", reply_id) or mailbox is None:
            stream = getattr(state_service, "chat_stream", None)
            if not isinstance(reply_id, str) or not re.fullmatch(r"goal-[0-9a-f]{32}", reply_id):
                return {"status": "missing", "message": "goal reply expired or is unavailable"}
            poll_ordered = getattr(stream, "poll_goal_reply", None)
            if callable(poll_ordered):
                ordered = await poll_ordered(reply_id)
                if ordered is not None:
                    return ordered
            return {"status": "missing", "message": "goal reply expired or is unavailable"}
        stream = getattr(state_service, "chat_stream", None)
        authorize = getattr(stream, "authorize_goal_reply", None)
        if callable(authorize):
            authorized = await authorize(reply_id)
            if authorized is False:
                return {"status": "missing", "message": "goal reply expired or is unavailable"}
            if authorized is True:
                poll_ordered = getattr(stream, "poll_goal_reply", None)
                ordered = await poll_ordered(reply_id) if callable(poll_ordered) else None
                if ordered is not None:
                    return ordered
        return mailbox.poll(reply_id, state_service.get_conversation_uid())

    async def _cancel_goal_reply(params: dict[str, Any]) -> dict[str, Any]:
        reply_id = params.get("reply_id")
        stream = getattr(state_service, "chat_stream", None)
        cancel_ordered = getattr(stream, "cancel_goal_reply", None)
        if callable(cancel_ordered):
            ordered = await cancel_ordered(reply_id)
            if ordered is not None:
                return ordered
        from .goal_replies import GOAL_REPLY_PATTERN, GoalReplyMailbox

        if not isinstance(reply_id, str) or GOAL_REPLY_PATTERN.fullmatch(reply_id) is None:
            return {"cancelled": False, "reason": "goal reply is unavailable"}
        mailbox = getattr(state_service, "_goal_reply_mailbox", None)
        if mailbox is None:
            mailbox = state_service._goal_reply_mailbox = GoalReplyMailbox()
        return mailbox.cancel(reply_id)

    def _panel_error(exc: Exception) -> dict[str, Any]:
        from kollabor.panels import PanelError

        if isinstance(exc, PanelError):
            return {"error": exc.message, "status": exc.status, "errors": exc.errors}
        # Never log params or the message: a panel payload can hold a secret.
        logger.error("panel call failed: %s", type(exc).__name__)
        return {"error": "panel unavailable", "status": 500}

    async def _get_panel(params: dict[str, Any]) -> dict[str, Any]:
        name, panel_params = params.get("name"), params.get("params", {})
        if (
            set(params) - {"name", "params"}
            or not isinstance(name, str)
            or not isinstance(panel_params, dict)
        ):
            return {"error": "invalid panel request", "status": 400}
        try:
            return {"panel": await state_service.get_panel(name, panel_params)}
        except Exception as exc:
            return _panel_error(exc)

    async def _panel_action(params: dict[str, Any]) -> dict[str, Any]:
        name, action = params.get("name"), params.get("action")
        payload = params.get("payload", {})
        if (
            set(params) - {"name", "action", "payload"}
            or not isinstance(name, str)
            or not isinstance(action, str)
            or not isinstance(payload, dict)
        ):
            return {"error": "invalid panel request", "status": 400}
        try:
            return {"result": await state_service.panel_action(name, action, payload)}
        except Exception as exc:
            return _panel_error(exc)

    async def _code_call(params: dict[str, Any]) -> dict[str, Any]:
        op, call_params = params.get("op"), params.get("params", {})
        if set(params) - {"op", "params"} or not isinstance(op, str) or not isinstance(call_params, dict):
            return {"error": "invalid code request", "status": 400}
        try:
            return {"answer": await state_service.code_call(op, call_params)}
        except Exception as exc:
            # Never log params or the message: they can hold file contents and terminal input.
            logger.error("code call failed: %s", type(exc).__name__)
            return {"error": "code service unavailable", "status": 500}

    async def _goal_command(params: dict[str, Any]) -> dict[str, Any]:
        try:
            return await state_service.goal_command(str(params.get("text", "")))
        except Exception as e:
            return {"error": str(e)}

    async def _compact_command(params: dict[str, Any]) -> str:
        try:
            return await state_service.compact_command(str(params.get("sub", "")))
        except Exception as e:
            return f"compact failed: {e}"

    handlers: dict[str, Any] = {
        "state.get_conversation": _get_conversation,
        "state.get_goal_state": _get_goal_state,
        "state.save_conversation": _save_conversation,
        "state.get_session_stats": _get_session_stats,
        "state.get_context_compaction_snapshot": _get_context_compaction_snapshot,
        "state.set_context_threshold": _set_context_threshold,
        "state.get_active_profile": _get_active_profile,
        "state.list_profiles": _list_profiles,
        "state.list_model_choices": _list_model_choices,
        "state.get_permission_state": _get_permission_state,
        "state.get_mcp_state": _get_mcp_state,
        "state.get_mcp_server_details": _get_mcp_server_details,
        "state.get_hub_state": _get_hub_state,
        "state.set_hub_participation": _set_hub_participation,
        "state.get_processing_state": _get_processing_state,
        "state.is_provider_available": _is_provider_available,
        "state.get_system_info": _get_system_info,
        # Goal layer: attach clients execute /goal daemon-side where the
        # conversation identity, store, and driver live
        "state.goal_command": _goal_command,
        "state.poll_goal_reply": _poll_goal_reply,
        "state.cancel_goal_reply": _cancel_goal_reply,
        "state.goal_reply_capabilities": lambda _params: {"private_goal_reply": True},
        "state.compact_command": _compact_command,
        "state.list_commands": _list_commands,
        "state.open_generated_artifact": _open_generated_artifact,
        "state.set_active_profile": _set_active_profile,
        "state.set_approval_mode": _set_approval_mode,
        # Phase 4.5: agents / skills / system prompt
        "state.get_active_agent": _get_active_agent,
        "state.list_agents": _list_agents,
        "state.set_agent": _set_agent,
        "state.reload_agent": _reload_agent,
        "state.clear_agent": _clear_agent,
        "state.list_skills": _list_skills,
        "state.activate_skill": _activate_skill,
        "state.deactivate_skill": _deactivate_skill,
        "state.get_system_prompt": _get_system_prompt,
        "state.set_system_prompt": _set_system_prompt,
        # Phase 4.5 step 6: conversation contexts
        "state.list_contexts": _list_contexts,
        "state.get_active_context": _get_active_context,
        "state.create_context": _create_context,
        "state.attach_to_context": _attach_to_context,
        "state.archive_context": _archive_context,
        # Phase 4.5 step 7: session management
        "state.restart_session": _restart_session,
        "state.restart_agent": _restart_agent,
        # Phase 4.5 step 7: MCP writes (file-only, no hot-reload)
        "state.enable_mcp_server": _enable_mcp_server,
        "state.disable_mcp_server": _disable_mcp_server,
        "state.mcp_stop_capabilities": _mcp_stop_capabilities,
        "state.mcp_fenced_authorization_capabilities": _mcp_fenced_authorization_capabilities,
        "state.fenced_mcp_server_identity": _fenced_mcp_server_identity,
        "state.disconnect_mcp_server": _disconnect_mcp_server,
        "state.disconnect_mcp_identity": _disconnect_mcp_identity,
        "state.connect_mcp_server": _connect_mcp_server,
        "state.mcp_attach_capabilities": _mcp_attach_capabilities,
        "state.reserve_mcp_attach": _reserve_mcp_attach,
        "state.begin_reserved_mcp_attach": _begin_reserved_mcp_attach,
        "state.attach_mcp_server": _attach_mcp_server,
        "state.finish_mcp_attach": _finish_mcp_attach,
        "state.rollback_mcp_attach": _rollback_mcp_attach,
        "state.get_mcp_attach_status": _get_mcp_attach_status,
        "state.capture_mcp_overrides": _capture_mcp_overrides,
        "state.restore_mcp_overrides": _restore_mcp_overrides,
        "state.begin_mcp_authorization": _begin_mcp_authorization,
        "state.begin_remote_mcp_authorization": _begin_remote_mcp_authorization,
        "state.begin_fenced_remote_mcp_authorization": _begin_fenced_remote_mcp_authorization,
        "state.fenced_mcp_recovery_scope": _fenced_mcp_recovery_scope,
        "state.abandon_fenced_remote_mcp_authorization": _abandon_fenced_remote_mcp_authorization,
        "state.complete_remote_mcp_authorization": _complete_remote_mcp_authorization,
        "state.complete_fenced_remote_mcp_authorization": _complete_fenced_remote_mcp_authorization,
        "state.access_mcp_primitive": _access_mcp_primitive,
        "state.get_mcp_elicitations": _get_mcp_elicitations,
        "state.respond_mcp_elicitation": _respond_mcp_elicitation,
        "state.mcp_authorization_status": _mcp_authorization_status,
        "state.cancel_mcp_authorization": _cancel_mcp_authorization,
        "state.abandon_mcp_authorization_start": _abandon_mcp_authorization_start,
        "state.test_mcp_server": _test_mcp_server,
        "state.get_mcp_tools": _get_mcp_tools,
        "state.reload_mcp_servers": _reload_mcp_servers,
        # Phase 4.5 step 7: permission writes + project reads
        "state.clear_session_approvals": _clear_session_approvals,
        "state.clear_project_approvals": _clear_project_approvals,
        "state.list_project_approvals": _list_project_approvals,
        # Phase 4.5 step 7: resume
        "state.resume_conversation": _resume_conversation,
        "state.branch_conversation": _branch_conversation,
        # Phase 4.5 step 8: hub reads (cheap wins)
        "state.get_hub_status_text": _get_hub_status_text,
        "state.get_hub_whoami_text": _get_hub_whoami_text,
        "state.get_hub_work_text": _get_hub_work_text,
        # Phase 4.6: hub writes (msg/broadcast from attach client)
        "state.hub_enroll": _hub_enroll,
        "state.hub_enroll_status": _hub_enroll_status,
        "state.hub_enrollment_offer": _hub_enrollment_offer,
        "state.hub_connect_snapshot": _hub_connect_snapshot,
        "state.hub_connect_decide": _hub_connect_decide,
        "state.hub_knocks": _hub_knocks,
        "state.get_panel": _get_panel,
        "state.panel_action": _panel_action,
        "state.code_call": _code_call,
        "state.hub_connect": _hub_connect,
        "state.hub_send_msg": _hub_send_msg,
        "state.list_hub_agents": _list_hub_agents,
        "state.send_hub_user_message": _send_hub_user_message,
        "state.hub_broadcast": _hub_broadcast,
        # Phase 4.6: cancel (ESC in attach mode)
        "state.cancel_current_request": _cancel_current_request,
        # Input: submit a user turn (engine / web UI clients)
        "state.send_message": _send_message,
        "state.send_message_batch": _send_message_batch,
    }

    async def _acp_submit(params):
        return await state_service.submit_client_turn(
            str(params.get("message") or ""), str(params.get("request_id") or "")
        )

    async def _acp_cancel(params):
        return await state_service.cancel_client_turn(str(params.get("request_id") or ""))

    handlers["state.acp_submit"] = _acp_submit
    handlers["state.acp_cancel"] = _acp_cancel

    async def _voice_admission(params):
        # The engine issues a voice turn's capability in its own process; this
        # keeps the daemon's registry in step so the turn validates here and an
        # engine revoke (barge-in, stop) also stops it here.
        from kollabor_agent import voice_admission as admissions

        action = params.get("action")
        try:
            if action == "admit":
                return {"admitted": admissions.register_voice_admission_context(params.get("context"))}
            if action == "revoke":
                admissions.revoke_voice_admission_context(params.get("context"))
            elif action == "revoke_turn":
                admissions.revoke_voice_admissions_for_turn(
                    str(params["voice_session_id"]), int(params["generation"]), str(params["turn_id"])
                )
            elif action == "revoke_generation":
                admissions.revoke_voice_admissions_for_generation(
                    str(params["voice_session_id"]), int(params["generation"])
                )
            else:
                return {"error": "unknown voice admission action"}
        except (KeyError, TypeError, ValueError):
            return {"error": "invalid voice admission request"}
        return {"revoked": True}

    handlers["state.voice_admission"] = _voice_admission

    async def _voice_interrupted_reply(params):
        try:
            return await state_service.record_interrupted_voice_reply(
                str(params.get("turn_id") or ""), str(params.get("text") or "")
            )
        except Exception as e:
            return {"error": str(e)}

    handlers["state.voice_interrupted_reply"] = _voice_interrupted_reply
    async def _acp_configure_mcp(params):
        return await state_service.configure_client_mcp(params.get("servers") or [])
    handlers["state.acp_configure_mcp"] = _acp_configure_mcp
    async def _acp_mode(params):
        return await state_service.set_client_approval_mode(str(params.get("mode") or ""))
    handlers["state.acp_mode"] = _acp_mode
    registered: list[str] = []
    for method_name, handler in handlers.items():
        try:
            rpc_server.register(method_name, handler)
        except ValueError:
            # Already registered by another caller - that's fine.
            logger.debug(
                "state rpc handler %s already registered, skipping", method_name
            )
            continue
        registered.append(method_name)

    if registered:
        logger.info("registered state rpc handlers: %s", ", ".join(registered))
    else:
        logger.debug("all state rpc handlers already registered, no-op")

    chat_stream = getattr(state_service, "chat_stream", None)
    if chat_stream is not None:
        attach_display_tap = getattr(chat_stream, "attach_display_tap", None)
        if callable(attach_display_tap):
            attach_display_tap()
        register_chat_stream_handlers(rpc_server, chat_stream)
