"""LLM Coordinator for Kollab.

Central orchestrator that wires together all LLM subsystems:
kollabor-ai (conversation, API, context), kollabor-agent (tools, MCP, queue),
kollabor-tui (display, status), and kollabor-events (hooks).
"""

import asyncio
import logging
import re
import uuid
from collections.abc import Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional, cast

from kollabor.user_input_source import HUMAN_USER_INPUT_SOURCES, UserInputSource
from kollabor_agent import BackgroundTaskManager, NativeToolsHandler
from kollabor_agent.execution_context import remote_task_id
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.queue_processor import (
    CancellationOrigin,
    QueuedInput,
    QueueHandoffInput,
    QueueProcessor,
    TaggedInput,
    batch_request_ids,
    merge_voice_origin_contexts,
)
from kollabor_agent.spend_limit import SpendLimit
from kollabor_agent.tool_executor import ToolExecutor
from kollabor_agent.voice_admission import (
    is_voice_origin,
    validate_voice_admission_context,
    validate_voice_origin,
)
from kollabor_ai import (
    ConversationManager,
    KollaborConversationLogger,
    ResponseParser,
    SystemPromptBuilder,
)
from kollabor_ai.api_communication_service import APICommunicationService
from kollabor_ai.context_injection import ContextService as ContextInjectionService
from kollabor_ai.context_service import ContextService
from kollabor_ai.conversation_logger import utc_stamp
from kollabor_ai.goal_image_scope import current_goal_image_scope
from kollabor_ai.message_content import (
    EphemeralImageStore,
    MessageContent,
    MessageContentError,
    chat_stream_parts,
    combine_message_contents,
    contains_image_content,
    content_to_text,
    normalize_message_content,
    serialize_gemini_parts,
)
from kollabor_ai.providers.registry import ProviderRegistry, create_config_from_profile
from kollabor_ai.providers.transformers import ToolCallAccumulator
from kollabor_ai.usage_ledger import resolve_pricing
from kollabor_config import LLMTaskConfig, get_project_data_dir
from kollabor_events import EventType, Hook, HookPriority
from kollabor_events.data_models import ConversationMessage
from kollabor_tui import MessageDisplayService
from kollabor_tui.display_tap import publish_semantic

from .acp_bridge import ACPError, ACPSteeringUnconfirmed
from .agent_hud import (
    AgentHudEntry,
    agent_hud_hub_metadata,
    format_agent_hud,
    merge_agent_hud_with_user_message,
    normalize_hud_label,
)
from .hook_system import LLMHookSystem
from .message_handler import MessageHandler
from .session_manager import SessionManager
from .status_service import StatusService
from .streaming_handler import StreamingHandler
from .voice_mode import SAID, VoiceMode

logger = logging.getLogger(__name__)

FORCE_SEND_STOP_TIMEOUT_SECONDS = 35.0


class _QueueHandoffBatchLease:
    """One in-process owner for a pre-reserved native queue handoff prefix."""

    __slots__ = (
        "uid",
        "revision",
        "scope_id",
        "incarnation",
        "batch_id",
        "claim_id",
        "request_ids",
        "attempt_ids",
        "processor",
        "gate_token",
        "reservations",
        "generation",
        "next_index",
        "accepted_count",
        "gate_released",
        "drain_action_done",
        "closed",
    )

    def __init__(
        self,
        *,
        uid: str,
        revision: int,
        scope_id: str,
        incarnation: str,
        batch_id: str,
        claim_id: str,
        request_ids: tuple[str, ...],
        processor: Any,
        gate_token: object,
        reservations: list[object | None],
        generation: int,
    ) -> None:
        self.uid = uid
        self.revision = revision
        self.scope_id = scope_id
        self.incarnation = incarnation
        self.batch_id = batch_id
        self.claim_id = claim_id
        self.request_ids = request_ids
        self.attempt_ids: set[str] = set()
        self.processor = processor
        self.gate_token = gate_token
        self.reservations = reservations
        self.generation = generation
        self.next_index = 0
        self.accepted_count = 0
        self.gate_released = False
        self.drain_action_done = False
        self.closed = False


class _ACPQueueHandoffBatchLease:
    """Exact ACP orchestrator/runner token for one queue handoff prefix."""

    __slots__ = (
        "uid",
        "revision",
        "scope_id",
        "incarnation",
        "batch_id",
        "claim_id",
        "request_ids",
        "force_send",
        "attempt_ids",
        "acp",
        "runner",
        "runner_token",
        "next_index",
        "accepted_count",
        "in_doubt",
        "closed",
    )

    def __init__(
        self,
        *,
        uid: str,
        revision: int,
        scope_id: str,
        incarnation: str,
        batch_id: str,
        claim_id: str,
        request_ids: tuple[str, ...],
        force_send: bool,
        acp: Any,
        runner: Any,
        runner_token: object,
        in_doubt: bool = False,
    ) -> None:
        self.uid = uid
        self.revision = revision
        self.scope_id = scope_id
        self.incarnation = incarnation
        self.batch_id = batch_id
        self.claim_id = claim_id
        self.request_ids = request_ids
        self.force_send = force_send
        self.attempt_ids: set[str] = set()
        self.acp = acp
        self.runner = runner
        self.runner_token = runner_token
        self.next_index = 0
        self.accepted_count = 0
        self.in_doubt = in_doubt
        self.closed = False


def _acp_unavailable_result(acp: Any) -> Dict[str, Any]:
    result = {"status": "rejected", "reason": "acp_unavailable"}
    closing = getattr(acp, "closing_reason", None)
    error = getattr(acp, "startup_error", None)
    if isinstance(closing, str) and closing:
        result["message"] = closing  # the model fallback is switching away (#548)
    elif isinstance(error, str) and error:
        result["message"] = f"ACP could not start: {error}"
    return result

_ACTIVE_OPERATION_PHASES = frozenset(
    {
        "provider_request",
        "provider_streaming",
        "provider_retry_wait",
        "provider_response",
        "provider_failed",
        "provider_cancelled",
        "tool_permission",
        "tool_execution",
        "tool_complete",
        "cancellation_cleanup",
    }
)
_ACTIVE_OPERATION_CLEANUP_STATES = frozenset(
    {"requested", "pending", "complete", "failed", "superseded"}
)


