"""StateService protocol - the single abstraction for reading and writing
daemon state.

LocalStateService (in-process) and RemoteStateService (RPC-backed) both
implement this protocol. Commands and widgets depend on the protocol,
never on a specific implementation, so code works identically in local
mode and attach mode.

Phase 2 includes only conversation and save methods. Phase 3 will add
profile/permissions/mcp/hub read methods. Phase 4 will add write methods.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from .context import ContextListSnapshot, ConversationContext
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

OFFER_FAILED = "connect offer could not be created"
ACP_CONVERSATION_BUSY = "ACP startup or profile change is in progress; retry when ready"
ACP_HARNESS_UNAVAILABLE = "ACP harness unavailable; retry when ready"


class ProfileActivationError(ValueError):
    """Provider startup failed while switching profiles.

    This typed error lets setup distinguish a failed provider activation from
    a state-service transport failure, which may still use its legacy fallback.
    """

    ERROR_CODE = "profile_activation_failed"

    def __init__(self, *, previous_profile_restored: bool) -> None:
        self.previous_profile_restored = bool(previous_profile_restored)
        if self.previous_profile_restored:
            message = "provider activation failed; previous profile was restored"
        else:
            message = "provider activation failed; previous profile restoration failed"
        super().__init__(message)


def offer_failure(result: Any = None) -> dict[str, str]:
    """A failed join-code offer, keeping a refusal ``reason`` a person can act on.

    The reason is the network's own line (``NetworkControl.admit_refusal``,
    e.g. "Only your main device can add new devices. Make the code on mac."),
    never exception text, so no join code can ride along (issue #355).
    """
    reason = result.get("reason") if isinstance(result, dict) else None
    if isinstance(reason, str) and reason and len(reason) <= 300 and reason.isprintable():
        return {"error": OFFER_FAILED, "reason": reason}
    return {"error": OFFER_FAILED}


def enrollment_result(
    result: Any, *, allow_failed: bool = False
) -> dict[str, str] | None:
    """The bounded, printable result of a join call, or None if it is off-shape.

    Shared by the daemon, its RPC handler and the attached window so all three
    accept exactly the same thing. ``detail`` is the one line the joining
    device shows once approved (`joined <network> as <device>. trust:
    <level>`); it is display text only, never a key or an id.
    """
    if not isinstance(result, dict) or result.get("error"):
        return None
    status = result.get("status")
    receipt_id = result.get("receipt_id")
    if (
        status == "pending"
        and isinstance(receipt_id, str)
        and 1 <= len(receipt_id) <= 128
    ):
        return {"status": "pending", "receipt_id": receipt_id}
    if status == "approved":
        approved = {"status": "approved"}
        detail = result.get("detail")
        if isinstance(detail, str) and 0 < len(detail) <= 200 and detail.isprintable():
            approved["detail"] = detail
        # The line about settings and logins. "" is an answer: the daemon still
        # waits for the primary's name, so the window must not guess one.
        note = result.get("note")
        if isinstance(note, str) and len(note) <= 200 and note.isprintable():
            approved["note"] = note
        # What the person checks after joining: the founder machine's short
        # fingerprint and the one-machine warning (plain display strings).
        for extra, limit in (("founder_fingerprint", 32), ("warning", 200)):
            value = result.get(extra)
            if isinstance(value, str) and 0 < len(value) <= limit and value.isprintable():
                approved[extra] = value
        return approved
    if allow_failed and status == "failed":
        failed = {"status": "failed"}
        # Why it failed: one line of display text, never a key or an id.
        reason = result.get("reason")
        if isinstance(reason, str) and 0 < len(reason) <= 200 and reason.isprintable():
            failed["reason"] = reason
        return failed
    if status == "rejected":
        return {"status": status}
    return None


@runtime_checkable
class StateService(Protocol):
    """The unified state access protocol.

    All methods are async so that remote implementations can await RPC calls
    without imposing sync constraints on callers. Local implementations
    should wrap sync reads in plain `async def` even if they don't await
    anything internally.
    """

    # === Conversation ===

    async def get_conversation(
        self, since: int | None = None, anchor: str | None = None,
        expected_conversation_uid: str | None = None,
    ) -> ConversationSnapshot:
        """Return the current conversation history as a snapshot.

        A caller that keeps a copy passes how many messages it holds
        (``since``) and the ``anchor`` the last snapshot carried, and gets only
        the rest while its copy still matches (ConversationSnapshot.tail).

        Used by /save and any other command that needs the full message list.
        The snapshot is a point-in-time copy; subsequent calls may return
        different data if the conversation is ongoing.
        """
        ...

    async def save_conversation(self, format: str = "transcript") -> str:
        """Format and return the conversation as a string.

        Args:
            format: One of "transcript", "markdown", "jsonl", "raw".

        Returns:
            The formatted conversation as a string. The CALLER is responsible
            for choosing a destination (clipboard, local file, project snapshots
            dir) and writing the bytes. This split exists because destinations
            are client-side context - even in attach mode, the file system or
            clipboard the user wants to save to is the client's.

        Raises:
            ValueError: if the format is not recognized.
        """
        ...

    # === Session stats ===

    async def get_session_stats(self) -> SessionStats:
        """Return current LLM session statistics.

        Used by status widgets that show message count and token usage.
        """
        ...

    # === Context compaction ===

    async def get_context_compaction_snapshot(self) -> ContextCompactionSnapshot:
        """Return current context usage and compaction-policy status."""
        ...

    async def set_context_threshold(
        self, tokens: int | None, scope: str
    ) -> ContextCompactionSnapshot:
        """Set or clear the running session's context threshold."""
        ...


    # === Profile ===

    async def get_active_profile(self) -> ProfileSnapshot:
        """Return the currently active LLM profile."""
        ...

    async def list_profiles(self) -> ProfileListSnapshot:
        """Return the full profile registry with the active one marked."""
        ...

    async def list_model_choices(self, refresh: bool = False) -> dict[str, Any]:
        """The web UI model picker's rows for this daemon's own profiles (#2296)."""
        ...

    # === Permissions ===

    async def get_permission_state(self) -> PermissionSnapshot:
        """Return the current tool permission manager state."""
        ...

    # === MCP ===

    async def get_mcp_state(self) -> McpSnapshot:
        """Return the current MCP server/tool state."""
        ...

    async def get_mcp_server_details(self) -> dict[str, Any]:
        """Return optional capability, authorization and tool-label metadata."""
        ...

    async def mcp_attach_capabilities(self) -> bool:
        """Report whether owned attach operations are available."""
        ...

    async def reserve_mcp_attach(self, names: list[str]) -> str:
        """Reserve a bounded token before taking an attach snapshot."""
        ...

    async def begin_reserved_mcp_attach(self, operation: str, names: list[str]) -> str:
        """Capture the attach snapshot once for a reserved token."""
        ...

    async def attach_mcp_server(self, operation: str, name: str) -> None:
        """Attach one server under the reserved operation."""
        ...

    async def finish_mcp_attach(self, operation: str) -> None:
        """Confirm a completed attach or acknowledge its earlier confirmation."""
        ...

    async def rollback_mcp_attach(self, operation: str) -> dict[str, list[str]]:
        """Restore operation-owned state and report conflicts."""
        ...

    async def get_mcp_attach_status(self, operation: str) -> dict[str, Any]:
        """Return bounded evidence of an attach outcome."""
        ...

    async def capture_mcp_overrides(self, names: list[str]) -> dict[str, dict[str, bool | None]]:
        """Capture session-only settings without exposing server secrets."""
        ...

    async def restore_mcp_overrides(self, overrides: dict[str, dict[str, bool | None]]) -> None:
        """Restore captured session-only settings without changing global config."""
        ...

    async def access_mcp_primitive(self, name: str, action: str, inputs: dict[str, Any]) -> dict[str, Any]:
        """Access one explicitly selected server resource or prompt."""
        ...

    async def get_mcp_elicitations(self) -> list[dict[str, Any]]:
        """List ephemeral input requests owned by this session's live connections."""
        ...

    async def respond_mcp_elicitation(self, name: str, request_id: str, action: str, content: Any) -> bool:
        """Answer one still-pending input request without persisting its contents."""
        ...

    # === Hub ===

    async def get_hub_state(self) -> HubSnapshot:
        """Return the current hub plugin identity + roster state."""
        ...

    async def set_hub_participation(self, enabled: bool) -> dict[str, Any]:
        """Put this agent on the hub mesh, or take it off (solo), live.

        Returns ``{"hub": enabled}``. Raises ValueError when the daemon
        runs no hub.
        """
        ...

    async def get_goal_state(self) -> dict[str, Any]:
        """Return persisted goal identity for the current conversation."""
        ...

    # === Processing ===

    async def get_processing_state(self) -> ProcessingSnapshot:
        """Return the current LLM processing / queue / task state."""
        ...

    async def is_provider_available(self) -> bool:
        """Whether this daemon has a provider that can run a turn."""
        ...

    # === System ===

    async def get_system_info(self) -> SystemInfoSnapshot:
        """Return daemon-level system info (cwd, git branch, pid, uptime)."""
        ...

    # === Command catalog ===

    async def list_commands(self) -> list[dict[str, Any]]:
        """Return visible slash-command metadata for interactive clients."""
        ...

    async def get_panel(
        self, name: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Describe one panel (``kollabor.panels``) as plain data.

        Raises ``PanelError`` (``.status``, ``.errors``) for an unknown panel or
        a request the panel cannot serve.
        """
        ...

    async def panel_action(
        self, name: str, action: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Run one panel action; returns ``{ok, message, errors, panel, open}``.

        Raises ``PanelError`` like ``get_panel``. Payloads can hold secrets: never
        log them.
        """
        ...

    async def code_call(self, op: str, params: dict[str, Any]) -> dict[str, Any]:
        """Run one code-editor operation (files, git or terminal) in this daemon's folder (#987).

        ``op`` is one of ``kollabor.code_service.OPS``. Returns ``{"status": int, "body": dict}``, the HTTP answer the
        engine passes on. A remote service asks the daemon it is connected to, so the folder, git and shell are the
        remote computer's. Params can hold file contents and terminal input: never log them.
        """
        ...

    async def open_generated_artifact(self, media_id: str) -> bool:
        """Open a session-private generated image by opaque media ID.

        The operation belongs to the daemon's active session in attach mode;
        clients must not try to resolve the artifact against their shadow
        ``llm_service``.
        """
        ...

    # === Writes (phase 4) ===
    #
    # Writes are synchronous from the caller's perspective: the user
    # initiates an action, expects it to complete, and sees confirmation.
    # They go straight to the daemon (no client-side cache). Each returns
    # the NEW snapshot reflecting the post-write state so callers can
    # display an updated view without a follow-up read.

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
        """Switch to a different LLM profile by name.

        Args:
            name: Profile name registered in the profile manager.
            persist: If True, also persist the profile to config (mirrors
                the legacy --save flag). Default False.
            persist_local: If True with persist, save to local project
                config instead of global (mirrors --save --local).
            reload_profile: If True, reload profile config before activation.
                Use this after a profile was created or edited by another
                process (for example the attached client).
            model: Optional model id applied to the profile before it is
                activated (`--model`). In-memory only regardless of persist.
            effort: Optional reasoning effort applied the same way
                (`--effort`), validated against EFFORT_LEVELS by the caller.

        Returns:
            ProfileSnapshot of the newly-active profile.

        Raises:
            ValueError: if the profile name doesn't exist.
        """
        ...

    async def set_approval_mode(
        self, mode: str, persist: bool = True
    ) -> PermissionSnapshot:
        """Change the tool permission approval mode.

        Args:
            mode: One of "DEFAULT", "CONFIRM_ALL", "AUTO_APPROVE_EDITS",
                "TRUST_ALL". Case-insensitive; aliases "strict" and "trust"
                are accepted for backward compatibility.
            persist: If False the change applies to this session only and
                the saved default in the config is left alone.

        Returns:
            PermissionSnapshot reflecting the updated mode.

        Raises:
            ValueError: if the mode name is not recognized.
        """
        ...

    # === Agents (phase 4.5) ===

    async def get_active_agent(self) -> AgentSnapshot:
        """Return the currently active agent as a snapshot.

        Returns an empty AgentSnapshot (name="") when no agent is active.
        """
        ...

    async def list_agents(self) -> AgentListSnapshot:
        """Return the full agent registry with the active one marked."""
        ...

    async def set_agent(self, name: str) -> AgentSnapshot:
        """Switch to a different agent by name.

        The daemon resolves the agent, swaps in its system prompt, default
        skills, and preferred profile (if set), and rebuilds the active
        system prompt. New requests use the switched agent.

        Args:
            name: Agent name from the agent registry.

        Returns:
            AgentSnapshot of the newly active agent.

        Raises:
            ValueError: if the agent name doesn't exist.
        """
        ...

    async def reload_agent(self, name: str) -> AgentSnapshot:
        """Reload the active agent's definition from disk for the next turn."""
        ...

    async def clear_agent(self) -> AgentSnapshot:
        """Clear the active agent, reverting to the default system prompt.

        Returns:
            AgentSnapshot of the agent that was cleared (or an empty
            snapshot if no agent was active).
        """
        ...

    # === Skills (phase 4.5) ===

    async def list_skills(self, agent_name: str = "") -> SkillListSnapshot:
        """Return all skills available to an agent.

        Args:
            agent_name: Optional agent name. When empty, lists skills
                for the currently active agent.

        Returns:
            SkillListSnapshot with every skill's name, description, and
            whether it's currently active on the target agent.
        """
        ...

    async def activate_skill(self, name: str) -> SkillListSnapshot:
        """Load a skill onto the active agent.

        Skill activation injects the skill's content into the conversation
        as a user-role message, so future turns are aware of the skill's
        instructions. The daemon acquires the hub plugin's history lock
        (if hub is present) before appending to avoid racing against
        hub message injection.

        Args:
            name: Skill name known to the active agent.

        Returns:
            SkillListSnapshot reflecting the updated skill state for the
            active agent.

        Raises:
            ValueError: if no active agent, or the skill name isn't
                registered for the active agent.
        """
        ...

    async def deactivate_skill(self, name: str) -> SkillListSnapshot:
        """Unload a skill from the active agent.

        Args:
            name: Skill name currently loaded on the active agent.

        Returns:
            SkillListSnapshot reflecting the updated skill state.

        Raises:
            ValueError: if no active agent, or the skill isn't loaded.
        """
        ...

    # === System prompt (phase 4.5) ===

    async def get_system_prompt(self) -> SystemPromptSnapshot:
        """Return the currently active system prompt as a snapshot.

        The snapshot contains the fully rendered content (post-trender
        expansion). Use this sparingly in widgets -- the content can be
        several KB.
        """
        ...

    async def set_system_prompt(
        self, content: str, *, source: str = "file", path: str = ""
    ) -> SystemPromptSnapshot:
        """Install a new system prompt on the daemon.

        In attach mode the client reads the --system-prompt file from
        its OWN cwd (because the daemon's cwd may differ) and sends the
        content string over RPC. The daemon installs it without touching
        the filesystem.

        Args:
            content: Full system prompt content.
            source: Provenance tag -- "file", "env", or "inline".
                Stored on the snapshot for /status and debugging.
            path: Optional absolute path the content came from. Stored
                for display only; the daemon does not re-read this file.

        Returns:
            SystemPromptSnapshot reflecting the newly installed prompt.

        Raises:
            ValueError: if content is empty or exceeds the size limit
                (currently 1 MB -- prompt files larger than this are
                almost certainly a mistake).
        """
        ...

    # === Contexts (phase 4.5 step 6) ===

    async def list_contexts(
        self, *, include_archived: bool = False
    ) -> ContextListSnapshot:
        """Return all conversation contexts in the daemon's registry.

        The live context is marked in the returned snapshot's
        ``active`` field. Archived contexts are hidden by default.
        """
        ...

    async def get_active_context(self) -> ConversationContext:
        """Return a snapshot of the currently live conversation context.

        Includes the full message history.
        """
        ...

    async def create_context(
        self,
        name: str,
        *,
        profile_name: str = "",
        agent_name: str = "",
        system_prompt: str = "",
    ) -> ConversationContext:
        """Create a new empty conversation context in the registry.

        The new context is NOT automatically activated. Use
        attach_to_context to make it live.

        Raises:
            ValueError: if the name is empty, already exists, or
                contains invalid characters (path separators, spaces,
                shell metacharacters, leading dot).
        """
        ...

    async def attach_to_context(self, name: str) -> ConversationContext:
        """Switch the live context to the named one.

        Snapshots the current live conversation history back into the
        registry, loads the target context's history into the live
        LLMCoordinator, and marks the target as live.

        Raises:
            ValueError: if the name doesn't exist or is archived.
            RuntimeError: if a turn is in progress on the current
                live context (llm_service.is_processing is True).
        """
        ...

    async def archive_context(self, name: str) -> ConversationContext:
        """Soft-delete a conversation context.

        Archived contexts are hidden from list_contexts by default
        but their history is preserved on disk.

        Raises:
            ValueError: if the name doesn't exist or is the currently
                live context (attach to another first).
        """
        ...

    # === Session management (phase 4.5 step 7) ===

    async def restart_session(self) -> ConversationSnapshot:
        """Clear the live conversation and rebuild the system prompt.

        Mirrors the legacy /restart command: drops the current
        conversation history and re-initializes with a fresh system
        prompt from the active agent/profile. The newly-restarted
        conversation snapshot is returned so the caller can display
        the post-restart state.
        """
        ...

    async def restart_agent(self) -> dict[str, Any]:
        """Restart this detached agent in place on the installed code, keeping its conversation (#968).

        Returns at once with ``{"restarting": True, "waiting_for_turn": bool}``:
        the daemon lets the turn in progress end, saves its state, then replaces
        its process image. Raises ``ValueError`` when this agent cannot restart
        itself (no daemon, not on a hub).
        """
        ...

    # === MCP writes (phase 4.5 step 7) ===
    #
    # MCP management methods persist settings by default. Callers can enable
    # a server for the current daemon only; they apply hot-reloads separately.
    # Each returns an McpSnapshot so callers need no follow-up state read.

    async def enable_mcp_server(self, name: str, *, persist: bool = True) -> McpSnapshot:
        """Enable a configured MCP server.

        With persist=True, sets `servers[name].enabled = True` in the MCP
        settings file. With persist=False, overlays the configured server as
        enabled in this daemon's memory. Neither path hot-reloads subprocesses.

        Args:
            name: MCP server name as it appears in mcp_settings.json.
            persist: Whether to save the enabled state for later sessions.

        Returns:
            Updated McpSnapshot with the new enabled flag reflected.

        Raises:
            ValueError: if no config exists or the server isn't in it.
        """
        ...

    async def disable_mcp_server(self, name: str) -> McpSnapshot:
        """Disable a configured MCP server.

        Sets `servers[name].enabled = False` in the MCP settings file.
        Does NOT hot-unload the server subprocess; caller should surface
        a "restart to apply" message.

        Args:
            name: MCP server name as it appears in mcp_settings.json.

        Returns:
            Updated McpSnapshot.

        Raises:
            ValueError: if no config exists or the server isn't in it.
        """
        ...

    async def disconnect_mcp_server(self, name: str) -> McpSnapshot:
        """Hot-unload a configured MCP server from this daemon only.

        Leaves saved settings unchanged and removes the server's tools from the
        live session. Raises ValueError if the server is not configured.
        """
        ...

    async def disconnect_mcp_identity(self, name: str, identity: str, scope: str, operation_id: str) -> str:
        """Stop only the specified credential identity under its removal fence."""
        ...

    async def connect_mcp_server(self, name: str) -> McpSnapshot:
        """Connect one server for this session without reloading its siblings."""
        ...

    async def begin_mcp_authorization(self, name: str) -> dict[str, Any]:
        """Begin a same-host loopback MCP authorization attempt."""
        ...

    async def begin_remote_mcp_authorization(self, name: str, callback_uri: str) -> dict[str, Any]:
        """Start remote authorization using the local operator's callback."""
        ...

    async def begin_fenced_remote_mcp_authorization(
        self, name: str, callback_uri: str, operation_id: str, endpoint_identity: str, recovery_scope: str,
    ) -> dict[str, Any]:
        """Start a pre-recorded operation that can be fenced before arrival."""
        ...

    async def fenced_mcp_server_identity(self, name: str) -> str:
        """Return an image-bound opaque identity for a configured endpoint."""
        ...

    async def fenced_mcp_recovery_scope(self) -> str:
        """Identify the agent's private recovery journal."""
        ...

    async def complete_fenced_remote_mcp_authorization(
        self, name: str, operation_id: str, endpoint_identity: str, state: str,
        issuer: str | None, code: str | None, error: str | None,
    ) -> dict[str, Any]:
        """Complete the reserved operation on its confirmed endpoint."""
        ...

    async def abandon_fenced_remote_mcp_authorization(self, name: str | None, operation_id: str) -> None:
        """Fence late starts and confirm cleanup for the selected operation."""
        ...

    async def complete_remote_mcp_authorization(
        self, name: str, attempt_id: str, state: str, issuer: str | None,
        code: str | None, error: str | None,
    ) -> dict[str, Any]:
        """Deliver a callback already bound to the initiating device by the engine."""
        ...

    async def mcp_authorization_status(self, name: str, attempt_id: str) -> str:
        """Return a pending authorization attempt's state."""
        ...

    async def cancel_mcp_authorization(self, name: str, attempt_id: str) -> None:
        """Cancel one pending authorization attempt."""
        ...

    async def abandon_mcp_authorization_start(self, name: str, attempt_id: str) -> None:
        """Discard a start whose initiating request is no longer active."""
        ...

    async def test_mcp_server(self, name: str) -> dict[str, Any]:
        """Test connection to an MCP server and return its status.

        Read-only equivalent of the legacy `/mcp test <name>` command.
        Returns a dict with `found`, `enabled`, `connected`, `tool_count`,
        and optional `error` keys — shape matches MCPManager.get_server_status
        so the command handler can render from it directly without
        transformation.

        Args:
            name: MCP server name.

        Returns:
            Status dict with the keys above.

        Raises:
            ValueError: if the server isn't found in config.
        """
        ...

    async def get_mcp_tools(
        self, server_filter: str | None = None
    ) -> dict[str, list[dict[str, Any]]]:
        """Return MCP tools grouped by server.

        Mirrors `/mcp tools` — returns {server_name: [{"name": ..., "description": ...}, ...]}.
        When server_filter is provided, returns only that server's tools
        (or an empty dict if it's not registered).

        Args:
            server_filter: Optional server name to limit results to.

        Returns:
            Dict of server_name → list of tool dicts.
        """
        ...

    async def reload_mcp_servers(self) -> dict[str, Any]:
        """Reload MCP config and reconnect enabled servers.

        This is the explicit hot-reload path for `/mcp reload`. Unlike
        enable/disable, which only writes the config file, this method is
        allowed to restart MCP subprocesses and returns summary counts
        plus a serialized `McpSnapshot`.
        """
        ...

    # === Permission writes + project reads (phase 4.5 step 7) ===
    #
    # set_approval_mode is already phase 4. These add the remaining
    # mutations and the project-approval listing so /permissions clear,
    # /permissions clear-project, and /permissions project work in
    # attach mode.

    async def clear_session_approvals(self) -> PermissionSnapshot:
        """Clear all session-scoped tool approvals.

        Mirrors PermissionManager.clear_session_approvals. The snapshot
        returned reflects the post-clear state so callers can confirm
        session_approvals_count dropped to 0.
        """
        ...

    async def clear_project_approvals(self) -> PermissionSnapshot:
        """Clear all project-scoped tool approvals.

        Mirrors PermissionManager.clear_project_approvals. Also wipes
        the project approval file on disk if the manager has one
        configured.
        """
        ...

    async def list_project_approvals(self) -> list[str]:
        """Return the list of project-scoped approval keys.

        Matches PermissionManager.get_project_approvals which returns
        a list of tool/pattern keys the user has approved for this
        project. Used by `/permissions project` for display.
        """
        ...

    # === Hub reads (phase 4.5 step 8) ===
    #
    # /hub status, /hub whoami, /hub work all render pre-formatted text
    # from the hub plugin's internal state. For phase 4.5 step 8 the
    # cheap-win migration returns the rendered strings directly so the
    # client can print them verbatim. A future phase 4.6 migration
    # could return structured data and move rendering to the client.

    async def get_hub_status_text(self) -> str:
        """Return the /hub status rendering as a monospace text blob.

        Mirrors HubPlugin._format_status: agent count, per-agent line,
        and pending work queue summary. Empty string when the hub plugin
        isn't loaded (hub disabled in config).
        """
        ...

    async def get_hub_whoami_text(self) -> str:
        """Return the /hub whoami rendering as a monospace text blob.

        Mirrors HubPlugin._format_whoami: identity, role, agent_id,
        pid, project. Empty string when hub isn't loaded.
        """
        ...

    async def get_hub_work_text(self) -> str:
        """Return the /hub work rendering as a monospace text blob.

        Mirrors HubPlugin._format_work: slot count + per-slot line.
        Empty string when hub isn't loaded.
        """
        ...

    # === Hub writes (phase 4.6 — attach mode msg/broadcast) ===

    async def hub_enroll(self, domain: str, code: str) -> dict[str, str]:
        """Submit a private device enrollment code through the owning daemon.

        This typed RPC keeps the code out of slash-command strings and model
        input. It returns once the relay holds the request: ``pending`` with a
        receipt for ``hub_enroll_status``, or a final result if it failed
        first. The result contains only a bounded status and optional receipt.
        """
        ...

    async def hub_enroll_status(self, receipt_id: str) -> dict[str, str]:
        """Where a submitted join request stands, without waiting.

        ``pending`` (with the receipt), ``approved`` (with the joined line),
        ``rejected`` or ``failed``. Raises when the daemon cannot tell.
        """
        ...

    async def hub_enrollment_offer(self, domain: str) -> dict[str, str]:
        """Create a one-device code for display in the private connect view."""
        ...

    async def hub_connect_snapshot(self) -> dict[str, Any]:
        """The Connect screen's data as plain JSON types (ConnectSnapshot.to_wire).

        Raises when this daemon does not own the relay; the window validates
        the reply with ``ConnectSnapshot.from_wire``.
        """
        ...

    async def hub_connect_decide(self, enrollment_id: str, decision: str) -> str:
        """Accept, accept and share the ChatGPT login ("share"), or reject one join
        request; "" when decided, else the reason."""
        ...

    async def hub_knocks(self, action: str, args: dict[str, Any]) -> dict[str, Any]:
        """One knock action on the daemon that owns the relay (plugins/hub/knocks.py).

        ``list`` answers ``{"snapshot": ...}`` for the knock screen; every other
        action ``{"text": ...}``, the line the human reads.
        """
        ...

    async def hub_connect(self, command: str) -> str:
        """Run beacon commands on the daemon that owns workspace identity."""
        ...

    async def hub_send_msg(
        self, target: str, content: str, *, input_source: str | None = None
    ) -> str:
        """Send a hub message to a specific agent via the daemon.

        Delegates to HubPlugin._handle_msg_command on the daemon side.
        Returns the result string (e.g. "sent to lapis" or error text).
        """
        ...

    async def list_hub_agents(self) -> list[dict[str, Any]]:
        """Return online and runnable Hub identities for the TUI mention menu."""
        ...

    async def send_hub_user_message(self, target: str, content: str) -> str:
        """Send a direct operator message to a Hub identity.

        The Hub owns the sender metadata and decides whether an offline
        identity should be started with the message as its initial task.
        """
        ...

    async def hub_broadcast(self, content: str, force: bool = False) -> str:
        """Broadcast a hub message to all agents via the daemon.

        Delegates to HubPlugin._handle_broadcast_command on the daemon side.
        Returns the result string (e.g. "broadcast to 3 agent(s)").
        """
        ...

    # === Resume (phase 4.5 step 7) ===

    async def resume_conversation(self, session_id: str) -> dict[str, Any]:
        """Resume a prior conversation by session id.

        Daemon-side flow mirrors the legacy ResumeConversationPlugin
        _load_conversation path:

          1. Auto-save the current conversation if it has messages.
          2. Load the target session from disk via conversation_manager.
          3. Convert raw dicts to ConversationMessage objects.
          4. Replace llm_service.conversation_history IN PLACE (via
             clear + extend so QueueProcessor / SessionManager / hub
             keep their cached list references valid).
          5. Generate a new session id for the resumed conversation.
          6. Return a metadata dict the client can render from.

        Args:
            session_id: ID of the session to resume.

        Returns:
            A dict shaped like:
              {
                "old_session_id": str,       # previous session (auto-saved)
                "new_session_id": str,       # freshly generated id
                "message_count": int,        # messages loaded
                "header": str,               # display header
                "success_message": str,      # confirmation line
                "messages": list[dict],      # [{role, content}, ...] for display
              }
            The client renders `header` + `messages` + `success_message`
            through its own message_coordinator -- the daemon does no
            display work.

        Raises:
            ValueError: if conversation_manager isn't available or the
                target session isn't found/loadable.
        """
        ...

    async def branch_conversation(
        self, session_id: str, branch_index: int
    ) -> dict[str, Any]:
        """Create and activate a branch from a saved conversation.

        The state owner saves the current conversation, creates the branch,
        synchronizes the active session IDs, and returns display metadata in
        the same shape as ``resume_conversation``.

        Args:
            session_id: ID of the saved conversation to branch from.
            branch_index: Zero-based message index to include in the branch.

        Returns:
            Metadata containing the old and new session IDs, branch point,
            message count, display header, success message, and visible
            messages.

        Raises:
            ValueError: if the active conversation or saved source cannot be
                loaded or the branch point is invalid.
        """
        ...

    # === Input ===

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
        """Submit a user turn to the daemon.

        Returns as soon as the turn is accepted, not when it finishes - a turn
        can run for minutes and the caller should not hold an RPC connection
        open for it. Follow the DisplayTap for `token` / `tool_start` /
        `tool_result` / `turn_complete` events to track progress.

        Args:
            message: The user's message.

        Returns:
            {"accepted": bool, "reason": str}. `accepted` is False when no LLM
            service is wired or a turn is already in flight.
        """
        ...

    async def send_message_batch(
        self,
        messages: list[dict[str, Any]],
        *,
        expected_active_request_ids: tuple[str, ...],
        on_attempt: Any = None,
        on_admission: Any = None,
    ) -> dict[str, Any]:
        """Admit an ordered batch after the captured active turn settles."""
        ...
