"""RemoteStateService: RPC-backed StateService implementation.

Used in attach mode (kollab --attach). Forwards every StateService call
to the daemon via kollabor_rpc.RpcClient and reconstructs snapshot DTOs
from the dict responses.

There is NO caching in phase 2 - every call goes to the wire. Phase 3
adds per-method TTLs and stale-while-revalidate semantics for reads.

This implementation is the mirror of LocalStateService: same interface,
different transport. Commands and widgets don't know which one they're
holding.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from typing import Any

from kollabor_agent.mcp_connection_lease import MCPConnectionOwnershipChanged
from kollabor_agent.mcp_oauth import InvalidRemoteMCPCallback
from kollabor_rpc.errors import RpcMethodNotFound

from .context import ContextListSnapshot, ConversationContext
from .interface import (
    ProfileActivationError,
    StateService,
    enrollment_result,
    offer_failure,
)
from .snapshots import (
    AgentListSnapshot,
    AgentSnapshot,
    ContextCompactionSnapshot,
    ConversationSnapshot,
    HubSnapshot,
    McpSnapshot,
    PermissionSnapshot,
    ProcessingSnapshot,
    ProfileListSnapshot,
    ProfileSnapshot,
    SessionStats,
    SkillListSnapshot,
    SystemInfoSnapshot,
    SystemPromptSnapshot,
)

logger = logging.getLogger(__name__)

class ReloadNeededError(ValueError):
    """The daemon failed because its code no longer matches the checkout.

    A long-lived daemon lazy-imports modules on first use; when a module it
    needs has left the checkout after the daemon started, every turn fails
    until the agent restarts onto the current code (#571).
    """


def _raise_for_error(result: dict[str, Any]) -> None:
    """Raise the RPC error result, preserving typed activation/reload failures."""
    error = str(result.get("error") or "")

    if result.get("error_code") == ProfileActivationError.ERROR_CODE:
        raise ProfileActivationError(
            previous_profile_restored=(
                result.get("previous_profile_restored") is True
            )
        )
    if result.get("reload_needed"):
        raise ReloadNeededError(error)
    raise ValueError(error)



def _screen_text(value: str) -> str:
    """A daemon's words for the screen: printable text, one bounded line."""
    return "".join(char for char in value if char.isprintable())[:200]


_UNREADABLE_PANEL_ANSWER = (
    "This session's agent sent an answer this engine cannot read. "
    "It may be running an older version; restart the session."
)


def _panel_answer(result: Any, key: str) -> dict[str, Any]:
    """The daemon's panel answer, or the PanelError it reported.

    An answer in a shape this engine does not know is the daemon's code and the
    engine's disagreeing (a daemon that outlived an update): a 502 that says so, not
    a TypeError the route would show as "daemon unreachable" (#955).
    """
    from kollabor.panels import PanelError

    if not isinstance(result, dict):
        # type name only: the daemon's words can carry a payload value
        logger.warning("panel rpc answer unreadable: it is a %s", type(result).__name__)
        raise PanelError(_UNREADABLE_PANEL_ANSWER, status=502)
    if result.get("error"):
        status = result.get("status")
        errors = result.get("errors")
        raise PanelError(
            _screen_text(str(result["error"])),
            {str(k): _screen_text(str(v)) for k, v in errors.items()}
            if isinstance(errors, dict)
            else None,
            status if isinstance(status, int) and 400 <= status <= 599 else 502,
        )
    value = result.get(key)
    if not isinstance(value, dict):
        logger.warning("panel rpc answer has no %r dict: it is a %s", key, type(value).__name__)
        raise PanelError(_UNREADABLE_PANEL_ANSWER, status=502)
    return value


class RemoteStateService(StateService):
    """RPC-backed StateService. Wraps a kollabor_rpc.RpcClient.

    The client is injected at construction. All methods serialize params
    as plain dicts, call the daemon via client.call("state.<method>", params),
    and reconstruct snapshot DTOs from the returned dicts.
    """

    # Default timeout for all state calls. Read operations are snapshot-shaped
    # and small; writes go through the same path with the same budget.
    DEFAULT_TIMEOUT: float = 10.0

    def __init__(self, rpc_client: Any, *, timeout: float | None = None, daemon_image: str | None = None) -> None:
        """Initialize with an RpcClient instance.

        Args:
            rpc_client: kollabor_rpc.RpcClient instance, already wired to a
                daemon via StreamWriter (handled by application.py attach path).
            timeout: Override default RPC timeout. None uses DEFAULT_TIMEOUT.
        """
        self._rpc = rpc_client
        self._timeout = timeout if timeout is not None else self.DEFAULT_TIMEOUT
        self._daemon_image = daemon_image

    # === Conversation ===

    async def get_conversation(
        self, since: int | None = None, anchor: str | None = None,
        expected_conversation_uid: str | None = None,
    ) -> ConversationSnapshot:
        """Fetch the daemon's conversation via RPC and reconstruct the snapshot.

        With ``since``/``anchor`` only what follows the caller's copy comes
        back (ConversationSnapshot.tail); a daemon too old to know sends it all.
        """
        logger.debug("state rpc: get_conversation since=%s", since)
        params = {} if since is None else {"since": since, "anchor": anchor or ""}
        if expected_conversation_uid is not None:
            params["expected_conversation_uid"] = expected_conversation_uid
        result = await self._rpc.call("state.get_conversation", params, timeout=self._timeout)
        if isinstance(result, dict) and result.get("_rpc_paged") is True:
            page_id = result.get("page_id")
            page_count = result.get("page_count")
            if (
                not isinstance(page_id, str)
                or isinstance(page_count, bool)
                or not isinstance(page_count, int)
                or page_count < 1
            ):
                raise TypeError("state.get_conversation returned invalid page metadata")
            pages = [self._conversation_page_bytes(result, page_id, 0, page_count)]
            for page_index in range(1, page_count):
                page = await self._rpc.call(
                    "state.get_conversation",
                    {"_rpc_page_id": page_id, "_rpc_page_index": page_index},
                    timeout=self._timeout,
                )
                pages.append(
                    self._conversation_page_bytes(page, page_id, page_index, page_count)
                )
            try:
                result = json.loads(b"".join(pages))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise TypeError("state.get_conversation returned invalid pages") from error
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_conversation expected dict, got {type(result).__name__}"
            )
        return ConversationSnapshot.from_dict(result)

    @staticmethod
    def _conversation_page_bytes(
        page: Any, page_id: str, page_index: int, page_count: int
    ) -> bytes:
        if (
            not isinstance(page, dict)
            or page.get("_rpc_paged") is not True
            or page.get("page_id") != page_id
            or page.get("page_index") != page_index
            or page.get("page_count") != page_count
            or not isinstance(page.get("page"), str)
        ):
            raise TypeError("state.get_conversation returned invalid page metadata")
        try:
            return base64.b64decode(page["page"], validate=True)
        except (ValueError, base64.binascii.Error) as error:
            raise TypeError("state.get_conversation returned invalid page data") from error

    async def get_goal_state(self) -> dict:
        result = await self._rpc.call("state.get_goal_state", {}, timeout=self._timeout)
        if not isinstance(result, dict):
            raise TypeError("state.get_goal_state expected dict")
        return result

    async def goal_command(self, text: str) -> dict:
        """Execute one /goal command daemon-side (goal spec 5 + 10.2).

        The daemon owns the conversation identity, goal store, and driver;
        its goal.state_changed events stream back over the attach socket.
        """
        logger.debug("state rpc: goal_command")
        result = await self._rpc.call(
            "state.goal_command", {"text": text}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.goal_command expected dict, got {type(result).__name__}"
            )
        return result

    async def compact_command(self, sub: str) -> str:
        """Run /compact ("" asks the model, "now" compacts) daemon-side,
        where the history, ledger and LLM loop live."""
        result = await self._rpc.call(
            "state.compact_command", {"sub": sub}, timeout=self._timeout
        )
        if not isinstance(result, str):
            raise TypeError(
                f"state.compact_command expected str, got {type(result).__name__}"
            )
        return result

    async def save_conversation(self, format: str = "transcript") -> str:
        """Ask the daemon to format the conversation and return the resulting string.

        The destination (file, clipboard, etc.) is the caller's concern.
        The daemon returns only the formatted content.
        """
        logger.debug("state rpc: save_conversation format=%s", format)
        result = await self._rpc.call(
            "state.save_conversation",
            {"format": format},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.save_conversation expected dict, got {type(result).__name__}"
            )
        content = result.get("content")
        if not isinstance(content, str):
            raise TypeError("state.save_conversation result missing 'content' string")
        return content

    # === Session stats ===

    async def get_session_stats(self) -> SessionStats:
        """Fetch current session stats from the daemon."""
        logger.debug("state rpc: get_session_stats")
        result = await self._rpc.call(
            "state.get_session_stats", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_session_stats expected dict, got {type(result).__name__}"
            )
        return SessionStats.from_dict(result)

    # === Context compaction ===

    async def get_context_compaction_snapshot(self) -> ContextCompactionSnapshot:
        """Fetch context usage and compaction policy from the daemon."""
        logger.debug("state rpc: get_context_compaction_snapshot")
        result = await self._rpc.call(
            "state.get_context_compaction_snapshot", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                "state.get_context_compaction_snapshot expected dict, "
                f"got {type(result).__name__}"
            )
        return ContextCompactionSnapshot.from_dict(result)

    async def set_context_threshold(
        self, tokens: int | None, scope: str
    ) -> ContextCompactionSnapshot:
        result = await self._rpc.call(
            "state.set_context_threshold",
            {"tokens": tokens, "scope": scope},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError("state.set_context_threshold expected dict")
        if result.get("error_code") == "context_threshold_save_failed":
            raise RuntimeError(str(result.get("error") or "Profile threshold save failed"))
        if result.get("error"):
            _raise_for_error(result)
        return ContextCompactionSnapshot.from_dict(result)


    # === Profile ===

    async def get_active_profile(self) -> ProfileSnapshot:
        """Fetch the daemon's currently active profile."""
        logger.debug("state rpc: get_active_profile")
        result = await self._rpc.call(
            "state.get_active_profile", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_active_profile expected dict, got {type(result).__name__}"
            )
        return ProfileSnapshot.from_dict(result)

    async def list_profiles(self) -> ProfileListSnapshot:
        """Fetch the full profile registry from the daemon."""
        logger.debug("state rpc: list_profiles")
        result = await self._rpc.call("state.list_profiles", {}, timeout=self._timeout)
        if not isinstance(result, dict):
            raise TypeError(
                f"state.list_profiles expected dict, got {type(result).__name__}"
            )
        return ProfileListSnapshot.from_dict(result)

    async def list_model_choices(self, refresh: bool = False) -> dict[str, Any]:
        """The daemon's own model picker rows (#2296), as ``GET /profiles/choices`` sends them."""
        result = await self._rpc.call("state.list_model_choices", {"refresh": bool(refresh)}, timeout=self._timeout)
        if not isinstance(result, dict):
            raise TypeError(f"state.list_model_choices expected dict, got {type(result).__name__}")
        return result

    # === Permissions ===

    async def get_permission_state(self) -> PermissionSnapshot:
        """Fetch the daemon's permission manager state."""
        logger.debug("state rpc: get_permission_state")
        result = await self._rpc.call(
            "state.get_permission_state", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_permission_state expected dict, got {type(result).__name__}"
            )
        return PermissionSnapshot.from_dict(result)

    # === MCP ===

    async def get_mcp_state(self) -> McpSnapshot:
        """Fetch the daemon's MCP integration state."""
        logger.debug("state rpc: get_mcp_state")
        result = await self._rpc.call("state.get_mcp_state", {}, timeout=self._timeout)
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_mcp_state expected dict, got {type(result).__name__}"
            )
        return McpSnapshot.from_dict(result)

    async def get_mcp_server_details(self) -> dict[str, Any]:
        try:
            result = await self._rpc.call("state.get_mcp_server_details", {}, timeout=self._timeout)
        except RpcMethodNotFound:
            return {}
        if not isinstance(result, dict) or not isinstance(result.get("servers"), dict):
            raise TypeError("state.get_mcp_server_details returned an invalid response")
        return result["servers"]

    # === Hub ===

    async def get_hub_state(self) -> HubSnapshot:
        """Fetch the daemon's hub plugin state."""
        logger.debug("state rpc: get_hub_state")
        result = await self._rpc.call("state.get_hub_state", {}, timeout=self._timeout)
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_hub_state expected dict, got {type(result).__name__}"
            )
        return HubSnapshot.from_dict(result)

    async def set_hub_participation(self, enabled: bool) -> dict[str, Any]:
        """Ask the daemon to put its agent on the hub mesh or take it off."""
        logger.debug("state rpc: set_hub_participation enabled=%r", enabled)
        result = await self._rpc.call(
            "state.set_hub_participation", {"enabled": enabled}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.set_hub_participation expected dict, got {type(result).__name__}"
            )
        if result.get("error"):
            _raise_for_error(result)
        return result

    # === Processing ===

    async def get_processing_state(self) -> ProcessingSnapshot:
        """Fetch the daemon's LLM processing / queue / task state."""
        logger.debug("state rpc: get_processing_state")
        result = await self._rpc.call(
            "state.get_processing_state", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_processing_state expected dict, got {type(result).__name__}"
            )
        return ProcessingSnapshot.from_dict(result)

    async def is_provider_available(self) -> bool:
        """Ask the daemon whether it has a provider that can run a turn."""
        logger.debug("state rpc: is_provider_available")
        result = await self._rpc.call(
            "state.is_provider_available", {}, timeout=self._timeout
        )
        available = result.get("available") if isinstance(result, dict) else None
        if not isinstance(available, bool):
            raise TypeError("state.is_provider_available expected {available: bool}")
        return available

    # === System ===

    async def get_system_info(self) -> SystemInfoSnapshot:
        """Fetch the daemon's system info (cwd, git branch, pid, uptime)."""
        logger.debug("state rpc: get_system_info")
        result = await self._rpc.call(
            "state.get_system_info", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_system_info expected dict, got {type(result).__name__}"
            )
        return SystemInfoSnapshot.from_dict(result)

    # === Command catalog ===

    async def list_commands(self) -> list[dict[str, Any]]:
        """Fetch the daemon's visible slash-command catalog."""
        logger.debug("state rpc: list_commands")
        result = await self._rpc.call("state.list_commands", {}, timeout=self._timeout)
        if not isinstance(result, dict):
            raise TypeError(
                f"state.list_commands expected dict, got {type(result).__name__}"
            )
        commands = result.get("commands", [])
        if not isinstance(commands, list):
            raise TypeError("state.list_commands result missing 'commands' list")
        return commands

    async def open_generated_artifact(self, media_id: str) -> bool:
        """Ask the daemon to open a generated image in its active session."""
        logger.debug("state rpc: open_generated_artifact media_id=%s", media_id)
        result = await self._rpc.call(
            "state.open_generated_artifact",
            {"media_id": media_id},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                "state.open_generated_artifact expected dict, "
                f"got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return bool(result.get("opened", False))

    # === Writes (phase 4) ===

    async def set_active_profile(
        self,
        name: str,
        *,
        persist: bool = False,
        persist_local: bool = False,
        reload_profile: bool = False,
        model: str | None = None,
        effort: str | None = None,
    ) -> ProfileSnapshot:
        """Ask the daemon to switch profiles and return the new snapshot.

        The daemon wraps LocalStateService.set_active_profile, which waits
        for the request provider to reinitialize before replying. Native
        tool reload may continue in the background, but the next chat turn
        cannot race the provider switch.

        persist/persist_local mirror the legacy --save / --save --local
        flags: when true the daemon writes the profile values back to
        config (global or local).
        reload_profile asks the daemon to reload profile config before
        activation, which is required after client-side profile edits.
        model/effort carry the --model / --effort launch overrides; the
        daemon applies them in memory before activating.
        """
        logger.debug(
            "state rpc: set_active_profile name=%s persist=%s local=%s reload=%s model=%s effort=%s",
            name,
            persist,
            persist_local,
            reload_profile,
            model,
            effort,
        )
        payload: dict[str, Any] = {
            "name": name,
            "persist": bool(persist),
            "persist_local": bool(persist_local),
            "reload_profile": bool(reload_profile),
        }
        # Omit rather than send null: an older daemon rejects unknown keys but
        # tolerates their absence, so a mixed-version attach still switches
        # profiles instead of failing outright.
        if model:
            payload["model"] = model
        if effort is not None:
            payload["effort"] = effort  # "" is the model's own default: it clears an earlier pick
        result = await self._rpc.call(
            "state.set_active_profile",
            payload,
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.set_active_profile expected dict, got {type(result).__name__}"
            )
        # The handler returns either a ProfileSnapshot dict (on success) or
        # a {"error": "..."} envelope when the underlying ValueError is
        # caught (bad name). Honour the envelope by raising on the client.
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return ProfileSnapshot.from_dict(result)

    async def set_approval_mode(
        self, mode: str, persist: bool = True
    ) -> PermissionSnapshot:
        """Ask the daemon to change the approval mode and return the new snapshot.

        Accepts the same mode aliases as LocalStateService.set_approval_mode
        ("strict", "trust", etc.) -- the daemon handler does the mapping.
        With persist=False the daemon applies the mode to the session only.
        """
        logger.debug("state rpc: set_approval_mode mode=%s persist=%s", mode, persist)
        result = await self._rpc.call(
            "state.set_approval_mode",
            {"mode": mode, "persist": persist},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.set_approval_mode expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return PermissionSnapshot.from_dict(result)

    # === Agents (phase 4.5) ===

    async def get_active_agent(self) -> AgentSnapshot:
        """Fetch the daemon's active agent snapshot."""
        logger.debug("state rpc: get_active_agent")
        result = await self._rpc.call(
            "state.get_active_agent", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_active_agent expected dict, got {type(result).__name__}"
            )
        return AgentSnapshot.from_dict(result)

    async def list_agents(self) -> AgentListSnapshot:
        """Fetch the daemon's full agent registry."""
        logger.debug("state rpc: list_agents")
        result = await self._rpc.call("state.list_agents", {}, timeout=self._timeout)
        if not isinstance(result, dict):
            raise TypeError(
                f"state.list_agents expected dict, got {type(result).__name__}"
            )
        return AgentListSnapshot.from_dict(result)

    async def set_agent(self, name: str) -> AgentSnapshot:
        """Ask the daemon to switch agents and return the new snapshot."""
        logger.debug("state rpc: set_agent name=%s", name)
        result = await self._rpc.call(
            "state.set_agent", {"name": name}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.set_agent expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return AgentSnapshot.from_dict(result)

    async def reload_agent(self, name: str) -> AgentSnapshot:
        """Ask the daemon to reload the active agent's definition."""
        result = await self._rpc.call(
            "state.reload_agent", {"name": name}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.reload_agent expected dict, got {type(result).__name__}"
            )
        if result.get("error"):
            _raise_for_error(result)
        return AgentSnapshot.from_dict(result)

    async def clear_agent(self) -> AgentSnapshot:
        """Ask the daemon to clear the active agent."""
        logger.debug("state rpc: clear_agent")
        result = await self._rpc.call("state.clear_agent", {}, timeout=self._timeout)
        if not isinstance(result, dict):
            raise TypeError(
                f"state.clear_agent expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return AgentSnapshot.from_dict(result)

    # === Skills (phase 4.5) ===

    async def list_skills(self, agent_name: str = "") -> SkillListSnapshot:
        """Fetch the skill list for an agent (active agent if empty)."""
        logger.debug("state rpc: list_skills agent=%s", agent_name or "<active>")
        result = await self._rpc.call(
            "state.list_skills",
            {"agent_name": agent_name},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.list_skills expected dict, got {type(result).__name__}"
            )
        return SkillListSnapshot.from_dict(result)

    async def activate_skill(self, name: str) -> SkillListSnapshot:
        """Ask the daemon to load a skill onto the active agent."""
        logger.debug("state rpc: activate_skill name=%s", name)
        result = await self._rpc.call(
            "state.activate_skill", {"name": name}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.activate_skill expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return SkillListSnapshot.from_dict(result)

    async def deactivate_skill(self, name: str) -> SkillListSnapshot:
        """Ask the daemon to unload a skill from the active agent."""
        logger.debug("state rpc: deactivate_skill name=%s", name)
        result = await self._rpc.call(
            "state.deactivate_skill", {"name": name}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.deactivate_skill expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return SkillListSnapshot.from_dict(result)

    # === System prompt (phase 4.5) ===

    async def get_system_prompt(self) -> SystemPromptSnapshot:
        """Fetch the daemon's currently active system prompt."""
        logger.debug("state rpc: get_system_prompt")
        result = await self._rpc.call(
            "state.get_system_prompt", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_system_prompt expected dict, got {type(result).__name__}"
            )
        return SystemPromptSnapshot.from_dict(result)

    async def set_system_prompt(
        self, content: str, *, source: str = "file", path: str = ""
    ) -> SystemPromptSnapshot:
        """Install a new system prompt on the daemon via RPC.

        The client is expected to have already read the file content in
        its own cwd and passed the string here -- the daemon never
        touches the filesystem for this operation.
        """
        logger.debug(
            "state rpc: set_system_prompt source=%s path=%s size=%d",
            source,
            path,
            len(content or ""),
        )
        result = await self._rpc.call(
            "state.set_system_prompt",
            {"content": content, "source": source, "path": path},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.set_system_prompt expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return SystemPromptSnapshot.from_dict(result)

    # === Contexts (phase 4.5 step 6) ===

    async def list_contexts(
        self, *, include_archived: bool = False
    ) -> ContextListSnapshot:
        """Fetch the daemon's registry of conversation contexts."""
        logger.debug("state rpc: list_contexts include_archived=%s", include_archived)
        result = await self._rpc.call(
            "state.list_contexts",
            {"include_archived": bool(include_archived)},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.list_contexts expected dict, got {type(result).__name__}"
            )
        return ContextListSnapshot.from_dict(result)

    async def get_active_context(self) -> ConversationContext:
        """Fetch the daemon's currently live context snapshot."""
        logger.debug("state rpc: get_active_context")
        result = await self._rpc.call(
            "state.get_active_context", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_active_context expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return ConversationContext.from_dict(result)

    async def create_context(
        self,
        name: str,
        *,
        profile_name: str = "",
        agent_name: str = "",
        system_prompt: str = "",
    ) -> ConversationContext:
        """Ask the daemon to create a new context and return its snapshot."""
        logger.debug("state rpc: create_context name=%s", name)
        result = await self._rpc.call(
            "state.create_context",
            {
                "name": name,
                "profile_name": profile_name,
                "agent_name": agent_name,
                "system_prompt": system_prompt,
            },
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.create_context expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return ConversationContext.from_dict(result)

    async def attach_to_context(self, name: str) -> ConversationContext:
        """Switch the daemon's live context by name."""
        logger.debug("state rpc: attach_to_context name=%s", name)
        result = await self._rpc.call(
            "state.attach_to_context",
            {"name": name},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.attach_to_context expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            # The daemon distinguishes "not found" from "turn in progress"
            # in the error string; the client just raises ValueError for
            # both. Callers that care can inspect the message.
            _raise_for_error(result)
        return ConversationContext.from_dict(result)

    async def archive_context(self, name: str) -> ConversationContext:
        """Soft-delete a conversation context on the daemon."""
        logger.debug("state rpc: archive_context name=%s", name)
        result = await self._rpc.call(
            "state.archive_context",
            {"name": name},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.archive_context expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return ConversationContext.from_dict(result)

    # === Session management (phase 4.5 step 7) ===

    async def restart_session(self) -> ConversationSnapshot:
        """Ask the daemon to restart the conversation session."""
        logger.debug("state rpc: restart_session")
        result = await self._rpc.call(
            "state.restart_session", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.restart_session expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return ConversationSnapshot.from_dict(result)

    async def restart_agent(self) -> dict[str, Any]:
        """Ask the daemon to restart itself in place, keeping its conversation."""
        from kollabor_rpc import RpcMethodNotFound

        logger.debug("state rpc: restart_agent")
        try:
            result = await self._rpc.call("state.restart_agent", {}, timeout=self._timeout)
        except RpcMethodNotFound as e:
            # An agent started before this call existed cannot restart itself (#968).
            raise ValueError("this agent is too old to restart itself: quit it and start it again") from e
        if not isinstance(result, dict):
            raise TypeError(f"state.restart_agent expected dict, got {type(result).__name__}")
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return result

    # === MCP writes (phase 4.5 step 7) ===

    async def enable_mcp_server(self, name: str, *, persist: bool = True) -> McpSnapshot:
        """Ask the daemon to enable an MCP server."""
        logger.debug("state rpc: enable_mcp_server name=%r", name)
        result = await self._rpc.call(
            "state.enable_mcp_server", {"name": name, "persist": persist}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.enable_mcp_server expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return McpSnapshot.from_dict(result)

    async def disable_mcp_server(self, name: str) -> McpSnapshot:
        """Ask the daemon to disable an MCP server."""
        logger.debug("state rpc: disable_mcp_server name=%r", name)
        result = await self._rpc.call(
            "state.disable_mcp_server", {"name": name}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.disable_mcp_server expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return McpSnapshot.from_dict(result)

    async def _require_mcp_stop_confirmation(self, message: str) -> None:
        try:
            result = await self._rpc.call("state.mcp_stop_capabilities", {}, timeout=self._timeout)
        except RpcMethodNotFound:
            raise ValueError(message) from None
        if not isinstance(result, dict) or result.get("verified_stop") is not True:
            raise ValueError(message)

    async def disconnect_mcp_server(self, name: str) -> McpSnapshot:
        """Ask the daemon to disconnect an MCP server for this session."""
        logger.debug("state rpc: disconnect_mcp_server name=%r", name)
        await self._require_mcp_stop_confirmation("Agent could not confirm MCP disconnect")
        result = await self._rpc.call(
            "state.disconnect_mcp_server", {"name": name, "verify_stop": True}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.disconnect_mcp_server expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        if result.get("stop_confirmed") is not True:
            raise ValueError("Agent could not confirm MCP disconnect")
        return McpSnapshot.from_dict(result)

    async def disconnect_mcp_identity(self, name: str, identity: str, scope: str, operation_id: str) -> str:
        if (not isinstance(self._daemon_image, str)
                or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", self._daemon_image) is None):
            raise ValueError("Agent cannot confirm MCP connection stop")
        result = await self._rpc.call(
            "state.disconnect_mcp_identity",
            {"name": name, "identity": identity, "scope": scope, "operation_id": operation_id,
             "daemon_image": self._daemon_image}, timeout=self._timeout,
        )
        if (not isinstance(result, dict) or result.get("error") or result.get("status") not in ("stopped", "unrelated")
                or result.get("operation_id_confirmed") != operation_id or result.get("identity_confirmed") != identity
                or result.get("scope_confirmed") != scope
                or result.get("daemon_image_confirmed") != self._daemon_image):
            raise ValueError("Agent cannot confirm MCP connection stop")
        return result["status"]

    async def connect_mcp_server(self, name: str) -> McpSnapshot:
        result = await self._rpc.call("state.connect_mcp_server", {"name": name}, timeout=45)
        if not isinstance(result, dict):
            raise TypeError("Invalid MCP connection response")
        if result.get("error"):
            _raise_for_error(result)
        return McpSnapshot.from_dict(result)

    def _owned_attach_image(self) -> str:
        if (not isinstance(self._daemon_image, str)
                or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", self._daemon_image) is None):
            raise ValueError("Agent cannot confirm MCP attach")
        return self._daemon_image

    @staticmethod
    def _owned_attach_names(names: Any) -> bool:
        return (isinstance(names, list) and bool(names) and len(names) <= 128
                and all(isinstance(name, str) and name and len(name) <= 64 for name in names)
                and len(set(names)) == len(names))

    async def _owned_attach_call(
        self, method: str, params: dict[str, Any], *, operation: str | None = None, timeout: float | None = None,
    ) -> dict[str, Any]:
        image = self._owned_attach_image()
        if method != "reserve_mcp_attach" and (
            not isinstance(operation, str) or re.fullmatch(r"[0-9a-f]{64}", operation) is None
        ):
            raise ValueError("Agent cannot confirm MCP attach")
        result = await self._rpc.call(
            f"state.{method}", {**params, "daemon_image": image}, timeout=self._timeout if timeout is None else timeout,
        )
        if (not isinstance(result, dict) or result.get("error") or result.get("daemon_image_confirmed") != image
                or (operation is not None and result.get("operation_id_confirmed") != operation)):
            raise ValueError("Agent cannot confirm MCP attach")
        return result

    async def mcp_attach_capabilities(self) -> bool:
        image = self._owned_attach_image()
        try:
            result = await self._rpc.call(
                "state.mcp_attach_capabilities", {"daemon_image": image}, timeout=self._timeout,
            )
        except RpcMethodNotFound:
            return False
        if not isinstance(result, dict) or not isinstance(result.get("owned_attach"), bool):
            raise ValueError("Agent cannot confirm MCP attach")
        if result["owned_attach"] and result.get("daemon_image_confirmed") != image:
            raise ValueError("Agent cannot confirm MCP attach")
        return result["owned_attach"]

    async def reserve_mcp_attach(self, names: list[str]) -> str:
        if not self._owned_attach_names(names):
            raise ValueError("Invalid MCP server names")
        result = await self._owned_attach_call("reserve_mcp_attach", {"names": names})
        operation = result.get("operation_id")
        if (not isinstance(operation, str) or re.fullmatch(r"[0-9a-f]{64}", operation) is None
                or result.get("names_confirmed") != names):
            raise ValueError("Agent cannot confirm MCP attach")
        return operation

    async def begin_reserved_mcp_attach(self, operation: str, names: list[str]) -> str:
        if not self._owned_attach_names(names):
            raise ValueError("Invalid MCP server names")
        result = await self._owned_attach_call(
            "begin_reserved_mcp_attach", {"operation_id": operation, "names": names}, operation=operation,
        )
        if result.get("names_confirmed") != names:
            raise ValueError("Agent cannot confirm MCP attach")
        return operation

    async def attach_mcp_server(self, operation: str, name: str) -> None:
        if not isinstance(name, str) or not name or len(name) > 64:
            raise ValueError("Invalid MCP server name")
        result = await self._owned_attach_call(
            "attach_mcp_server", {"operation_id": operation, "name": name}, operation=operation, timeout=45,
        )
        if result.get("status") != "connected" or result.get("name_confirmed") != name:
            raise ValueError("Agent cannot confirm MCP attach")

    async def finish_mcp_attach(self, operation: str) -> None:
        result = await self._owned_attach_call(
            "finish_mcp_attach", {"operation_id": operation}, operation=operation,
        )
        if result.get("status") != "confirmed":
            raise ValueError("Agent cannot confirm MCP attach")

    @staticmethod
    def _owned_attach_conflicts(value: Any) -> bool:
        return (isinstance(value, list) and len(value) <= 128
                and all(isinstance(name, str) and name and len(name) <= 64 for name in value)
                and len(set(value)) == len(value))

    async def rollback_mcp_attach(self, operation: str) -> dict[str, list[str]]:
        result = await self._owned_attach_call(
            "rollback_mcp_attach", {"operation_id": operation}, operation=operation, timeout=45,
        )
        if not self._owned_attach_conflicts(result.get("conflicts")):
            raise ValueError("Agent cannot confirm MCP attach rollback")
        return {"conflicts": result["conflicts"]}

    async def get_mcp_attach_status(self, operation: str) -> dict[str, Any]:
        result = await self._owned_attach_call(
            "get_mcp_attach_status", {"operation_id": operation}, operation=operation,
        )
        status = result.get("status")
        if not isinstance(status, str) or status not in {
            "reserved", "pending", "cleanup_pending", "confirmed", "rolled_back", "expired", "unknown",
        }:
            raise ValueError("Agent cannot confirm MCP attach status")
        if status in {"rolled_back", "expired"}:
            if not self._owned_attach_conflicts(result.get("conflicts")):
                raise ValueError("Agent cannot confirm MCP attach status")
            return {"status": status, "conflicts": result["conflicts"]}
        return {"status": status}

    async def capture_mcp_overrides(self, names: list[str]) -> dict[str, dict[str, bool | None]]:
        result = await self._rpc.call("state.capture_mcp_overrides", {"names": names}, timeout=self._timeout)
        if isinstance(result, dict) and result.get("error"):
            _raise_for_error(result)
        if not isinstance(result, dict) or not isinstance(result.get("overrides"), dict):
            raise TypeError("Invalid MCP session settings response")
        overrides = result["overrides"]
        if set(overrides) != set(names) or any(
            not isinstance(value, dict) or set(value) != {"override", "connected"}
            or (value["override"] is not None and not isinstance(value["override"], bool))
            or not isinstance(value["connected"], bool)
            for value in overrides.values()
        ):
            raise TypeError("Invalid MCP session settings response")
        return overrides

    async def restore_mcp_overrides(self, overrides: dict[str, dict[str, bool | None]]) -> None:
        result = await self._rpc.call("state.restore_mcp_overrides", {"overrides": overrides}, timeout=self._timeout)
        if not isinstance(result, dict):
            raise TypeError("Invalid MCP session settings response")
        if result.get("error"):
            _raise_for_error(result)

    async def access_mcp_primitive(self, name: str, action: str, inputs: dict[str, Any]) -> dict[str, Any]:
        result = await self._rpc.call(
            "state.access_mcp_primitive", {"name": name, "action": action, "inputs": inputs}, timeout=165,
        )
        if not isinstance(result, dict):
            raise TypeError("Invalid MCP response")
        if result.get("error"):
            _raise_for_error(result)
        return result

    async def get_mcp_elicitations(self) -> list[dict[str, Any]]:
        result = await self._rpc.call("state.get_mcp_elicitations", {}, timeout=self._timeout)
        if not isinstance(result, dict):
            raise TypeError("Invalid MCP interaction response")
        if result.get("error"):
            _raise_for_error(result)
        requests = result.get("requests")
        if not isinstance(requests, list) or len(requests) > 16 or any(not isinstance(item, dict) for item in requests):
            raise TypeError("Invalid MCP interaction response")
        return requests

    async def respond_mcp_elicitation(self, name: str, request_id: str, action: str, content: Any) -> bool:
        result = await self._rpc.call(
            "state.respond_mcp_elicitation",
            {"name": name, "request_id": request_id, "action": action, "content": content},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError("Invalid MCP interaction response")
        if result.get("error"):
            _raise_for_error(result)
        if not isinstance(result.get("accepted"), bool):
            raise TypeError("Invalid MCP interaction response")
        return result["accepted"]

    async def begin_mcp_authorization(self, name: str) -> dict[str, Any]:
        result = await self._rpc.call(
            "state.begin_mcp_authorization", {"name": name}, timeout=45,
        )
        if not isinstance(result, dict):
            raise TypeError("Invalid MCP authorization response")
        if result.get("error") and result.get("error_code") == "mcp_ownership_changed":
            raise MCPConnectionOwnershipChanged("MCP credential ownership changed")
        if result.get("error"):
            _raise_for_error(result)
        return result

    async def begin_remote_mcp_authorization(self, name: str, callback_uri: str) -> dict[str, Any]:
        result = await self._rpc.call(
            "state.begin_remote_mcp_authorization", {"name": name, "callback_uri": callback_uri}, timeout=45
        )
        if not isinstance(result, dict):
            raise TypeError("Invalid MCP authorization response")
        if result.get("error"):
            _raise_for_error(result)
        return result

    async def _require_mcp_fenced_authorization(self) -> None:
        if (not isinstance(self._daemon_image, str)
                or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", self._daemon_image) is None):
            raise ValueError("Agent cannot confirm remote MCP recovery; restart the agent")
        try:
            result = await self._rpc.call("state.mcp_fenced_authorization_capabilities", {}, timeout=self._timeout)
        except RpcMethodNotFound:
            raise ValueError("Agent cannot confirm remote MCP recovery; restart the agent") from None
        if (not isinstance(result, dict) or result.get("fenced_authorization") is not True
                or result.get("daemon_image_confirmed") != self._daemon_image):
            raise ValueError("Agent cannot confirm remote MCP recovery; restart the agent")

    async def begin_fenced_remote_mcp_authorization(
        self, name: str, callback_uri: str, operation_id: str, endpoint_identity: str, recovery_scope: str,
    ) -> dict[str, Any]:
        await self._require_mcp_fenced_authorization()
        result = await self._rpc.call(
            "state.begin_fenced_remote_mcp_authorization",
            {"name": name, "callback_uri": callback_uri, "operation_id": operation_id,
             "daemon_image": self._daemon_image, "endpoint_identity": endpoint_identity,
             "recovery_scope": recovery_scope}, timeout=45,
        )
        if (not isinstance(result, dict) or result.get("error") or result.get("attempt_id") != operation_id
                or result.get("operation_id_confirmed") != operation_id
                or result.get("daemon_image_confirmed") != self._daemon_image
                or result.get("endpoint_identity_confirmed") != endpoint_identity
                or result.get("recovery_scope_confirmed") != recovery_scope):
            raise ValueError("Agent could not confirm remote MCP authorization")
        return result

    async def fenced_mcp_recovery_scope(self) -> str:
        await self._require_mcp_fenced_authorization()
        result = await self._rpc.call(
            "state.fenced_mcp_recovery_scope", {"daemon_image": self._daemon_image}, timeout=self._timeout,
        )
        if (not isinstance(result, dict) or result.get("error")
                or result.get("daemon_image_confirmed") != self._daemon_image
                or not isinstance(result.get("recovery_scope"), str)
                or re.fullmatch(r"[0-9]{1,32}:[0-9]{1,32}", result["recovery_scope"]) is None):
            raise ValueError("Agent could not confirm MCP recovery storage")
        return result["recovery_scope"]

    async def fenced_mcp_server_identity(self, name: str) -> str:
        await self._require_mcp_fenced_authorization()
        result = await self._rpc.call(
            "state.fenced_mcp_server_identity", {"name": name, "daemon_image": self._daemon_image},
            timeout=self._timeout,
        )
        if (not isinstance(result, dict) or result.get("error")
                or result.get("daemon_image_confirmed") != self._daemon_image
                or not isinstance(result.get("endpoint_identity"), str)
                or re.fullmatch(r"[a-f0-9]{64}", result["endpoint_identity"]) is None):
            raise ValueError("Agent could not confirm MCP server identity")
        return result["endpoint_identity"]

    async def complete_fenced_remote_mcp_authorization(
        self, name: str, operation_id: str, endpoint_identity: str, state: str,
        issuer: str | None, code: str | None, error: str | None,
    ) -> dict[str, Any]:
        await self._require_mcp_fenced_authorization()
        result = await self._rpc.call(
            "state.complete_fenced_remote_mcp_authorization",
            {"name": name, "operation_id": operation_id, "endpoint_identity": endpoint_identity,
             "daemon_image": self._daemon_image, "state": state, "issuer": issuer, "code": code, "error": error},
            timeout=65,
        )
        if isinstance(result, dict) and result.get("error_code") == "invalid_mcp_callback":
            raise InvalidRemoteMCPCallback("Invalid remote MCP authorization response")
        if (not isinstance(result, dict) or result.get("error") or result.get("status") not in ("connected", "denied")
                or result.get("operation_id_confirmed") != operation_id
                or result.get("daemon_image_confirmed") != self._daemon_image
                or result.get("endpoint_identity_confirmed") != endpoint_identity):
            raise ValueError("Agent could not confirm remote MCP authorization completion")
        return result

    async def abandon_fenced_remote_mcp_authorization(self, name: str | None, operation_id: str) -> None:
        await self._require_mcp_fenced_authorization()
        result = await self._rpc.call(
            "state.abandon_fenced_remote_mcp_authorization",
            {"name": name, "operation_id": operation_id, "daemon_image": self._daemon_image},
            timeout=self._timeout,
        )
        if (not isinstance(result, dict) or result.get("error") or result.get("status") != "abandoned"
                or result.get("operation_id_confirmed") != operation_id
                or result.get("daemon_image_confirmed") != self._daemon_image):
            raise ValueError("Agent could not confirm remote MCP authorization cleanup")

    async def complete_remote_mcp_authorization(
        self, name: str, attempt_id: str, state: str, issuer: str | None,
        code: str | None, error: str | None,
    ) -> dict[str, Any]:
        result = await self._rpc.call(
            "state.complete_remote_mcp_authorization",
            {"name": name, "attempt_id": attempt_id, "state": state, "issuer": issuer, "code": code, "error": error},
            timeout=65,
        )
        if not isinstance(result, dict):
            raise TypeError("Invalid MCP authorization response")
        if result.get("error_code") == "invalid_mcp_callback":
            raise InvalidRemoteMCPCallback("Invalid remote MCP authorization response")
        if result.get("error"):
            _raise_for_error(result)
        return result

    async def mcp_authorization_status(self, name: str, attempt_id: str) -> str:
        result = await self._rpc.call(
            "state.mcp_authorization_status", {"name": name, "attempt_id": attempt_id}, timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError("Invalid MCP authorization response")
        if result.get("error"):
            _raise_for_error(result)
        return str(result.get("status", "expired"))

    async def cancel_mcp_authorization(self, name: str, attempt_id: str) -> None:
        result = await self._rpc.call(
            "state.cancel_mcp_authorization", {"name": name, "attempt_id": attempt_id}, timeout=self._timeout,
        )
        if isinstance(result, dict) and result.get("error"):
            _raise_for_error(result)

    async def abandon_mcp_authorization_start(self, name: str, attempt_id: str) -> None:
        await self._require_mcp_stop_confirmation("Agent could not confirm MCP authorization cleanup")
        result = await self._rpc.call(
            "state.abandon_mcp_authorization_start", {"name": name, "attempt_id": attempt_id, "verify_stop": True},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError("Invalid MCP authorization response")
        if result.get("error"):
            _raise_for_error(result)
        if result.get("status") != "abandoned" or result.get("stop_confirmed") is not True:
            raise ValueError("Agent could not confirm MCP authorization cleanup")

    async def test_mcp_server(self, name: str) -> dict[str, Any]:
        """Ask the daemon for an MCP server's status dict.

        The shape matches MCPManager.get_server_status (found / enabled /
        connected / tool_count / optional error) so the command handler
        can render it identically whether state came from local or remote.
        """
        logger.debug("state rpc: test_mcp_server name=%r", name)
        result = await self._rpc.call(
            "state.test_mcp_server", {"name": name}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.test_mcp_server expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            # Only raise if found=False or error indicates "server not found".
            # Otherwise the status dict may legitimately include an "error"
            # key describing a connection problem, which the caller renders
            # as a diagnostic.
            if not result.get("found", True):
                _raise_for_error(result)
        return result

    async def get_mcp_tools(
        self, server_filter: str | None = None
    ) -> dict[str, list[dict[str, Any]]]:
        """Ask the daemon for MCP tools grouped by server."""
        logger.debug("state rpc: get_mcp_tools filter=%r", server_filter)
        params: dict[str, Any] = {}
        if server_filter is not None:
            params["server_filter"] = server_filter
        result = await self._rpc.call(
            "state.get_mcp_tools", params, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_mcp_tools expected dict, got {type(result).__name__}"
            )
        # The daemon wraps the payload under "tools" so the envelope can
        # carry metadata later. Unwrap defensively.
        tools = result.get("tools", result)
        if not isinstance(tools, dict):
            return {}
        normalized: dict[str, list[dict[str, Any]]] = {}
        for server_name, server_tools in tools.items():
            if isinstance(server_tools, list):
                normalized[str(server_name)] = [
                    dict(t) for t in server_tools if isinstance(t, dict)
                ]
        return normalized

    # The agent starts one server after the other and waits up to 15 s for each answer, so this ends only a hang.
    MCP_RELOAD_TIMEOUT: float = 1200.0

    async def reload_mcp_servers(self) -> dict[str, Any]:
        """Ask the daemon to hot-reload MCP config and reconnect servers."""
        logger.debug("state rpc: reload_mcp_servers")
        result = await self._rpc.call(
            "state.reload_mcp_servers", {}, timeout=max(self._timeout, self.MCP_RELOAD_TIMEOUT)
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.reload_mcp_servers expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return result

    # === Permission writes + project reads (phase 4.5 step 7) ===

    async def clear_session_approvals(self) -> PermissionSnapshot:
        """Ask the daemon to clear session-scoped approvals."""
        logger.debug("state rpc: clear_session_approvals")
        result = await self._rpc.call(
            "state.clear_session_approvals", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.clear_session_approvals expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return PermissionSnapshot.from_dict(result)

    async def clear_project_approvals(self) -> PermissionSnapshot:
        """Ask the daemon to clear project-scoped approvals."""
        logger.debug("state rpc: clear_project_approvals")
        result = await self._rpc.call(
            "state.clear_project_approvals", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.clear_project_approvals expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return PermissionSnapshot.from_dict(result)

    async def list_project_approvals(self) -> list[str]:
        """Ask the daemon for the project-scoped approval list."""
        logger.debug("state rpc: list_project_approvals")
        result = await self._rpc.call(
            "state.list_project_approvals", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.list_project_approvals expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        approvals = result.get("approvals", [])
        if not isinstance(approvals, list):
            return []
        return [str(key) for key in approvals]

    # === Hub reads (phase 4.5 step 8) ===

    async def get_hub_status_text(self) -> str:
        """Ask the daemon for the /hub status text rendering."""
        logger.debug("state rpc: get_hub_status_text")
        result = await self._rpc.call(
            "state.get_hub_status_text", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_hub_status_text expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        text = result.get("text", "")
        return str(text)

    async def get_hub_whoami_text(self) -> str:
        """Ask the daemon for the /hub whoami text rendering."""
        logger.debug("state rpc: get_hub_whoami_text")
        result = await self._rpc.call(
            "state.get_hub_whoami_text", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_hub_whoami_text expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return str(result.get("text", ""))

    async def get_hub_work_text(self) -> str:
        """Ask the daemon for the /hub work text rendering."""
        logger.debug("state rpc: get_hub_work_text")
        result = await self._rpc.call(
            "state.get_hub_work_text", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.get_hub_work_text expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return str(result.get("text", ""))

    # === Hub writes (phase 4.6 — attach mode msg/broadcast) ===

    async def hub_enroll(self, domain: str, code: str) -> dict[str, str]:
        """Submit enrollment through the daemon without a slash-command string."""
        result = await self._rpc.call(
            "state.hub_enroll",
            {"domain": domain, "code": code},
            timeout=max(self._timeout, 90.0),
        )
        checked = enrollment_result(result, allow_failed=True)
        if checked is None:
            raise ValueError("daemon connect enrollment failed")
        return checked

    async def hub_enroll_status(self, receipt_id: str) -> dict[str, str]:
        """Where a submitted join request stands, asked of the daemon."""
        result = await self._rpc.call(
            "state.hub_enroll_status",
            {"receipt_id": receipt_id},
            timeout=self._timeout,
        )
        checked = enrollment_result(result, allow_failed=True)
        if checked is None:
            raise ValueError("daemon connect request status failed")
        return checked

    async def hub_enrollment_offer(self, domain: str) -> dict[str, str]:
        """Create an offer through the daemon for the private connect view."""
        result = await self._rpc.call(
            "state.hub_enrollment_offer",
            {"domain": domain},
            timeout=max(self._timeout, 90.0),
        )
        if isinstance(result, dict) and result.get("reason"):
            return offer_failure(result)  # a refusal the person can act on (#355)
        if not isinstance(result, dict) or result.get("error"):
            raise ValueError("daemon connect offer failed")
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
        raise ValueError("daemon connect offer failed")

    async def hub_connect_snapshot(self) -> dict[str, Any]:
        """The daemon's Connect screen data; the caller validates its shape."""
        result = await self._rpc.call(
            "state.hub_connect_snapshot", {}, timeout=max(self._timeout, 30.0)
        )
        if (
            not isinstance(result, dict)
            or result.get("error")
            or not isinstance(result.get("snapshot"), dict)
        ):
            raise ValueError("daemon connect screen failed")
        return result["snapshot"]

    async def hub_connect_decide(self, enrollment_id: str, decision: str) -> str:
        """Accept or reject one join request on the daemon; "" when decided."""
        result = await self._rpc.call(
            "state.hub_connect_decide",
            {"enrollment_id": enrollment_id, "decision": decision},
            timeout=max(self._timeout, 30.0),
        )
        if (
            not isinstance(result, dict)
            or result.get("error")
            or not isinstance(result.get("reason"), str)
        ):
            raise ValueError("daemon connect decision failed")
        return _screen_text(result["reason"])

    async def hub_knocks(self, action: str, args: dict[str, Any]) -> dict[str, Any]:
        """One knock action on the daemon; the caller validates the answer."""
        result = await self._rpc.call(
            "state.hub_knocks",
            {"action": action, "args": args},
            timeout=max(self._timeout, 45.0),
        )
        if isinstance(result, dict) and isinstance(result.get("text"), str):
            return {"text": _screen_text(result["text"])}
        if isinstance(result, dict) and isinstance(result.get("snapshot"), dict):
            return {"snapshot": result["snapshot"]}
        raise ValueError("daemon knock action failed")

    # panel_action can wait on a provider (the setup connection test is
    # bounded at 25 s), so it outlasts DEFAULT_TIMEOUT.
    PANEL_ACTION_TIMEOUT: float = 40.0
    PANEL_ACTION_TIMEOUTS: dict[str, float] = {"apps": 630.0, "apps-install": 630.0}
    PANEL_DESCRIBE_TIMEOUTS: dict[str, float] = {"apps-registry": 45.0, "apps-install": 45.0}

    async def get_panel(
        self, name: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        result = await self._rpc.call(
            "state.get_panel",
            {"name": name, "params": params or {}},
            timeout=max(self._timeout, self.PANEL_DESCRIBE_TIMEOUTS.get(name, 0.0)),
        )
        return _panel_answer(result, "panel")

    async def panel_action(
        self, name: str, action: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        result = await self._rpc.call(
            "state.panel_action",
            {"name": name, "action": action, "payload": payload or {}},
            timeout=max(self._timeout, self.PANEL_ACTION_TIMEOUTS.get(name, self.PANEL_ACTION_TIMEOUT)),
        )
        return _panel_answer(result, "result")

    # Terminal polls need short deadlines. Other Code responses can approach the 16 MiB RPC frame limit and
    # traverse a base64-encoded, rate-limited device tunnel; allow time for the full frame plus contention.
    CODE_CALL_TIMEOUT: float = 40.0
    BULK_CODE_CALL_TIMEOUT: float = 1200.0

    async def code_call(self, op: str, params: dict[str, Any]) -> dict[str, Any]:
        timeout = max(
            self._timeout, self.CODE_CALL_TIMEOUT if op.startswith("terminal.") else self.BULK_CODE_CALL_TIMEOUT
        )
        result = await self._rpc.call(
            "state.code_call", {"op": op, "params": params}, timeout=timeout
        )
        answer = result.get("answer") if isinstance(result, dict) else None
        if (
            not isinstance(answer, dict)
            or not isinstance(answer.get("status"), int)
            or not isinstance(answer.get("body"), dict)
        ):
            # A daemon that outlived an update answers in a shape this engine does not know (compare #955).
            raise ValueError("daemon code call failed")
        return answer

    async def hub_connect(self, command: str) -> str:
        result = await self._rpc.call(
            "state.hub_connect", {"command": command}, timeout=max(self._timeout, 50.0)
        )
        if not isinstance(result, dict) or result.get("error"):
            # The daemon's reason (e.g. the discovery address_denied hint)
            # surfaces here so attached windows and pipe output can show it.
            detail = (
                str(result.get("error"))
                if isinstance(result, dict) and result.get("error")
                else "daemon beacon command failed"
            )
            raise ValueError(detail)
        return str(result.get("text", ""))

    async def hub_send_msg(
        self, target: str, content: str, *, input_source: str | None = None
    ) -> str:
        """Ask the daemon to send a hub message to a specific agent."""
        logger.debug("state rpc: hub_send_msg target=%r", target)
        result = await self._rpc.call(
            "state.hub_send_msg",
            {
                "target": target,
                "content": content,
                **({"input_source": input_source} if input_source is not None else {}),
            },
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.hub_send_msg expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return str(result.get("text", ""))

    async def list_hub_agents(self) -> list[dict[str, Any]]:
        """Ask the daemon for online and runnable Hub identities."""
        logger.debug("state rpc: list_hub_agents")
        result = await self._rpc.call(
            "state.list_hub_agents", {}, timeout=self._timeout
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.list_hub_agents expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        agents = result.get("agents", [])
        return agents if isinstance(agents, list) else []

    async def send_hub_user_message(self, target: str, content: str) -> str:
        """Ask the daemon to send a direct human-origin Hub message."""
        logger.debug("state rpc: send_hub_user_message target=%r", target)
        result = await self._rpc.call(
            "state.send_hub_user_message",
            {"target": target, "content": content},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.send_hub_user_message expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return str(result.get("text", ""))

    async def hub_broadcast(self, content: str, force: bool = False) -> str:
        """Ask the daemon to broadcast a hub message to all agents."""
        logger.debug("state rpc: hub_broadcast")
        result = await self._rpc.call(
            "state.hub_broadcast",
            {"content": content, "force": force},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.hub_broadcast expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return str(result.get("text", ""))

    # === Resume (phase 4.5 step 7) ===

    async def send_message(
        self,
        message: Any,
        *,
        request_id: str | None = None,
        thread_id: str | None = None,
        origin_context: dict[str, Any] | None = None,
        input_source: str | None = None,
        prompt_context: str | None = None,
        private_goal_reply: bool = False,
        private_goal_reply_id: str | None = None,
        goal_conversation_uid: str | None = None,
    ) -> dict[str, Any]:
        """Submit a user turn to the daemon. Returns once accepted, not done."""
        logger.debug(
            "state rpc: send_message len=%d",
            len(str(message or "")),
        )
        result = await self._rpc.call(
            "state.send_message",
            {
                "message": message,
                "request_id": request_id,
                "thread_id": thread_id,
                "origin_context": origin_context,
                **({"prompt_context": prompt_context} if prompt_context is not None else {}),
                **({"private_goal_reply": True, "private_goal_reply_id": private_goal_reply_id,
                    "goal_conversation_uid": goal_conversation_uid} if private_goal_reply else {}),
                **({"input_source": input_source} if input_source is not None else {}),
            },
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.send_message expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return result

    async def send_message_batch(
        self,
        messages: list[dict[str, Any]],
        *,
        expected_active_request_ids: tuple[str, ...],
        on_attempt: Any = None,
        on_admission: Any = None,
    ) -> dict[str, Any]:
        """Admit a forced message batch through the daemon's queue gate."""
        if not isinstance(messages, list) or not messages:
            return {
                "accepted": False,
                "complete": False,
                "accepted_count": 0,
                "reason": "invalid_force_batch",
                "results": [],
            }
        # The daemon performs admission atomically; conservatively mark every
        # member as attempted so cancellation of this RPC retains each request
        # ID for event handover and avoids resubmission.
        if on_attempt is not None:
            for index in range(len(messages)):
                on_attempt(index)
        result = await self._rpc.call(
            "state.send_message_batch",
            {
                "messages": messages,
                "expected_active_request_ids": list(expected_active_request_ids),
            },
            # The daemon's forced native stop may take up to 35 seconds.
            timeout=max(self._timeout, 45.0),
        )
        if not isinstance(result, dict):
            raise TypeError("state.send_message_batch expected a result dict")
        if result.get("error"):
            _raise_for_error(result)
        raw_results = result.get("results")
        if on_admission is not None and isinstance(raw_results, list):
            for index, item in enumerate(raw_results[: len(messages)]):
                if isinstance(item, dict):
                    on_admission(index, item)
        return result

    async def cancel_current_request(self, voice_turn_id: str | None = None) -> dict[str, Any]:
        """Ask the daemon to cancel the currently processing LLM request (with
        `voice_turn_id`, only while that voice turn is the one running)."""
        logger.debug("state rpc: cancel_current_request")
        result = await self._rpc.call(
            "state.cancel_current_request",
            {"voice_turn_id": voice_turn_id} if voice_turn_id else {},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.cancel_current_request expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return result

    async def resume_conversation(self, session_id: str) -> dict[str, Any]:
        """Ask the daemon to resume a saved conversation by id.

        Returns the metadata dict shape documented on the interface:
        old/new session ids, message count, display header + success
        message, and the list of rendered messages.
        """
        logger.debug("state rpc: resume_conversation id=%r", session_id)
        result = await self._rpc.call(
            "state.resume_conversation",
            {"session_id": session_id},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.resume_conversation expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return result

    async def branch_conversation(
        self, session_id: str, branch_index: int
    ) -> dict[str, Any]:
        """Ask the daemon to create and activate a saved-session branch."""
        logger.debug(
            "state rpc: branch_conversation id=%r index=%r", session_id, branch_index
        )
        result = await self._rpc.call(
            "state.branch_conversation",
            {"session_id": session_id, "branch_index": branch_index},
            timeout=self._timeout,
        )
        if not isinstance(result, dict):
            raise TypeError(
                f"state.branch_conversation expected dict, got {type(result).__name__}"
            )
        if "error" in result and result.get("error"):
            _raise_for_error(result)
        return result