class LLMService:
    """Core LLM service providing essential language model functionality.

    This service is initialized as a core component and cannot be disabled.
    It manages conversation history, model communication, and intelligent
    conversation logging with memory features.
    """

    # Admission-serial cursor protocol state (#676 r7) as class defaults:
    # instances built via ``object.__new__`` (isolated tests, thin doubles)
    # still carry the protocol, and each instance rebinds its own counter on
    # first claim (ints are immutable, so no cross-instance sharing).
    _turn_serial = 0
    _cursor_winner_serial = -1
    _continue_serial: int | None = None
    # Chain-local tail (#676): the last row of the batch/continuation chain
    # a tool loop is walking, kept separate from the shared cursor pointer
    # a mid-run mention completion may advance. _batch_tail_serial applies
    # the continue-ticket discipline: an older suspended batch completing
    # late must not clobber a newer batch's tail.
    _batch_tail_uuid: str | None = None
    _batch_tail_serial: int | None = None
    # Whether the user listens to this agent (#3506). This one is off for good: each
    # service makes its own (_init_config).
    voice_mode = VoiceMode()
    _acp_voice_note: tuple[Any, str] = (None, "")  # (CLI session, the state note it has)

    def _is_hidden_voice_message(self, message) -> bool:
        """The user message that carries a hidden voice turn's instruction."""
        if (message.metadata or {}).get("tool_output_batch"):
            return False
        origin = getattr(getattr(self, "_queue_processor", None), "active_origin_context", None)
        return (
            isinstance(origin, dict)
            and origin.get("voice_hidden") is True
            and validate_voice_admission_context(origin)
        )

    def _add_conversation_message(
        self, message_or_role, content=None, parent_uuid=None, metadata=None, *, publish_user_event=True
    ) -> str:
        """Add a message to both conversation manager and legacy history.

        This wrapper method ensures that messages are added to both the
        ConversationManager and the legacy conversation_history for compatibility.

        Args:
            message_or_role: Either a ConversationMessage object or a role string
            content: Message content (required if first arg is role string)
            parent_uuid: Optional parent UUID for message threading

        Returns:
            UUID of the added message
        """
        from kollabor_events.data_models import ConversationMessage

        # Handle both signatures: ConversationMessage object or separate role/content
        if isinstance(message_or_role, ConversationMessage):
            message = message_or_role
            role = message.role
            content = message.content
        else:
            role = message_or_role
            if content is None:
                raise TypeError("Content is required when role is provided as string")
            message = ConversationMessage(
                role=role, content=content, metadata=dict(metadata or {})
            )
        hidden = role == "user" and self._is_hidden_voice_message(message)
        if hidden:
            message.metadata["hidden"] = True

        # Add to conversation manager if available
        if hasattr(self, "conversation_manager") and self.conversation_manager:
            message_uuid = self.conversation_manager.add_message(
                role=role,
                # ConversationManager has legacy text-search/reporting helpers;
                # the canonical structured message remains in conversation_history.
                content=content_to_text(content),
                parent_uuid=parent_uuid,
                metadata=dict(getattr(message, "metadata", None) or metadata or {}),
            )
        else:
            # Fallback - create a UUID if conversation manager not available
            import uuid

            message_uuid = str(uuid.uuid4())

        # conversation_history: primary list used by API calls
        # conversation_manager: adds persistence, UUID tracking, metadata
        # both systems stay synchronized
        self.conversation_history.append(message)
        pending_plugin_admission = (
            role == "user"
            and isinstance(getattr(message, "metadata", None), dict)
            and (
                message.metadata.get("chat_stream_trigger_llm") is True
                or message.metadata.get("chat_stream_pending_input_id")
            )
        )
        if role == "user" and not hidden and publish_user_event and not pending_plugin_admission:
            # What mirrors this conversation (the engine) follows it by these,
            # so a window opened mid-turn shows the message being answered.
            metadata = getattr(message, "metadata", None)
            event_fields = {}
            if isinstance(metadata, dict):
                for field in (
                    "request_id",
                    "request_ids",
                    "input_id",
                    "turn_id",
                    "operator_inputs",
                    "chat_stream_trigger_llm",
                ):
                    value = metadata.get(field)
                    if value is not None:
                        event_fields[field] = value
                display_text = metadata.get("chat_stream_display_text")
                if isinstance(display_text, str):
                    event_fields["display_text"] = display_text
            publish_semantic(
                getattr(self, "event_bus", None),
                "user_message",
                role="user",
                text=content_to_text(content),
                **event_fields,
            )

        return cast(str, message_uuid)

    async def inject_system_message(
        self, content: str, subtype: str = "injection"
    ) -> None:
        """Queue an agent HUD entry and log it.

        Use this for non-human runtime context. It must not create a
        standalone model turn; queued HUD diffs are merged into the next
        real user or actionable hub turn.

        Args:
            content: Message content to inject
            subtype: Message subtype for logging (e.g. 'hub_result', 'nudge')
        """
        normalized_subtype = normalize_hud_label(subtype, fallback="injection")
        entry = self.queue_agent_hud(
            section="system",
            label=normalized_subtype,
            content=content,
        )
        formatted_content = format_agent_hud([entry]) if entry else ""

        if (
            formatted_content
            and hasattr(self, "conversation_logger")
            and self.conversation_logger
        ):
            # The HUD entry is queued already: a history write failure must not
            # stop the caller (grants, hub results) from completing.
            try:
                await self.conversation_logger.log_system_message(
                    formatted_content,
                    parent_uuid=getattr(self, "current_parent_uuid", None),
                    subtype=normalized_subtype,
                )
            except Exception as exc:
                logger.warning("HUD entry not written to history: %s", exc)
                display = getattr(self, "message_display_service", None)
                if display is not None:
                    display.display_system_message(
                        "Conversation history not saved for this message."
                    )

    async def inject_tool_grant(
        self,
        tool_name: str,
        reason: str = "",
    ) -> None:
        """Inject a tool grant notification for the current agent.

        Called by the plugin system or permission system when a new
        tool becomes available mid-session. Renders the tool's
        documentation from the registry, updates the bundle scope,
        and injects a user message with the [notification] prefix.

        Args:
            tool_name: The registry name of the newly available tool
                (e.g. 'file-read', 'hub-msg').
            reason: Optional explanation for why the tool is being
                granted. E.g. 'MCP server github connected'.
        """
        from kollabor_agent.tool_generators.markdown import render_tool_markdown
        from kollabor_agent.tool_registry import get_registry

        tool = get_registry().get(tool_name)
        if tool is None:
            logger.warning(f"inject_tool_grant: unknown tool '{tool_name}', skipping")
            return

        # Update the bundle scope to include the new tool
        current_scope = self.tool_executor._bundle_tools
        if current_scope is not None:
            if tool_name not in current_scope:
                updated = list(current_scope) + [tool_name]
                self.tool_executor.set_bundle_scope(updated)

        await self._refresh_native_tools_after_scope_change()

        # Render docs and inject notification
        docs = render_tool_markdown(tool)
        reason_block = f" ({reason})" if reason else ""

        xml_tag = tool.xml_tag_name
        content = (
            f"[notification] new tool available{reason_block}\n\n"
            f"you now have access to the `{tool_name}` tool.\n\n"
            f"{docs}\n\n"
            f"start using `<{xml_tag}>` from your next turn onwards."
        )

        await self.inject_system_message(content, subtype="tool_grant")
        logger.info(f"Tool grant injected: {tool_name}{reason_block}")

        # Env-notification: tool grant (fire-and-forget). The grant flow
        # must not fail because the env rail is down, but the outage must
        # be visible.
        try:
            from kollabor_ai.notifications.producer import push_env

            delivered = push_env(
                self.event_bus,
                "capability",
                f"+tool:{tool_name}",
                kind="tool_grant",
            )
        except Exception as exc:  # import or unexpected failure
            delivered = False
            logger.warning(
                "tool-grant env notification for %s could not be sent (%s)",
                tool_name,
                exc,
            )
        if not delivered:
            logger.warning(
                "tool-grant env notification for %s was NOT delivered",
                tool_name,
            )

    async def inject_tool_revoke(
        self,
        tool_name: str,
        reason: str = "",
    ) -> None:
        """Inject a tool revoke notification for the current agent.

        Called when a tool becomes unavailable mid-session (plugin
        shutdown, MCP server disconnect, user command). Updates the
        bundle scope and injects a notification.

        Args:
            tool_name: The registry name of the tool being revoked.
            reason: Optional explanation for why.
        """
        # Update the bundle scope to remove the tool
        current_scope = self.tool_executor._bundle_tools
        if current_scope is not None and tool_name in current_scope:
            updated = [t for t in current_scope if t != tool_name]
            self.tool_executor.set_bundle_scope(updated)

        await self._refresh_native_tools_after_scope_change()

        reason_block = f" ({reason})" if reason else ""

        # Find the xml tag for the tool
        xml_tag = tool_name
        try:
            from kollabor_agent.tool_registry import get_registry

            tool = get_registry().get(tool_name)
            if tool:
                xml_tag = tool.xml_tag_name
        except Exception as exc:
            logger.debug(
                "Could not resolve xml tag for revoked tool %s, using "
                "tool name as tag: %s",
                tool_name,
                exc,
            )

        content = (
            f"[notification] tool revoked{reason_block}\n\n"
            f"you no longer have access to the `{tool_name}` tool. "
            "attempts to use it will return an error. the tool has "
            "been removed from your available tool list.\n\n"
            f"do not emit `<{xml_tag}>` tags in your responses."
        )

        await self.inject_system_message(content, subtype="tool_revoke")
        logger.info(f"Tool revoke injected: {tool_name}{reason_block}")

        # Env-notification: tool revoke (fire-and-forget). The revoke flow
        # must not fail because the env rail is down, but the outage must
        # be visible.
        try:
            from kollabor_ai.notifications.producer import push_env

            delivered = push_env(
                self.event_bus,
                "capability",
                f"-tool:{tool_name}",
                kind="tool_revoke",
            )
        except Exception as exc:  # import or unexpected failure
            delivered = False
            logger.warning(
                "tool-revoke env notification for %s could not be sent (%s)",
                tool_name,
                exc,
            )
        if not delivered:
            logger.warning(
                "tool-revoke env notification for %s was NOT delivered",
                tool_name,
            )

    async def _refresh_native_tools_after_scope_change(self) -> None:
        """Reload native tool schemas after dynamic tool scope changes."""
        native_tools = getattr(self, "_native_tools", None)
        load_tools = getattr(native_tools, "load_tools", None)
        if not callable(load_tools):
            return
        try:
            await load_tools()
        except Exception as e:
            logger.debug("Failed to refresh native tool schemas: %s", e)

    def __init__(
        self,
        config,
        event_bus,
        renderer,
        profile_manager=None,
        agent_manager=None,
        default_timeout: Optional[float] = None,
        enable_metrics: bool = False,
    ):
        """Initialize the core LLM service.

        Args:
            config: Configuration manager instance
            event_bus: Event bus for hook registration
            renderer: Terminal renderer for output
            profile_manager: Profile manager for LLM endpoint profiles
            agent_manager: Agent manager for agent/skill system
            default_timeout: Default timeout for background tasks in seconds
            enable_metrics: Whether to enable detailed task metrics tracking
        """
        # Initialize in logical phases
        self._init_config(
            config,
            default_timeout,
            enable_metrics,
            profile_manager,
            agent_manager,
            event_bus,
            renderer,
        )
        self._conversation_admission_lock = asyncio.Lock()
        self._conversation_revision = 0
        self._init_conversation_system(config)
        self._init_tools_and_parsers(config, event_bus, renderer)
        self._init_api_service(config)
        self._init_stats_and_metrics()
        self._init_components()
        self._init_hooks()
        # Cancellation cleanup tasks are keyed to their generation. Relay
        # admission waits for all in-flight cleanup so an older background
        # cancel cannot reach a later remote turn.
        self._cancellation_cleanup_tasks: dict[int, asyncio.Task | None] = {}
        self._queue_handoff_batch_lease: _QueueHandoffBatchLease | None = None
        self._acp_queue_handoff_batch_lease: _ACPQueueHandoffBatchLease | None = None

        logger.info("Core LLM Service initialized")

    def _init_config(
        self,
        config,
        default_timeout,
        enable_metrics,
        profile_manager,
        agent_manager,
        event_bus,
        renderer,
    ):
        """Initialize configuration and core dependencies."""
        self.config = config
        self.event_bus = event_bus
        self.renderer = renderer
        self.profile_manager = profile_manager
        self.voice_mode = VoiceMode(
            lambda text: publish_semantic(self.event_bus, "voice_say", text=text)
        )
        self.agent_manager = agent_manager
        self._initialize_active_operation_tracking()

        # True once the agent has completed at least one turn. Used by
        # auto_grant_mcp_tools to skip boot-time connects (tools are already
        # in the initial system prompt) and only fire per-tool grants for
        # MCP servers that connect mid-conversation.
        self._first_turn_complete = False

        # Timeout and metrics configuration
        self.default_timeout = default_timeout
        self.enable_metrics = enable_metrics

        # Load task management configuration using structured dataclass
        task_config_dict = config.get("kollabor.llm.task_management", {})
        self.task_config = LLMTaskConfig.from_dict(task_config_dict)

    def _initialize_active_operation_tracking(self) -> None:
        self._active_operation_generation = 0
        self._active_operation: dict[str, Any] = {
            "task_id": None,
            "generation": 0,
            "phase": "idle",
            "provider": None,
            "request_id": None,
            "tool_name": None,
            "tool_call_id": None,
            "tool_call_id_generated": False,
            "cancel_generation": None,
            "cleanup_state": "none",
        }

    def _init_conversation_system(self, config):
        """Initialize conversation state, logger, and manager."""
        from kollabor_config.config_utils import get_conversations_dir

        # Conversation state
        self.conversation_history: List[ConversationMessage] = []
        self._image_store = EphemeralImageStore()
        self._pending_agent_hud: List[AgentHudEntry] = []
        # Note: max_queue_size is now owned by QueueProcessor, accessed via property

        # Initialize conversation logger with intelligence features
        conversations_dir = get_conversations_dir()
        conversations_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

        # Initialize raw conversation logging directory (inside conversations/)
        self.raw_conversations_dir = conversations_dir / "raw"
        self.raw_conversations_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.conversation_logger = KollaborConversationLogger(conversations_dir)

        # Set conversations_dir on config for ConversationManager (kollabor-ai needs it externally)
        self.config._conversations_dir = conversations_dir

        # Initialize conversation manager for advanced features
        self.conversation_manager = ConversationManager(
            config=self.config, conversation_logger=self.conversation_logger
        )

    def get_conversation_revision(self) -> int:
        value = getattr(self, "_conversation_revision", 0)
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0

    def _current_conversation_uid(self) -> str | None:
        manager = getattr(self, "conversation_manager", None)
        value = getattr(manager, "conversation_uid", None)
        try:
            value = value() if callable(value) else value
        except Exception:
            return None
        return value if isinstance(value, str) and value else None

    @asynccontextmanager
    async def conversation_transition(self):
        """Fence session replacement against queue provider admission."""
        lock = getattr(self, "_conversation_admission_lock", None)
        if lock is None:
            lock = asyncio.Lock()
            self._conversation_admission_lock = lock
        async with lock:
            changed = False

            def mark_changed() -> None:
                nonlocal changed
                changed = True

            try:
                yield mark_changed
            finally:
                if changed:
                    self._conversation_revision = self.get_conversation_revision() + 1
                    self._notify_web_queue_identity_change()

    def _notify_web_queue_identity_change(self) -> None:
        self._wake_web_queue_runtime()

    def _wake_web_queue_runtime(self) -> None:
        """Wake daemon queue scheduling after identity or turn state changes."""
        try:
            runtime = self.event_bus.get_service("web_message_queue_runtime")
            wake = getattr(runtime, "wake_all", None)
            if callable(wake):
                wake()
        except Exception:
            logger.debug("WebUI queue wake after conversation transition failed")

    async def submit_queued_human_input(
        self,
        message: MessageContent,
        *,
        queue_handoff: Any,
        batch_lease: object | None = None,
    ) -> Dict[str, Any]:
        """Admit one worker-owned item under the captured conversation fence."""
        from .queue_handoff import QueueHandoffContext

        if not isinstance(queue_handoff, QueueHandoffContext):
            return {"status": "rejected", "reason": "invalid_queue_capability"}
        if queue_handoff.force_send:
            return await self.submit_forced_queue_handoff_input(
                message, queue_handoff, batch_lease=batch_lease
            )
        if batch_lease is not None:
            return {"status": "rejected", "reason": "invalid_queue_batch"}
        if self._can_handle_plain_queue_input_during_active_turn(
            message, queue_handoff
        ):
            steered = await self._submit_plain_queue_input_during_active_turn(
                message, queue_handoff
            )
            if steered is not None:
                return steered
        async with self._conversation_admission_lock:
            current_uid = self._current_conversation_uid()
            current_revision = self.get_conversation_revision()
            if (
                current_uid != queue_handoff.conversation_uid
                or current_revision != queue_handoff.conversation_revision
            ):
                return {"status": "rejected", "reason": "stale_conversation"}
            return await self.submit_human_input(
                message,
                source=UserInputSource.STATE_RPC,
                request_id=queue_handoff.request_id,
                queue_handoff=queue_handoff,
                force_next_turn=queue_handoff.force_send,
            )

    def _can_handle_plain_queue_input_during_active_turn(
        self, message: MessageContent, queue_handoff: Any
    ) -> bool:
        """Limit active-turn handoffs to direct WebUI text/image inputs."""
        from .queue_handoff import QueueHandoffContext

        if not isinstance(queue_handoff, QueueHandoffContext) or queue_handoff.force_send:
            return False
        try:
            message_text = content_to_text(message)
        except (TypeError, ValueError):
            return False
        if message_text.lstrip().startswith("/"):
            return False
        return self.can_handle_plain_queue_input_during_active_turn()

    def can_handle_plain_queue_input_during_active_turn(self) -> bool:
        """Whether an active ACP turn can steer or stop for a plain queue input."""
        runner = self._plain_queue_input_runner()
        return runner is not None

    def can_steer_active_turn(self) -> bool:
        """Whether a harness turn runs now that takes messages while it works."""
        runner = self._plain_queue_input_runner()
        return bool(runner is not None and getattr(runner, "supports_steering", False))

    def _plain_queue_input_runner(self):
        """Return the live ACP runner if no earlier plain queue input blocks it."""
        acp = self._active_acp()
        runner = getattr(acp, "_runner", None)
        if not (
            acp is not None
            and getattr(acp, "active", False) is True
            and getattr(runner, "_active_context", None) is not None
        ):
            return None
        if any(
            getattr(queued, "source", None) == UserInputSource.STATE_RPC.value
            for queued in tuple(runner._queue._queue)
        ):
            return None
        return runner

    async def _submit_plain_queue_input_during_active_turn(
        self, message: MessageContent, queue_handoff: Any
    ) -> Dict[str, Any] | None:
        """Steer when supported, or stop the active turn before admitting."""
        lease = await self.begin_queue_handoff_batch(
            conversation_uid=queue_handoff.conversation_uid,
            conversation_revision=queue_handoff.conversation_revision,
            queue_scope_id=queue_handoff.queue_scope_id or "",
            queue_incarnation=queue_handoff.queue_incarnation or "",
            batch_id=queue_handoff.batch_id or "",
            claim_id=queue_handoff.claim_id or "",
            request_ids=(queue_handoff.request_id,),
            force_send=False,
        )
        if not isinstance(lease, _ACPQueueHandoffBatchLease):
            return None
        try:
            result = await self._submit_forced_acp_queue_handoff(
                message, queue_handoff, lease
            )
        except BaseException:
            self.finish_queue_handoff_batch(
                lease,
                accepted_count=lease.accepted_count,
                uncertain=lease.in_doubt
                or queue_handoff.provider_admission_started
                or queue_handoff.history_row_preexisting
                or queue_handoff.recording_status == "uncertain",
            )
            raise
        if not self.finish_queue_handoff_batch(
            lease,
            accepted_count=lease.accepted_count,
            uncertain=lease.in_doubt or queue_handoff.recording_status == "uncertain",
        ):
            # The owner changed under the lease (harness switched or restarted).
            self.finish_queue_handoff_batch(
                lease, accepted_count=lease.accepted_count, uncertain=True
            )
        return result

    async def submit_forced_queue_handoff_input(
        self,
        message: MessageContent,
        queue_handoff: Any,
        *,
        batch_lease: object | None = None,
    ) -> Dict[str, Any]:
        """Admit one Send Now item through the shared native/ACP queue gate.

        Batch workers pass their existing lease. A standalone input reserves
        the same gate as a batch of one, so both paths stop the current owner
        and place this input ahead of the waiting queue without steering.
        """
        from .queue_handoff import QueueHandoffContext

        if (
            not isinstance(queue_handoff, QueueHandoffContext)
            or not queue_handoff.force_send
        ):
            return {"status": "rejected", "reason": "invalid_queue_capability"}
        if batch_lease is not None:
            return await self._submit_forced_queue_handoff(
                message, queue_handoff, batch_lease
            )

        lease = await self.begin_queue_handoff_batch(
            conversation_uid=queue_handoff.conversation_uid,
            conversation_revision=queue_handoff.conversation_revision,
            queue_scope_id=queue_handoff.queue_scope_id or "",
            queue_incarnation=queue_handoff.queue_incarnation or "",
            batch_id=queue_handoff.batch_id or "",
            claim_id=queue_handoff.claim_id or "",
            request_ids=(queue_handoff.request_id,),
        )
        if lease is None:
            return {"status": "rejected", "reason": "force_send_unavailable"}

        uncertain = getattr(lease, "in_doubt", False) is True
        try:
            result = await self._submit_forced_queue_handoff(
                message, queue_handoff, lease
            )
        except BaseException:
            uncertain = uncertain or (
                queue_handoff.provider_admission_started
                or queue_handoff.history_row_preexisting
                or queue_handoff.recording_status == "uncertain"
            )
            try:
                self.finish_queue_handoff_batch(
                    lease,
                    accepted_count=getattr(lease, "accepted_count", 0),
                    uncertain=uncertain,
                )
            except Exception:
                logger.warning("Single-input queue handoff finalization failed")
            raise

        uncertain = uncertain or queue_handoff.recording_status == "uncertain"
        if not self.finish_queue_handoff_batch(
            lease,
            accepted_count=getattr(lease, "accepted_count", 0),
            uncertain=uncertain,
        ):
            raise RuntimeError("Single-input queue handoff finalization failed")
        return result

    async def begin_queue_handoff_batch(
        self,
        *,
        conversation_uid: str,
        conversation_revision: int,
        queue_scope_id: str,
        queue_incarnation: str,
        batch_id: str,
        claim_id: str,
        request_ids: tuple[str, ...],
        force_send: bool = True,
    ) -> object | None:
        """Reserve the full native prefix and stop the active turn once.

        The returned object is an in-process capability. It is never accepted
        from a client or serialized through RPC.
        """
        if (
            not isinstance(conversation_uid, str)
            or not conversation_uid
            or isinstance(conversation_revision, bool)
            or not isinstance(conversation_revision, int)
            or conversation_revision < 0
            or any(
                not isinstance(value, str) or not value
                for value in (
                    queue_scope_id,
                    queue_incarnation,
                    batch_id,
                    claim_id,
                )
            )
            or not isinstance(request_ids, tuple)
            or not request_ids
            or any(not isinstance(item, str) or not item for item in request_ids)
            or len(set(request_ids)) != len(request_ids)
            or not isinstance(force_send, bool)
            or self._queue_handoff_batch_lease is not None
            or getattr(self, "_acp_queue_handoff_batch_lease", None) is not None
        ):
            return None
        if (
            self._current_conversation_uid() != conversation_uid
            or self.get_conversation_revision() != conversation_revision
        ):
            return None
        acp = self._active_acp()
        selected_acp, _ = self._profile_selects_acp()
        if selected_acp or acp is not None:
            if acp is None:
                return None
            runner = getattr(acp, "_runner", None)
            begin = getattr(runner, "begin_queue_handoff_batch", None)
            if not callable(begin):
                return None
            in_doubt = False
            runner_token = None
            try:
                runner_token = (
                    await begin(request_ids)
                    if force_send
                    else await begin(
                        request_ids, prioritize=False, allow_steering=True
                    )
                )
                if runner_token is not None:
                    # The runner may clear its active context when the RPC
                    # finishes, before the completion observer saves history.
                    wait_for_history = getattr(
                        acp, "wait_for_unsettled_history", None
                    )
                    if not callable(wait_for_history):
                        raise RuntimeError("ACP completion barrier is unavailable")
                    await wait_for_history()
            except asyncio.CancelledError:
                if runner_token is not None:
                    mark_in_doubt = getattr(
                        runner, "mark_queue_handoff_in_doubt", None
                    )
                    if callable(mark_in_doubt):
                        mark_in_doubt(runner_token)
                raise
            except ACPError as exc:
                if runner_token is not None:
                    mark_in_doubt = getattr(
                        runner, "mark_queue_handoff_in_doubt", None
                    )
                    if callable(mark_in_doubt):
                        mark_in_doubt(runner_token)
                    in_doubt = True
                else:
                    if getattr(exc, "error_class", None) != "queue_batch_in_doubt":
                        return None
                    runner_token = getattr(runner, "_queue_handoff_batch", None)
                    if runner_token is None:
                        return None
                    in_doubt = True
            except Exception:
                if runner_token is None:
                    raise
                mark_in_doubt = getattr(
                    runner, "mark_queue_handoff_in_doubt", None
                )
                if callable(mark_in_doubt):
                    mark_in_doubt(runner_token)
                in_doubt = True
            if runner_token is None:
                return None
            if (
                acp is not self._active_acp()
                or runner is not getattr(acp, "_runner", None)
                or self._current_conversation_uid() != conversation_uid
                or self.get_conversation_revision() != conversation_revision
            ):
                mark_in_doubt = getattr(runner, "mark_queue_handoff_in_doubt", None)
                if callable(mark_in_doubt):
                    mark_in_doubt(runner_token)
                in_doubt = True
            lease = _ACPQueueHandoffBatchLease(
                uid=conversation_uid,
                revision=conversation_revision,
                scope_id=queue_scope_id,
                incarnation=queue_incarnation,
                batch_id=batch_id,
                claim_id=claim_id,
                request_ids=request_ids,
                force_send=force_send,
                acp=acp,
                runner=runner,
                runner_token=runner_token,
                in_doubt=(
                    in_doubt or getattr(runner_token, "in_doubt", False) is True
                ),
            )
            self._acp_queue_handoff_batch_lease = lease
            return lease

        if not force_send:
            return None

        processor = getattr(self, "_queue_processor", None)
        self._clear_settled_queue_cancellation(processor)
        begin = getattr(processor, "begin_forced_send", None)
        end = getattr(processor, "end_forced_send", None)
        reserve = getattr(processor, "reserve_admission_slot", None)
        refresh = getattr(processor, "refresh_admission_slot", None)
        release = getattr(processor, "release_admission_slot", None)
        if not all(callable(method) for method in (begin, end, reserve, refresh, release)):
            return None
        max_size = getattr(processor, "max_queue_size", 0)
        if (
            isinstance(max_size, bool)
            or not isinstance(max_size, int)
            or len(request_ids) > max_size
        ):
            return None

        try:
            gate_token = await begin()
        except asyncio.CancelledError:
            raise
        except Exception:
            return None
        reservations: list[object | None] = []
        generation = getattr(processor, "cancel_generation", 0)
        if isinstance(generation, bool) or not isinstance(generation, int):
            end(gate_token)
            return None
        lease: _QueueHandoffBatchLease | None = None
        initiated_stop = False
        try:
            if (
                getattr(processor, "cancel_processing", False)
                and not getattr(processor, "is_processing", False)
                and getattr(processor, "cancel_origin", None) != "human"
            ):
                clear_stale = getattr(processor, "clear_stale_cancellation", None)
                if not callable(clear_stale) or not clear_stale(
                    getattr(processor, "cancel_generation", None)
                ):
                    return None
            if (
                getattr(processor, "cancel_processing", False)
                and getattr(processor, "cancel_origin", None) != "human"
            ):
                return None
            for _ in request_ids:
                reservation = reserve()
                if reservation is None:
                    return None
                reservations.append(reservation)

            if self.is_processing:
                generation = self.cancel_current_request(
                    origin="human", preserve_queued=True
                )
                initiated_stop = True
                if generation is None or not await self._await_forced_native_stop(generation):
                    return None
                if (
                    getattr(processor, "cancel_generation", None) != generation
                    or getattr(processor, "is_processing", True)
                    or (
                        getattr(processor, "cancel_processing", False)
                        and getattr(processor, "cancel_origin", None) != "human"
                    )
                ):
                    return None
                if any(
                    not refresh(reservation, expected_generation=generation)
                    for reservation in reservations
                ):
                    return None

            if (
                self._current_conversation_uid() != conversation_uid
                or self.get_conversation_revision() != conversation_revision
                or getattr(processor, "cancel_generation", None) != generation
            ):
                return None

            lease = _QueueHandoffBatchLease(
                uid=conversation_uid,
                revision=conversation_revision,
                scope_id=queue_scope_id,
                incarnation=queue_incarnation,
                batch_id=batch_id,
                claim_id=claim_id,
                request_ids=request_ids,
                processor=processor,
                gate_token=gate_token,
                reservations=reservations,
                generation=generation,
            )
            self._queue_handoff_batch_lease = lease
            return lease
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Queue handoff batch preparation failed closed")
            return None
        finally:
            if lease is None:
                for reservation in reservations:
                    if reservation is not None:
                        release(reservation)
                end(gate_token)
                if initiated_stop and generation is not None:
                    self.create_background_task(
                        lambda: self._resume_queue_after_forced_stop(generation),
                        name=f"resume_queue_after_handoff_prepare_{generation}",
                    )

    async def _submit_forced_queue_handoff(
        self, message: MessageContent, queue_handoff: Any, batch_lease: object | None
    ) -> Dict[str, Any]:
        from .queue_handoff import QueueHandoffContext

        if isinstance(batch_lease, _ACPQueueHandoffBatchLease):
            return await self._submit_forced_acp_queue_handoff(
                message, queue_handoff, batch_lease
            )

        lease = self._queue_handoff_batch_lease
        if (
            not isinstance(queue_handoff, QueueHandoffContext)
            or lease is None
            or batch_lease is not lease
            or lease.closed
            or lease.next_index >= len(lease.request_ids)
            or lease.request_ids[lease.next_index] != queue_handoff.request_id
            or lease.uid != queue_handoff.conversation_uid
            or lease.revision != queue_handoff.conversation_revision
            or lease.scope_id != queue_handoff.queue_scope_id
            or lease.incarnation != queue_handoff.queue_incarnation
            or lease.batch_id != queue_handoff.batch_id
            or lease.claim_id != queue_handoff.claim_id
            or not queue_handoff.attempt_id
            or queue_handoff.attempt_id in lease.attempt_ids
            or lease.gate_released
        ):
            return {"status": "rejected", "reason": "invalid_queue_batch"}
        reservation = lease.reservations[lease.next_index]
        if reservation is None:
            return {"status": "rejected", "reason": "invalid_queue_batch"}
        async with self._conversation_admission_lock:
            if (
                self._queue_handoff_batch_lease is not lease
                or lease.closed
                or lease.gate_released
                or lease.next_index >= len(lease.request_ids)
                or lease.request_ids[lease.next_index] != queue_handoff.request_id
                or queue_handoff.attempt_id in lease.attempt_ids
                or not lease.processor.owns_current_admission_slot(reservation)
                or getattr(lease.processor, "cancel_generation", None)
                != lease.generation
                or not lease.processor.owns_forced_send(lease.gate_token)
                or self._current_conversation_uid() != lease.uid
                or self.get_conversation_revision() != lease.revision
            ):
                return {"status": "rejected", "reason": "stale_conversation"}
            result = await self.submit_human_input(
                message,
                source=UserInputSource.STATE_RPC,
                request_id=queue_handoff.request_id,
                queue_handoff=queue_handoff,
                force_next_turn=True,
                _force_gate_held=True,
                _force_reservation=reservation,
                _force_gate_token=lease.gate_token,
            )
        if queue_handoff.provider_custody_id:
            lease.reservations[lease.next_index] = None
            lease.attempt_ids.add(queue_handoff.attempt_id)
            lease.next_index += 1
            lease.accepted_count += 1
        elif (
            queue_handoff.provider_admission_started
            or queue_handoff.history_row_preexisting
            or queue_handoff.recording_status == "uncertain"
        ):
            raise RuntimeError("queue handoff admission outcome is uncertain")
        return result

    async def _submit_forced_acp_queue_handoff(
        self,
        message: MessageContent,
        queue_handoff: Any,
        lease: _ACPQueueHandoffBatchLease,
    ) -> Dict[str, Any]:
        """Submit one ACP queue item under the exact runner-owned gate."""
        from .queue_handoff import QueueHandoffContext

        validate = getattr(lease.runner, "validate_queue_handoff_batch", None)
        if (
            not isinstance(queue_handoff, QueueHandoffContext)
            or lease.in_doubt
            or lease.closed
            or getattr(self, "_acp_queue_handoff_batch_lease", None) is not lease
            or self._active_acp() is not lease.acp
            or getattr(lease.acp, "_runner", None) is not lease.runner
            or lease.next_index >= len(lease.request_ids)
            or lease.request_ids[lease.next_index] != queue_handoff.request_id
            or queue_handoff.conversation_uid != lease.uid
            or queue_handoff.conversation_revision != lease.revision
            or queue_handoff.queue_scope_id != lease.scope_id
            or queue_handoff.queue_incarnation != lease.incarnation
            or queue_handoff.batch_id != lease.batch_id
            or queue_handoff.claim_id != lease.claim_id
            or queue_handoff.force_send != lease.force_send
            or not queue_handoff.attempt_id
            or queue_handoff.attempt_id in lease.attempt_ids
            or not callable(validate)
            or validate(lease.runner_token, queue_handoff.request_id) is not True
        ):
            return {"status": "rejected", "reason": "invalid_queue_batch"}

        async with self._conversation_admission_lock:
            if (
                getattr(self, "_acp_queue_handoff_batch_lease", None) is not lease
                or lease.in_doubt
                or lease.closed
                or self._active_acp() is not lease.acp
                or getattr(lease.acp, "_runner", None) is not lease.runner
                or self._current_conversation_uid() != lease.uid
                or self.get_conversation_revision() != lease.revision
                or lease.next_index >= len(lease.request_ids)
                or lease.request_ids[lease.next_index] != queue_handoff.request_id
                or validate(lease.runner_token, queue_handoff.request_id) is not True
            ):
                return {"status": "rejected", "reason": "stale_conversation"}
            result = await self.submit_human_input(
                message,
                source=UserInputSource.STATE_RPC,
                request_id=queue_handoff.request_id,
                queue_handoff=queue_handoff,
                force_next_turn=lease.force_send,
                _force_gate_held=True,
                _force_acp_batch_token=lease.runner_token,
            )

        if (
            queue_handoff.recording_status == "uncertain"
            or queue_handoff.history_row_preexisting
            or (
                queue_handoff.provider_admission_started
                and not queue_handoff.provider_custody_id
            )
        ):
            lease.in_doubt = True
            mark_in_doubt = getattr(lease.runner, "mark_queue_handoff_in_doubt", None)
            if callable(mark_in_doubt):
                mark_in_doubt(lease.runner_token)
            raise RuntimeError("ACP queue admission outcome is uncertain")
        if (
            queue_handoff.provider_custody_id
            and queue_handoff.recording_status == "recorded"
        ):
            lease.attempt_ids.add(queue_handoff.attempt_id)
            lease.next_index += 1
            lease.accepted_count += 1
        elif queue_handoff.provider_custody_id:
            lease.in_doubt = True
            mark_in_doubt = getattr(lease.runner, "mark_queue_handoff_in_doubt", None)
            if callable(mark_in_doubt):
                mark_in_doubt(lease.runner_token)
            raise RuntimeError("ACP queue admission outcome is uncertain")
        return result

    def finish_queue_handoff_batch(
        self,
        batch_lease: object,
        *,
        accepted_count: int,
        uncertain: bool,
    ) -> bool:
        """Release one forced gate and start/resume native work exactly once."""
        acp_lease = getattr(self, "_acp_queue_handoff_batch_lease", None)
        if acp_lease is not None:
            if (
                batch_lease is not acp_lease
                or acp_lease.closed
                or type(accepted_count) is not int
                or accepted_count != acp_lease.accepted_count
                or not isinstance(uncertain, bool)
            ):
                return False
            finish_acp = getattr(acp_lease.runner, "finish_queue_handoff_batch", None)
            if not callable(finish_acp):
                acp_lease.in_doubt = True
                return False
            if uncertain or acp_lease.in_doubt:
                acp_lease.in_doubt = True
                try:
                    finish_acp(
                        acp_lease.runner_token,
                        accepted_count=accepted_count,
                        uncertain=True,
                    )
                except Exception:
                    pass
                if not acp_lease.force_send:
                    # Only this message is in doubt; the harness queue goes on.
                    acp_lease.closed = True
                    self._acp_queue_handoff_batch_lease = None
                    return True
                return False
            if (
                self._active_acp() is not acp_lease.acp
                or getattr(acp_lease.acp, "_runner", None) is not acp_lease.runner
            ):
                acp_lease.in_doubt = True
                mark_in_doubt = getattr(
                    acp_lease.runner, "mark_queue_handoff_in_doubt", None
                )
                if callable(mark_in_doubt):
                    mark_in_doubt(acp_lease.runner_token)
                return False
            try:
                if finish_acp(
                    acp_lease.runner_token,
                    accepted_count=accepted_count,
                    uncertain=False,
                ) is not True:
                    acp_lease.in_doubt = True
                    return False
            except Exception:
                acp_lease.in_doubt = True
                return False
            acp_lease.closed = True
            self._acp_queue_handoff_batch_lease = None
            return True

        lease = self._queue_handoff_batch_lease
        if (
            lease is None
            or batch_lease is not lease
            or lease.closed
            or type(accepted_count) is not int
            or accepted_count != lease.accepted_count
            or not isinstance(uncertain, bool)
        ):
            return False
        release = getattr(lease.processor, "release_admission_slot", None)
        end = getattr(lease.processor, "end_forced_send", None)
        owns_slot = getattr(lease.processor, "owns_admission_slot", None)
        clear = getattr(lease.processor, "clear_force_cancellation", None)
        if not callable(release) or not callable(end) or not callable(owns_slot):
            return False
        for index, reservation in enumerate(lease.reservations):
            if reservation is not None:
                if owns_slot(reservation) and not release(reservation):
                    return False
                lease.reservations[index] = None
        if not lease.gate_released:
            if not end(lease.gate_token):
                return False
            lease.gate_released = True

        should_drain = False
        current_generation = getattr(lease.processor, "cancel_generation", None)
        if current_generation == lease.generation:
            if getattr(lease.processor, "cancel_processing", False):
                if (
                    getattr(lease.processor, "cancel_origin", None) == "human"
                    and callable(clear)
                    and clear(lease.generation)
                ):
                    should_drain = True
            else:
                should_drain = True

        if should_drain and not lease.drain_action_done:
            try:
                self.create_background_task(
                    lambda: self._process_queue(), name="queue_handoff_process_queue"
                )
            except Exception:
                # The gate is released but task creation is uncertain. Retain
                # this exact lease so callers fail closed instead of starting
                # a competing batch.
                return False
            lease.drain_action_done = True

        lease.closed = True
        self._queue_handoff_batch_lease = None
        return True

    def _init_tools_and_parsers(self, config, event_bus, renderer):
        """Initialize hook system, MCP integration, response parser, tool executor, and display/context services."""
        # Initialize hook system
        self.hook_system = LLMHookSystem(event_bus)

        # Initialize MCP integration and tool components
        self.mcp_integration = MCPIntegration(
            event_bus=event_bus,
            agent_manager=self.agent_manager,
        )
        self.response_parser = ResponseParser()
        self.tool_executor = ToolExecutor(
            mcp_integration=self.mcp_integration,
            event_bus=event_bus,
            terminal_timeout=config.get("kollabor.llm.terminal_timeout", 120),
            mcp_timeout=config.get("kollabor.llm.mcp_timeout", 120),
            config=config,  # Tool guards read tools.block_kollab_terminal_spawn (#1147)
            renderer=renderer,  # Pass renderer for tool execution state
        )
        # Wire up cancellation callback so tool executor can check for user cancellation
        self.tool_executor.set_cancel_callback(lambda: self.cancel_processing)
        self.tool_executor.set_operation_observer(self._observe_tool_operation)
        self.tool_executor.register_plugin_handler(
            "room_reply", self._room_reply, bypass_scope=True
        )
        self.tool_executor.register_plugin_handler("speak", self._speak, bypass_scope=True)
        # Issue #202: tool loads change the dynamic scope inside the
        # executor; refresh the native API schemas so loaded tools are
        # callable in native mode immediately.
        self.tool_executor.set_scope_change_callback(
            self._refresh_native_tools_after_scope_change
        )

        # Register as services so plugins can access them
        event_bus.register_service("response_parser", self.response_parser)
        event_bus.register_service("tool_executor", self.tool_executor)

        # Initialize message display service (KISS/DRY: eliminates duplicated display code)
        self.message_display_service = MessageDisplayService(renderer)

        # Old keyword-trigger context service (kept for backward compat)
        self.context_service = ContextInjectionService(
            config=self.config,
            conversation_manager=self.conversation_manager,
            event_bus=event_bus,
        )

        # New ledger-based context service — registered on event bus
        self._context_ledger = ContextService()
        self._context_ledger.set_event_bus(event_bus)
        event_bus.register_service("context_service", self._context_ledger)

    def _init_api_service(self, config):
        """Initialize API communication service with profile resolution."""
        # Get active profile for API service (fallback to minimal default if no profile manager)
        if self.profile_manager:
            api_profile = self.profile_manager.get_active_profile()
        else:
            # Fallback: create minimal default profile (profile_manager should always exist)
            from kollabor_ai import LLMProfile

            api_profile = LLMProfile(
                name="default",
                provider="custom",
                base_url="http://localhost:1234",
                model="default",
                temperature=0.7,
            )

        # Initialize API communication service (KISS: pure API communication separation)
        self.api_service = APICommunicationService(
            config, self.raw_conversations_dir, api_profile
        )

        # Link session ID for raw log correlation
        self.api_service.set_session_id(self.conversation_logger.session_id)
        self.api_service.set_media_resolver(self.resolve_media)
        self.api_service.set_operation_observer(self._observe_provider_operation)

    @staticmethod
    def _safe_operation_task_id(task_id: Any) -> str | None:
        if not isinstance(task_id, str) or not re.fullmatch(r"[0-9a-f]{32}", task_id):
            return None
        return task_id

    @staticmethod
    def _safe_operation_provider(provider: Any) -> str | None:
        from kollabor_ai.providers.models import ProviderType

        provider_id = getattr(provider, "value", provider)
        if not isinstance(provider_id, str):
            return None
        allowed = {entry.value for entry in ProviderType}
        return provider_id if provider_id in allowed else None

    @staticmethod
    def _safe_operation_tool_name(tool_data: Any) -> str | None:
        if not isinstance(tool_data, dict):
            return None
        candidates = []
        tool_type = tool_data.get("type")
        if isinstance(tool_type, str):
            candidates.append(tool_type.replace("-", "_"))
        if isinstance(tool_type, str) and tool_type in {"mcp_tool", "mcp-tool"}:
            name = tool_data.get("name")
            if isinstance(name, str):
                candidates.append(name)

        try:
            from kollabor_agent.tool_registry import get_registry

            registry = get_registry()
            for candidate in candidates:
                definition = registry.get_by_native_name(candidate)
                if definition is None:
                    definition = registry.get(candidate.replace("_", "-"))
                if definition is None:
                    definition = registry.get_by_xml_tag(candidate)
                if definition is not None:
                    native_name = definition.native_name
                    if re.fullmatch(r"[a-z][a-z0-9_]{0,63}", native_name):
                        return native_name
        except Exception as exc:
            logger.debug(
                "Native tool name resolution failed for candidates %s: %s",
                candidates,
                exc,
            )
        return None

    @staticmethod
    def _safe_operation_id(value: Any) -> str | None:
        if not isinstance(value, str) or len(value) > 128:
            return None
        return (
            value
            if re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value
            )
            else None
        )

    def _operation_context_task_id(self) -> str | None:
        return self._safe_operation_task_id(remote_task_id.get())

    def _begin_active_operation(
        self,
        phase: str,
        *,
        task_id: str | None = None,
        provider: Any = None,
        request_id: Any = None,
        tool_name: str | None = None,
        tool_call_id: Any = None,
        tool_call_id_generated: bool = False,
    ) -> int:
        if phase not in _ACTIVE_OPERATION_PHASES:
            return self._active_operation_generation
        current_task_id = self._safe_operation_task_id(task_id)
        if current_task_id is None:
            current_task_id = self._operation_context_task_id()

        # A remote operation that has entered cancellation cleanup cannot
        # become active again under stale work from the same task.
        if (
            current_task_id is not None
            and self._active_operation.get("task_id") == current_task_id
            and self._active_operation.get("cleanup_state")
            in {"requested", "pending", "failed", "superseded"}
        ):
            return int(self._active_operation.get("generation", 0))

        self._active_operation_generation += 1
        generation = self._active_operation_generation
        safe_tool_name = (
            tool_name
            if isinstance(tool_name, str)
            and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", tool_name)
            else None
        )
        self._active_operation = {
            "task_id": current_task_id,
            "generation": generation,
            "phase": phase,
            "provider": self._safe_operation_provider(provider),
            "request_id": self._safe_operation_id(request_id),
            "tool_name": safe_tool_name,
            "tool_call_id": self._safe_operation_id(tool_call_id),
            "tool_call_id_generated": bool(tool_call_id_generated),
            "cancel_generation": None,
            "cleanup_state": "none",
        }
        return generation

    def _update_active_operation(
        self,
        phase: str,
        *,
        task_id: str | None = None,
        operation_generation: int | None = None,
        provider: Any = None,
        request_id: Any = None,
        tool_name: str | None = None,
        tool_call_id: Any = None,
        tool_call_id_generated: bool | None = None,
    ) -> bool:
        if phase not in _ACTIVE_OPERATION_PHASES:
            return False
        current_task_id = self._safe_operation_task_id(task_id)
        if current_task_id is None:
            current_task_id = self._operation_context_task_id()
        current = self._active_operation
        if (
            isinstance(operation_generation, bool)
            or not isinstance(operation_generation, int)
            or current.get("generation") != operation_generation
            or current.get("task_id") != current_task_id
        ):
            return False
        if current.get("cleanup_state") != "none":
            return False

        current["phase"] = phase
        if provider is not None:
            current["provider"] = self._safe_operation_provider(provider)
        if request_id is not None:
            current["request_id"] = self._safe_operation_id(request_id)
        if tool_name is not None:
            current["tool_name"] = (
                tool_name
                if isinstance(tool_name, str)
                and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", tool_name)
                else None
            )
        if tool_call_id is not None:
            current["tool_call_id"] = self._safe_operation_id(tool_call_id)
        if tool_call_id_generated is not None:
            current["tool_call_id_generated"] = bool(tool_call_id_generated)
        return True

    def _observe_provider_operation(
        self,
        *,
        phase: str,
        provider: Any,
        request_id: Any,
        operation_generation: int | None,
        begin: bool,
    ) -> int | None:
        if begin:
            return self._begin_active_operation(
                phase,
                provider=provider,
                request_id=request_id,
            )
        self._update_active_operation(
            phase,
            operation_generation=operation_generation,
            provider=provider,
            request_id=request_id,
        )
        return operation_generation

    def _observe_tool_operation(
        self,
        *,
        phase: str,
        tool_data: Any,
        tool_call_id: Any,
        tool_call_id_generated: bool,
        operation_generation: int | None,
        begin: bool,
    ) -> int | None:
        tool_name = self._safe_operation_tool_name(tool_data)
        if begin:
            return self._begin_active_operation(
                phase,
                tool_name=tool_name,
                tool_call_id=tool_call_id,
                tool_call_id_generated=tool_call_id_generated,
            )
        self._update_active_operation(
            phase,
            operation_generation=operation_generation,
            tool_name=tool_name,
            tool_call_id=tool_call_id,
            tool_call_id_generated=tool_call_id_generated,
        )
        return operation_generation

    def get_active_operation_snapshot(self) -> dict[str, Any]:
        """Return a detached, allowlisted owner-visible activity snapshot."""
        return dict(self._active_operation)

    def _set_operation_cleanup_state(
        self, task_id: str, cancel_generation: int, cleanup_state: str
    ) -> bool:
        safe_task_id = self._safe_operation_task_id(task_id)
        current = self._active_operation
        if (
            safe_task_id is None
            or current.get("task_id") != safe_task_id
            or current.get("cancel_generation") != cancel_generation
        ):
            return False
        if cleanup_state not in _ACTIVE_OPERATION_CLEANUP_STATES:
            return False
        current["phase"] = "cancellation_cleanup"
        current["cleanup_state"] = cleanup_state
        return True

    def _record_operation_cancellation(
        self, task_id: str, cancel_generation: int
    ) -> None:
        safe_task_id = self._safe_operation_task_id(task_id)
        if safe_task_id is None:
            return
        current = self._active_operation
        if current.get("task_id") != safe_task_id:
            self._begin_active_operation(
                "cancellation_cleanup", task_id=safe_task_id
            )
            current = self._active_operation
        current["phase"] = "cancellation_cleanup"
        current["cancel_generation"] = cancel_generation
        current["cleanup_state"] = "requested"

    def _mark_current_operation_superseded(self, cancel_generation: int) -> None:
        current = self._active_operation
        task_id = current.get("task_id")
        if task_id is not None:
            self._set_operation_cleanup_state(
                task_id, cancel_generation, "superseded"
            )

    def resolve_media(self, media_id: str) -> Optional[str]:
        """Resolve one live pasted image for a provider request."""
        store = getattr(self, "_image_store", None)
        return store.resolve(media_id) if store is not None else None

    def _persist_managed_upload_for_chat_stream(self, media_id: str) -> str | None:
        """Make an accepted native image available through the authenticated media route."""
        data_url = self.resolve_media(media_id)
        conversation_logger = getattr(self, "conversation_logger", None)
        conversations_dir = getattr(conversation_logger, "conversations_dir", None)
        session_id = getattr(conversation_logger, "session_id", None)
        if (
            not isinstance(data_url, str)
            or conversations_dir is None
            or not isinstance(session_id, str)
            or not session_id
        ):
            return None
        try:
            from kollabor_engine.media_store import save_managed_upload_media

            record = save_managed_upload_media(
                conversations_dir, session_id, media_id, data_url
            )
        except Exception:
            logger.warning(
                "Could not persist managed upload %s for chat display",
                media_id,
                exc_info=True,
            )
            return None
        return f"/media/{record.ref}"

    def supports_image_input(self) -> bool:
        """Return whether the active provider model accepts image input."""
        acp = self._active_acp()
        selected_acp, _ = self._profile_selects_acp()
        if selected_acp or acp is not None:
            return bool(acp and getattr(acp, "supports_image_input", False))
        return bool(
            getattr(
                getattr(self, "api_service", None),
                "supports_image_input",
                lambda: False,
            )()
        )

    def image_input_rejection_reason(self) -> str:
        selected_acp, _ = self._profile_selects_acp()
        if selected_acp or self._active_acp() is not None:
            return "This harness can't take images."
        return f"model '{self.api_service.model}' does not accept image input"

    def _init_components(self):
        """Initialize all extracted components (NativeToolsHandler, SystemPromptBuilder, QueueProcessor, etc)."""
        config = self.config

        # Native tools handler (owns MCP discovery, tool loading, tool execution)
        self._native_tools = NativeToolsHandler(
            mcp_integration=self.mcp_integration,
            profile_manager=self.profile_manager,
            api_service=self.api_service,
            config=config,
        )

        # Track current message threading
        self.current_parent_uuid = None

        # System prompt builder (owns prompt construction + plugin prompt additions)
        self._prompt_builder = SystemPromptBuilder(
            config=self.config,
            agent_manager=self.agent_manager,
            profile_manager=self.profile_manager,
            conversation_logger=self.conversation_logger,
            mcp_integration=self.mcp_integration,
        )

        # Provider system integration (wrapper pattern - LEGACY mode for backward compatibility)
        self._provider_registry = ProviderRegistry
        self._tool_accumulator = ToolCallAccumulator(legacy_mode=True)
        self._provider_lock = asyncio.Lock()
        self._provider_transition_owner = None
        self._current_provider = None

        # Queue overflow metrics counters (shared between task manager and queue processor)
        self._queue_metrics = {
            "drop_oldest_count": 0,
            "drop_newest_count": 0,
            "block_count": 0,
            "block_timeout_count": 0,
            "total_enqueue_attempts": 0,
            "total_enqueue_successes": 0,
        }

        # Streaming handler (owns streaming state, thinking display, LLM call orchestration)
        self._streaming = StreamingHandler(
            api_service=self.api_service,
            message_display_service=self.message_display_service,
            renderer=self.renderer,
            # A voice turn's settings reach its model calls through the running
            # turn's origin context; every other turn has none.
            origin_context=lambda: getattr(
                getattr(self, "_queue_processor", None), "voice_model_origin", None
            ),
            profile_manager=lambda: getattr(self, "profile_manager", None),
            listening=lambda: self.voice_mode.on,
        )

        # Background task manager (owns task tracking, circuit breaker, monitoring)
        self._task_manager = BackgroundTaskManager(
            task_config=self.task_config,
            queue_metrics=self._queue_metrics,
            enable_metrics=self.enable_metrics,
        )

        # Session manager (owns conversation init, restart, context setup)
        self._session = SessionManager(
            conversation_logger=self.conversation_logger,
            conversation_manager=self.conversation_manager,
            config=self.config,
            event_bus=self.event_bus,
            api_service=self.api_service,
            prompt_builder=self._prompt_builder,
            session_stats=self.session_stats,
        )

        # Queue processor (owns message queue, overflow strategies, LLM turns)
        self._queue_processor = QueueProcessor(
            conversation_history=self.conversation_history,
            session_stats=self.session_stats,
            stats=self.stats,
            queue_metrics=self._queue_metrics,
            task_config=self.task_config,
            api_service=self.api_service,
            tool_executor=self.tool_executor,
            response_parser=self.response_parser,
            message_display_service=self.message_display_service,
            renderer=self.renderer,
            config=self.config,
            event_bus=self.event_bus,
            conversation_logger=self.conversation_logger,
            streaming_handler=self._streaming,
            native_tools_handler=self._native_tools,
            add_message_fn=self._add_conversation_message,
            max_queue_size=self.task_config.queue.max_size,
        )
        self._queue_processor.voice_mode = self.voice_mode

        # This agent's spend limit (#2168): the queue asks it before every model call
        self.spend_limit = SpendLimit(
            get_project_data_dir(), self._hub_name, self.session_stats, self._next_model_has_price
        )
        self._queue_processor.spend_limit = self.spend_limit
        self._queue_processor.on_spend_pause = self.go_on_after_limit
        self._spend_limit_wait: Optional[asyncio.Task] = None

        # Message handler (owns event/message handling methods)
        self._message_handler = MessageHandler(coordinator=self)

        # Progress watchdog: recovers a session that goes silent while alive
        # (wedged is_processing / orphaned queue). Started in initialize().
        # Config-gated so it can be disabled if it ever misbehaves.
        self._turn_watchdog = None
        if self.config.get("kollabor.llm.watchdog_enabled", True):
            from kollabor.llm.turn_watchdog import TurnWatchdog

            self._turn_watchdog = TurnWatchdog(
                queue_processor=self._queue_processor,
                api_service=self.api_service,
                message_handler=self._message_handler,
                restart_queue=self._watchdog_restart_queue,
                stuck_threshold_s=float(
                    self.config.get("kollabor.llm.watchdog_stuck_threshold_s", 600)
                ),
                check_interval_s=float(
                    self.config.get("kollabor.llm.watchdog_check_interval_s", 60)
                ),
            )

        # Status service (owns status line generation and queue metrics)
        self._status_service = StatusService(coordinator=self)

    def _watchdog_restart_queue(self) -> None:
        """Re-kick the queue drain on behalf of the watchdog.

        Fire-and-forget: launches _process_queue as a background task and
        returns None so the watchdog's heal step does not block on the whole
        drain completing.
        """
        self.create_background_task(
            lambda: self._process_queue(), name="watchdog_requeue"
        )

    def _init_hooks(self):
        """Create hooks for LLM service (delegated to MessageHandler)."""
        self.hooks = [
            Hook(
                name="inject_context",
                plugin_name="llm_core",
                event_type=EventType.USER_INPUT,
                priority=HookPriority.PREPROCESSING.value,
                callback=self._handle_context_injection,
            ),
            Hook(
                name="process_user_input",
                plugin_name="llm_core",
                event_type=EventType.USER_INPUT,
                priority=HookPriority.LLM.value,
                callback=self._handle_user_input,
            ),
            Hook(
                name="cancel_request",
                plugin_name="llm_core",
                event_type=EventType.CANCEL_REQUEST,
                priority=HookPriority.SYSTEM.value,
                callback=self._handle_cancel_request,
            ),
            Hook(
                name="add_message_handler",
                plugin_name="llm_core",
                event_type=EventType.ADD_MESSAGE,
                priority=HookPriority.LLM.value,
                callback=self._handle_add_message,
            ),
            Hook(
                name="trigger_llm_continue",
                plugin_name="llm_core",
                event_type=EventType.TRIGGER_LLM_CONTINUE,
                priority=HookPriority.LLM.value,
                callback=self._handle_llm_continue,
            ),
        ]

    def _init_stats_and_metrics(self):
        """Initialize session statistics and processing state tracking."""
        # Session statistics
        self.stats = {
            "total_messages": 0,
            "total_thinking_time": 0.0,
            "sessions_count": 0,
            "last_session": None,
            "total_input_tokens": 0,
            "total_output_tokens": 0,
        }

        self.session_stats = {
            "input_tokens": 0,  # Last request input tokens (context size)
            "input_tokens_estimated": False,  # True when provider omitted usage
            "output_tokens": 0,  # Last request output tokens
            "total_input_tokens": 0,  # Cumulative session input
            "total_output_tokens": 0,  # Cumulative session output
            "cache_read_tokens": 0,
            "cache_creation_tokens": 0,
            "total_cache_read_tokens": 0,
            "total_cache_creation_tokens": 0,
            "messages": 0,
        }

        # Current processing state
        self.current_processing_tokens = 0
        self.processing_start_time = None

    # Forwarding properties for QueueProcessor state (owned by QueueProcessor)
    @property
    def processing_queue(self):
        return self._queue_processor.processing_queue

    @property
    def max_queue_size(self) -> int:
        return cast(int, self._queue_processor.max_queue_size)

    @property
    def dropped_messages(self) -> int:
        return cast(int, self._queue_processor.dropped_messages)

    @dropped_messages.setter
    def dropped_messages(self, value: int):
        self._queue_processor.dropped_messages = value

    @property
    def is_processing(self) -> bool:
        native = cast(bool, self._queue_processor.is_processing)
        try:
            acp = self.event_bus.get_service("acp_orchestrator")
            return native or getattr(acp, "is_processing", False) is True
        except Exception:
            return native

    @is_processing.setter
    def is_processing(self, value: bool):
        self._queue_processor.is_processing = value

    @property
    def turn_completed(self) -> bool:
        return cast(bool, self._queue_processor.turn_completed)

    @turn_completed.setter
    def turn_completed(self, value: bool):
        self._queue_processor.turn_completed = value
        # One-way latch: once a turn has completed, never unset. Consumed
        # by auto_grant_mcp_tools to distinguish boot-time MCP connects
        # (skip grants — tools are in initial prompt) from mid-session
        # connects (fire grants per tool).
        if value:
            self._first_turn_complete = True

    @property
    def cancel_processing(self) -> bool:
        return cast(bool, self._queue_processor.cancel_processing)

    @cancel_processing.setter
    def cancel_processing(self, value: bool):
        self._queue_processor.cancel_processing = value

    @property
    def cancellation_message_shown(self) -> bool:
        return cast(bool, self._queue_processor.cancellation_message_shown)

    @cancellation_message_shown.setter
    def cancellation_message_shown(self, value: bool):
        self._queue_processor.cancellation_message_shown = value

    @property
    def current_processing_tokens(self) -> int:
        return cast(int, self._queue_processor.current_processing_tokens)

    @current_processing_tokens.setter
    def current_processing_tokens(self, value: int):
        if hasattr(self, "_queue_processor"):
            self._queue_processor.current_processing_tokens = value

    @property
    def processing_start_time(self):
        return self._queue_processor.processing_start_time

    @processing_start_time.setter
    def processing_start_time(self, value):
        if hasattr(self, "_queue_processor"):
            self._queue_processor.processing_start_time = value

    def _active_profile_is_acp(self) -> bool:
        """Return whether the selected profile is handled by the ACP runner."""
        try:
            if self.profile_manager is None:
                return False
            profile = self.profile_manager.get_active_profile()
            if isinstance(profile, dict):
                provider = profile.get("provider", "")
            elif hasattr(profile, "get_provider"):
                provider = profile.get_provider()
            else:
                provider = getattr(profile, "provider", "")
            return str(provider).lower() == "acp"
        except Exception:
            # Profile discovery failures preserve native startup behavior.
            return False

    async def initialize(self) -> bool:
        """Initialize the LLM service components."""
        # ACP profiles own their transport and must not initialize the native
        # API/provider stack. Native profiles retain the historical startup
        # order and behavior unchanged.
        if not self._active_profile_is_acp():
            await self.api_service.initialize()
            await self._initialize_provider()

        # Register hooks
        await self.hook_system.register_hooks()

        # Register registry tool XML tags with the response parser
        # This bridges ToolDefinitions (web, workspace, on_demand, etc.)
        # into the XML tag parser so they're recognized in agent responses
        self._register_registry_tool_tags()

        # Discover MCP servers in background (non-blocking startup)
        # This allows the UI to start immediately while MCP servers connect
        try:
            self.create_background_task(
                lambda: self._background_mcp_discovery(), name="mcp_discovery"
            )
        except Exception as e:
            # Log but don't fail startup - MCP discovery is non-critical
            logger.warning(f"Failed to start background MCP discovery: {e}")

        # Initialize conversation with context
        await self._initialize_conversation()

        # Set conversation context before logging start
        self._set_conversation_context()

        # Log conversation start; a history write failure must not stop startup
        try:
            await self.conversation_logger.log_conversation_start()
        except Exception as exc:
            logger.warning("Conversation start not written to history: %s", exc)

        # Start task monitoring
        if self.task_config.background_tasks.enable_monitoring:
            await self.start_task_monitor()

        # Start the progress watchdog (recovers wedged/silent sessions).
        if self._turn_watchdog is not None:
            try:
                self.create_background_task(
                    lambda: self._turn_watchdog.run(), name="turn_watchdog"
                )
            except Exception as e:
                logger.warning(f"Failed to start turn watchdog: {e}")

        logger.info("Core LLM Service initialized and ready")
        return True

    async def _room_reply(self, tool_data):
        from kollabor_agent.tool_executor import ToolExecutionResult
        from kollabor_tui.turn_context import current_turn

        stream = self.event_bus.get_service("chat_stream")
        turn = current_turn.get()
        ids = turn.get("request_ids") or [turn.get("request_id")]
        result = (stream.post_to_room(ids[0], tool_data.get("invitation"), tool_data.get("message"))
                  if stream and len(ids) == 1 and isinstance(ids[0], str)
                  else {"error": "No active room invitation."})
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"), tool_type="room_reply",
            success="result" in result, output=result.get("result", ""), error=result.get("error"),
        )

    async def _speak(self, tool_data):
        """The speak tool: what it is given is said out loud in the voice room (#3506)."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        error = self.voice_mode.say(tool_data.get("text"), quiet=tool_data.get("quiet"))
        if error is None:
            self.tool_executor.yes_approvals.asked_aloud()
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"), tool_type="speak",
            success=error is None, output="" if error else SAID, error=error or "",
        )

    def _register_registry_tool_tags(self) -> None:
        """Register all registry ToolDefinitions as XML tags with the response parser.

        The response parser uses hardcoded regex patterns for legacy tools
        (terminal, file ops, etc.) and a plugin-tag system for dynamically
        registered tags. Tools that are defined in the unified ToolRegistry
        but NOT hardcoded in the parser (web, workspace, on_demand, mcp, etc.)
        need to be registered here so their XML tags are recognized in agent
        responses.

        This bridges the gap between ToolDefinition.get_xml_regex() and
        ResponseParser.register_plugin_tag().
        """
        import re

        try:
            from kollabor_agent.tool_generators.xml_regex import build_regex_for_tool
            from kollabor_agent.tool_registry import get_registry

            registry = get_registry()

            # Tags already hardcoded in response_parser — don't double-register
            hardcoded_tags = {
                "git",
                "terminal",
                "terminal-status",
                "terminal-output",
                "terminal-kill",
                "tool",
                "tool_call",
                "read",
                "edit",
                "create",
                "create-overwrite",
                "delete",
                "move",
                "copy",
                "copy-overwrite",
                "append",
                "insert-after",
                "insert-before",
                "grep",
                "mkdir",
                "rmdir",
            }

            # Also skip tags registered by plugins (hub, agent_orchestrator, etc.)
            # We check by seeing if the tag is already in _plugin_tags
            existing_plugin_tags = {
                t["tool_type"] for t in self.response_parser._plugin_tags
            }
            existing_plugin_tags.update(
                t["tool_type"].replace("_", "-")
                for t in self.response_parser._plugin_tags
            )

            count = 0
            for tool in registry.list():
                tag_name = tool.xml_tag_name

                # Skip hardcoded tags
                if tag_name in hardcoded_tags:
                    continue

                # Skip tags already registered by plugins
                tool_type_hyphen = tool.name  # e.g. "web-search"
                tool_type_underscore = tool_type_hyphen.replace(
                    "-", "_"
                )  # e.g. "web_search"

                if tool_type_underscore in existing_plugin_tags:
                    continue
                if tool_type_hyphen in existing_plugin_tags:
                    continue

                # Build regex pattern from the ToolDefinition
                pattern_str = build_regex_for_tool(tool)
                pattern = re.compile(pattern_str, re.DOTALL | re.IGNORECASE)

                # Create extract function based on xml_form
                if tool.xml_form == "nested":

                    def _make_extract(tl):
                        def _extract(m):
                            raw = m.group(1)
                            params = {}
                            for param in tl.parameters:
                                param_pattern = re.compile(
                                    rf"<{re.escape(param.name)}>(.*?)</{re.escape(param.name)}>",
                                    re.DOTALL | re.IGNORECASE,
                                )
                                pm = param_pattern.search(raw)
                                if pm:
                                    params[param.name] = pm.group(1).strip()
                            return params

                        return _extract

                    extract_fn = _make_extract(tool)
                elif tool.xml_form == "body":

                    def _make_body_extract(tl):
                        body_param = (
                            tl.xml_body_param or tl.parameters[0].name
                            if tl.parameters
                            else "command"
                        )

                        def _extract(m):
                            return {body_param: m.group(1).strip()}

                        return _extract

                    extract_fn = _make_body_extract(tool)
                else:
                    # Attributes and body text have separate meanings. Match
                    # attribute values by the names declared on the tool.
                    def _make_attr_extract(tl):
                        def _extract(m):
                            params = {}
                            attr_group = m.group(1) or ""
                            attrs = {
                                match.group(1).casefold(): match.group(3).strip()
                                for match in re.finditer(
                                    r"([\w:-]+)\s*=\s*([\"'])(.*?)\2",
                                    attr_group,
                                    re.DOTALL,
                                )
                            }
                            for attr_name in tl.xml_attributes:
                                value = attrs.get(attr_name.casefold())
                                if value is not None:
                                    params[attr_name] = value
                            if tl.xml_form == "mixed" and tl.xml_body_param:
                                body = m.group(2)
                                if body is not None:
                                    params[tl.xml_body_param] = body.strip()
                            return params

                        return _extract

                    extract_fn = _make_attr_extract(tool)

                self.response_parser.register_plugin_tag(
                    tag_name,
                    pattern,
                    tool_type_underscore,
                    extract_fn,
                )
                count += 1

            if count > 0:
                logger.info(
                    f"Registered {count} registry tool XML tags with response parser (web, workspace, on_demand, etc.)"
                )
        except Exception as e:
            logger.warning(f"Failed to register registry tool tags: {e}", exc_info=True)

    # --- SessionManager forwarding methods ---

    async def _initialize_conversation(self):
        """Initialize conversation with project context."""
        if self.conversation_logger and hasattr(self.conversation_logger, "session_id"):
            self._prompt_builder.set_session_id(self.conversation_logger.session_id)
        parent_uuid = await self._session.initialize_conversation(
            conversation_history=self.conversation_history,
            add_message_fn=self._add_conversation_message,
        )
        if parent_uuid is not None:
            self.current_parent_uuid = parent_uuid

    async def restart_session(self) -> dict:
        """Restart the conversation session - save current, start fresh."""
        self.current_parent_uuid = None
        # Issue #203: a session reset is the one path where tools granted
        # mid-session (tool-load, plugin grants) should not survive. Revoke
        # them — notifications render, the scope narrows, and the native
        # schema list refreshes via inject_tool_revoke.
        await self._revoke_granted_tools_for_reset()
        return cast(
            dict,
            await self._session.restart_session(
                conversation_history=self.conversation_history,
                add_message_fn=self._add_conversation_message,
            ),
        )

    async def _revoke_granted_tools_for_reset(self) -> None:
        """Revoke dynamically granted tools on session reset (issue #203).

        The executor's bundle scope starts at the active agent's declared
        tools; anything granted on top of that during the session is
        transient and is revoked here so revoked tools actually stop being
        callable after a reset.
        """
        declared_scope = None
        try:
            if self.agent_manager is not None:
                from kollabor_agent.runtime import get_agent_tool_scope

                declared_scope = get_agent_tool_scope(
                    self.agent_manager.get_active_agent()
                )
        except Exception as e:
            logger.debug("Could not read agent tool scope for reset: %s", e)

        current_scope = getattr(self.tool_executor, "_bundle_tools", None)
        if current_scope is None:
            # No dynamic grants to unwind when no scope is active.
            return
        declared = set(declared_scope) if declared_scope is not None else set()
        granted = [t for t in current_scope if t not in declared]
        for tool_name in granted:
            try:
                await self.inject_tool_revoke(tool_name, reason="session reset")
            except Exception as e:
                logger.warning("inject_tool_revoke failed for %s: %s", tool_name, e)

    async def _initialize_provider(self) -> None:
        """Initialize provider from active profile.

        Wrapper pattern integration: Uses provider system transparently.
        Falls back to legacy HTTP system if provider fails.
        """
        try:
            if self.profile_manager:
                profile = self.profile_manager.get_active_profile()
                provider_config = create_config_from_profile(profile.to_dict())

                async with self._provider_lock:
                    self._current_provider = await self._provider_registry.get_provider(
                        provider_config
                    )
                    set_resolver = getattr(
                        self._current_provider, "set_media_resolver", None
                    )
                    if callable(set_resolver):
                        set_resolver(self.resolve_media)

                logger.info(
                    f"Provider initialized: {self._current_provider.provider_name} "
                    f"(model={self._current_provider.model})"
                )
        except Exception as e:
            logger.warning(
                "Provider initialization failed, using legacy system (%s)",
                type(e).__name__,
            )
            self._current_provider = None

    async def _announce_hub_model_switch(
        self, profile: Any, previous_model: Optional[str] = None
    ) -> None:
        """Best-effort lifecycle notice after a successful profile switch."""
        if not self.event_bus or profile is None:
            return
        try:
            hub = self.event_bus.get_service("hub_plugin")
            announce = getattr(hub, "announce_model_switch", None)
            if not callable(announce):
                return
            await announce(
                profile_name=profile.name,
                provider=profile.get_provider(),
                model=profile.get_model(),
                previous_model=previous_model,
            )
        except Exception:
            logger.debug("hub model-switch announcement failed", exc_info=True)

    @asynccontextmanager
    async def provider_transition(self):
        """Hold the provider lock for a whole profile-selection transition.

        ``/model`` (``switch_profile``) and the state service both pick a
        profile and initialize the request provider; running them at once left
        the selected profile and the request provider on different profiles.
        A task that already holds the transition passes through, so an
        activation nested in the same task does not wait on itself.
        """
        task = asyncio.current_task()
        if getattr(self, "_provider_transition_owner", None) is task:
            yield
            return
        async with self._provider_lock:
            self._provider_transition_owner = task
            try:
                yield
            finally:
                self._provider_transition_owner = None

    async def switch_profile(self, profile_name: str, persist: bool = True) -> bool:
        """Switch to a different profile with thread-safe provider reinitialization.

        Wrapper pattern: Updates provider system transparently while maintaining
        backward compatibility with legacy HTTP system.

        Also syncs ``profile_manager`` active state so the runtime provider,
        the status bar, ``/model``, and ``/loadout`` all agree. With
        ``persist=True`` (default) the choice is written to config so it
        survives restart and becomes the startup default; callers that only
        want a session-scoped switch (e.g. ``/login`` when the user declines
        making it the default) pass ``persist=False``.

        Args:
            profile_name: Name of the profile to switch to
            persist: If True, persist as the active/default profile in config

        Returns:
            True if switch successful, False otherwise
        """
        provider_touched = False
        selected = False
        async with LLMService.provider_transition(self):
            try:
                if not self.profile_manager:
                    logger.error("Cannot switch profile: no profile manager")
                    return False

                # Get the profile
                profile = self.profile_manager.get_profile(profile_name)
                if not profile:
                    logger.error(f"Profile not found: {profile_name}")
                    return False

                active_profile = self.profile_manager.get_active_profile()
                previous_model = (
                    active_profile.get_model() if active_profile is not None else None
                )


                previous_runtime_profile = getattr(
                    self.api_service, "_profile", None
                )
                if (
                    previous_runtime_profile is None
                    and active_profile is not None
                    and str(getattr(active_profile, "provider", "") or "").lower()
                    != "acp"
                ):
                    previous_runtime_profile = active_profile
                previous_provider = getattr(self, "_current_provider", None)
                acp_orchestrator = None
                acp_closed = False
                acp_close_started = False

                if str(getattr(profile, "provider", "") or "").lower() == "acp":
                    event_bus = getattr(self, "event_bus", None)
                    acp_orchestrator = (
                        event_bus.get_service("acp_orchestrator")
                        if event_bus is not None
                        else None
                    )
                    if acp_orchestrator is None:
                        logger.error(
                            "Cannot switch to ACP profile %r: ACP orchestrator is unavailable",
                            profile_name,
                        )
                        return False
                    try:
                        started = await acp_orchestrator.start(profile)
                        if started is False:
                            return False
                        try:
                            profile_updated = self.profile_manager.set_active_profile(
                                profile_name, persist=persist
                            )
                            if profile_updated is False:
                                logger.warning(
                                    "ACP profile %r is active for this session but "
                                    "could not be persisted",
                                    profile_name,
                                )
                        except Exception as exc:
                            logger.warning(
                                "ACP profile %r is active for this session but "
                                "could not be persisted: %s",
                                profile_name,
                                exc,
                            )
                        self._current_provider = None
                        self.conversation_logger.set_provider(profile.provider)
                        await LLMService._announce_hub_model_switch(
                            self, profile, previous_model
                        )
                        logger.info("Switched to ACP profile %r", profile_name)
                        return True
                    except Exception as exc:
                        logger.error(
                            "ACP profile switch failed for %r (%s)",
                            profile_name,
                            type(exc).__name__,
                        )
                        return False

                # Auto-refresh OAuth tokens and resolve model before switching
                if profile.auth_type == "oauth":
                    try:
                        from kollabor_ai.oauth import OAuthTokenStorage

                        storage = OAuthTokenStorage()
                        tokens = await storage.load_tokens("openai", auto_refresh=True)
                        if tokens:
                            if tokens.access_token != profile.api_key:
                                profile.api_key = tokens.access_token
                                logger.info(
                                    "OAuth token refreshed during profile switch"
                                )
                            if tokens.account_id:
                                if not profile.extra_headers:
                                    profile.extra_headers = {}
                                profile.extra_headers["ChatGPT-Account-Id"] = (
                                    tokens.account_id
                                )
                            # Resolve generic model name
                            if profile.model in ("codex", ""):
                                from kollabor_ai.oauth.openai_oauth import (
                                    pick_best_model,
                                    query_codex_models,
                                )

                                revision = profile.revision
                                models = await query_codex_models(
                                    tokens.access_token, tokens.account_id
                                )
                                # The lookup awaited: an edit or replacement made
                                # meanwhile wins, so this stale switch is refused.
                                stale = (
                                    profile.revision != revision
                                    or self.profile_manager.get_profile(profile_name)
                                    is not profile
                                )
                                if stale:
                                    logger.warning(
                                        "Profile %r was edited while its model was "
                                        "being resolved; switch cancelled",
                                        profile_name,
                                    )
                                    return False
                                resolved = pick_best_model(models)
                                if resolved != "codex":
                                    profile.model = resolved
                                    logger.info(f"Resolved model to: {resolved}")
                    except Exception as e:
                        logger.warning(
                            "OAuth refresh during switch failed for %r (%s)",
                            profile_name,
                            type(e).__name__,
                        )
                        self.renderer.message_coordinator.display_message_sequence(
                            [
                                (
                                    "system",
                                    "OAuth refresh failed; using cached token.",
                                    {"display_type": "warning"},
                                )
                            ]
                        )

                # Reinitialize the provider used by the request path.  The
                # coordinator also keeps a provider reference for its wrapper
                # integrations, but StreamingHandler calls
                # ``api_service.call_llm``.  Updating only the coordinator
                # reference leaves APICommunicationService holding the old
                # provider (and, after a failed startup, its old
                # ``_provider_error``), so the next turn can still report the
                # previous profile's error.
                provider_config = create_config_from_profile(profile.to_dict())
                revision = profile.revision


                def target_profile_is_stale() -> bool:
                    return (
                        profile.revision != revision
                        or self.profile_manager.get_profile(profile_name) is not profile
                    )

                async def restore_previous_runtime(
                    *, restart_acp: bool = False
                ) -> None:
                    self._current_provider = previous_provider
                    if previous_runtime_profile is not None:
                        previous_profile_name = getattr(
                            previous_runtime_profile, "name", profile_name
                        )
                        try:
                            restored = await self.api_service.reinitialize_provider(
                                previous_runtime_profile
                            )
                            if restored is False:
                                logger.error(
                                    "Could not restore provider profile %r after "
                                    "switch rollback",
                                    previous_profile_name,
                                )
                        except Exception as exc:
                            logger.error(
                                "Could not restore provider profile %r after "
                                "switch rollback (%s)",
                                previous_profile_name,
                                type(exc).__name__,
                            )
                    if (
                        restart_acp
                        and acp_orchestrator is not None
                        and active_profile is not None
                    ):
                        try:
                            await acp_orchestrator.start(active_profile)
                        except Exception as exc:
                            logger.error(
                                "Could not restore ACP profile %r after switch rollback (%s)",
                                active_profile.name,
                                type(exc).__name__,
                            )
                provider_touched = True
                api_reinitialized = await self.api_service.reinitialize_provider(
                    profile
                )
                # Re-initialization can look up the OAuth model (profile-scoped
                # tokens skip the lookup above), so an edit or replacement made
                # meanwhile refuses this switch and restores the previous provider.
                if target_profile_is_stale():
                    logger.warning(
                        "Profile %r changed while its provider was being "
                        "initialized; switch cancelled",
                        profile_name,
                    )
                    await restore_previous_runtime()
                    return False
                if not api_reinitialized:
                    logger.warning(
                        "API service could not reinitialize for profile '%s'",
                        profile_name,
                    )
                    await restore_previous_runtime()
                    return False

                acp_orchestrator = None
                if (
                    active_profile is not None
                    and str(getattr(active_profile, "provider", "") or "").lower()
                    == "acp"
                ):
                    event_bus = getattr(self, "event_bus", None)
                    acp_orchestrator = (
                        event_bus.get_service("acp_orchestrator")
                        if event_bus is not None
                        else None
                    )
                    if acp_orchestrator is not None:
                        try:
                            acp_close_started = True
                            await acp_orchestrator.close()

                            acp_closed = True
                            if target_profile_is_stale():
                                logger.warning(
                                    "Profile %r changed while stopping ACP; "
                                    "switch cancelled",
                                    profile_name,
                                )
                                await restore_previous_runtime(restart_acp=True)
                                return False
                        except Exception as exc:
                            logger.error(
                                "Could not stop ACP profile %r during native switch (%s)",
                                active_profile.name,
                                type(exc).__name__,
                            )
                            # The API runtime already moved to the target above: restore
                            # it and restart ACP once, as one rollback.
                            await restore_previous_runtime(restart_acp=True)
                            return False

                # Keep the coordinator's provider reference in sync with the
                # API service. ProviderRegistry caches matching configurations,
                # so this normally returns the same instance.
                try:
                    current_provider = await self._provider_registry.get_provider(
                        provider_config
                    )
                except Exception:
                    # The API service already moved; undo both provider changes.
                    await restore_previous_runtime(restart_acp=acp_closed)
                    raise
                if target_profile_is_stale():
                    logger.warning(
                        "Profile %r changed while its provider was being resolved; "
                        "switch cancelled",
                        profile_name,
                    )
                    await restore_previous_runtime(restart_acp=acp_closed)
                    return False
                self._current_provider = current_provider

                # Keep profile_manager's active state (and optionally the
                # persisted config) in sync with the runtime provider. Without
                # this the provider switches but active_profile never updates --
                # e.g. after `/login openai` the status bar and next launch
                # would still show the old profile.
                try:
                    profile_updated = self.profile_manager.set_active_profile(
                        profile_name, persist=persist
                    )
                    if profile_updated is False:
                        logger.warning(
                            "Profile %r switched at runtime but could not be persisted",
                            profile_name,
                        )
                        self.profile_manager.set_active_profile(
                            profile_name, persist=False
                        )
                except Exception as exc:
                    logger.warning(
                        "Profile %r switched at runtime but could not be persisted: %s",
                        profile_name,
                        exc,
                    )
                    if persist:
                        try:
                            self.profile_manager.set_active_profile(
                                profile_name, persist=False
                            )
                        except Exception as persist_error:
                            logger.error(
                                "Could not update active profile %r (%s)",
                                profile_name,
                                type(persist_error).__name__,
                            )

                selected = True
                self.conversation_logger.set_provider(profile.provider)

                if acp_orchestrator is not None:
                    # Peer messages the closed harness still held are in the
                    # conversation; one native turn answers them.
                    try:
                        await acp_orchestrator.hand_over_to_native()
                    except Exception as exc:
                        logger.warning(
                            "Could not hand buffered ACP messages to profile %r (%s)",
                            profile_name,
                            type(exc).__name__,
                        )

                # Keep this explicit class call compatible with the focused
                # unbound-method test stand-in used for switch_profile.
                await LLMService._announce_hub_model_switch(
                    self, profile, previous_model
                )

                logger.info(
                    f"Switched to profile '{profile_name}' "
                    f"(provider={self._current_provider.provider_name}, "
                    f"model={self._current_provider.model}, persist={persist})"
                )
                return True

            except asyncio.CancelledError:
                if provider_touched and not selected:
                    await restore_previous_runtime(restart_acp=acp_close_started)
                raise
            except Exception as e:
                logger.error(
                    "Failed to switch profile %r (%s)",
                    profile_name,
                    type(e).__name__,
                )
                return False

    def _set_conversation_context(self):
        """Set dynamic context on conversation logger before logging start."""
        self._session.set_conversation_context()

    def claim_turn_serial(self) -> int:
        """Claim this turn's admission ticket (#676 r7).

        Called at the atomic admission point of every cursor-writing turn:
        the mention spawn (same instant as its lineage capture) and the
        ordinary pipeline's user-row log. Monotonic, so admission order is
        total and comparable across turn kinds.
        """
        self._turn_serial += 1
        return self._turn_serial

    def publish_cursor(self, uuid: str | None, serial: int | None) -> bool:
        """Advance the shared cursor for an admitted turn.

        A strictly later-admitted turn that already completed wins and this
        write is dropped. Same-serial writes (one turn advancing its own
        chain: user row, HUD insert, batch output, tool-loop continuation)
        all land. Only an explicitly untracked write (serial None) is
        rejected: batches claim a ticket at batch start (#676), so every
        batch that runs holds one.
        """
        if serial is None or serial < self._cursor_winner_serial:
            return False
        self._cursor_winner_serial = serial
        self.current_parent_uuid = uuid
        return True

    # --- QueueProcessor forwarding methods ---

    async def _enqueue_with_overflow_strategy(self, message: MessageContent) -> bool:
        """Enqueue message with overflow strategy. Delegates to QueueProcessor.

        False when the message was dropped and will not run (#589).
        """
        return await self._queue_processor.enqueue(message)

    async def send_now_native_plugin_input(self, request_id: str) -> Dict[str, Any]:
        """Force one already-queued plugin input to the front of native work."""
        if not isinstance(request_id, str) or not request_id:
            return {"found": False}
        processor = getattr(self, "_queue_processor", None)
        begin = getattr(processor, "begin_forced_send", None)
        end = getattr(processor, "end_forced_send", None)
        find_queued = getattr(processor, "_queued_plugin_input", None)
        prioritize = getattr(processor, "prioritize_queued_plugin_input", None)
        clear_batch = getattr(processor, "clear_forced_plugin_batch", None)
        clear = getattr(processor, "clear_force_cancellation", None)
        if not all(
            callable(method)
            for method in (begin, end, find_queued, prioritize, clear_batch, clear)
        ):
            return {"found": False}

        token = await begin()
        generation: int | None = None
        accepted = False
        try:
            item = find_queued(request_id)
            if item is None:
                active_ids = getattr(processor, "active_request_ids", ())
                if request_id in active_ids:
                    return {
                        "found": True,
                        "accepted": False,
                        "state": "started",
                    }
                return {"found": False}

            if (
                getattr(processor, "cancel_processing", False)
                and not self.is_processing
                and getattr(processor, "cancel_origin", None) != "human"
            ):
                clear_stale = getattr(processor, "clear_stale_cancellation", None)
                if not callable(clear_stale) or not clear_stale(
                    getattr(processor, "cancel_generation", None)
                ):
                    return {"found": True, "accepted": False, "state": "queued"}

            if getattr(processor, "cancel_processing", False):
                if getattr(processor, "cancel_origin", None) != "human":
                    return {"found": True, "accepted": False, "state": "queued"}
                generation = getattr(processor, "cancel_generation", None)

            if self.is_processing:
                generation = self.cancel_current_request(
                    origin="human", preserve_queued=True
                )
                if generation is None or not await self._await_forced_native_stop(
                    generation
                ):
                    return {"found": True, "accepted": False, "state": "queued"}
                if (
                    getattr(processor, "cancel_generation", None) != generation
                    or getattr(processor, "is_processing", True)
                    or not clear(generation)
                ):
                    return {"found": True, "accepted": False, "state": "queued"}

            if not prioritize(request_id):
                if find_queued(request_id) is not None:
                    return {
                        "found": True,
                        "accepted": False,
                        "state": "queued",
                    }
                return {"found": False}
            if generation is not None and not clear(generation):
                clear_batch(request_id)
                return {"found": True, "accepted": False, "state": "queued"}
            accepted = True
            return {"found": True, "accepted": True, "state": "queued"}
        finally:
            end(token)
            if accepted:
                self.create_background_task(
                    lambda: self._process_queue(),
                    name="force_send_plugin_input",
                )
            elif generation is not None:
                resume = getattr(self, "_resume_queue_after_forced_stop", None)
                if callable(resume):
                    self.create_background_task(
                        lambda: resume(generation),
                        name=f"resume_queue_after_force_{generation}",
                    )

    def _hub_name(self) -> str:
        """The name people know this agent by, including local agents without a hub."""
        service = self.event_bus.get_service if self.event_bus else lambda _name: None
        # The state service hears the name first: a restarted agent opens its chat before the hub is ready.
        state_service = service("state_service")
        name = getattr(state_service, "_context_identity", "") or getattr(
            getattr(service("hub_plugin"), "_identity", None), "identity", ""
        )
        if isinstance(name, str) and name:
            return name

        # A local agent still has a stable manager name when Hub is disabled.
        manager = getattr(state_service, "_agent_manager", None)
        name = getattr(manager, "active_agent_name", None)
        if isinstance(name, str) and name:
            return name
        try:
            name = getattr(manager.get_active_agent(), "name", "")
        except (AttributeError, RuntimeError):
            name = ""
        return name if isinstance(name, str) else ""

    def _next_model_has_price(self) -> bool:
        api = self.api_service
        return resolve_pricing(api.effective_provider_type, api.effective_model) is not None

    def go_on_after_limit(self) -> None:
        """Once the agent is not paused anymore: finish the turn that the limit cut, then take the waiting messages."""
        if self._spend_limit_wait is None or self._spend_limit_wait.done():
            self._spend_limit_wait = self.create_background_task(
                lambda: self._go_on_after_limit(), name="spend_limit"
            )

    async def _go_on_after_limit(self) -> None:
        # ponytail: looks once a second, and only while work waits. A new limit, model or chat can each end the pause,
        # the limit also from another process of this agent, so no single event tells it.
        while self._queue_processor.spend_paused or self.is_processing:
            await asyncio.sleep(1)
        if self._queue_processor.take_up_after_limit():
            await self._process_queue()

    async def _process_queue(self):
        """Process queued messages. Delegates to QueueProcessor."""
        wait_force = getattr(self._queue_processor, "wait_for_forced_send", None)
        if callable(wait_force):
            await wait_force()
        self._clear_settled_queue_cancellation(self._queue_processor)
        # Several input paths can schedule a drain while an earlier task is
        # waking. Only one consumer may own the queue; in particular, a queued
        # drain must wait behind a forced-send reservation.
        if self.is_processing:
            return
        try:
            await self._queue_processor.process_queue(
                task_manager=self._task_manager,
                process_message_batch_fn=self._process_message_batch,
                continue_conversation_fn=self._continue_conversation,
            )
        finally:
            # Normal durable queue work waits for an active turn to settle.
            # This wake happens after QueueProcessor clears its active state,
            # so the runtime can re-read the queue and dispatch the next batch.
            self._wake_web_queue_runtime()

    def _clear_settled_queue_cancellation(self, processor) -> bool:
        """Retire an idle cancellation only after its owner has settled."""
        if (
            processor is None
            or getattr(processor, "is_processing", False)
            or not getattr(processor, "cancel_processing", False)
        ):
            return False
        origin = getattr(processor, "cancel_origin", None)
        generation = getattr(processor, "cancel_generation", None)
        if origin == "external":
            processor.cancel_processing = False
            logger.info(
                "Cleared stale cancellation latch before queue admission "
                "(origin=external generation=%s)",
                generation,
            )
            return True
        if origin == "remote_task":
            if (
                isinstance(generation, int)
                and not isinstance(generation, bool)
                and self.remote_task_cancellation_ready(generation)
                and self.clear_remote_task_cancellation(generation)
            ):
                logger.info(
                    "Cleared settled cancellation latch before queue admission "
                    "(origin=remote_task generation=%d)",
                    generation,
                )
                return True
        return False

    async def _process_message_batch(self, messages: List[MessageContent]):
        """Process a batch of messages. Delegates to QueueProcessor."""
        request_ids = batch_request_ids(messages)
        dispatch_history_rows = tuple(
            (item.history_row_uuid, content_to_text(item.content))
            for item in messages
            if isinstance(item, (QueuedInput, TaggedInput))
            and isinstance(item.history_row_uuid, str)
            and item.history_row_uuid
        )
        # Capture each input's original content and exact JSONL row before a
        # pending HUD note folds the batch into one model payload. The stream
        # projection and terminal persistence still need the per-input view.
        stream_inputs = tuple(
            {
                "request_id": request_id,
                "history_row_uuid": item.history_row_uuid,
                "content": (
                    item.stream_display_content
                    if isinstance(item, TaggedInput)
                    and isinstance(item.stream_display_content, str)
                    else item.content
                ),
            }
            for item in messages
            if isinstance(item, (QueuedInput, TaggedInput))
            for request_id in item.request_ids
        )
        # ``messages`` can also contain an untracked item that has no
        # request ID. Preserve the count before HUD rebatching so legacy
        # projection can distinguish a genuinely single-input history row
        # from a mixed batch with only one tracked request.
        stream_input_count = max(
            len(messages), len(request_ids), len(stream_inputs)
        )
        # Keep the admission-time capture through the rebatch (#676): the
        # most recent capture, since the pointer today lands on the last row
        # admitted into the batch. Read BEFORE the rebatch so the non-voice
        # branch (bare combined payload, no capture on it) keeps the value
        # for the queue-start read below; otherwise a detached completion
        # that advanced the pointer mid-queue would mis-parent the turn.
        admission_parent = next(
            (
                m.parent_uuid
                for m in reversed(messages)
                if getattr(m, "parent_uuid", None)
            ),
            None,
        )
        # The batch's admission serial (#676 r7): the newest ticket carried
        # by any item in the batch, so the batch's cursor writes resolve by
        # the admission order of what it contains. A batch with no ticket
        # (system nudges, bare payloads) claims one at batch start (#676):
        # the claim is strictly later than everything already admitted --
        # the batch's true execution order -- so its output can advance the
        # cursor instead of stranding it before the nudge rows.
        batch_serial = max(
            (
                getattr(m, "admission_serial", None)
                for m in messages
                if getattr(m, "admission_serial", None) is not None
            ),
            default=None,
        )
        if batch_serial is None:
            batch_serial = self.claim_turn_serial()
        # Leave ambient Hub observations queued for a normal turn.
        if self._pending_agent_hud and not any(getattr(m, "room_prompt", None) for m in messages):
            voice_inputs = [m for m in messages if isinstance(m, QueuedInput)]
            prompt_contexts = [
                item.prompt_context
                for item in messages
                if isinstance(item, QueuedInput)
                and isinstance(item.prompt_context, str)
                and item.prompt_context
            ]
            prompt_contexts.extend(
                item.membership_context for item in messages if getattr(item, "membership_context", None)
            )
            operator_inputs = tuple(
                record
                for item in messages
                if isinstance(item, (QueuedInput, TaggedInput))
                for record in item.operator_inputs
            )
            merged_origin_context = merge_voice_origin_contexts(messages)
            combined = combine_message_contents(
                [m.content if isinstance(m, (QueuedInput, TaggedInput)) else m for m in messages]
            )
            # This is the model prompt payload. Admission rows were captured
            # before this merge, so HUD wrappers stay context and never become
            # the text part of a user's input row.
            combined = self.merge_pending_agent_hud(combined)
            if voice_inputs or prompt_contexts:
                merged_input = QueuedInput(
                    combined,
                    voice_inputs[-1].voice if voice_inputs else {},
                    merged_origin_context,
                    prompt_context="\n\n---\n\n".join(dict.fromkeys(prompt_contexts))
                    if prompt_contexts
                    else None,
                    parent_uuid=admission_parent,
                    admission_serial=batch_serial,
                    operator_inputs=operator_inputs,
                )
            elif operator_inputs:
                merged_input = TaggedInput(
                    combined,
                    request_ids,
                    parent_uuid=admission_parent,
                    admission_serial=batch_serial,
                    operator_inputs=operator_inputs,
                )
            else:
                merged_input = combined
            messages = [merged_input]
        # Parent from the admission-time capture, not the pointer: a detached
        # completion (hub mention, voice reply) may have advanced the pointer
        # while this batch sat queued (#676). Items without a capture (system
        # nudges, bare content) keep the pointer fallback.
        batch_parent_uuid = next(
            (
                m.parent_uuid
                for m in reversed(messages)
                if getattr(m, "parent_uuid", None)
            ),
            admission_parent or self.current_parent_uuid,
        )
        # Expose this ticket while the admitted batch is running so callbacks
        # caused by the turn can capture its serial before they yield. Do not
        # assign it again after the await: an older batch must not restore its
        # ticket over a later batch that started while it was suspended.
        self._continue_serial = batch_serial
        if len(dispatch_history_rows) > 1:
            reorder_history = getattr(
                self.conversation_logger,
                "reorder_native_queue_history",
                None,
            )
            if (
                callable(reorder_history)
                and await reorder_history(dispatch_history_rows) is not True
            ):
                logger.error(
                    "Native queue history could not be reconciled to provider order"
                )
        batch_uuid = await self._queue_processor.process_message_batch(
            messages=messages,
            current_parent_uuid=batch_parent_uuid,
            request_ids=request_ids,
            stream_inputs=stream_inputs,
            stream_input_count=stream_input_count,
        )
        # Seed the chain-local tail for this batch's tool-loop continuations
        # (#676), under the same discipline as the continue ticket: an older
        # suspended batch completing late must not clobber a newer batch's
        # tail.
        if (
            self._batch_tail_serial is None
            or batch_serial >= self._batch_tail_serial
        ):
            self._batch_tail_uuid = batch_uuid
            self._batch_tail_serial = batch_serial
        # Completion publishes through the admission-serial protocol: a
        # later-admitted mention that completed while this batch ran keeps
        # the cursor; a same-turn tool-loop continuation below writes on.
        self.publish_cursor(batch_uuid, batch_serial)

    async def _continue_conversation(self):
        """Continue an ongoing conversation. Delegates to QueueProcessor.

        Note: HUD injection here is gated on turn_completed because this
        method is called from both process_queue (where turn_completed=True
        means the previous turn finished and HUD should be shown) and
        _hub_continue (where turn_completed should be False so HUD is NOT
        injected mid-continuation). See FIX in message_handler.py
        _hub_continue for the session-dying bug this coupling caused.
        """
        if self._pending_agent_hud and getattr(
            self._queue_processor, "turn_completed", False
        ):
            hud_entries = self.pop_pending_agent_hud()
            hud_content = format_agent_hud(hud_entries)
            if hud_content:
                from kollabor_events.data_models import ConversationMessage

                hud_metadata = {
                    "agent_hud": True,
                    "agent_hud_sources": ["pending"],
                    **agent_hud_hub_metadata(hud_entries),
                }
                hud_message = ConversationMessage(
                    role="user",
                    content=hud_content,
                    metadata=hud_metadata,
                )
                image_scope = current_goal_image_scope()
                if (
                    image_scope is not None
                    and image_scope.owner_queue is self._queue_processor
                    and image_scope.carrier is None
                ):
                    hud_message._goal_image_marker = image_scope.marker
                    image_scope.carrier = hud_message
                hud_uuid = self._add_conversation_message(
                    hud_message, parent_uuid=self.current_parent_uuid
                )
                # The HUD insert belongs to the turn draining the queue
                # (#676 r7): it publishes on that turn's admission serial
                # so a later-admitted mention completion still wins over it.
                self.publish_cursor(hud_uuid, self._continue_serial)
        # Chain-local parenting (#676): a tool-loop continuation follows
        # this chain's own last row, not the shared pointer -- a
        # later-admitted mention that completed mid-batch keeps the cursor
        # while the chain stays contiguous. None = chain start: parent on
        # the pointer.
        # Capture the owning serial BEFORE the await (continue-ticket
        # discipline, #676 r7): a newer batch admitted while this
        # continuation is suspended owns the tail and the cursor, and the
        # stale continuation must commit under its own captured serial, not
        # the re-read ticket it would inherit on resume (bismuth #768
        # verdict: the unguarded commits let the stale chain hijack both).
        admission_serial = self._continue_serial
        chain_parent = self._batch_tail_uuid or self.current_parent_uuid
        cont_uuid = await self._queue_processor.continue_conversation(
            current_parent_uuid=chain_parent,
        )
        # Tail seeding mirrors the batch guard above: only a serial that
        # still owns (or extends) the chain tail may advance it.
        if admission_serial is not None and (
            self._batch_tail_serial is None
            or admission_serial >= self._batch_tail_serial
        ):
            self._batch_tail_uuid = cont_uuid
            self._batch_tail_serial = admission_serial
        # Same-turn handoff (batch -> tool-loop continuation): publishes on
        # the captured serial so later-admitted mention completions still
        # win over this chain, while the chain itself stays contiguous
        # (#676 r7). A stale continuation's captured serial loses to the
        # newer batch in publish_cursor's monotonic check.
        self.publish_cursor(cont_uuid, admission_serial)

    def queue_agent_hud(
        self,
        section: str,
        label: str,
        content: str,
        *,
        message_id: str | None = None,
        hub_note: dict[str, Any] | None = None,
        hub_admission: str | None = None,
    ) -> AgentHudEntry | None:
        """Queue model context, retaining structured identity for hub entries."""
        body = (content or "").strip()
        if not body:
            return None
        if not hasattr(self, "_pending_agent_hud"):
            self._pending_agent_hud = []
        entry = AgentHudEntry(
            section=normalize_hud_label(section, fallback="state"),
            label=normalize_hud_label(label, fallback="info"),
            content=body,
            message_id=message_id,
            hub_note=dict(hub_note) if hub_note is not None else None,
            hub_admission=hub_admission,
        )
        self._pending_agent_hud.append(entry)
        return entry

    def pop_pending_agent_hud(self) -> List[AgentHudEntry]:
        """Drain queued HUD diffs waiting for the next turn."""
        if not hasattr(self, "_pending_agent_hud"):
            self._pending_agent_hud = []
        pending = list(self._pending_agent_hud)
        self._pending_agent_hud.clear()
        return pending

    def drain_pending_agent_hud(self) -> str:
        """Return only pending HUD diffs, without creating a turn by itself."""
        return format_agent_hud(self.pop_pending_agent_hud())

    def merge_pending_agent_hud(self, user_message: MessageContent) -> MessageContent:
        """Return one user payload containing queued HUD diffs + message."""
        return merge_agent_hud_with_user_message(
            self.pop_pending_agent_hud(),
            user_message,
        )

    # -- Forwarding methods to BackgroundTaskManager --

    def create_background_task(
        self, coro_or_factory, name: str | None = None
    ) -> asyncio.Task:
        """Create and track a background task. Delegates to BackgroundTaskManager."""
        return cast(
            asyncio.Task,
            self._task_manager.create_background_task(coro_or_factory, name),
        )

    async def start_task_monitor(self):
        """Start background task monitoring. Delegates to BackgroundTaskManager."""
        await self._task_manager.start_task_monitor()

    async def cancel_all_tasks(self):
        """Cancel all background tasks. Delegates to BackgroundTaskManager.

        Consumed by shutdown() to drain tracked tasks. The monitor loop in
        BackgroundTaskManager is a janitor (reaps done tasks, logs its own
        activity), so it needs no external status consumer. The former
        get_task_status and wait_for_tasks forwards had no production
        caller and were removed; use _task_manager directly for those.
        """
        await self._task_manager.cancel_all_tasks()

    # --- SystemPromptBuilder forwarding methods ---

    def set_plugin_instances(self, plugin_instances: Dict[str, Any]) -> None:
        """Set plugin instances reference for system prompt additions."""
        self._prompt_builder.set_plugin_instances(plugin_instances)
        # Sync session ID in case it was set before plugins were loaded
        if self.conversation_logger and hasattr(self.conversation_logger, "session_id"):
            self._prompt_builder.set_session_id(self.conversation_logger.session_id)

    def refresh_mcp_tools(self) -> None:
        """Refresh MCP integration reference in prompt builder.

        Called after MCP server discovery completes so the prompt builder
        can generate up-to-date MCP tool summaries on the next build.
        """
        self._prompt_builder.set_mcp_integration(self.mcp_integration)

    def _build_system_prompt(self) -> str:
        """Build system prompt from file or agent."""
        return cast(str, self._prompt_builder.build())

    def set_system_prompt_content(self, content: str | None) -> None:
        """Install or clear a rendered base prompt for this conversation."""
        self._prompt_builder.set_installed_prompt(content)

    def rebuild_system_prompt(self) -> bool:
        """Rebuild the system prompt and update conversation history."""
        return cast(bool, self._prompt_builder.rebuild(self.conversation_history))

    def build_volatile_context(self) -> list[tuple[str, str]]:
        """Render per-turn volatile context as keyed blocks for the injection rail.

        Empty when stable_prefix is off or nothing renders. The queue processor
        attaches a block to the conversation only when it changed, so the
        stable system prefix stays byte-identical across sessions.
        """
        try:
            return cast(
                list[tuple[str, str]], self._prompt_builder.build_volatile_context()
            )
        except Exception:
            return []

    # --- NativeToolsHandler forwarding properties and methods ---

    @property
    def native_tools(self):
        """Native tool definitions for API function calling."""
        return self._native_tools.tools

    @native_tools.setter
    def native_tools(self, value):
        """Set native tool definitions."""
        self._native_tools.tools = value

    @property
    def native_tool_calling_enabled(self):
        """Whether native tool calling is enabled."""
        return self._native_tools.tool_calling_enabled

    @native_tool_calling_enabled.setter
    def native_tool_calling_enabled(self, value):
        """Set native tool calling enabled flag."""
        self._native_tools.tool_calling_enabled = value

    @property
    def mcp_discovery_complete(self):
        """Event signaling MCP discovery is complete."""
        return self._native_tools.discovery_complete

    async def _background_mcp_discovery(self) -> None:
        """Discover MCP servers in background."""
        await self._native_tools.background_discovery()
        # Refresh MCP tools in prompt builder for lazy injection
        self.refresh_mcp_tools()

    async def _load_native_tools(self) -> None:
        """Load MCP tools for native API function calling."""
        await self._native_tools.load_tools()

    async def process_user_input(
        self,
        message: MessageContent,
        pre_displayed: bool = False,
        voice: dict | None = None,
        origin_context: dict | None = None,
        prompt_context: str | None = None,
        may_answer: bool = False,
        native_only: bool = False,
        request_id: str | None = None,
        thread_id: str | None = None,
        hub_message_id: str | None = None,
        hub_note: dict[str, Any] | None = None,
        operator_source: str | None = None,
        queue_handoff: Any = None,
        queue_handoff_batch: object | None = None,
        force_next_turn: bool = False,
        force_reservation: object | None = None,
        force_gate_token: object | None = None,
    ) -> Dict[str, Any]:
        """Process user input through the LLM.

        This is the main entry point for user messages.

        Args:
            message: User's input message
            pre_displayed: Whether the user message was already echoed to the UI
                before startup gating released.
            origin_context: Trusted internal provenance for a voice-originated
                turn. Public messages cannot set the reserved source.
            may_answer: True only when a person answering live said the words
                (MessageHandler sets it for YES_SOURCES). Closed by default: a
                generation prompt, a hub peer, a pipe is never the user's yes.
            native_only: the caller needs the native tool loop (agent/skill
                generation writes files); refused while ACP owns the chat.
            request_id: the client follows this turn by it (#551): its events
                carry it in ``request_ids``, and the result echoes it.
            thread_id: hub thread associated with this admission, when present.
            hub_message_id: stable id of the structured hub message, when present.
            hub_note: structured hub fields retained for the transcript row.
            operator_source: authenticated source of words spoken/written by the
                human operator. Untrusted or absent sources are not preserved.

        Returns:
            Status information about processing
        """
        image_store = getattr(self, "_image_store", None)
        if image_store is None:
            image_store = EphemeralImageStore()
            self._image_store = image_store
        if contains_image_content(message) and not self.supports_image_input():
            return {
                "status": "rejected",
                "reason": self.image_input_rejection_reason(),
            }
        try:
            normalized_message = normalize_message_content(message, image_store)
        except MessageContentError as exc:
            logger.warning("Rejected message content: %s", exc)
            return {"status": "rejected", "reason": str(exc)}

        display_text = content_to_text(normalized_message)
        if not display_text.strip() and not contains_image_content(normalized_message):
            return {"status": "rejected", "reason": "empty message"}
        if queue_handoff is not None:
            from .queue_handoff import QueueHandoffContext

            if (
                not isinstance(queue_handoff, QueueHandoffContext)
                or not isinstance(request_id, str)
                or request_id != queue_handoff.request_id
                or queue_handoff.force_send != force_next_turn
            ):
                return {"status": "rejected", "reason": "invalid_queue_capability"}
        if not isinstance(force_next_turn, bool):
            return {"status": "rejected", "reason": "invalid_force_send"}
        if force_next_turn:
            processor = getattr(self, "_queue_processor", None)
            owns_gate = getattr(processor, "owns_forced_send", None)
            if not callable(owns_gate) or not owns_gate(force_gate_token):
                return {"status": "rejected", "reason": "invalid_force_send"}
        if not force_next_turn:
            processor = getattr(self, "_queue_processor", None)
            wait_force = getattr(processor, "wait_for_forced_send", None)
            if callable(wait_force):
                await wait_force()
        elif queue_handoff is None or self._active_acp() is None:
            processor = getattr(self, "_queue_processor", None)
            owns_reservation = getattr(processor, "owns_admission_slot", None)
            owns_current_reservation = getattr(
                processor, "owns_current_admission_slot", None
            )
            if (
                force_reservation is None
                or not callable(owns_reservation)
                or not owns_reservation(force_reservation)
                or not callable(owns_current_reservation)
                or not owns_current_reservation(force_reservation)
            ):
                return {"status": "rejected", "reason": "native_queue_stopped"}
        if (
            contains_image_content(normalized_message)
            and not self.supports_image_input()
        ):
            return {
                "status": "rejected",
                "reason": self.image_input_rejection_reason(),
            }

        # Every accepted native input needs an identity before it is logged or
        # queued so its transcript row, turn_start and terminal event agree.
        # Keep a sender-chosen id when the caller supplied one.
        if not isinstance(request_id, str) or not request_id:
            request_id = uuid.uuid4().hex

        input_source = getattr(operator_source, "value", operator_source)
        operator_inputs: tuple[dict[str, str], ...] = ()
        if (
            isinstance(input_source, str)
            and input_source in HUMAN_USER_INPUT_SOURCES
        ):
            record = {
                "source": input_source,
                "timestamp": utc_stamp(),
                "text": message if isinstance(message, str) else display_text,
            }
            # The saved row names the send, so a page tells its own send from
            # another sender's identical words (#1359).
            if isinstance(request_id, str) and request_id:
                record["request_id"] = request_id
            operator_inputs = (record,)

        # A LiveKit room's turn, or a /voice turn VoicePlugin.admit let in.
        claims_voice_origin = isinstance(origin_context, dict) and is_voice_origin(origin_context)
        answered = self._hear(display_text, origin_context, by_user=bool(operator_inputs))
        if answered is not None:
            return answered

        # ACP owns the chat: never enqueue on the native queue behind its back.
        acp = self._active_acp()
        selected_acp, _ = self._profile_selects_acp()
        if selected_acp or acp is not None:
            if native_only:
                return {"status": "rejected", "reason": "native_provider_required"}
            if acp is None:
                return _acp_unavailable_result(self._acp_service())
            return await self._admit_acp(
                acp,
                {
                    "message": normalized_message,
                    "request_id": request_id,
                    "thread_id": thread_id,
                    "hub_message_id": hub_message_id,
                    "hub_note": hub_note,
                    "voice": voice,
                    "origin_context": origin_context,
                    "operator_inputs": operator_inputs,
                    "queue_handoff": queue_handoff,
                    "queue_handoff_batch": queue_handoff_batch,
                },
                input_source if operator_inputs else UserInputSource.TUI.value,
            )

        if queue_handoff is not None:
            return await self._admit_queue_handoff_native(
                normalized_message,
                display_text,
                queue_handoff,
                force_reservation=force_reservation,
            )

        trusted_origin_context = (
            dict(origin_context) if claims_voice_origin else None
        )
        if not isinstance(prompt_context, str) or len(prompt_context) > 256:
            prompt_context = None
        if (voice or trusted_origin_context) and self._queue_processor.processing_queue.full():
            return {"status": "rejected", "reason": "Agent input queue is full"}

        # A hidden voice turn (the greeting) is an instruction, not something the
        # user said: it is never shown as a user message.
        hidden_voice_turn = bool(
            trusted_origin_context and trusted_origin_context.get("voice_hidden") is True
        )
        if not hidden_voice_turn and may_answer:
            # The user's own words: a short yes runs what the agent asked to run,
            # unless they said it over the agent (they never heard the whole ask).
            self.tool_executor.yes_approvals.on_human_input(
                display_text,
                self.conversation_manager.current_session_id,
                talk_over=bool(
                    trusted_origin_context
                    and trusted_origin_context.get("voice_talk_over") is True
                ),
            )

        # Display user message using MessageDisplayService (DRY refactoring)
        if not pre_displayed and not hidden_voice_turn:
            logger.debug(
                f"DISPLAY DEBUG: About to display user message: '{display_text[:100]}...' ({len(display_text)} chars)"
            )
            self.message_display_service.display_user_message(display_text)

        prompt_builder = getattr(self, "_prompt_builder", None)
        if prompt_builder and prompt_builder.ensure_shell_aliases_loaded():
            self.rebuild_system_prompt()

        # Reset turn_completed flag
        self.turn_completed = False
        if force_next_turn and queue_handoff is None and self._active_acp() is None:
            processor = getattr(self, "_queue_processor", None)
            if getattr(processor, "cancel_processing", False):
                generation = getattr(processor, "cancel_generation", None)
                clear = getattr(processor, "clear_force_cancellation", None)
                if not callable(clear) or not clear(generation):
                    return {"status": "rejected", "reason": "native_queue_stopped"}
        elif not force_next_turn:
            # Ordinary user input resumes the chat. Forced admission clears
            # only its exact human-owned Stop generation after fencing its
            # reservation above; it never erases a newer remote/external stop.
            self.cancel_processing = False
        self.cancellation_message_shown = False

        # Log user message. Admission claims this turn's serial at the same
        # atomic point its lineage capture rides, and the cursor advance is
        # published through the admission-serial protocol so concurrent
        # detached completions resolve by admission order, not wall clock
        # (#676 r7). A failed write is logged and shown; the message still
        # goes to the model.
        turn_serial = self.claim_turn_serial()
        admission_parent_uuid = self.current_parent_uuid
        # A failed write has no row to point at: the cursor stays where it is
        # (publishing None would cut the chain) and the queue item keeps the
        # parent captured at admission.
        admitted_parent_uuid = admission_parent_uuid
        history_row_uuid: str | None = None
        input_metadata: dict[str, Any] = {}
        if request_id:
            input_metadata["request_id"] = request_id
        if contains_image_content(normalized_message):
            display_parts = chat_stream_parts(
                normalized_message,
                persist_managed_upload=self._persist_managed_upload_for_chat_stream,
            )
            if any(part.get("type") == "image" for part in display_parts):
                input_metadata["chat_stream_parts"] = display_parts
        try:
            user_uuid = await self.conversation_logger.log_user_message(
                display_text,
                parent_uuid=admission_parent_uuid,
                # The saved row names the sender's id, so it pairs with the input
                # it admits and with the events that answer that input (#1371).
                message_metadata=input_metadata or None,
            )
        except Exception as exc:
            logger.error("User message not written to history: %s", exc)
            self.message_display_service.display_system_message(
                "Conversation history not saved for this message."
            )
        else:
            self.publish_cursor(user_uuid, turn_serial)
            # This queue item belongs under the user row created for its
            # admission, even if another completion won the shared cursor
            # during the logger await. Never re-read mutable
            # current_parent_uuid after yielding.
            admitted_parent_uuid = user_uuid
            history_row_uuid = user_uuid

        # Add to processing queue with overflow handling. Plain input rides a
        # zero-id TaggedInput so the capture travels with the item (#676); a
        # bare string could not carry it, and an empty request_ids tuple
        # behaves like bare content in every batch-pipeline consumer.
        queued_item = (
            QueuedInput(
                normalized_message,
                voice or {},
                trusted_origin_context,
                prompt_context=prompt_context,
                parent_uuid=admitted_parent_uuid,
                admission_serial=turn_serial,
                operator_inputs=operator_inputs,
                history_row_uuid=history_row_uuid,
                request_ids=(request_id,) if request_id else (),
            )
            if voice or trusted_origin_context or prompt_context
            else TaggedInput(
                normalized_message,
                (request_id,) if request_id else (),
                parent_uuid=admitted_parent_uuid,
                admission_serial=turn_serial,
                operator_inputs=operator_inputs,
                history_row_uuid=history_row_uuid,
            )
        )
        try:
            if force_next_turn:
                commit = getattr(self._queue_processor, "commit_admission_slot", None)
                admitted = bool(
                    callable(commit)
                    and commit(force_reservation, queued_item, priority=True)
                )
                if not admitted:
                    self._queue_processor._end_dropped(
                        queued_item,
                        "The forced message could not enter the next turn. Retry it.",
                    )
            else:
                admitted = await self._enqueue_with_overflow_strategy(queued_item)
        except RuntimeError:
            # The overflow strategy refused it, and the queue already ended its
            # stream. Raising here would make the hook pipeline retry this turn.
            admitted = False

        # Start processing if not already running
        if not self.is_processing and not force_next_turn:
            self.create_background_task(
                lambda: self._process_queue(), name="process_queue"
            )

        if not admitted:
            # Dropped, or swept by a Stop: its stream already ended, so it is not
            # reported as queued (#589).
            return {"status": "rejected", "reason": "input_not_queued"}
        if request_id:
            return {"status": "queued", "request_id": request_id}
        return {"status": "queued"}

    async def _admit_queue_handoff_native(
        self,
        message: MessageContent,
        display_text: str,
        queue_handoff: Any,
        *,
        force_reservation: object | None = None,
    ) -> Dict[str, Any]:
        """Persist and atomically admit a worker-owned native queue item."""
        from .queue_handoff import QueueHandoffContext

        if not isinstance(queue_handoff, QueueHandoffContext):
            return {"status": "rejected", "reason": "invalid_queue_capability"}
        if contains_image_content(message) and not self.supports_image_input():
            return {
                "status": "rejected",
                "reason": self.image_input_rejection_reason(),
            }
        processor = getattr(self, "_queue_processor", None)
        reserve = getattr(processor, "reserve_admission_slot", None)
        commit = getattr(processor, "commit_admission_slot", None)
        release = getattr(processor, "release_admission_slot", None)
        if not all(callable(method) for method in (reserve, commit, release)):
            return {"status": "rejected", "reason": "queue_admission_unavailable"}
        reservation = force_reservation if force_reservation is not None else reserve()
        if reservation is None:
            return {"status": "rejected", "reason": "native_queue_full"}
        owns_reservation = getattr(processor, "owns_admission_slot", None)
        if not callable(owns_reservation) or not owns_reservation(reservation):
            return {"status": "rejected", "reason": "invalid_force_send"}

        turn_serial = self.claim_turn_serial()
        parent_uuid = self.current_parent_uuid
        item: TaggedInput | None = None

        def validate_identity() -> bool:
            return (
                self._current_conversation_uid() == queue_handoff.conversation_uid
                and self.get_conversation_revision()
                == queue_handoff.conversation_revision
            )

        def prepare_admission(row_uuid: str, _metadata: dict[str, Any]) -> bool:
            nonlocal reservation, item
            if not validate_identity():
                return False
            item = QueueHandoffInput(
                message,
                (queue_handoff.request_id,),
                parent_uuid=row_uuid,
                admission_serial=turn_serial,
                queue_request_id=queue_handoff.request_id,
                room_prompt=queue_handoff.room_prompt,
                membership_context=queue_handoff.membership_context,
                attempt_id=queue_handoff.attempt_id,
                history_row_uuid=row_uuid,
            )
            # The reservation and cancellation generation make this
            # synchronous put the native provider-queue custody boundary.
            queue_handoff.provider_admission_started = True
            admitted = commit(
                reservation, item, priority=queue_handoff.force_send
            )
            # commit consumes the token for both success and fenced refusal.
            reservation = None
            if not admitted:
                queue_handoff.provider_admission_started = False
                return False
            queue_handoff.provider_custody_id = (
                f"native-queue:{queue_handoff.request_id}:{turn_serial}"
            )
            return True

        def rollback_admission(_row_uuid: str) -> bool:
            if item is None:
                return False
            rollback = getattr(processor, "rollback_committed_admission", None)
            if not callable(rollback) or rollback(item) is not True:
                return False
            queue_handoff.provider_admission_started = False
            queue_handoff.provider_custody_id = None
            return True

        try:
            row_uuid = await queue_handoff.record_user_history(
                self.conversation_logger,
                display_text,
                prepare_admission=prepare_admission,
                rollback_admission=rollback_admission,
                validate_admission=validate_identity,
                parent_uuid=parent_uuid,
            )
            self.publish_cursor(row_uuid, turn_serial)
        except Exception as exc:
            from kollabor_ai.conversation_logger import (
                ConversationAppendConflict,
                ConversationAppendRejected,
            )

            if isinstance(exc, ConversationAppendRejected):
                return {"status": "rejected", "reason": "native_queue_stopped"}
            if isinstance(exc, ConversationAppendConflict):
                queue_handoff.history_row_preexisting = True
            if (
                queue_handoff.provider_admission_started
                or queue_handoff.provider_custody_id
                or queue_handoff.history_row_preexisting
                or queue_handoff.recording_status == "uncertain"
            ):
                raise
            # A definitive pre-custody persistence failure is a normal rejected
            # input result. Raising would make the generic hook executor replay
            # this exact queue request several times.
            logger.error(
                "Queue history admission failed before provider custody (%s)",
                type(exc).__name__,
            )
            return {"status": "rejected", "reason": "history_persistence_failed"}
        finally:
            if reservation is not None:
                release(reservation)

        if not display_text.strip():
            display_text = "[image attachment]"
        try:
            self.message_display_service.display_user_message(display_text)
        except Exception:
            logger.warning("Queue-admitted message display failed")
        if not self.is_processing and not queue_handoff.force_send:
            try:
                self.create_background_task(
                    lambda: self._process_queue(), name="process_queue"
                )
            except Exception:
                logger.error("Queue-admitted message could not start the native drain")
        return {"status": "queued", "request_id": queue_handoff.request_id}

    def _hear(self, text: str, origin: Any, *, by_user: bool) -> dict[str, Any] | None:
        """Voice mode's part in every new message (#3506). An answer: the message goes no further."""
        spoken = isinstance(origin, dict) and is_voice_origin(origin)
        if spoken and not validate_voice_origin(origin):
            return {"status": "rejected", "reason": "Invalid or expired voice admission"}
        if spoken and self._spoken_stop(text, origin):
            return {"status": "submitted"}
        if spoken or by_user:
            said = origin if spoken else {}
            self.voice_mode.user_said(
                spoken=spoken,
                heard=str(said.get("voice_heard") or ""),
                missed=str(said.get("voice_missed") or ""),
                left_out=said.get("voice_left_out") or (),
            )
            if said.get("voice_hidden") is True and self._active_acp() is None and self._queue_processor.spend_paused:
                self.voice_mode.paused()  # no greeting waits for the limit, to be said long after
                return {"status": "submitted"}
        return None

    def _spoken_stop(self, text: str, origin: Mapping[str, Any]) -> bool:
        """A spoken "stop" is the Stop button: no model is asked, and nothing is queued (#3506).

        With nothing running, the talk-over already cut the line. Only the agent's open
        ask gets the words then: they are the user's no.
        """
        from kollabor_voice.responder import STOP_LINE, is_stop

        if not self.voice_mode.on or origin.get("voice_hidden") is True or not is_stop(text):
            return False
        approvals = self.tool_executor.yes_approvals
        if self.is_processing:
            approvals.on_human_input(text, self.conversation_manager.current_session_id)
            self.cancel_current_request()
            self.voice_mode.say(STOP_LINE)
            return True
        return not approvals.has_open_ask()

    async def submit_human_input(
        self,
        message: MessageContent,
        *,
        source: UserInputSource,
        pre_displayed: bool = False,
        request_id: str | None = None,
        thread_id: str | None = None,
        origin_context: dict[str, Any] | None = None,
        prompt_context: str | None = None,
        queue_handoff: Any = None,
        _force_acp_batch_token: object | None = None,
        force_next_turn: bool = False,
        _force_gate_held: bool = False,
        _force_reservation: object | None = None,
        _force_gate_token: object | None = None,
    ) -> Dict[str, Any]:
        """Submit trusted human input through the canonical hook pipeline.

        RPC, initial CLI and pipe producers use this method so they receive the
        same pre/main/post phases exactly once. Internal/model-origin callers
        cannot select an arbitrary source string here.
        """
        is_agent = source == "agent" and bool((origin_context or {}).get("authenticated"))
        if not isinstance(source, UserInputSource) and not is_agent:
            return {"status": "rejected", "reason": "invalid_input_source"}
        if not isinstance(force_next_turn, bool):
            return {"status": "rejected", "reason": "invalid_force_send"}
        if queue_handoff is not None:
            from .queue_handoff import QueueHandoffContext

            if (
                not isinstance(queue_handoff, QueueHandoffContext)
                or request_id != queue_handoff.request_id
                or queue_handoff.force_send != force_next_turn
            ):
                return {"status": "rejected", "reason": "invalid_queue_capability"}
        if _force_gate_held:
            if not force_next_turn and _force_acp_batch_token is None:
                return {"status": "rejected", "reason": "invalid_force_send"}
            if _force_acp_batch_token is not None:
                acp = self._active_acp()
                runner = getattr(acp, "_runner", None)
                validate = getattr(runner, "validate_queue_handoff_batch", None)
                if (
                    acp is None
                    or not isinstance(queue_handoff, QueueHandoffContext)
                    or request_id != queue_handoff.request_id
                    or not callable(validate)
                    or validate(_force_acp_batch_token, request_id) is not True
                ):
                    return {"status": "rejected", "reason": "native_queue_stopped"}
            else:
                owns_gate = getattr(self._queue_processor, "owns_forced_send", None)
                if (
                    not callable(owns_gate)
                    or not owns_gate(_force_gate_token)
                ):
                    return {"status": "rejected", "reason": "invalid_force_send"}
                if _force_reservation is not None:
                    owns_current_slot = getattr(
                        self._queue_processor, "owns_current_admission_slot", None
                    )
                    if not callable(owns_current_slot) or not owns_current_slot(
                        _force_reservation
                    ):
                        return {"status": "rejected", "reason": "native_queue_stopped"}
        if force_next_turn and not _force_gate_held:
            return await self._submit_forced_human_input(
                message,
                source=source,
                pre_displayed=pre_displayed,
                request_id=request_id,
                thread_id=thread_id,
                origin_context=origin_context,
                queue_handoff=queue_handoff,
            )
        if not force_next_turn and _force_reservation is not None:
            return {"status": "rejected", "reason": "invalid_force_send"}
        source_value = "agent" if is_agent else source.value

        acp = self._acp_service()
        acp_dispatch = acp is not None and getattr(acp, "active", False) is True
        selected_acp, profile_unknown = self._profile_selects_acp()
        if (selected_acp or (is_agent and profile_unknown)) and not acp_dispatch:
            return _acp_unavailable_result(acp)
        emit = getattr(self.event_bus, "emit_with_hooks", None)
        if not callable(emit):
            return {"status": "rejected", "reason": "input_pipeline_unavailable"}

        try:
            outcome = await emit(
                EventType.USER_INPUT,
                {
                    "message": message,
                    "message_pre_displayed": pre_displayed,
                    "request_id": request_id,
                    "thread_id": thread_id,
                    "origin_context": dict(origin_context or {}),
                    "prompt_context": prompt_context,
                    "queue_handoff": queue_handoff,
                    "queue_handoff_batch": _force_acp_batch_token,
                    "force_next_turn": force_next_turn,
                    "force_reservation": _force_reservation,
                    "force_gate_token": _force_gate_token,
                },
                source_value,
            )
        except Exception as exc:
            # Do not include user content or exception text in logs/results.
            logger.error("Human input event dispatch failed (%s)", type(exc).__name__)
            return {"status": "rejected", "reason": "input_dispatch_failed"}

        if not isinstance(outcome, dict):
            return {"status": "rejected", "reason": "invalid_event_result"}

        pre_result = outcome.get("pre") or {}
        if pre_result.get("cancelled"):
            return {"status": "cancelled", "phase": "pre_user_input"}

        main_result = outcome.get("main") or {}
        if main_result.get("cancelled"):
            return {"status": "cancelled", "phase": "user_input"}

        for hook_result in main_result.get("hook_results", []):
            if hook_result.get("hook_key") != "llm_core.process_user_input":
                continue
            if not hook_result.get("success"):
                return {
                    "status": "rejected",
                    "reason": "input_processing_failed",
                }
            result = hook_result.get("result")
            if isinstance(result, dict):
                return result
            return {"status": "rejected", "reason": "invalid_input_result"}

        return {"status": "rejected", "reason": "input_handler_unavailable"}

    async def _submit_forced_human_input(
        self,
        message: MessageContent,
        *,
        source: UserInputSource,
        pre_displayed: bool,
        request_id: str | None,
        thread_id: str | None,
        origin_context: dict[str, Any] | None,
        queue_handoff: Any,
    ) -> Dict[str, Any]:
        """Force a turn boundary before admitting a trusted Send Now input."""
        if queue_handoff is not None:
            return await self.submit_forced_queue_handoff_input(message, queue_handoff)

        processor = getattr(self, "_queue_processor", None)
        begin = getattr(processor, "begin_forced_send", None)
        end = getattr(processor, "end_forced_send", None)
        reserve = getattr(processor, "reserve_admission_slot", None)
        refresh = getattr(processor, "refresh_admission_slot", None)
        release = getattr(processor, "release_admission_slot", None)
        if not all(callable(method) for method in (begin, end, reserve, refresh, release)):
            return {"status": "rejected", "reason": "force_send_unavailable"}

        acp = self._active_acp()
        selected_acp, _ = self._profile_selects_acp()
        if selected_acp and acp is None:
            return _acp_unavailable_result(self._acp_service())

        token = await begin()
        reservation: object | None = None
        generation: int | None = None
        accepted = False
        try:
            # ACP decides between a confirmed steer and its own stop/next-turn
            # fallback. Native input reserves capacity before stopping A, so a
            # full provider queue cannot interrupt work and then reject B.
            if acp is None:
                processor_cancelled = getattr(processor, "cancel_processing", False)
                if (
                    processor_cancelled
                    and not getattr(processor, "is_processing", False)
                    and getattr(processor, "cancel_origin", None) != "human"
                ):
                    clear_stale = getattr(
                        processor, "clear_stale_cancellation", None
                    )
                    if callable(clear_stale) and clear_stale(
                        getattr(processor, "cancel_generation", None)
                    ):
                        processor_cancelled = False
                if processor_cancelled:
                    if getattr(processor, "cancel_origin", None) != "human":
                        return {
                            "status": "rejected",
                            "reason": "force_stop_unconfirmed",
                        }
                    generation = getattr(processor, "cancel_generation", None)
                reservation = reserve()
                if reservation is None:
                    return {"status": "rejected", "reason": "native_queue_full"}
                if self.is_processing:
                    generation = self.cancel_current_request(
                        origin="human", preserve_queued=True
                    )
                    if generation is None or not await self._await_forced_native_stop(
                        generation
                    ):
                        return {
                            "status": "rejected",
                            "reason": "force_stop_unconfirmed",
                        }
                    if (
                        getattr(processor, "cancel_generation", None) != generation
                        or getattr(processor, "is_processing", True)
                        or (
                            getattr(processor, "cancel_processing", False)
                            and getattr(processor, "cancel_origin", None) != "human"
                        )
                    ):
                        return {
                            "status": "rejected",
                            "reason": "force_stop_unconfirmed",
                        }
                    if not refresh(
                        reservation, expected_generation=generation
                    ):
                        return {
                            "status": "rejected",
                            "reason": "native_queue_full",
                        }

            result = await self.submit_human_input(
                message,
                source=source,
                pre_displayed=pre_displayed,
                request_id=request_id,
                thread_id=thread_id,
                origin_context=origin_context,
                queue_handoff=queue_handoff,
                force_next_turn=True,
                _force_gate_held=True,
                _force_reservation=reservation,
                _force_gate_token=token,
            )
            accepted = isinstance(result, dict) and result.get("status") in {
                "queued",
                "injected",
                "submitted",
            }
            if accepted and acp is None:
                reservation = None  # process_user_input consumed the token
                self.create_background_task(
                    lambda: self._process_queue(), name="force_send_process_queue"
                )
            return result
        finally:
            if reservation is not None:
                release(reservation)
            end(token)
            if generation is not None and not accepted:
                self.create_background_task(
                    lambda: self._resume_queue_after_forced_stop(generation),
                    name=f"resume_queue_after_force_{generation}",
                )

    async def submit_forced_human_batch(
        self,
        *,
        count: int,
        expected_active_request_ids: tuple[str, ...],
        submit_one: Callable[[int, object, object], Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        """Stop the captured native owner, then admit one ordered batch once.

        The caller owns user-message preparation and the normal input pipeline.
        This boundary reserves every queue slot before stopping the active
        turn, holds ordinary admissions until all batch members are handled,
        and starts one drain after the ordered prefix is committed.
        """
        processor = getattr(self, "_queue_processor", None)
        begin = getattr(processor, "begin_forced_send", None)
        end = getattr(processor, "end_forced_send", None)
        reserve = getattr(processor, "reserve_admission_slot", None)
        refresh = getattr(processor, "refresh_admission_slot", None)
        release = getattr(processor, "release_admission_slot", None)
        if (
            type(count) is not int
            or count < 1
            or not isinstance(expected_active_request_ids, tuple)
            or any(not isinstance(item, str) or not item for item in expected_active_request_ids)
            or len(set(expected_active_request_ids)) != len(expected_active_request_ids)
            or not callable(begin)
            or not callable(end)
            or not callable(reserve)
            or not callable(refresh)
            or not callable(release)
            or not callable(submit_one)
        ):
            return {
                "accepted": False,
                "reason": "invalid_force_batch",
                "results": [],
            }

        max_size = getattr(processor, "max_queue_size", 0)
        if isinstance(max_size, bool) or not isinstance(max_size, int) or count > max_size:
            return {
                "accepted": False,
                "reason": "native_queue_full",
                "results": [{"accepted": False, "reason": "native_queue_full"} for _ in range(count)],
            }

        token = await begin()
        reservations: list[object] = []
        results: list[dict[str, Any]] = []
        accepted_count = 0
        failure: str | None = None
        generation = getattr(processor, "cancel_generation", 0)
        if isinstance(generation, bool) or not isinstance(generation, int):
            end(token)
            return {
                "accepted": False,
                "reason": "force_stop_unconfirmed",
                "results": [],
            }
        should_process = False
        should_resume = False
        try:
            for _ in range(count):
                reservation = reserve()
                if reservation is None:
                    failure = "native_queue_full"
                    break
                reservations.append(reservation)

            if failure is None and self.is_processing:
                active_ids = getattr(processor, "active_request_ids", ())
                active_set = (
                    set(active_ids)
                    if isinstance(active_ids, (tuple, list, set, frozenset))
                    and all(isinstance(item, str) for item in active_ids)
                    else set()
                )
                if (
                    not expected_active_request_ids
                    or not set(expected_active_request_ids).issubset(active_set)
                ):
                    failure = "turn_changed"
                else:
                    generation = self.cancel_current_request(
                        origin="human", preserve_queued=True
                    )
                    if generation is None or not await self._await_forced_native_stop(generation):
                        failure = "force_stop_unconfirmed"
                    elif (
                        getattr(processor, "cancel_generation", None) != generation
                        or getattr(processor, "cancel_origin", None) != "human"
                        or not getattr(processor, "cancel_processing", False)
                    ):
                        failure = "force_stop_unconfirmed"
                    elif any(
                        not refresh(
                            reservation, expected_generation=generation
                        )
                        for reservation in reservations
                    ):
                        failure = "native_queue_full"

            if failure is None:
                for index, reservation in enumerate(reservations):
                    try:
                        result = await submit_one(index, reservation, token)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        logger.error(
                            "Forced message admission failed (%s)",
                            type(exc).__name__,
                        )
                        result = {
                            "accepted": False,
                            "reason": "input_not_accepted",
                            "possibly_accepted": True,
                        }
                    if not isinstance(result, dict):
                        result = {"accepted": False, "reason": "input_not_accepted"}
                    results.append(result)
                    if result.get("accepted") is not True:
                        failure = str(result.get("reason") or "input_not_accepted")
                        break
                    accepted_count += 1

            if failure is not None:
                results.extend(
                    {"accepted": False, "reason": failure}
                    for _ in range(count - len(results))
                )
        finally:
            for reservation in reservations:
                release(reservation)
            end(token)
            if accepted_count:
                if getattr(processor, "cancel_generation", None) == generation:
                    if getattr(processor, "cancel_processing", False):
                        clear = getattr(processor, "clear_force_cancellation", None)
                        should_process = bool(
                            callable(clear) and clear(generation)
                        )
                    else:
                        should_process = True
            elif generation is not None:
                current_generation = getattr(processor, "cancel_generation", None)
                if current_generation == generation:
                    if getattr(processor, "cancel_processing", False):
                        should_resume = True
                    elif not self.is_processing:
                        should_process = True
            if should_process:
                self.create_background_task(
                    lambda: self._process_queue(), name="force_send_process_queue"
                )
            elif should_resume and generation is not None:
                self.create_background_task(
                    lambda: self._resume_queue_after_forced_stop(generation),
                    name=f"resume_queue_after_force_{generation}",
                )

        return {
            "accepted": accepted_count > 0,
            "complete": accepted_count == count,
            "accepted_count": accepted_count,
            "reason": failure,
            "results": results,
        }

    async def _await_forced_native_stop(self, generation: int) -> bool:
        """Require the old queue drain and its cancellation cleanup to settle."""
        processor = getattr(self, "_queue_processor", None)
        wait_idle = getattr(processor, "wait_until_idle", None)
        if not callable(wait_idle):
            return False
        deadline = asyncio.get_running_loop().time() + FORCE_SEND_STOP_TIMEOUT_SECONDS
        try:
            async with asyncio.timeout(FORCE_SEND_STOP_TIMEOUT_SECONDS):
                await wait_idle()
        except TimeoutError:
            return False

        if getattr(processor, "cancel_generation", None) != generation:
            return False
        cleanup_tasks = getattr(self, "_cancellation_cleanup_tasks", {})
        if isinstance(cleanup_tasks, dict) and generation in cleanup_tasks:
            task = cleanup_tasks[generation]
            if not isinstance(task, asyncio.Task):
                return False
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return False
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=remaining)
            except TimeoutError:
                return False
            except Exception:
                return False
        return (
            not self.is_processing
            and getattr(processor, "cancel_generation", None) == generation
        )

    async def _resume_queue_after_forced_stop(self, generation: int) -> None:
        """A failed force admission still releases preserved older queue work."""
        processor = getattr(self, "_queue_processor", None)
        wait_idle = getattr(processor, "wait_until_idle", None)
        clear = getattr(processor, "clear_force_cancellation", None)
        if not callable(wait_idle) or not callable(clear):
            return
        try:
            async with asyncio.timeout(FORCE_SEND_STOP_TIMEOUT_SECONDS):
                await wait_idle()
                await processor.wait_for_forced_send()
        except (TimeoutError, asyncio.CancelledError):
            return
        if clear(generation) and not processor.processing_queue.empty():
            self.create_background_task(
                lambda: self._process_queue(),
                name=f"process_queue_after_force_{generation}",
            )

    # --- MessageHandler delegation methods ---

    async def _handle_context_injection(
        self, data: Dict[str, Any], event
    ) -> Dict[str, Any]:
        """Handle context injection before user input processing (delegated)."""
        return cast(
            Dict[str, Any],
            await self._message_handler.handle_context_injection(data, event),
        )

    async def _handle_user_input(self, data: Dict[str, Any], event) -> Dict[str, Any]:
        """Admit ACP input through its owner; otherwise delegate native handling."""
        acp = self._active_acp()
        selected_acp, _ = self._profile_selects_acp()
        if selected_acp and acp is None:
            return _acp_unavailable_result(self._acp_service())
        if acp is not None:
            source = getattr(event, "source", UserInputSource.STATE_RPC.value)
            text = data["message"] if isinstance(data["message"], str) else ""  # nobody speaks an image
            answered = self._hear(
                text,
                data.get("origin_context"),
                by_user=source in HUMAN_USER_INPUT_SOURCES,
            )
            if answered is not None:
                return answered
            return await self._admit_acp(acp, data, source)
        return cast(
            Dict[str, Any], await self._message_handler.handle_user_input(data, event)
        )

    def _acp_service(self):
        try:
            return self.event_bus.get_service("acp_orchestrator")
        except Exception:
            return None

    def _active_acp(self):
        acp = self._acp_service()
        return acp if getattr(acp, "active", False) is True else None

    def _profile_selects_acp(self) -> tuple[bool, bool]:
        """(the active profile is ACP, the profile could not be read)."""
        profile_manager = getattr(self, "profile_manager", None)
        if profile_manager is None:
            return False, True
        try:
            profile = profile_manager.get_active_profile()
            if profile is None:
                return False, True
            return str(profile.get_provider() or "").strip().lower() == "acp", False
        except Exception:
            return False, True

    def _manual_relay_origin_authorized(self, origin: Mapping[str, Any]) -> bool:
        """Fail closed when a manual relay grant expires before ACP delivery."""
        if not origin.get("relay_turn_id"):
            return True
        event_bus = getattr(self, "event_bus", None)
        get_service = getattr(event_bus, "get_service", None)
        if not callable(get_service):
            return False
        try:
            hub_plugin = get_service("hub_plugin")
            validate = getattr(hub_plugin, "_manual_relay_origin_authorized", None)
            return callable(validate) and validate(origin) is True
        except Exception:
            logger.warning(
                "manual relay ACP admission authority check failed", exc_info=True
            )
            return False

    async def _admit_acp(self, acp, data: Dict[str, Any], source: str) -> Dict[str, Any]:
        """The one ACP admission: steer a running turn or queue a new one."""
        request_id = data.get("request_id") or uuid.uuid4().hex
        queue_handoff = data.get("queue_handoff")
        queue_handoff_batch = data.get("queue_handoff_batch")
        prompt_context = data.get("prompt_context")
        if not isinstance(prompt_context, str) or not prompt_context or len(prompt_context) > 256:
            prompt_context = None
        if queue_handoff is not None:
            from .queue_handoff import QueueHandoffContext

            if (
                not isinstance(queue_handoff, QueueHandoffContext)
                or queue_handoff.request_id != request_id
            ):
                return {"status": "rejected", "reason": "invalid_queue_capability"}
        if queue_handoff_batch is not None and queue_handoff is None:
            return {"status": "rejected", "reason": "invalid_queue_batch"}
        if queue_handoff is not None and queue_handoff.force_send and queue_handoff_batch is None:
            return {"status": "rejected", "reason": "invalid_queue_batch"}
        origin = dict(data.get("origin_context") or {})
        if isinstance(data.get("hub_note"), dict):
            origin["hub_note"] = dict(data["hub_note"])
            hub_message_id = data.get("hub_message_id") or request_id
            if isinstance(hub_message_id, str) and hub_message_id:
                origin["hub_message_id"] = hub_message_id
        origin.setdefault("operator", source != "agent")
        if not self._manual_relay_origin_authorized(origin):
            return {
                "status": "rejected",
                "reason": "remote conversation authority is no longer valid",
            }
        content = data["message"]
        images: tuple[dict[str, str], ...] = ()
        if not isinstance(content, str):
            if contains_image_content(content) and not getattr(acp, "supports_image_input", False):
                return {"status": "rejected", "reason": "This harness can't take images."}
            image_store = getattr(self, "_image_store", None)
            if image_store is None:
                image_store = EphemeralImageStore()
                self._image_store = image_store
            existing_media_ids = {
                source.get("media_id")
                for part in content if isinstance(part, Mapping)
                for source in [part.get("source")]
                if isinstance(source, Mapping)
                and source.get("kind") == "managed_upload"
                and isinstance(source.get("media_id"), str)
            } if isinstance(content, list) else set()
            try:
                content = normalize_message_content(content, image_store)
            except MessageContentError as exc:
                return {"status": "rejected", "reason": str(exc)}
            try:
                parts = serialize_gemini_parts(content, self.resolve_media)
                images = tuple(
                    {"mime_type": part["inline_data"]["mime_type"],
                     "data": part["inline_data"]["data"]}
                    for part in parts if "inline_data" in part
                )
                image_count = (
                    sum(part.get("type") == "image" for part in content)
                    if isinstance(content, list) else 0
                )
                if len(images) != image_count:
                    raise MessageContentError("ACP image data is unavailable")
            except MessageContentError:
                # Drop only images created by this normalization; existing
                # managed references may still be used by an earlier turn.
                if isinstance(content, list):
                    for part in content:
                        source = part.get("source")
                        if isinstance(source, Mapping) and source.get("kind") == "managed_upload":
                            media_id = source.get("media_id")
                            if isinstance(media_id, str) and media_id not in existing_media_ids:
                                image_store.remove(media_id)
                return {"status": "rejected", "reason": "Image unavailable or unsupported; upload it and retry."}
        message = content_to_text(content)
        if not message.strip() and not images:
            return {"status": "rejected", "reason": "empty message"}
        voice = data.get("voice")
        voice_note, notes = self._acp_voice_notes(acp)
        prompt_context = "\n\n---\n\n".join(filter(None, (notes, prompt_context))) or None
        # A room's greeting is an instruction, not something the user said.
        hidden = origin.get("voice_hidden") is True and validate_voice_admission_context(origin)
        if voice:
            # A mic turn carries the voice rules, as on the native path, and
            # its reply is spoken when the turn ends (acp.voice_turns).
            from kollabor_voice.voice_context import voice_preamble

            epoch = voice.get("epoch")
            message = voice_preamble(voice, epoch in acp.voice_rules_epochs) + message
            acp.voice_rules_epochs.add(epoch)
        elif queue_handoff is None and not hidden:
            try:
                steered = await acp.steer(
                    message, origin=origin, thread_id=data.get("thread_id"),
                    request_id=data.get("request_id") or None,
                    record_request_id=request_id,
                    **({"images": images} if images else {}),
                    **({"prompt_context": notes} if notes else {}),
                )
            except ACPSteeringUnconfirmed:
                # The harness may have accepted it; queueing it would send it twice.
                return {"status": "rejected", "reason": "steering_unconfirmed"}
            except RuntimeError as exc:
                if images and (
                    getattr(exc, "error_class", None) == "images_unsupported"
                    or "can't take images" in str(exc)
                ):
                    return {"status": "rejected", "reason": "This harness can't take images."}
                raise
            if steered:
                self._acp_voice_note = voice_note
                result = {"status": "injected", "request_id": request_id}
                if isinstance(steered, dict):
                    for key in ("joined_request_id", "joined_turn_id"):
                        if key in steered:
                            result[key] = steered[key]
                return result
        # `steer` above can await while a relay is revoked; re-check at the
        # actual queue-admission boundary before sending anything to ACP.
        if not self._manual_relay_origin_authorized(origin):
            return {
                "status": "rejected",
                "reason": "remote conversation authority is no longer valid",
            }

        if queue_handoff is not None:
            handed = await self._admit_acp_queue_handoff(
                acp,
                queue_handoff,
                message,
                images,
                source=source,
                request_id=request_id,
                thread_id=data.get("thread_id"),
                origin=origin,
                operator_inputs=tuple(data.get("operator_inputs") or ()),
                queue_handoff_batch=queue_handoff_batch,
                prompt_context=prompt_context,
            )
            if handed.get("status") != "rejected":
                self._acp_voice_note = voice_note
            return handed

        try:
            admission = acp.admit(
                message, request_id=request_id, source=source,
                thread_id=data.get("thread_id"),
                origin=origin,
                **({"record": False} if hidden else {}),
                **({"prompt_context": prompt_context} if prompt_context else {}),
                **(
                    {"operator_inputs": data["operator_inputs"]}
                    if data.get("operator_inputs")
                    else {}
                ),
                **({"images": images} if images else {}),
                **({"queue_handoff": queue_handoff} if queue_handoff is not None else {}),
            )
        except (RuntimeError, ValueError) as exc:
            error_class = getattr(exc, "error_class", None)
            if error_class == "queue_full" or "full" in str(exc).lower():
                return {"status": "rejected", "reason": "acp_queue_full"}
            if images and (
                error_class == "images_unsupported" or "can't take images" in str(exc)
            ):
                return {"status": "rejected", "reason": "This harness can't take images."}
            return _acp_unavailable_result(acp)
        except Exception as exc:
            if "full" in str(exc).lower():
                return {"status": "rejected", "reason": "acp_queue_full"}
            return {"status": "rejected", "reason": "acp_admission_failed"}
        self._acp_voice_note = voice_note
        if voice:
            # A /voice mic turn's reply is spoken by this process's voice plugin.
            # Key includes the turn id: this admission's metadata must not
            # be overwritten by a later admission that reuses the same
            # caller request ID (#597), and the orchestrator pops by the
            # same (request_id, turn_id) key when the turn finishes.
            acp.voice_turns[(admission.request_id, admission.turn_id)] = voice
        return {
            "status": "queued",
            "request_id": admission.request_id,
            "turn_id": admission.turn_id,
        }

    def _acp_voice_notes(self, acp: Any) -> tuple[tuple[Any, str], str]:
        """What an agent CLI's next words tell it about voice mode (#3506): (state, text).

        The state goes along when it changed or the CLI's session is a new one. The caller
        keeps it as `_acp_voice_note` once the CLI has taken the words.
        """
        note = self.voice_mode.state_note()
        if not note:  # voice never was on
            return self._acp_voice_note, ""
        state = (getattr(acp.runner, "session_id", None), note)
        told = [] if state == self._acp_voice_note else [note]
        return state, "\n\n---\n\n".join([*told, *self.voice_mode.once_notes(working_for=0.0)])

    async def _admit_acp_queue_handoff(
        self,
        acp: Any,
        queue_handoff: Any,
        message: str,
        images: tuple[dict[str, Any], ...],
        *,
        source: str,
        request_id: str,
        thread_id: str | None,
        origin: dict[str, Any],
        operator_inputs: tuple[dict[str, str], ...],
        queue_handoff_batch: object | None = None,
        prompt_context: str | None = None,
    ) -> Dict[str, Any]:
        """Admit ACP synchronously inside the durable history transaction."""
        from .queue_handoff import QueueHandoffContext

        if not isinstance(queue_handoff, QueueHandoffContext):
            return {"status": "rejected", "reason": "invalid_queue_capability"}
        logger_service = getattr(self, "conversation_logger", None)
        if logger_service is None:
            return {"status": "rejected", "reason": "queue_history_unavailable"}
        admitted: list[Any] = []
        runner = getattr(acp, "_runner", None)
        steering_owner: Any = None

        def validate_identity() -> bool:
            try:
                identity = (
                    self._current_conversation_uid(),
                    self.get_conversation_revision(),
                )
            except Exception:
                identity = (None, None)
            if identity != (
                queue_handoff.conversation_uid,
                queue_handoff.conversation_revision,
            ):
                queue_handoff.admission_failure_reason = "stale_conversation"
                return False
            if not self._manual_relay_origin_authorized(origin):
                queue_handoff.admission_failure_reason = "remote_authority_revoked"
                return False
            return True

        def prepare_admission(
            _row_uuid: str, row_metadata: dict[str, Any]
        ) -> bool:
            nonlocal steering_owner
            if not validate_identity():
                return False
            prepare_steering = getattr(
                runner, "prepare_queue_handoff_steering", None
            )
            if (
                queue_handoff_batch is not None
                and source == UserInputSource.STATE_RPC.value
                and not message.lstrip().startswith("/")
                and callable(prepare_steering)
            ):
                steering_owner = prepare_steering(
                    queue_handoff_batch, request_id
                )
                if steering_owner is not None:
                    queue_handoff.provider_admission_started = True
                    queue_handoff.provider_custody_id = (
                        f"acp-steering:{steering_owner.generation}:"
                        f"{steering_owner.turn_id}:{request_id}"
                    )
                    return True
            queue_handoff.provider_admission_started = True
            try:
                admission = acp.admit(
                    message,
                    request_id=request_id,
                    source=source,
                    thread_id=thread_id,
                    origin=origin,
                    record=False,
                    defer_completion=True,
                    defer_turn_history=True,
                    operator_inputs=operator_inputs,
                    **({"prompt_context": prompt_context} if prompt_context else {}),
                    **({"images": images} if images else {}),
                    queue_handoff=queue_handoff,
                    **(
                        {"queue_handoff_batch": queue_handoff_batch}
                        if queue_handoff_batch is not None
                        else {}
                    ),
                )
            except (ACPError, ValueError) as exc:
                queue_handoff.provider_admission_started = False
                error_class = getattr(exc, "error_class", None)
                queue_handoff.admission_failure_reason = (
                    "acp_queue_full"
                    if error_class == "queue_full" or "full" in str(exc).lower()
                    else "acp_admission_rejected"
                )
                return False
            admitted.append(admission)
            if admission.future.done() or admission.future.cancelled():
                queue_handoff.admission_failure_reason = "acp_admission_not_owned"
                if rollback_admission(_row_uuid):
                    queue_handoff.provider_admission_started = False
                else:
                    queue_handoff.recording_status = "uncertain"
                return False
            row_metadata["turn_id"] = admission.turn_id
            row_metadata["acp_turn_key"] = admission.history_key
            queue_handoff.provider_custody_id = (
                f"acp:{admission.generation}:{admission.turn_id}"
            )
            return True

        def rollback_admission(_row_uuid: str) -> bool:
            nonlocal steering_owner
            if steering_owner is not None:
                settle = getattr(
                    runner, "settle_queue_handoff_steering", None
                )
                if (
                    not callable(settle)
                    or settle(
                        queue_handoff_batch, request_id, accepted=False
                    ) is not True
                ):
                    return False
                steering_owner = None
                queue_handoff.provider_admission_started = False
                queue_handoff.provider_custody_id = None
                return True
            if not admitted:
                return False
            rollback = getattr(acp, "rollback_queue_handoff_admission", None)
            if not callable(rollback):
                return False
            if queue_handoff_batch is not None:
                rolled_back = rollback(
                    admitted[0], queue_handoff_batch=queue_handoff_batch
                )
            else:
                rolled_back = rollback(admitted[0])
            if rolled_back is not True:
                return False
            queue_handoff.provider_admission_started = False
            queue_handoff.provider_custody_id = None
            return True

        metadata: dict[str, Any] = {
            "provider": "acp",
            "request_id": request_id,
            "source": source,
            "thread_id": thread_id,
            "chat_stream_input_count": 1,
        }
        if operator_inputs:
            metadata["operator_inputs"] = list(operator_inputs)
        try:
            await queue_handoff.record_user_history(
                logger_service,
                message,
                prepare_admission=prepare_admission,
                rollback_admission=rollback_admission,
                validate_admission=validate_identity,
                parent_uuid=self.current_parent_uuid,
                message_metadata=metadata,
            )
        except Exception as exc:
            from kollabor_ai.conversation_logger import ConversationAppendRejected

            if isinstance(exc, ConversationAppendRejected):
                return {
                    "status": "rejected",
                    "reason": queue_handoff.admission_failure_reason
                    or "acp_admission_rejected",
                }
            if (
                queue_handoff.provider_admission_started
                or queue_handoff.provider_custody_id
                or queue_handoff.history_row_preexisting
                or queue_handoff.recording_status == "uncertain"
            ):
                raise
            logger.error(
                "ACP queue history failed before provider custody (%s)",
                type(exc).__name__,
            )
            return {"status": "rejected", "reason": "history_persistence_failed"}

        if steering_owner is not None:
            try:
                steered = await acp.steer(
                    message,
                    origin=origin,
                    thread_id=thread_id,
                    request_id=request_id,
                    record_request_id=request_id,
                    images=images,
                    record=False,
                    **({"prompt_context": prompt_context} if prompt_context else {}),
                )
            except Exception as exc:
                queue_handoff.recording_status = "uncertain"
                mark_in_doubt = getattr(
                    runner, "mark_queue_handoff_in_doubt", None
                )
                if callable(mark_in_doubt):
                    mark_in_doubt(queue_handoff_batch)
                raise RuntimeError(
                    "ACP steering outcome is uncertain"
                ) from exc

            settle_steering = getattr(
                runner, "settle_queue_handoff_steering", None
            )
            if not callable(settle_steering):
                queue_handoff.recording_status = "uncertain"
                raise RuntimeError("ACP steering custody could not be settled")
            if steered:
                if settle_steering(
                    queue_handoff_batch, request_id, accepted=True
                ) is not True:
                    queue_handoff.recording_status = "uncertain"
                    mark_in_doubt = getattr(
                        runner, "mark_queue_handoff_in_doubt", None
                    )
                    if callable(mark_in_doubt):
                        mark_in_doubt(queue_handoff_batch)
                    raise RuntimeError(
                        "ACP steering custody changed after acknowledgement"
                    )
                record_steered = getattr(
                    acp, "record_queue_handoff_steering", None
                )
                if callable(record_steered):
                    try:
                        record_steered(
                            request_id,
                            message,
                            source,
                            thread_id,
                            queue_handoff=queue_handoff,
                            operator_inputs=operator_inputs,
                            joined_request_id=(
                                steered.get("joined_request_id")
                                if isinstance(steered, dict)
                                else None
                            ),
                            joined_turn_id=(
                                steered.get("joined_turn_id")
                                if isinstance(steered, dict)
                                else None
                            ),
                        )
                    except Exception as exc:
                        logger.error(
                            "ACP steering history mirror failed (%s)",
                            type(exc).__name__,
                        )
                result: Dict[str, Any] = {
                    "status": "injected",
                    "request_id": request_id,
                }
                if isinstance(steered, dict):
                    for key in ("joined_request_id", "joined_turn_id"):
                        if key in steered:
                            result[key] = steered[key]
                return result

            if settle_steering(
                queue_handoff_batch, request_id, accepted=False
            ) is not True:
                queue_handoff.recording_status = "uncertain"
                mark_in_doubt = getattr(
                    runner, "mark_queue_handoff_in_doubt", None
                )
                if callable(mark_in_doubt):
                    mark_in_doubt(queue_handoff_batch)
                raise RuntimeError("ACP refusal did not release its queue slot")
            stop_active = getattr(runner, "stop_queue_handoff_active", None)
            try:
                stopped = callable(stop_active) and await stop_active(
                    queue_handoff_batch
                ) is True
            except Exception:
                stopped = False
            if not stopped:
                queue_handoff.recording_status = "uncertain"
                mark_in_doubt = getattr(
                    runner, "mark_queue_handoff_in_doubt", None
                )
                if callable(mark_in_doubt):
                    mark_in_doubt(queue_handoff_batch)
                raise RuntimeError(
                    "ACP refusal fallback could not stop the active turn"
                )
            queue_handoff.provider_admission_started = False
            queue_handoff.provider_custody_id = None
            steering_owner = None
            try:
                admission = acp.admit(
                    message,
                    request_id=request_id,
                    source=source,
                    thread_id=thread_id,
                    origin=origin,
                    record=False,
                    defer_completion=True,
                    defer_turn_history=True,
                    operator_inputs=operator_inputs,
                    **({"prompt_context": prompt_context} if prompt_context else {}),
                    **({"images": images} if images else {}),
                    queue_handoff=queue_handoff,
                    **(
                        {"queue_handoff_batch": queue_handoff_batch}
                        if queue_handoff_batch is not None
                        else {}
                    ),
                )
            except Exception as exc:
                queue_handoff.recording_status = "uncertain"
                mark_in_doubt = getattr(
                    runner, "mark_queue_handoff_in_doubt", None
                )
                if callable(mark_in_doubt):
                    mark_in_doubt(queue_handoff_batch)
                raise RuntimeError(
                    "ACP refusal fallback admission is uncertain"
                ) from exc
            admitted.append(admission)
            if admission.future.done() or admission.future.cancelled():
                queue_handoff.recording_status = "uncertain"
                mark_in_doubt = getattr(
                    runner, "mark_queue_handoff_in_doubt", None
                )
                if callable(mark_in_doubt):
                    mark_in_doubt(queue_handoff_batch)
                raise RuntimeError("ACP refusal fallback was not retained")
            queue_handoff.provider_admission_started = True
            queue_handoff.provider_custody_id = (
                f"acp:{admission.generation}:{admission.turn_id}"
            )

        if not admitted:
            queue_handoff.recording_status = "uncertain"
            raise RuntimeError("ACP custody was not retained after history commit")
        if queue_handoff_batch is not None:
            owns = getattr(acp, "owns_queue_handoff_admission", None)
            if (
                getattr(acp, "_runner", None)
                is not getattr(queue_handoff_batch, "owner", None)
                or not callable(owns)
                or owns(queue_handoff_batch, admitted[0]) is not True
            ):
                queue_handoff.recording_status = "uncertain"
                mark_in_doubt = getattr(
                    getattr(queue_handoff_batch, "owner", None),
                    "mark_queue_handoff_in_doubt",
                    None,
                )
                if callable(mark_in_doubt):
                    mark_in_doubt(queue_handoff_batch)
                raise RuntimeError("ACP queue owner changed after history commit")
        activate = getattr(acp, "activate_queue_handoff_admission", None)
        if not callable(activate) or activate(
            admitted[0],
            text=message,
            source=source,
            thread_id=thread_id,
            queue_handoff=queue_handoff,
            operator_inputs=operator_inputs,
        ) is not True:
            # History and custody are durable. Start the completion observer so
            # the accepted request still receives its terminal, then fail closed
            # at the worker boundary until the history mirror can be reconciled.
            start = getattr(acp, "_start_completion", None)
            if callable(start):
                start(admitted[0])
            queue_handoff.recording_status = "uncertain"
            raise RuntimeError("ACP queue admission history activation is uncertain")
        return {
            "status": "queued",
            "request_id": request_id,
            "turn_id": admitted[0].turn_id,
        }

    async def _handle_cancel_request(
        self, data: Dict[str, Any], event
    ) -> Dict[str, Any]:
        """Handle cancel request hook callback (delegated)."""
        return cast(
            Dict[str, Any],
            await self._message_handler.handle_cancel_request(data, event),
        )

    async def _handle_add_message(self, data: Dict[str, Any], event) -> Dict[str, Any]:
        """Handle ADD_MESSAGE event - inject messages into conversation (delegated)."""
        return cast(
            Dict[str, Any], await self._message_handler.handle_add_message(data, event)
        )

    async def _handle_llm_continue(self, data: Dict[str, Any], event) -> Dict[str, Any]:
        """Handle TRIGGER_LLM_CONTINUE event - trigger LLM to process injected messages (delegated)."""
        return cast(
            Dict[str, Any], await self._message_handler.handle_llm_continue(data, event)
        )

    async def register_hooks(self) -> None:
        """Register LLM service hooks with the event bus."""
        for hook in self.hooks:
            await self.event_bus.register_hook(hook)
        logger.info(f"Registered {len(self.hooks)} hooks for LLM core service")

    async def register_cancel_hook(self) -> None:
        """Register only the cancel hook (for attach-mode clients).

        In attach mode the client skips full hook registration to avoid
        competing with the remote daemon for USER_INPUT / TRIGGER_LLM_CONTINUE.
        The cancel hook is still needed so ESC can forward the request to the
        daemon via RPC.
        """
        cancel_hook = next((h for h in self.hooks if h.name == "cancel_request"), None)
        if cancel_hook:
            await self.event_bus.register_hook(cancel_hook)
            logger.info("Registered cancel hook for attach-mode client")

    def _selected_active_acp_orchestrator(self):
        """Return the live ACP transport only for an explicitly selected ACP profile."""
        return self._active_acp() if self._profile_selects_acp()[0] else None

    def cancel_current_request(
        self,
        *,
        origin: CancellationOrigin = "human",
        task_id: str | None = None,
        preserve_queued: bool = False,
    ) -> int | None:
        """Cancel the current turn and return its cancellation generation.

        Human callers keep the default origin. Relay cancellation is scoped to
        one remote turn and can be cleared after that turn is idle, but only if
        no later human or external cancellation superseded its generation.
        """
        if origin not in {"human", "remote_task", "external"}:
            raise ValueError("invalid cancellation origin")
        if not isinstance(preserve_queued, bool):
            raise ValueError("preserve_queued must be a bool")

        queue_processor = self._queue_processor
        acp = self._selected_active_acp_orchestrator()
        if acp is not None:
            generation = queue_processor.request_cancellation(
                origin=origin, preserve_queued=preserve_queued
            )
            active = getattr(getattr(acp, "runner", None), "_active_context", None)
            request_id = getattr(active, "request_id", None)
            self._cancel_open_prompts(
                park=False,
                request_id=request_id if isinstance(request_id, str) and request_id else None,
            )
            async def cancel_acp() -> None:
                try:
                    await asyncio.wait_for(acp.cancel(), timeout=35.0)
                except Exception:
                    logger.exception("ACP cancellation failed")
            task = self.create_background_task(
                cancel_acp(), name=f"acp_cancel_{generation}"
            )
            self._cancellation_cleanup_tasks[generation] = task
            return generation
        if not self.is_processing:
            # A human ESC can arrive after the provider stopped but while the
            # bridge is still holding its cancellation latch. Keep that pause
            # and supersede the bridge token. An idle ESC with no pending
            # cancellation preserves the existing no-op behavior.
            if origin == "human" and queue_processor.cancel_processing:
                previous_generation = queue_processor.cancel_generation
                if queue_processor.cancel_origin == "remote_task":
                    self._mark_current_operation_superseded(previous_generation)
                generation = queue_processor.request_cancellation(origin="human")
                self._schedule_queue_handoff_resume(generation)
                return generation
            return None

        if queue_processor.cancel_processing:
            if queue_processor.cancel_origin != origin:
                # Never let a relay stop replace an existing human/external
                # cancellation. Human input, however, intentionally supersedes
                # a relay cancellation below.
                if origin != "human":
                    return None
                if queue_processor.cancel_origin == "remote_task":
                    self._mark_current_operation_superseded(
                        queue_processor.cancel_generation
                    )
            elif origin == "remote_task":
                # Repeated bridge stop requests for the same turn are
                # idempotent and retain the token that owns the latch.
                return queue_processor.cancel_generation

        generation = queue_processor.request_cancellation(
            origin=origin, preserve_queued=preserve_queued
        )
        if origin == "human" and not preserve_queued:
            self._schedule_queue_handoff_resume(generation)
        self._cancel_open_prompts(park=True)
        cancellation_task_id = self._safe_operation_task_id(task_id)
        if cancellation_task_id is None:
            cancellation_task_id = self._operation_context_task_id()
        if cancellation_task_id is not None:
            self._record_operation_cancellation(cancellation_task_id, generation)
            self._set_operation_cleanup_state(
                cancellation_task_id, generation, "pending"
            )
        if self.is_processing:
            # Cancel API request through API service (KISS refactoring)
            self.api_service.cancel_current_request()
            # Cancel any running shell subprocess so ESC interrupts
            # long-running terminal commands, not just API streaming.
            try:
                coord = self  # alias for clarity in the closure
                if coord.tool_executor is not None:
                    cleanup_task = coord.create_background_task(
                        lambda: coord.tool_executor.cancel_running_tool(),
                        name=f"esc_cancel_tool_{generation}",
                    )
                    self._prune_cancellation_cleanup_tasks()
                    self._cancellation_cleanup_tasks[generation] = cleanup_task
                    cleanup_task.add_done_callback(
                        lambda _task: self._prune_cancellation_cleanup_tasks()
                    )
            except Exception as e:
                # A rejected cleanup task must fail closed. Do not let a relay
                # turn release its token while a subprocess or MCP call may
                # still be running.
                if origin == "remote_task":
                    self._prune_cancellation_cleanup_tasks()
                    self._cancellation_cleanup_tasks[generation] = None
                    if cancellation_task_id is not None:
                        self._set_operation_cleanup_state(
                            cancellation_task_id, generation, "failed"
                        )
                logger.debug(f"Could not cancel running tool: {e}")
            logger.info("Processing cancellation requested")
        return generation

    def _schedule_queue_handoff_resume(self, generation: int) -> None:
        """Wake protected daemon handoffs after a human Stop settles."""
        processor = getattr(self, "_queue_processor", None)
        has_handoffs = getattr(processor, "has_queued_queue_handoffs", None)
        if not callable(has_handoffs) or not has_handoffs():
            return
        self.create_background_task(
            lambda: self._resume_queue_handoffs_after_stop(generation),
            name=f"resume_queue_handoffs_after_stop_{generation}",
        )

    async def _resume_queue_handoffs_after_stop(self, generation: int) -> None:
        """Restart only protected, not-yet-started handoffs from this Stop."""
        processor = getattr(self, "_queue_processor", None)
        wait_idle = getattr(processor, "wait_until_idle", None)
        wait_force_gate = getattr(processor, "wait_for_forced_send", None)
        has_handoffs = getattr(processor, "has_queued_queue_handoffs", None)
        clear = getattr(processor, "clear_force_cancellation", None)
        if (
            not callable(wait_idle)
            or not callable(wait_force_gate)
            or not callable(has_handoffs)
        ):
            return
        try:
            async with asyncio.timeout(FORCE_SEND_STOP_TIMEOUT_SECONDS):
                await wait_idle()
                await wait_force_gate()
        except TimeoutError:
            logger.warning("Stopped queue handoff did not reach native idle")
            return
        if (
            getattr(processor, "cancel_generation", None) != generation
            or self.is_processing
            or not has_handoffs()
        ):
            return
        if getattr(processor, "cancel_processing", False):
            if (
                getattr(processor, "cancel_origin", None) != "human"
                or not callable(clear)
                or not clear(generation)
            ):
                return
        elif getattr(processor, "cancel_origin", None) is not None:
            return
        self.create_background_task(
            lambda: self._process_queue(), name="resume_stopped_queue_handoffs"
        )

    def _cancel_open_prompts(self, *, park: bool, request_id: str | None = None) -> None:
        """A prompt left waiting would hold the stopped turn until answered.

        A native Stop parks it: the turn ends, the card stays open, and the card
        or the user's yes runs it. ACP's are answered cancelled.
        """
        bus = getattr(self, "event_bus", None)
        permissions = bus.get_service("permission_manager") if bus is not None else None
        name = "park_confirmations" if park else "cancel_confirmations"
        release = getattr(permissions, name, None)
        if release is None:
            return
        try:
            release() if park else release(request_id)
        except Exception:  # the Stop still ends the stream and the running tool
            logger.warning("could not release the open approval prompts", exc_info=True)

    def clear_remote_task_cancellation(
        self, generation: int, *, task_id: str | None = None
    ) -> bool:
        """Release an idle relay cancellation only when its token still owns it."""
        if not self.remote_task_cancellation_ready(generation, task_id=task_id):
            return False
        if task_id is not None:
            if self._active_operation.get("cleanup_state") == "superseded":
                return False
        cleared = self._queue_processor.clear_remote_task_cancellation(generation)
        if task_id is not None:
            if cleared:
                self._set_operation_cleanup_state(task_id, generation, "complete")
            elif (
                self._queue_processor.cancel_generation != generation
                or self._queue_processor.cancel_origin != "remote_task"
            ):
                self._set_operation_cleanup_state(task_id, generation, "superseded")
        return cleared

    def remote_task_cancellation_ready(
        self, generation: int, *, task_id: str | None = None
    ) -> bool:
        """Whether cancellation cleanup for this token has completed safely."""
        if isinstance(generation, bool) or not isinstance(generation, int):
            return False
        if task_id is not None:
            safe_task_id = self._safe_operation_task_id(task_id)
            operation = self._active_operation
            if (
                safe_task_id is None
                or operation.get("task_id") != safe_task_id
                or operation.get("cancel_generation") != generation
                or operation.get("cleanup_state") == "failed"
            ):
                return False
        return self.cancellation_cleanup_ready()

    def cancellation_cleanup_ready(self) -> bool:
        """Whether any owned cancellation cleanup can still affect a later turn."""
        self._prune_cancellation_cleanup_tasks()
        return not self._cancellation_cleanup_tasks

    def _prune_cancellation_cleanup_tasks(self) -> None:
        """Drop terminal cleanup records once they cannot own a remote latch."""
        queue_processor = self._queue_processor
        current_remote_generation = (
            queue_processor.cancel_generation
            if queue_processor.cancel_processing
            and queue_processor.cancel_origin == "remote_task"
            else None
        )
        for generation, task in tuple(self._cancellation_cleanup_tasks.items()):
            if task is not None and not task.done():
                continue
            failed = task is None or task.cancelled()
            if task is not None and not failed:
                try:
                    failed = task.exception() is not None
                except Exception:
                    failed = True
            if failed and generation == current_remote_generation:
                # The current remote cancellation has no verified cleanup.
                # Keep its marker and block release until ownership changes.
                operation = self._active_operation
                task_id = operation.get("task_id")
                if (
                    isinstance(task_id, str)
                    and operation.get("cancel_generation") == generation
                ):
                    self._set_operation_cleanup_state(
                        task_id, generation, "failed"
                    )
                continue
            operation = self._active_operation
            operation_task_id = operation.get("task_id")
            if (
                not failed
                and not self.is_processing
                and current_remote_generation != generation
                and isinstance(operation_task_id, str)
                and operation.get("cancel_generation") == generation
                and operation.get("cleanup_state") not in {"failed", "superseded"}
            ):
                self._set_operation_cleanup_state(
                    operation_task_id, generation, "complete"
                )
            self._cancellation_cleanup_tasks.pop(generation, None)

    # --- StreamingHandler forwarding methods ---

    async def _handle_streaming_chunk(self, chunk: str) -> None:
        """Handle streaming content chunk from API."""
        await self._streaming.handle_chunk(chunk)

    def _cleanup_streaming_state(self) -> None:
        """Clean up streaming state after request completion or failure."""
        self._streaming.cleanup()

    def reload_config(self) -> None:
        """Reload configuration values from config service (hot reload support).

        Called when configuration changes via /config modal or file watcher.
        Re-reads all cached config values to apply changes without restart.
        """
        logger.info("Hot reloading LLM configuration...")

        # Reload tool executor timeouts
        self.tool_executor.terminal_timeout = self.config.get(
            "kollabor.llm.terminal_timeout", 120
        )
        self.tool_executor.mcp_timeout = self.config.get(
            "kollabor.llm.mcp_timeout", 120
        )

        # Reload streaming setting
        self.api_service.enable_streaming = self.config.get(
            "kollabor.llm.enable_streaming", False
        )

        # Note: processing_delay and thinking_delay are already read dynamically each call

        logger.info(
            f"Config reloaded: terminal_timeout={self.tool_executor.terminal_timeout}, "
            f"mcp_timeout={self.tool_executor.mcp_timeout}, "
            f"streaming={self.api_service.enable_streaming}"
        )

    # --- StatusService delegation methods ---

    def get_status_line(self) -> Dict[str, List[str]]:
        """Get status information for display (delegated)."""
        return cast(Dict[str, List[str]], self._status_service.get_status_line())

    def get_queue_metrics(self) -> dict:
        """Get comprehensive queue metrics for monitoring (delegated)."""
        return cast(dict, self._status_service.get_queue_metrics())

    def reset_queue_metrics(self):
        """Reset queue metrics (for testing or maintenance) (delegated)."""
        self._status_service.reset_queue_metrics()

    async def shutdown(self):
        """Shutdown the LLM service."""
        # Log conversation end; a history write failure must not skip the cleanup below
        try:
            await self.conversation_logger.log_conversation_end()
        except Exception as exc:
            logger.warning("Conversation end not written to history: %s", exc)

        # Cancel all background tasks
        await self.cancel_all_tasks()

        # Stop task monitoring
        monitoring_task = self._task_manager._monitoring_task
        if monitoring_task and not monitoring_task.done():
            monitoring_task.cancel()
            try:
                await monitoring_task
            except asyncio.CancelledError:
                pass

        # Shutdown API communication service (KISS refactoring)
        await self.api_service.shutdown()

        # Shutdown provider system (wrapper pattern cleanup)
        try:
            await self._provider_registry.shutdown_all()
            logger.info("Provider system shutdown complete")
        except Exception as e:
            logger.warning(f"Provider shutdown error: {e}")

        image_store = getattr(self, "_image_store", None)
        if image_store is not None:
            image_store.clear()

        # Shutdown MCP integration
        try:
            await self.mcp_integration.shutdown()
            logger.info("MCP integration shutdown complete")
        except Exception as e:
            logger.warning(f"MCP shutdown error: {e}")

        logger.info("Core LLM Service shutdown complete")
