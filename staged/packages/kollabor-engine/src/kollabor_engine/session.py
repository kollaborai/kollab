"""EngineSession - a thin proxy over one headless kollab daemon.

This used to be a second, smaller implementation of a conversation: its own
services, its own history list, and ``turn_runner.py`` running its own turn
loop. It drifted from the terminal client and shipped without plugins, the XML
tag pipeline, the vault, compaction, or a conversation log.

Now a session owns a ``kollab --detached`` daemon - the same process the
terminal client forks - and this class is the adapter between the engine's HTTP
surface and that daemon:

  * reads and writes go out as ``state.*`` RPC calls
  * ``send_message`` submits a turn and returns immediately
  * the daemon's structured display events are relayed as SSE

Everything the terminal client can do, a web session can now do, because it is
the same process doing it.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, ClassVar, Dict, List, Optional

from kollabor.state.remote import ReloadNeededError
from kollabor.state.snapshots import ProfileSnapshot
from kollabor_agent.voice_admission import validate_voice_admission_context
from kollabor_ai.message_content import content_to_text
from kollabor_ai.model_registry import supports_vision
from kollabor_ai.session_naming import session_display_name
from kollabor_config.config_utils import get_conversations_dir
from kollabor_events.permissions_models import ApprovalMode

from .daemon_pool import DaemonHandle, get_daemon_pool
from .history_provenance import mark_system_initialization
from .history_store import anchor_digest, read_history_from_disk_async
from .history_xml_tools import web_history
from .hub_bridge import HubBridge
from .session_context import SessionReadContext

if TYPE_CHECKING:
    from .phone_notify import PhoneNotifier

logger = logging.getLogger(__name__)

PERMISSION_RESPONSE_RPC_METHOD = "permission.respond_owned"

# The profile a POST /sessions builds from request credentials. No saved
# profile has this name, so the daemon builds it from KOLLAB_APP_INLINE_* vars
# (ProfileManager._try_create_profile_from_env).
INLINE_PROFILE = "app-inline"
# Opening a busy agent must return its local history mirror promptly. A daemon
# RPC can be queued behind a long-running tool, so this is deliberately shorter
# than the normal RPC timeout and falls back to the cached snapshot.
HISTORY_REFRESH_TIMEOUT_SECONDS = 0.75
# The background refresh has no caller waiting on it, so it lets the daemon
# answer: an agent on another computer answers over the relay in seconds, and
# cutting it at the open-path budget dropped every answer (#927). The state
# client's own RPC timeout normally ends a dead call first; this only bounds
# the coalesced task.
HISTORY_BACKGROUND_REFRESH_TIMEOUT_SECONDS = 30.0
# Until the daemon has answered once, a failed background answer is tried again
# after these pauses: the relay can outlast that RPC timeout (~19 s seen live),
# and the page waits for history_updated rather than asking again.
HISTORY_UNCONFIRMED_RETRY_DELAYS_SECONDS = (1.0, 2.0, 4.0)
OUTDATED_AGENT_IDLE_POLL_SECONDS = 0.5
OUTDATED_AGENT_IDLE_TIMEOUT_SECONDS = 3600.0


class HistoryRefreshUnavailable(Exception):
    """refresh_history could not prove a fresh mirror; the cache it would
    return is stale.

    The synced watermark consumer asks for this explicitly: a watermark set
    from a stale mirror misses the turn a window just ran, so the next
    history reload replays that turn next to its already-shown rows (#666).
    """
ACP_STARTUP_TIMEOUT_SECONDS = 45.0


def inline_profile_env(profile: Any) -> Dict[str, str]:
    """The env vars that carry an inline profile to its daemon; {} for a saved one."""
    if getattr(profile, "name", None) != INLINE_PROFILE:
        return {}
    fields = {
        "PROVIDER": profile.provider,
        "MODEL": profile.model,
        "API_KEY": profile.api_key,
        "BASE_URL": profile.base_url,
        "MAX_TOKENS": profile.max_tokens,
        "STREAMING": profile.streaming,
        "SUPPORTS_TOOLS": profile.supports_tools,
    }
    prefix = "KOLLAB_" + INLINE_PROFILE.replace("-", "_").upper() + "_"
    return {
        prefix + key: str(value).lower() if isinstance(value, bool) else str(value)
        for key, value in fields.items()
        if value not in (None, "")
    }


_APPROVAL_MODE_MAP = {
    "confirm_all": ApprovalMode.CONFIRM_ALL,
    "default": ApprovalMode.DEFAULT,
    "auto_approve_edits": ApprovalMode.AUTO_APPROVE_EDITS,
    "trust_all": ApprovalMode.TRUST_ALL,
}


# HTTP decision+scope -> the ConfirmationResponse name the daemon expects.
_APPROVE_SCOPE_RESPONSES = {
    "once": "APPROVE_ONCE",
    "session": "APPROVE_SESSION",
    "project": "APPROVE_PROJECT",
    "always_edits": "APPROVE_ALWAYS",
    "trust_tool": "APPROVE_TOOL_ALWAYS",
}


def _confirmation_response_name(decision: str, scope: str) -> str:
    """Map an API decision+scope onto a ConfirmationResponse member name.

    Anything unrecognized denies: an unknown scope must never widen access.
    """
    if decision != "approve":
        return "DENY"
    return _APPROVE_SCOPE_RESPONSES.get(scope, "APPROVE_ONCE")


def _permission_input_payload(tool_data: Dict[str, Any]) -> Dict[str, Any]:
    """Build the user-visible permission input payload."""
    explicit_input = tool_data.get("input")
    if isinstance(explicit_input, dict) and explicit_input:
        return explicit_input

    arguments = tool_data.get("arguments")
    if isinstance(arguments, dict) and arguments:
        return arguments

    if tool_data.get("type") == "terminal":
        payload: Dict[str, Any] = {}
        for key in (
            "command",
            "cwd",
            "background",
            "timeout",
            "session_name",
            "lines",
        ):
            value = tool_data.get(key)
            if value not in (None, ""):
                payload[key] = value
        return payload

    return {}


def person_acted(session: "EngineSession", act: str) -> None:
    """A person sent the message ``act``, answered the prompt ``act``, or did a "stop"."""
    if EngineSession.phone_notifier is not None:
        EngineSession.phone_notifier.person_acted(session.session_id, act)


class EngineSession:
    """One conversation, backed by a headless kollab daemon."""

    # Set while this engine serves paired phones (PhoneLink.start): every session tells it
    # what happens in its chat, and it decides what a phone hears of (#3534).
    phone_notifier: ClassVar[Optional["PhoneNotifier"]] = None

    def __init__(
        self,
        session_id: str,
        profile: Any,
        approval_mode: str = "trust_all",
        workspace: Optional[str] = None,
        system_prompt: Optional[str] = None,
        mcp_server_names: Optional[List[str]] = None,
        user_token: Optional[str] = None,
        agent: Optional[str] = None,
        identity: Optional[str] = None,
        solo: bool = False,
        stop_on_owner_exit: bool = False,
        launch_brief: Optional[str] = None,
        webui_owned: bool = False,
        hub_project_root: Optional[str] = None,
    ):
        self.session_id = session_id
        self.launch_brief = launch_brief or ""
        self.hub_project_root = hub_project_root
        self.solo = solo
        self.stop_on_owner_exit = stop_on_owner_exit
        # Only sessions created through the WebUI are detached and reowned
        # across engine shutdown. CLI-created sessions keep the old stop policy.
        self.webui_owned = bool(webui_owned)

        self.on_persistence_changed: Optional[Callable[["EngineSession"], None]] = None
        self.user_token = user_token
        self.workspace = self._resolve_workspace(workspace)
        self.system_prompt = system_prompt or ""
        # timezone-aware now(): datetime.utcnow() is deprecated in Python 3.12+
        # and removed-planned for future versions (launch runtime is 3.14).
        self.created_at = datetime.now(timezone.utc)
        self.profile = profile
        self._profile_revision = 0
        self.agent = agent
        self.requested_identity = identity
        # The model and effort the daemon starts on, from a saved or live pick (#2312): {"model", "effort"}.
        self.launch_pick: Dict[str, str] = {}
        # The profile that pick was made for: after a switch to another profile (an automatic one is not a pick) a
        # respawn must not hand it a model that belongs to the old one.
        self.launch_pick_profile = ""
        self.approval_mode = approval_mode
        # Actionable warnings for facts that could not be read or saved.
        # They never carry private transport or filesystem details, and None
        # means no known problem.
        self.approval_mode_warning: Optional[str] = None
        # What its agent says about its spend limit (#2168). None: not known, or an agent that has no limits.
        self.spend_limit: Optional[Dict[str, Any]] = None
        self.persistence_warning: Optional[str] = None
        # Set when the daemon fails a turn because its code no longer
        # matches the checkout (lazy import of a removed module): the
        # agent needs a restart onto the current code (#571).
        self.reload_needed: Optional[str] = None
        # Delete stopped the daemon but its durable owner record is still
        # present: the row stays listed and a retried Delete clears it
        # without stopping anything a second time.
        self.deletion_pending = False
        self.deletion_warning: Optional[str] = None
        self.mcp_server_names = mcp_server_names or []
        # Started outside this engine (a terminal, another engine) and attached
        # by adopt(): shutdown detaches. display_name is its own conversation's
        # name, kept current by list_sessions.
        self.external = False
        self.display_name = ""
        # The network name of the computer an agent runs on, when it is not this
        # one (server.open_named_session of an agent@device). Empty here.
        self.device = ""
        self.remote_settings_binding: tuple[str, str, str] | None = None

        self.daemon: Optional[DaemonHandle] = None
        self._borrowed_daemon = False

        # Mirror of the daemon's conversation. The daemon is the source of
        # truth; this is refreshed on demand so synchronous readers (to_dict,
        # the history route) don't have to await mid-render.
        self.history: List[Dict[str, Any]] = []
        # Thread ids a message was sent on; a voice room may bind only one of these.
        self.known_thread_ids: set[str] = set()
        # The daemon's messages as sent, and the digest it gave for them: a
        # refresh asks for only what follows (an agent on another computer
        # would otherwise send its whole history over the network every turn).
        self._raw_history: List[Dict[str, Any]] = []
        self._history_anchor = ""
        self._history_conversation_uid: str | None = None
        self._history_authoritative = False
        self._history_lock = asyncio.Lock()
        # Serializes same-session MCP attach snapshot/apply/rollback transactions.
        self._mcp_lock = asyncio.Lock()
        self._restart_guard = asyncio.Lock()
        self._restart_task: Optional[asyncio.Task[Dict[str, bool]]] = None
        self._outdated_restart_pending = False
        # The mirror holds a disk seed the daemon has not replaced yet. A seed
        # is no prefix of the daemon's history (hub messages are logged apart),
        # so a page showing it replaces its thread whole when the daemon answers.
        self._history_seeded = False
        # A page was told the mirror is still unconfirmed (empty and never
        # answered by the daemon); the first answer must reach it (#927).
        self._history_unconfirmed_shown = False
        # The last refresh got no usable answer (timeout, error, unjoinable
        # tail, lock busy); with no answer ever, the background one retries.
        self._history_refresh_failed = False
        # Digest of the mirror a window holds after a notifying refresh got
        # no answer; the next refresh to land announces any change since it.
        self._history_announce_from: Optional[str] = None

        # The daemon's own conversation id (its conversations/<id>.jsonl
        # name). Arrives with the first answered snapshot; before that, disk
        # seeding falls back to the newest log in the workspace's folder.
        self.conversation_id = ""
        # The coalesced background refresh (get_history_nonblocking, daemon
        # events). One task at a time; a request that arrives while one runs
        # makes it go once more, because the one in flight may have asked the
        # daemon before the change behind the request.
        self._history_refresh_task: Optional[asyncio.Task] = None
        self._history_refresh_again = False
        # Whether the refresh ahead announces what it changed (history_updated).
        self._history_refresh_notify = False
        # True while a refresh is in flight, for the UI's syncing badge.
        self.history_syncing = False

        self.total_turns = 0
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        # Why the last turn failed, if it did: the terminal prints it once,
        # but the conversation keeps no trace, so a reloaded page asks here.
        # ``history_length`` places it after that turn's messages.
        self.last_turn_error: Optional[Dict[str, Any]] = None
        self.acp_waiting = False
        self.acp_plan: Dict[str, Any] = {}
        self.acp_protocol = "ACP protocol: unknown"
        self.acp_usage: Dict[str, Any] = {}
        self.acp_turn_usage: Dict[str, Any] = {}
        self._acp_usage_display_turn: tuple[str, int] | None = None

        self._pending_permissions: Dict[tuple[str, str], Dict[str, Any]] = {}
        # None until an event or status request establishes the current turn state.
        self._turn_in_progress: Optional[bool] = None
        self._active_turns: set[tuple[str, str]] = set()
        self._unidentified_active_turns = 0
        self._active_turn_task: Optional[asyncio.Task] = None
        self._cancel_tasks: set[asyncio.Task] = set()
        self._turn_completion_tasks: set[asyncio.Task] = set()
        self._event_task: Optional[asyncio.Task] = None
        self._facts_task: Optional[asyncio.Task] = None
        self._workspace_refresh_after = 0.0

    @staticmethod
    def _resolve_workspace(workspace: Optional[str]) -> str:
        """Normalize and validate the daemon's working directory.

        With no folder named the daemon runs in this engine's own, so that is
        the folder the session reports: a null left every reader to guess it.
        """
        path = Path(workspace or Path.cwd()).expanduser().resolve()
        if not path.exists():
            raise ValueError(f"Workspace does not exist: {workspace}")
        if not path.is_dir():
            raise ValueError(f"Workspace is not a directory: {workspace}")
        return str(path)

    # === lifecycle ===

    async def _notify_persistence_changed(self) -> None:
        """Persist changed public session metadata without interrupting chat."""
        callback = getattr(self, "on_persistence_changed", None)
        if callback is None:
            return
        try:
            await asyncio.to_thread(callback, self)
        except Exception:
            logger.exception("could not update persisted metadata for session %s", self.session_id)
            # Report the failure, never the underlying path or transport error.
            self.persistence_warning = (
                "This agent's saved details could not be updated. It keeps "
                "running, but an engine restart may restore older details. "
                "The next successful save clears this."
            )
        else:
            self.persistence_warning = None


    async def initialize(
        self,
        on_spawned: Optional[Callable[["EngineSession"], Awaitable[None]]] = None,
        resume_conversation_id: Optional[str] = None,
    ) -> None:
        """Spawn the daemon, persist its owner record, then initialize it.

        ``on_spawned`` is awaited immediately after attach, before any profile,
        approval, or history RPC can block. WebUI persistence therefore exists
        as soon as the daemon PID and socket are known.
        """
        profile_name = getattr(self.profile, "name", None) or str(self.profile or "")
        is_acp = str(getattr(self.profile, "provider", "")).lower() == "acp"
        if is_acp:
            from kollabor.llm.acp_bridge import ACPProfile

            # Fail with installation guidance before creating a Hub identity.
            ACPProfile.from_dict(profile_name, {
                "command": getattr(self.profile, "command", None) or None,
                "cwd": getattr(self.profile, "cwd", None) or self.workspace,
                "env": getattr(self.profile, "env", None) or {},
                "pass_env": getattr(self.profile, "pass_env", None) or (),
            }).resolve()
        pick = self.launch_pick if self.launch_pick_profile in ("", profile_name) else {}
        self.daemon = await get_daemon_pool().spawn(
            self.session_id,
            profile=profile_name or None,
            agent=self.agent,
            identity=self.requested_identity,
            workspace=self.workspace,
            system_prompt=self.system_prompt or None,
            launch_brief=self.launch_brief or None,
            user_token=self.user_token,
            solo=self.solo,
            profile_env=inline_profile_env(self.profile),
            stop_on_owner_exit=self.stop_on_owner_exit,
            webui_owned=self.webui_owned,
            resume_conversation_id=resume_conversation_id,
            base_env=(
                {**os.environ, "KOLLAB_PROJECT_ROOT": self.hub_project_root}
                if self.hub_project_root
                else None
            ),
            model=pick.get("model") or None,
            effort=pick.get("effort") or None,
            clear_effort=bool(pick) and not pick.get("effort"),  # a pick with no level: the model's own default
            harness_pick=is_acp,  # a harness refuses --model/--effort and takes its pick from the environment
        )
        if on_spawned is not None:
            await on_spawned(self)
        if isinstance(self.profile, str):
            # Inbound clients pass a portable profile name. The daemon loads
            # it in the requested workspace, whose config can differ from the
            # engine's cwd; read that authoritative provider before admission.
            self.profile = await self.state.get_active_profile()
            is_acp = str(getattr(self.profile, "provider", "")).lower() == "acp"
        if is_acp:
            await self._await_acp_startup()
            # The harness advertises image support only after initialize.
            # Read the daemon's negotiated value, not the profile's model guess.
            try:
                self.profile = await self.state.get_active_profile()
            except Exception as exc:
                logger.warning("session %s: could not read ACP profile (%s)", self.session_id, type(exc).__name__)

        if self.approval_mode:
            try:
                # Session-only: never move the person's saved default (#1111).
                await self.state.set_approval_mode(self.approval_mode, persist=False)
            except Exception as e:
                logger.warning(
                    "session %s: could not set approval mode %s: %s",
                    self.session_id,
                    self.approval_mode,
                    e,
                )
        await self._read_spend_limit()

        # Session-scoped MCP servers: the request asked for these, so the
        # daemon must actually run them. Without this, mcp_server_names was
        # stored and reported but never applied -- every session came up with
        # whatever the daemon's global settings happened to enable.
        if self.mcp_server_names:
            try:
                await self._apply_mcp_servers()
            except Exception as e:
                logger.warning(
                    "session %s: could not apply MCP servers %s: %s",
                    self.session_id,
                    self.mcp_server_names,
                    e,
                )

        self._event_task = asyncio.create_task(
            self._track_events(), name=f"session-track-{self.session_id}"
        )
        await self.refresh_history()

    async def restart_outdated_agent(self) -> Dict[str, bool]:
        """Coalesce concurrent restart requests for this session."""
        async with self._restart_guard:
            task = self._restart_task
            if task is None or task.done():
                task = asyncio.create_task(
                    self._restart_outdated_agent_once(),
                    name=f"restart-{self.session_id}",
                )
                self._restart_task = task
        return await asyncio.shield(task)

    async def _restart_outdated_agent_once(self) -> Dict[str, bool]:
        """Stop a pre-restart-RPC agent through Hub and start this session again."""
        if self._outdated_restart_pending:
            await self._initialize_outdated_agent()
            return {"restarting": True, "waiting_for_turn": False}
        if self.device:
            raise ValueError(
                "This agent is on another computer and cannot be restarted by this engine."
            )
        daemon = self.daemon
        if daemon is None or not daemon.identity or not daemon.socket_path:
            raise ValueError("This agent is not connected to this engine.")

        bridge = HubBridge()
        presence = await asyncio.to_thread(
            bridge.get_agent_by_identity,
            daemon.identity,
            use_cache=False,
            project=daemon.project or self.workspace,
        )
        if not presence:
            raise ValueError("This agent could not be found in the hub.")

        agent_id = presence.get("agent_id")
        pid = presence.get("pid")
        started_at = presence.get("started_at")
        if (
            not isinstance(agent_id, str)
            or not agent_id
            or agent_id != daemon._daemon_image
            or type(pid) is not int
            or pid <= 0
            or pid != daemon.pid
        ):
            raise ValueError("This agent's identity changed before it could be restarted.")

        from plugins.hub.messenger import AgentMessenger

        waiting_for_turn = await self._wait_for_outdated_agent_idle(
            daemon, AgentMessenger
        )
        generation = AgentMessenger.shutdown_generation(agent_id, pid, started_at)
        if not generation:
            raise ValueError("This agent's identity could not be confirmed.")
        current = await asyncio.to_thread(
            bridge.get_agent_by_identity,
            daemon.identity,
            use_cache=False,
            project=daemon.project or self.workspace,
        )
        if not current or (
            current.get("agent_id") != agent_id
            or current.get("pid") != pid
            or current.get("started_at") != started_at
        ):
            raise ValueError("This agent's identity changed before shutdown.")
        accepted = await AgentMessenger.signal_shutdown(
            daemon.socket_path,
            reason="Restart Agent requested by the web UI",
            timeout=3.0,
            generation_check=False,
            **generation,
        )
        if not accepted:
            raise ValueError("This agent did not accept the restart request.")

        loop = asyncio.get_running_loop()
        deadline = loop.time() + 10.0
        while await asyncio.to_thread(lambda: daemon.alive) and loop.time() < deadline:
            await asyncio.sleep(0.1)
        if await asyncio.to_thread(lambda: daemon.alive):
            raise ValueError("This agent did not shut down. Try again.")

        current = await asyncio.to_thread(
            bridge.get_agent_by_identity,
            daemon.identity,
            use_cache=False,
            project=daemon.project or self.workspace,
        )
        if current and (
            current.get("agent_id") != agent_id
            or current.get("pid") != pid
            or current.get("started_at") != started_at
        ):
            raise ValueError("Another agent with this identity is already running.")

        await self.shutdown()
        self._borrowed_daemon = False
        self.external = False
        self._outdated_restart_pending = True
        await self._initialize_outdated_agent()
        return {"restarting": True, "waiting_for_turn": waiting_for_turn}

    async def _initialize_outdated_agent(self) -> None:
        """Start the confirmed-stopped session and retain a retry after spawn failure."""

        async def persist_spawned(candidate: "EngineSession") -> None:
            candidate._outdated_restart_pending = False
            await candidate._notify_persistence_changed()

        try:
            # initialize() uses DaemonPool.spawn(), the same kollab_argv()-based
            # launcher used for an Offline row in the sidebar.
            await self.initialize(
                on_spawned=persist_spawned,
                resume_conversation_id=self.conversation_id,
            )
        except Exception as exc:
            logger.warning(
                "session %s stopped its old agent but could not restart it (%s)",
                self.session_id,
                type(exc).__name__,
            )
            raise ValueError(
                "The agent stopped, but the engine could not start it again."
            ) from exc

    async def _outdated_agent_processing(self) -> bool:
        """Whether the agent is working or has queued work, from its state RPC."""
        try:
            snapshot = await self.state.get_processing_state()
        except Exception as exc:
            raise ValueError("This agent's turn state could not be confirmed.") from exc
        return bool(snapshot.is_processing or snapshot.queue_size)

    async def _wait_for_outdated_agent_idle(self, daemon, messenger) -> bool:
        """Wait for the old daemon's published turn state to settle before shutdown."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + OUTDATED_AGENT_IDLE_TIMEOUT_SECONDS
        waiting_for_turn = False

        while True:
            if not await asyncio.to_thread(lambda: daemon.alive):
                raise ValueError("This agent stopped before its turn could finish.")
            status = await messenger.request_status(daemon.socket_path, timeout=3.0)
            state = status.get("state") if isinstance(status, dict) else None
            state = state.lower() if isinstance(state, str) else None

            if state in {"working", "active"}:
                busy = True
            elif state in {"idle", "waiting", "registered"}:
                busy = self._turn_in_progress is True
            elif self._turn_in_progress is not None:
                busy = self._turn_in_progress
            else:
                # Old agents answer get_status with state "unknown"; before any
                # turn event arrives, the agent's own processing state decides.
                busy = await self._outdated_agent_processing()

            if not busy:
                return waiting_for_turn
            waiting_for_turn = True
            if loop.time() >= deadline:
                raise ValueError("This agent's turn did not finish. Try again.")
            await asyncio.sleep(OUTDATED_AGENT_IDLE_POLL_SECONDS)

    async def _await_acp_startup(self) -> None:
        """A connected daemon is usable only after its adapter has started."""
        try:
            async with asyncio.timeout(ACP_STARTUP_TIMEOUT_SECONDS):
                while True:
                    if self.daemon is None or not await asyncio.to_thread(lambda: self.alive):
                        raise RuntimeError("ACP daemon closed before startup completed")
                    info = await self.state.get_system_info()
                    status = getattr(info, "startup_state", "")
                    if status == "failed":
                        raise RuntimeError(info.startup_error or "ACP startup failed")
                    if status == "ready":
                        return
                    await asyncio.sleep(0.05)
        except TimeoutError as exc:
            raise TimeoutError(
                f"ACP adapter did not become ready within {ACP_STARTUP_TIMEOUT_SECONDS:g} seconds"
            ) from exc
        except Exception as exc:
            startup_error = getattr(self.daemon, "startup_error", "")
            if startup_error:
                raise RuntimeError(startup_error) from exc
            raise

    @classmethod
    async def adopt(
        cls,
        found: Dict[str, Any],
        *,
        owned: bool = False,
        webui_owned: bool = False,
        created_at: Optional[datetime] = None,
    ) -> "EngineSession":
        """Attach to a discoverable or manifest-reowned local agent.

        Ordinary discovery remains external and detach-only. A WebUI manifest
        may explicitly transfer process ownership after the prior engine exits;
        profile and approval settings are still read, never mutated.
        """
        session_id = str(found["session_id"])
        # What presence says it runs: the row keeps its model while a busy
        # daemon is slow to answer _read_agent_facts, which then replaces this.
        seed = ProfileSnapshot(
            name=str(found.get("profile") or ""),
            model=str(found.get("model") or ""),
            provider=str(found.get("provider") or ""),
            description=str(found.get("harness") or ""),
        )
        session = cls(
            session_id=session_id,
            profile=seed if seed.name or seed.model else None,
            approval_mode="",
            agent=str(found.get("agent") or "") or None,
            identity=str(found.get("identity") or "") or None,
        )
        session.external = not webui_owned
        session.webui_owned = bool(webui_owned)
        session.display_name = str(found.get("name") or "")
        session.device = str(found.get("device") or "")
        source, peer, agent_id = (found.get(key) for key in ("settings_source", "settings_peer", "settings_agent"))
        if session.device and all(isinstance(value, str) and value for value in (source, peer, agent_id)):
            session.remote_settings_binding = (source, peer, agent_id)
        discovered_workspace = str(found.get("workspace") or "") or None
        # Keep the discovered path for remote agents (it is meaningful on their
        # host even when it is not mounted locally); session_log validation
        # below prevents using an unrelated local cache.
        session.workspace = discovered_workspace
        # Hub discovery is the authority for an adopted conversation.  Accept
        # a session_log only when it is an existing file under this workspace's
        # project data directory; never guess by newest mtime.
        session_log = str(found.get("session_log") or "")
        if session_log and not session.device:
            def is_valid_session_log() -> bool:
                log_path = Path(session_log).expanduser()
                conversations_dir = Path(
                    session._disk_conversation_dir() or ""
                ).resolve()
                return (
                    log_path.is_file()
                    and conversations_dir in log_path.resolve().parents
                )

            try:
                valid_log = await asyncio.to_thread(is_valid_session_log)
                if valid_log:
                    session.conversation_id = Path(session_log).stem
            except OSError:
                pass
        if created_at is not None:
            session.created_at = (
                created_at.replace(tzinfo=timezone.utc)
                if created_at.tzinfo is None
                else created_at.astimezone(timezone.utc)
            )
        elif found.get("created_at"):
            # keep it aware: created_at is timezone-aware since the 3.14
            # launch-runtime change (datetime.now(timezone.utc) above), and a
            # naive/aware mix would break any comparison or subtraction.
            session.created_at = datetime.fromtimestamp(
                float(found["created_at"]), timezone.utc
            )
        if not session.conversation_id:
            # The per-port manifest stores only the opaque log identifier, not
            # history contents. Restrict it to a filename component before it
            # is used to resolve a path below the workspace conversations dir.
            conversation_id = str(found.get("conversation_id") or "")
            if (
                conversation_id
                and Path(conversation_id).name == conversation_id
                and conversation_id not in {".", ".."}
            ):
                session.conversation_id = conversation_id
        try:
            session.daemon, reused = await get_daemon_pool().adopt(
                session_id, found, owned=owned, webui_owned=webui_owned
            )
            # An existing pool-owned handle belongs to its original session;
            # this attached view only owns its own subscriptions/tasks.
            session._borrowed_daemon = reused
            # Read in the background so opening a busy agent stays prompt.
            session._facts_task = asyncio.create_task(
                session._read_agent_facts(), name=f"session-facts-{session_id}"
            )
            session._event_task = asyncio.create_task(
                session._track_events(), name=f"session-track-{session_id}"
            )
            # Adoption must not wait for a busy or silent daemon.  The first
            # history response is served by the mirror/disk path; reconciliation
            # runs after the HTTP open has returned.
            session._schedule_refresh()
        except BaseException:
            if session.daemon is not None:
                try:
                    await session.shutdown(stop_daemon=not webui_owned)
                except BaseException as cleanup_error:
                    logger.warning("adopted session cleanup failed (%s)", type(cleanup_error).__name__)
            raise
        return session

    async def _read_agent_facts(self) -> None:
        """An adopted agent's profile, approval mode and, on another computer, folder."""
        # These facts are independent. In particular, a slow profile or
        # permission RPC must not hold up the remote daemon's authoritative cwd.
        async def read_profile() -> None:
            try:
                revision = self._profile_revision
                profile = await self.state.get_active_profile()
                # A profile-change event can arrive while this initial RPC waits.
                if revision == self._profile_revision:
                    self.profile = profile
                    await self._notify_persistence_changed()
            except Exception as e:
                logger.debug(
                    "session %s: could not read its profile: %s", self.session_id, e
                )

        async def read_approval_mode() -> None:
            try:
                mode = (await self.state.get_permission_state()).approval_mode
                self.approval_mode = str(mode or "").lower()
                self.approval_mode_warning = None
            except Exception as e:
                self.approval_mode_warning = (
                    "This agent's approval mode could not be read, so it shows as "
                    "unknown. Open the agent again or send it a message to refresh it."
                )
                logger.debug(
                    "session %s: could not read its approval mode: %s", self.session_id, e
                )

        reads = [read_profile(), read_approval_mode(), self._read_spend_limit()]
        if self.device:
            reads.append(self._read_remote_workspace())
        await asyncio.gather(*reads)

    async def _read_spend_limit(self) -> None:
        try:
            self.spend_limit = await self.state.get_spend_limit()
        except Exception as e:  # an agent of an older version does not know the question
            logger.debug("session %s: could not read its spend limit: %s", self.session_id, e)

    async def _read_remote_workspace(self) -> None:
        try:
            # Its folder is on that computer: what its own daemon reports.
            self.workspace = (await self.state.get_system_info()).cwd or None
        except Exception as e:
            logger.debug(
                "session %s: could not read its folder: %s", self.session_id, e
            )

    def _schedule_remote_workspace_refresh(self) -> None:
        """Retry an empty remote folder when an existing session is reopened."""
        if not self.device or self.workspace:
            return
        if self._facts_task is not None and not self._facts_task.done():
            return

        loop = asyncio.get_running_loop()
        now = loop.time()
        if now < self._workspace_refresh_after:
            return
        self._workspace_refresh_after = now + 2.0
        self._facts_task = asyncio.create_task(
            self._read_remote_workspace(),
            name=f"session-workspace-{self.session_id}",
        )

    async def shutdown(self, *, stop_daemon: bool = True) -> None:
        """Close session tasks and either stop or detach the daemon.

        Delete and `/quit` keep the default stop behavior. The engine lifespan
        passes ``False`` only for explicitly WebUI-owned persistent sessions.
        """
        tasks = (
            self._facts_task,
            self._event_task,
            self._history_refresh_task,
            self._active_turn_task,
            *self._cancel_tasks,
            *self._turn_completion_tasks,
        )
        for task in tasks:
            if task is None:
                continue
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self._facts_task = None
        self._event_task = None
        self._history_refresh_task = None
        self._active_turn_task = None
        self._cancel_tasks.clear()
        self._turn_completion_tasks.clear()
        handover_ledger = getattr(
            self, "_assistant_transport_handover_ledger", None
        )
        if isinstance(handover_ledger, dict):
            for entry in handover_ledger.values():
                if not isinstance(entry, dict):
                    continue
                handle = entry.pop("expiry_handle", None)
                if handle is not None:
                    handle.cancel()
            handover_ledger.clear()
        if not self._borrowed_daemon:
            pool = get_daemon_pool()
            if stop_daemon:
                await pool.stop(self.session_id)
            else:
                await pool.detach(self.session_id)
        self.daemon = None

    # === daemon access ===

    @property
    def state(self) -> Any:
        """The daemon's StateService (the 41 ``state.*`` RPC methods)."""
        if self.daemon is None or self.daemon.state is None:
            raise RuntimeError(f"session {self.session_id} has no live daemon")
        return self.daemon.state

    @property
    def alive(self) -> bool:
        return self.daemon is not None and self.daemon.alive

    def subscribe(
        self, context: SessionReadContext | None = None
    ) -> asyncio.Queue:
        if self.daemon is None:
            raise RuntimeError(f"session {self.session_id} has no live daemon")
        if context is None:
            return self.daemon.subscribe()
        return self.daemon.subscribe(context=context)

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        if self.daemon is not None:
            self.daemon.unsubscribe(queue)

    def subscribe_terminal(self, link: str, after_seq: int | None = None) -> asyncio.Queue:
        if self.daemon is None:
            raise RuntimeError(f"session {self.session_id} has no live daemon")
        return self.daemon.subscribe_terminal(link, after_seq=after_seq)

    def unsubscribe_terminal(self, link: str, queue: asyncio.Queue) -> None:
        if self.daemon is not None:
            self.daemon.unsubscribe_terminal(link, queue)

    def discard_terminal_history(self, link: str) -> None:
        if self.daemon is not None:
            self.daemon.discard_terminal_history(link)

    # === conversation ===

    async def _apply_mcp_servers(
        self, server_names: Optional[List[str]] = None
    ) -> None:
        """Enable the selected MCP servers on the live daemon.

        By default, session creation enables the full requested list. An
        adopted-session attach passes only newly requested names so an
        unrelated attach cannot re-enable a server that was explicitly
        disconnected. One hot-reload reconnects the whole enabled set. Unknown
        names are warned about instead of failing session creation.
        """
        requested_servers = (
            self.mcp_server_names if server_names is None else server_names
        )
        for server_name in requested_servers:
            try:
                await self.state.enable_mcp_server(server_name, persist=False)
            except ValueError as e:
                logger.warning(
                    "session %s: requested MCP server %r unavailable: %s",
                    self.session_id,
                    server_name,
                    e,
                )
        await self.state.reload_mcp_servers()

    async def refresh_history(
        self,
        notify: bool = False,
        stale_raises: bool = False,
        timeout: Optional[float] = None,
        requeue: bool = True,
    ) -> List[Dict[str, Any]]:
        """Pull the daemon's conversation into the local mirror.

        Asks for only the messages past the ones already held, with the digest
        the daemon gave for them; a daemon whose history changed (compaction,
        /clear, /resume), or one too old to know, sends all of it.

        ``timeout``: how long to wait for each answer; default
        ``HISTORY_REFRESH_TIMEOUT_SECONDS``, for callers that are waiting.
        ``requeue``: a notifying refresh that got no answer in that time (the
        lock was busy, the daemon slow) is handed to the background refresh,
        so what it would have announced still reaches the page. The
        background refresh itself passes False.

        Subscribers hear ``history_updated`` when the answer replaces a disk
        seed or an unconfirmed empty mirror a page was shown (whoever asked)
        or, with ``notify``, when it changed anything.
        """
        wait = HISTORY_REFRESH_TIMEOUT_SECONDS if timeout is None else timeout
        # The background refresh holds the lock while the daemon answers; a
        # caller that is waiting gets the same budget for the lock as for
        # the answer, never the whole background wait (#927).
        try:
            await asyncio.wait_for(self._history_lock.acquire(), timeout=wait)
        except asyncio.TimeoutError as exc:
            self._history_refresh_failed = True
            if notify and requeue:
                self._owe_history_announcement()
            if stale_raises:
                raise HistoryRefreshUnavailable(
                    f"timed out after {wait}s waiting for another history refresh"
                ) from exc
            logger.debug(
                "session %s history refresh busy; using cached history",
                self.session_id,
            )
            return self.history
        try:
            history = await self._refresh_history_locked(notify, stale_raises, wait)
        finally:
            self._history_lock.release()
        if notify and requeue and getattr(self, "_history_refresh_failed", False):
            self._owe_history_announcement()
        return history

    def _owe_history_announcement(self) -> None:
        """A waiting caller's notifying refresh got no answer in its budget.

        Its window holds the mirror as it is now. Whichever refresh lands
        next (the one in flight may already hold the change, stored without
        an event) announces any change since then, and one is queued in case
        none is running.
        """
        if getattr(self, "_history_announce_from", None) is None:
            self._history_announce_from = anchor_digest(self._raw_history)
        self._schedule_refresh()

    async def _refresh_history_locked(
        self, notify: bool, stale_raises: bool, wait: float,
    ) -> List[Dict[str, Any]]:
        """refresh_history's work; the caller holds ``_history_lock``."""
        held = self._raw_history
        before = anchor_digest(held)
        previous_uid = getattr(self, "_history_conversation_uid", None)
        try:
            kwargs = {"since": len(held) or None, "anchor": self._history_anchor or None}
            if previous_uid:
                kwargs["expected_conversation_uid"] = previous_uid
            snapshot = await asyncio.wait_for(
                self.state.get_conversation(**kwargs), timeout=wait,
            )
            metadata = (
                snapshot.get("metadata", {}) if isinstance(snapshot, dict)
                else getattr(snapshot, "metadata", {})
            )
            current_uid = metadata.get("conversation_uid") if isinstance(metadata, dict) else None
            # An older daemon may ignore the expected uid and send a tail
            # from a different conversation. Ask again for a full snapshot.
            since = snapshot.get("since") if isinstance(snapshot, dict) else getattr(snapshot, "since", None)
            if previous_uid and current_uid and previous_uid != current_uid and since is not None:
                snapshot = await asyncio.wait_for(
                    self.state.get_conversation(), timeout=wait,
                )
                metadata = (
                    snapshot.get("metadata", {}) if isinstance(snapshot, dict)
                    else getattr(snapshot, "metadata", {})
                )
                current_uid = metadata.get("conversation_uid") if isinstance(metadata, dict) else None
        except asyncio.TimeoutError as exc:
            if stale_raises:
                raise HistoryRefreshUnavailable(
                    f"timed out after {wait}s waiting for the daemon"
                ) from exc
            logger.debug(
                "session %s history refresh timed out; using cached history",
                self.session_id,
            )
            self._history_refresh_failed = True
            return self.history
        except Exception as e:
            if stale_raises:
                raise HistoryRefreshUnavailable(
                    f"daemon answered with an error: {e}"
                ) from e
            logger.debug(
                "session %s history refresh failed: %s", self.session_id, e
            )
            self._history_refresh_failed = True
            return self.history

        messages = getattr(snapshot, "messages", None)
        if messages is None and isinstance(snapshot, dict):
            messages = snapshot.get("messages", [])

        # StateService returns MessageDto snapshots with timestamps, metadata,
        # and thinking. Keep the complete wire shape in the engine mirror;
        # reducing messages to role/content here hides native tool-call IDs
        # from both the trajectory projector and the restored chat runtime.
        received: List[Dict[str, Any]] = []
        for message in messages or []:
            if isinstance(message, dict):
                received.append(message)
                continue
            to_dict = getattr(message, "to_dict", None)
            if callable(to_dict):
                received.append(to_dict())
                continue
            received.append(
                {
                    "role": getattr(message, "role", ""),
                    "content": getattr(message, "content", "") or "",
                    "timestamp": str(getattr(message, "timestamp", "") or ""),
                    "metadata": dict(getattr(message, "metadata", None) or {}),
                    "thinking": getattr(message, "thinking", None),
                }
            )
        since = (
            snapshot.get("since")
            if isinstance(snapshot, dict)
            else getattr(snapshot, "since", None)
        )
        if since is not None and since > len(held):
            # A tail past what is held cannot be joined; the next refresh
            # sends no anchor and gets all of it.
            if stale_raises:
                raise HistoryRefreshUnavailable(
                    "the daemon sent a tail the mirror cannot join"
                )
            self._history_anchor = ""
            self._history_refresh_failed = True
            return self.history
        raw_history = (held[:since] if since is not None else []) + received
        uid_changed = bool(previous_uid and current_uid and previous_uid != current_uid)
        display_history = raw_history
        native_session_id = (
            snapshot.get("session_id", "")
            if isinstance(snapshot, dict)
            else getattr(snapshot, "session_id", "")
        ) or ""
        # The agent's id changes with New Chat, /resume and /branch and at every restart (#3592).
        # A chat without a file here cannot be opened again, so it never replaces one that can.
        saved_id = getattr(self, "conversation_id", "")
        if (
            native_session_id
            and native_session_id != saved_id
            and (not saved_id or await asyncio.to_thread(self._has_history_file, native_session_id))
        ):
            self.conversation_id = native_session_id

            await self._notify_persistence_changed()
        if native_session_id and display_history and display_history[0].get("role") == "user":
            # Old resumed bases lost initialization metadata. Recover it
            # from typed source records for display only; the daemon and
            # raw mirror/anchor must remain byte-for-byte unchanged.
            try:
                workspace = getattr(self, "workspace", None)
                first = await asyncio.to_thread(
                    mark_system_initialization,
                    get_conversations_dir(Path(workspace) if workspace else None),
                    native_session_id,
                    display_history[0],
                )
                if first is not display_history[0]:
                    display_history = [first, *display_history[1:]]
            except Exception as exc:
                logger.debug("session %s display provenance unavailable: %s", self.session_id, exc)
        # Publish the raw mirror and what windows read together, with no await
        # between them: a caller that gives up mid-refresh records the mirror
        # its window holds, so the announcement it is owed is never lost (#927).
        self._raw_history = raw_history
        self._history_anchor = (
            snapshot.get("anchor", "")
            if isinstance(snapshot, dict)
            else getattr(snapshot, "anchor", "")
        ) or ""
        self._history_conversation_uid = current_uid if isinstance(current_uid, str) and current_uid else None
        self._history_authoritative = True
        self._history_refresh_failed = False
        # XML tool turns in the shape the web renders for native tools.
        self.history = web_history(display_history)
        seed_replaced, self._history_seeded = self._history_seeded, False
        unconfirmed_replaced = getattr(self, "_history_unconfirmed_shown", False)
        self._history_unconfirmed_shown = False
        owed_from = getattr(self, "_history_announce_from", None)
        self._history_announce_from = None
        current = anchor_digest(self._raw_history)
        if (
            uid_changed
            or seed_replaced
            or unconfirmed_replaced
            or (owed_from is not None and current != owed_from)
            or (notify and current != before)
        ):
            event = {"type": "history_updated"}
            if self._history_conversation_uid:
                event["conversation_uid"] = self._history_conversation_uid
            self._emit_event(event)
        return self.history

    # --- nonblocking open path -------------------------------------------

    def _disk_conversation_dir(self) -> Optional[Path]:
        """Where this session's daemon writes its conversation, when known.

        A daemon on another computer keeps its history there: disk seeding is
        for this machine's agents only.
        """
        if self.device or not self.workspace:
            return None
        from kollabor_config.config_utils import get_project_data_dir

        return Path(get_project_data_dir(Path(self.workspace))) / "conversations"

    def _has_history_file(self, conversation_id: str) -> bool:
        conversations_dir = self._disk_conversation_dir()
        return conversations_dir is not None and (conversations_dir / f"{conversation_id}.jsonl").is_file()

    def _disk_seed_id(self, conversations_dir: Path) -> str:
        """Return only a validated daemon-provided conversation id.

        Never infer ownership from file mtime: a workspace can contain several
        resumed agents and the newest log is not necessarily this session.
        Discovery/adoption supplies the id from its validated ``session_log``;
        otherwise the mirror waits for the daemon's first snapshot.
        """
        if not self.conversation_id:
            return ""
        candidate = conversations_dir / f"{self.conversation_id}.jsonl"
        snapshot = conversations_dir / "snapshots" / f"{self.conversation_id}_snapshot.json"
        return self.conversation_id if candidate.exists() or snapshot.exists() else ""

    async def get_history_nonblocking(
        self, limit: Optional[int] = None
    ) -> Dict[str, Any]:
        """The conversation without waiting on the daemon.

        The warm mirror answers at once; a cold one is seeded from this
        machine's disk. A background refresh (coalesced: one task, however
        many requests arrive) reconciles with the daemon afterward, and the
        ``history_updated`` event it emits when it lands brings late
        replies to the page instead of throwing them away. Until it lands the
        answer says ``stale``: the page replaces what it built from the seed.
        """
        if not self.history and not getattr(self, "_history_authoritative", False):
            conversations_dir = self._disk_conversation_dir()
            if conversations_dir is not None:
                conversation_id = self._disk_seed_id(conversations_dir)
                if conversation_id:
                    seeded = await read_history_from_disk_async(
                        conversations_dir, conversation_id
                    )
                    # The daemon may have authoritatively answered while the
                    # disk was read. Serialize this write with refresh_history.
                    async with self._history_lock:
                        if (
                            seeded
                            and not self.history
                            and not self._history_authoritative
                        ):
                            self.history = seeded
                            self._history_anchor = (
                                ""  # seed is not anchor-safe: refetch whole
                            )
                            self._history_seeded = True
        history = self.history[-limit:] if limit else self.history
        # An empty mirror the daemon never confirmed is unknown, not an empty
        # chat: an agent on another computer has no disk here to seed from, so
        # its page waits for the daemon's answer instead of showing "No
        # conversation messages yet" (#927).
        unconfirmed = not self.history and not getattr(self, "_history_authoritative", False)
        if unconfirmed:
            self._history_unconfirmed_shown = True
        self._schedule_refresh()
        turn_error = dict(self.last_turn_error) if self.last_turn_error else None
        if turn_error and limit and history is not self.history:
            turn_error = {
                **turn_error,
                "history_length": max(
                    0, turn_error["history_length"] - max(0, len(self.history) - limit)
                ),
            }
        return {
            "session_id": self.session_id,
            "history": history,
            "conversation_uid": getattr(self, "_history_conversation_uid", None),
            "last_turn_error": turn_error,
            "source": "disk" if self._history_seeded else "mirror",
            "stale": self._history_seeded or unconfirmed,
        }

    def _schedule_refresh(self, notify: bool = True) -> None:
        """One background refresh at a time, run again for a request made during it.

        ``notify``: announce what the refresh changed to the open windows
        (history_updated). Keeping the mirror warm needs no announcement.
        """
        if self.daemon is None:
            return
        self._history_refresh_notify = self._history_refresh_notify or notify
        if (
            self._history_refresh_task is not None
            and not self._history_refresh_task.done()
        ):
            self._history_refresh_again = True
            return
        self.history_syncing = True

        async def _run() -> None:
            retries = iter(HISTORY_UNCONFIRMED_RETRY_DELAYS_SECONDS)
            try:
                if self.daemon is None or not await asyncio.to_thread(lambda: self.alive):
                    return
                while True:
                    self._history_refresh_again = False
                    announce, self._history_refresh_notify = (
                        self._history_refresh_notify,
                        False,
                    )
                    await self.refresh_history(
                        notify=announce,
                        timeout=HISTORY_BACKGROUND_REFRESH_TIMEOUT_SECONDS,
                        requeue=False,
                    )
                    if (
                        not getattr(self, "_history_authoritative", False)
                        and getattr(self, "_history_refresh_failed", False)
                        and self.daemon is not None
                        and await asyncio.to_thread(lambda: self.alive)
                    ):
                        # The daemon has never answered: the page waits on this
                        # refresh alone, since it polls sessions, not history.
                        delay = next(retries, None)
                        if delay is not None:
                            self._history_refresh_notify = (
                                self._history_refresh_notify or announce
                            )
                            await asyncio.sleep(delay)
                            continue
                    if not self._history_refresh_again:
                        break
            except Exception as e:  # a background refresh never breaks a route
                logger.debug(
                    "session %s background refresh failed: %s", self.session_id, e
                )
            finally:
                self.history_syncing = False
                self._history_refresh_task = None

        self._history_refresh_task = asyncio.get_running_loop().create_task(
            _run(), name=f"session-history-{self.session_id}"
        )

    def _last_answer(self) -> str:
        """What the agent said last, unless somebody wrote after it or the mirror is stale."""
        if not self._history_refresh_failed:
            for row in reversed(self.history):
                text = content_to_text(row.get("content") or "")
                if row.get("role") == "user" or (row.get("role") == "assistant" and text.strip()):
                    return text if row["role"] == "assistant" else ""
        return ""

    def _schedule_turn_completion_refresh(
        self, turn_error: str, turn_error_fields: Dict[str, Any],
        event: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Refresh after turn completion without blocking daemon event reads."""
        if not turn_error:
            self.last_turn_error = None
        try:
            self._schedule_refresh(notify=True)
        except Exception as error:
            logger.warning(
                "session %s could not schedule turn-completion history refresh: %s",
                self.session_id,
                error,
                exc_info=(type(error), error, error.__traceback__),
            )

        async def update_turn_error() -> None:
            refresh = self._history_refresh_task
            if refresh is not None:
                await refresh
            self.last_turn_error = (
                {
                    "message": turn_error,
                    "history_length": len(self.history),
                    **turn_error_fields,
                }
                if turn_error
                else None
            )
            if self.phone_notifier is not None:
                self.phone_notifier.turn_ended(self, event or {}, bool(turn_error), self._last_answer())

        task = asyncio.create_task(
            update_turn_error(), name=f"session-turn-complete-{self.session_id}"
        )
        self._turn_completion_tasks.add(task)

        def finished(done: asyncio.Task) -> None:
            self._turn_completion_tasks.discard(done)
            try:
                error = done.exception()
            except asyncio.CancelledError:
                return
            if error is not None:
                logger.warning(
                    "session %s turn completion refresh failed: %s",
                    self.session_id,
                    error,
                    exc_info=(type(error), error, error.__traceback__),
                )

        task.add_done_callback(finished)

    def _emit_event(self, event: Dict[str, Any]) -> None:
        """Fan an engine-generated event out to this session's subscribers."""
        if self.daemon is None:
            return
        self.daemon.fan_out(event)

    async def send_message(
        self,
        content: Any,
        *,
        request_id: str | None = None,
        thread_id: str | None = None,
        origin_context: Dict[str, Any] | None = None,
        input_source: str | None = None,
        prompt_context: str | None = None,
        private_goal_reply: bool = False,
        private_goal_reply_id: str | None = None,
        goal_conversation_uid: str | None = None,
    ) -> Dict[str, Any]:
        """Submit a user turn. Returns once accepted, not once complete."""
        if private_goal_reply:
            # Check before sending: an older daemon would otherwise accept the
            # command and publish its result on the shared event stream.
            if self.daemon is None or self.daemon.rpc is None:
                return {"accepted": False, "reason": "daemon does not support private goal replies"}
            try:
                capability = await self.daemon.rpc.call("state.goal_reply_capabilities", {})
            except Exception:
                return {"accepted": False, "reason": "daemon does not support private goal replies"}
            if not isinstance(capability, dict) or capability.get("private_goal_reply") is not True:
                return {"accepted": False, "reason": "daemon does not support private goal replies"}
        voice_turn = (
            isinstance(origin_context, dict)
            and origin_context.get("source") == "livekit_voice"
        )
        if voice_turn:
            # The capability was issued in this process; the daemon checks its own,
            # so mirror it there, but only while this process still holds it.
            if not validate_voice_admission_context(origin_context):
                return {"accepted": False, "reason": "invalid voice admission capability"}
            admitted = await self.voice_admission("admit", context=origin_context)
            if admitted.get("admitted") is not True:
                return {"accepted": False, "reason": "invalid voice admission capability"}
        else:
            # Before the daemon has it: a phone may lock while the answer is on its way.
            request_id = request_id or uuid.uuid4().hex
            person_acted(self, request_id)
        try:
            kwargs = {
                "request_id": request_id,
                "thread_id": thread_id,
                "origin_context": origin_context,
            }
            if prompt_context is not None:
                kwargs["prompt_context"] = prompt_context
            if input_source is not None:
                kwargs["input_source"] = input_source
            if private_goal_reply:
                kwargs["private_goal_reply"] = True
                kwargs["private_goal_reply_id"] = private_goal_reply_id
                kwargs["goal_conversation_uid"] = goal_conversation_uid
            result = await self.state.send_message(content, **kwargs)
        except ReloadNeededError as exc:
            self.reload_needed = str(exc)
            agent_name = (
                self.agent
                or (self.daemon.agent_name if self.daemon else "")
                or "default"
            )
            enriched = ReloadNeededError(
                f"{agent_name} could not run the turn: {exc}. "
                "Its code changed on disk after it started. Restart it."
            )
            if voice_turn:
                # Revoke cleanup must not mask the reload-needed error the
                # route and voice worker rely on: voice_admission raises on
                # RPC errors, and the turn already failed for a real reason.
                try:
                    await self.voice_admission("revoke", context=origin_context)
                except Exception as revoke_error:
                    logger.warning(
                        "voice admission revoke failed for session %s (%s)",
                        self.session_id,
                        type(revoke_error).__name__,
                    )
            raise enriched from exc
        except BaseException:
            if voice_turn:
                try:
                    await self.voice_admission("revoke", context=origin_context)
                except Exception as revoke_error:
                    logger.warning(
                        "voice admission revoke failed for session %s (%s)",
                        self.session_id,
                        type(revoke_error).__name__,
                    )
            raise
        if voice_turn and not (isinstance(result, dict) and result.get("accepted")):
            await self.voice_admission("revoke", context=origin_context)
        if thread_id and isinstance(result, dict) and result.get("accepted"):
            self.__dict__.setdefault("known_thread_ids", set()).add(thread_id)
        return result

    async def send_message_batch(
        self,
        messages: list[Dict[str, Any]],
        *,
        expected_active_request_ids: tuple[str, ...],
        input_source: str | None = None,
        on_attempt: Any = None,
        on_admission: Any = None,
    ) -> Dict[str, Any]:
        """Admit an ordered Send Now batch through the session state service."""
        if not await asyncio.to_thread(lambda: self.alive):
            return {
                "accepted": False,
                "complete": False,
                "accepted_count": 0,
                "reason": "session_unavailable",
                "results": [],
            }
        submit = getattr(self.state, "send_message_batch", None)
        if not callable(submit):
            return {
                "accepted": False,
                "complete": False,
                "accepted_count": 0,
                "reason": "force_send_unavailable",
                "results": [],
            }
        batch_kwargs = {
            "expected_active_request_ids": expected_active_request_ids,
            "on_attempt": on_attempt,
            "on_admission": on_admission,
        }
        if input_source is not None:
            batch_kwargs["input_source"] = input_source
        for message in messages:
            person_acted(self, message["request_id"])
        result = await submit(messages, **batch_kwargs)
        if not isinstance(result, dict):
            raise TypeError("state.send_message_batch expected a result dict")
        return result

    async def poll_goal_reply(self, reply_id: str) -> Dict[str, Any]:
        """Poll one private goal reply without blocking the daemon RPC loop."""
        if self.daemon is None or self.daemon.rpc is None:
            return {"status": "missing", "message": "goal reply unavailable"}
        result = await self.daemon.rpc.call("state.poll_goal_reply", {"reply_id": reply_id})
        return result if isinstance(result, dict) else {"status": "missing", "message": "goal reply unavailable"}

    async def voice_admission(self, action: str, **params: Any) -> Dict[str, Any]:
        """Admit or revoke a voice capability in this session's daemon."""
        if self.daemon is None or self.daemon.rpc is None:
            raise RuntimeError(f"session {self.session_id} has no live daemon")
        result = await self.daemon.rpc.call(
            "state.voice_admission", {"action": action, **params}
        )
        if not isinstance(result, dict):
            raise TypeError("state.voice_admission expected a result dict")
        if result.get("error"):
            raise ValueError(str(result["error"]))
        return result

    async def record_interrupted_reply(self, turn_id: str, text: str) -> Dict[str, Any]:
        """Keep the part of a voice reply the listener heard before talking over it."""
        if self.daemon is None or self.daemon.rpc is None:
            raise RuntimeError(f"session {self.session_id} has no live daemon")
        result = await self.daemon.rpc.call(
            "state.voice_interrupted_reply", {"turn_id": turn_id, "text": text}
        )
        if not isinstance(result, dict):
            raise TypeError("state.voice_interrupted_reply expected a result dict")
        if result.get("error"):
            raise ValueError(str(result["error"]))
        if result.get("recorded"):
            await self.refresh_history(notify=True)  # open windows hear the new row
        return result

    def cancel_turn(self, voice_turn_id: str | None = None) -> None:
        """Ask the daemon to cancel the in-flight turn (fire and forget).

        With `voice_turn_id`, only while that voice turn is the one running: a
        typed turn that started after it runs on.
        """
        if self.daemon is None:
            return
        state = self.daemon.state
        if state is None:
            return
        person_acted(self, "stop")
        if voice_turn_id is None:
            self._track_cancel_task(
                state.cancel_current_request(), name=f"cancel-{self.session_id}"
            )
            # A cancelled tool call may never report a result or a turn end: tell
            # the open windows so a gem does not keep acting out the dead call.
            # Its late tool result arrives marked, so it restarts nothing.
            self.daemon.mark_cancelled()
            self._emit_event({"type": "turn_cancelled"})
            return

        async def cancel_voice_turn() -> None:
            result = await state.cancel_current_request(voice_turn_id=voice_turn_id)
            # Marked only for a stop that happened: a refused or queued cancel
            # leaves the running typed turn's tools unmarked.
            if result.get("cancelled") and not result.get("queued"):
                if self.daemon is not None:
                    self.daemon.mark_cancelled()
                self._emit_event({"type": "turn_cancelled"})

        self._track_cancel_task(
            cancel_voice_turn(), name=f"cancel-{self.session_id}"
        )

    def _track_cancel_task(self, coroutine: Awaitable[Any], *, name: str) -> None:
        """Keep fire-and-forget cancellation work observable and owned."""
        task = asyncio.create_task(coroutine, name=name)
        self._cancel_tasks.add(task)

        def finished(done: asyncio.Task) -> None:
            self._cancel_tasks.discard(done)
            try:
                error = done.exception()
            except asyncio.CancelledError:
                return
            if error is not None:
                logger.warning(
                    "session %s cancel request failed: %s",
                    self.session_id,
                    error,
                    exc_info=(type(error), error, error.__traceback__),
                )

        task.add_done_callback(finished)

    async def cancel_owned_turn(self, request_id: str) -> Dict[str, Any]:
        """Cancel only this admitted owner, without a current-turn fallback."""
        if self.daemon is None or self.daemon.rpc is None:
            return {"cancelled": False, "request_id": request_id}
        person_acted(self, "stop")
        if request_id.startswith("goal-"):
            result = await self.daemon.rpc.call("state.cancel_goal_reply", {"reply_id": request_id})
            if not isinstance(result, dict) or not isinstance(result.get("cancelled"), bool):
                raise TypeError("state.cancel_goal_reply expected a cancelled boolean")
            return {**result, "request_id": request_id}
        result = await self.daemon.rpc.call(
            "state.acp_cancel", {"request_id": request_id}
        )
        if not isinstance(result, dict):
            raise TypeError("state.acp_cancel expected a result dict")
        if result.get("error"):
            raise ValueError(str(result["error"]))
        if not isinstance(result.get("cancelled"), bool):
            raise TypeError("state.acp_cancel expected a cancelled boolean")
        if result["cancelled"]:
            self.daemon.mark_cancelled()
        return {**result, "request_id": request_id}

    # === permissions ===

    async def resolve_permission(
        self,
        tool_id: str,
        decision: str,
        scope: str = "once",
        option_id: str | None = None,
        permission_id: str | None = None,
    ) -> bool:
        """Answer a permission prompt the daemon is blocked on.

        The HTTP surface speaks decision+scope; the daemon speaks
        ``ConfirmationResponse`` names, so translate at this boundary.
        """
        if self.daemon is None or self.daemon.rpc is None or not permission_id:
            return False

        response = _confirmation_response_name(decision, scope)
        payload = {"tool_id": tool_id, "permission_id": permission_id, "control": response}
        if option_id is not None:
            payload = {"tool_id": tool_id, "permission_id": permission_id, "option_id": option_id}
        person_acted(self, permission_id)
        try:
            result = await self.daemon.rpc.call(
                PERMISSION_RESPONSE_RPC_METHOD,
                payload,
            )
        except Exception as e:
            logger.warning("permission response failed for %s: %s", tool_id, e)
            return False
        accepted = isinstance(result, dict) and result.get("ok") is True
        if accepted:
            self._pending_permissions.pop((tool_id, permission_id), None)
        return accepted

    # === event tracking ===

    async def _track_events(self) -> None:
        """Keep session-level counters and pending prompts in step with the daemon.

        SSE consumers get their own subscription; this one exists so that a
        session with no attached browser still reports accurate stats and knows
        which permission prompts are outstanding.
        """
        queue = self.subscribe()
        turn_error = ""
        turn_error_fields: Dict[str, Any] = {}
        try:
            while True:
                event = await queue.get()
                etype = event.get("type")
                if self.phone_notifier is not None:
                    try:
                        self.phone_notifier.on_event(self, event)
                    except Exception as error:  # never at the cost of the chat, never its text
                        logger.warning("phone notifier skipped a %s: %s", etype, type(error).__name__)

                if etype == "error":
                    turn_error = str(event.get("message") or "") or "engine error"
                    # Structured classification rides the event untouched so
                    # consumers read code/class, never message text (#549, #720).
                    turn_error_fields = {
                        key: event[key]
                        for key in ("error_class", "code", "provider", "retryable", "cause")
                        if event.get(key) is not None
                    }

                elif etype == "turn_start":
                    self._turn_in_progress = True
                    request_id = event.get("request_id")
                    turn_id = event.get("turn_id")
                    if request_id is not None or turn_id is not None:
                        self._active_turns.add(
                            (str(request_id or ""), str(turn_id or ""))
                        )
                    else:
                        self._unidentified_active_turns += 1
                    if event.get("generation") is None:
                        continue
                    # ACP can start another prompt while the prior completion
                    # is still persisting. Never display that prior turn as the
                    # new turn's usage if its completion arrives late.
                    self._acp_usage_display_turn = (
                        str(event.get("request_id") or ""), str(event.get("turn_id") or "")
                    )
                    self.acp_turn_usage = {}

                elif etype == "turn_complete":
                    if event.get("input_source") == "acp_client" and event.get("queued") is True:
                        # This admitted request was cancelled before a native
                        # turn started; it has no history or usage to count.
                        continue
                    request_id = event.get("request_id")
                    turn_id = event.get("turn_id")
                    if request_id is not None or turn_id is not None:
                        turn_key = (str(request_id or ""), str(turn_id or ""))
                        if turn_key not in self._active_turns and turn_id is not None:
                            # A batch turn can complete under another request id.
                            turn_key = next(
                                (key for key in self._active_turns if key[1] == str(turn_id)),
                                turn_key,
                            )
                        if turn_key in self._active_turns:
                            self._active_turns.discard(turn_key)
                        elif not self._active_turns and self._unidentified_active_turns:
                            self._unidentified_active_turns -= 1
                    elif self._unidentified_active_turns:
                        self._unidentified_active_turns -= 1
                    self._turn_in_progress = bool(
                        self._active_turns or self._unidentified_active_turns
                    )
                    self.total_turns += 1
                    self.total_input_tokens += int(event.get("input_tokens", 0) or 0)
                    self.total_output_tokens += int(event.get("output_tokens", 0) or 0)
                    # Reconciled per-prompt totals when the adapter reports
                    # them on the response; cleared each turn so a
                    # stale total never lingers on adapters without it (#495).
                    # Native turn ids are strings (native-<hex>, #1451); compare as text.
                    usage_turn = (str(event.get("request_id") or ""), str(event.get("turn_id") or ""))
                    if self._acp_usage_display_turn in (None, usage_turn):
                        self.acp_turn_usage = dict(event.get("turn_usage") or {})
                    # Keep consuming daemon events while history catches up.
                    # A disconnect can be queued behind this completion, and
                    # must clear stale permission prompts without waiting for
                    # a slow history RPC.
                    self._schedule_turn_completion_refresh(
                        turn_error, turn_error_fields, event
                    )
                    turn_error = ""
                    turn_error_fields = {}

                elif etype == "user_message":
                    # The daemon took a human's message into its history, from
                    # any window or its terminal: a window that opens mid-turn
                    # must find it in the mirror. The refresh announces nothing
                    # (open windows reload on turn_complete), so a turn that
                    # starts never reloads the page that sent it.
                    self._schedule_refresh(notify=False)

                elif etype in ("hub_message", "tool_result"):
                    # Mid-turn conversation movement (a background message
                    # landed, a tool wrote its result): keep the mirror warm
                    # without a per-event RPC -- one coalesced refresh serves
                    # any burst. turn_complete does its own awaited refresh.
                    self._schedule_refresh()

                elif etype == "voice_reply_cut":
                    # A talk-over's cut queued while its turn unwound landed
                    # after the RPC answered: open windows reload the cut reply.
                    self._schedule_refresh(notify=True)

                elif etype == "permission_request":
                    # Store the whole normalized event, not just the raw
                    # details: a client that reloads mid-prompt needs to
                    # re-render it, and the daemon will not re-send it.
                    tool_id = str(event.get("tool_id") or "")
                    if tool_id:
                        details = event.get("details") if isinstance(event.get("details"), dict) else {}
                        permission_id = str(event.get("permission_id") or details.get("permission_id") or "")
                        self._pending_permissions[(tool_id, permission_id)] = event
                elif etype == "permission_parked":
                    # Its turn ended and left the prompt open (a Stop, or 5 min
                    # unanswered): a window that loads it now must know.
                    tool_id = str(event.get("tool_id") or "")
                    permission_id = str(event.get("permission_id") or "")
                    key = (tool_id, permission_id)
                    stored = self._pending_permissions.get(key)
                    if stored is not None:
                        details = {**(stored.get("details") or {}), "parked": True}
                        self._pending_permissions[key] = {**stored, "details": details}
                elif etype == "acp_waiting":
                    self.acp_waiting = bool(event.get("waiting"))
                elif etype == "plan":
                    self.acp_plan = dict(event.get("payload") or {})
                elif etype == "usage_update":
                    self.acp_usage = dict(event.get("payload") or {})

                elif etype in ("permission_granted", "permission_denied", "permission_cancelled"):
                    tool_id = str(event.get("tool_id") or "")
                    event_id = str(event.get("permission_id") or "")
                    self._pending_permissions.pop((tool_id, event_id), None)
                elif etype == "acp_session":
                    self.acp_plan = {}
                    self.acp_usage = {}
                    self.acp_turn_usage = {}
                    self._acp_usage_display_turn = None
                    self.acp_waiting = False
                    protocol = event.get("protocol")
                    self.acp_protocol = protocol if isinstance(protocol, str) else "ACP protocol: unknown"
                    if isinstance(self.profile, ProfileSnapshot) and self.profile.provider == "acp":
                        self.profile.supports_vision = event.get("supports_vision") is True
                elif etype == "profile_changed":
                    payload = event.get("profile")
                    if isinstance(payload, dict) and payload.get("name"):
                        self.profile = ProfileSnapshot.from_dict(payload)

                        await self._notify_persistence_changed()
                        self._profile_revision += 1
                        if self.profile.provider != "acp":
                            self.acp_plan = {}
                            self.acp_usage = {}
                            self.acp_turn_usage = {}
                            self._acp_usage_display_turn = None
                            self.acp_waiting = False

                elif etype == "spend_limit":
                    self.spend_limit = event.get("state")

                elif etype == "daemon_closed":
                    self._pending_permissions.clear()
                    break
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("session %s event tracking stopped: %s", self.session_id, e)
        finally:
            self.unsubscribe(queue)

    # === serialization ===

    def to_dict(self) -> Dict[str, Any]:
        identity = self.daemon.identity if self.daemon else ""
        agent_name = (
            self.agent or (self.daemon.agent_name if self.daemon else "") or "default"
        )
        model = getattr(self.profile, "model", "")
        provider = getattr(self.profile, "provider", "")
        harness = ""
        if provider == "acp":
            harness = getattr(self.profile, "description", "") or getattr(self.profile, "name", "")
        return {
            "harness": harness,
            "provider": provider,
            "protocol": self.acp_protocol if provider == "acp" else None,
            "acp_waiting": self.acp_waiting,
            "acp_usage": self.acp_usage,
            "acp_turn_usage": self.acp_turn_usage,
            "acp_plan": self.acp_plan,
            "session_id": self.session_id,
            "conversation_id": self.conversation_id,
            "name": self.display_name or session_display_name(self.session_id),
            "external": self.external,
            "profile": getattr(self.profile, "name", str(self.profile or "")),
            "model": model,
            # What the daemon will send next (mirrored by apply_profile_mirror).
            "effort": getattr(self.profile, "effort", "") or "",
            "model_override_env": getattr(self, "_model_override_env", ""),
            "effort_override_env": getattr(self, "_effort_override_env", ""),
            "supports_vision": (
                bool(getattr(self.profile, "supports_vision", False))
                if provider == "acp" else supports_vision(model, provider)
            ),
            "agent": agent_name,
            "reload_needed": self.reload_needed is not None,
            "reload_needed_error": self.reload_needed or "",
            "workspace": self.workspace,
            "device": self.device,
            # The mode name, matching permissions.py; None (unknown) while the
            # facts read has not answered or last failed. Reporting a guessed
            # mode here would let the UI act on permissions the agent does not
            # have.
            "approval_mode": (
                self.approval_mode
                if self.approval_mode in _APPROVAL_MODE_MAP
                and not self.approval_mode_warning
                else None
            ),
            "approval_mode_warning": self.approval_mode_warning,
            "spend_limit": None if provider == "acp" else self.spend_limit,
            "persistence_warning": self.persistence_warning,
            "deletion_pending": self.deletion_pending,
            "deletion_warning": self.deletion_warning,
            "created_at": self.created_at.isoformat(),
            "total_turns": self.total_turns,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "history_length": len(self.history),
            "active": self.alive,
            "identity": identity,
            "daemon_pid": self.daemon.pid if self.daemon else 0,
            "mcp_servers": self.mcp_server_names,
        }
