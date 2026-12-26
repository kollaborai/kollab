"""LocalStateService: in-process StateService implementation.

Wraps the existing in-process services (llm_service, profile_manager, etc.)
and exposes them behind the StateService protocol. This is the "native" code
path - no RPC, no serialization, just direct attribute reads and method calls
that get wrapped in snapshot DTOs.

This implementation is used in two places:
  1. Local `kollab` mode - the single-process TUI talks to it directly
  2. Daemon side of `kollab --detached` - RPC handlers (kollabor/state/handlers.py)
     call into this implementation, then serialize the snapshots to JSON
     for the wire.

Either way, there's exactly ONE place where the business logic lives.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
import re
from contextlib import asynccontextmanager, nullcontext
from copy import deepcopy
from datetime import datetime
from typing import Any, Awaitable, Callable, List

from kollabor.user_input_source import (
    HUMAN_USER_INPUT_SOURCES,
    UserInputSource,
)
from kollabor_agent.mcp_config_store import run_mcp_mutation
from kollabor_agent.runtime import get_agent_tool_scope
from kollabor_agent.voice_admission import validate_voice_admission_context
from kollabor_agent.yes_approval import YesApprovals
from kollabor_ai.message_content import contains_image_content, content_to_text
from kollabor_ai.model_registry import supports_vision
from kollabor_ai.profile_manager import redact_profile_endpoint

from .context import ContextListSnapshot, ConversationContext
from .context_registry import ContextRegistry
from .interface import (
    ACP_CONVERSATION_BUSY,
    ACP_HARNESS_UNAVAILABLE,
    ProfileActivationError,
    StateService,
    enrollment_result,
    offer_failure,
)
from .snapshots import (
    ActiveOperationSnapshot,
    AgentListSnapshot,
    AgentSnapshot,
    ContextCompactionSnapshot,
    ConversationSnapshot,
    HubPeer,
    HubSnapshot,
    McpServerInfo,
    McpSnapshot,
    MessageDto,
    PermissionSnapshot,
    ProcessingSnapshot,
    ProfileListSnapshot,
    ProfileSnapshot,
    SessionStats,
    SkillInfo,
    SkillListSnapshot,
    SystemInfoSnapshot,
    SystemPromptSnapshot,
)
from .web_message_queue_worker import ConversationIdentity

logger = logging.getLogger(__name__)
_MCP_ATTACH_REAPER_TASKS: set[asyncio.Task[Any]] = set()


def _schedule_mcp_attach_callback(delay: float, callback: Callable[[], Awaitable[None]]) -> asyncio.TimerHandle:
    loop = asyncio.get_running_loop()

    def start() -> None:
        task = loop.create_task(callback())
        _MCP_ATTACH_REAPER_TASKS.add(task)

        def done(completed: asyncio.Task[Any]) -> None:
            _MCP_ATTACH_REAPER_TASKS.discard(completed)
            try:
                completed.result()
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.warning("Expired MCP attach cleanup task failed")

        task.add_done_callback(done)

    return loop.call_later(delay, start)


def _mcp_attach_value_supported(value: Any, *, depth: int = 0, seen: set[int] | None = None) -> bool:
    """Accept only bounded JSON-like settings that the mutation observer tracks."""
    if depth > 32:
        return False
    if value is None or type(value) in (str, bool, int):
        return True
    if type(value) is float:
        return math.isfinite(value)
    if not isinstance(value, (dict, list)):
        return False
    seen = set() if seen is None else seen
    if id(value) in seen:
        return False
    seen.add(id(value))
    try:
        if isinstance(value, dict):
            return len(value) <= 4096 and all(
                isinstance(key, str) and _mcp_attach_value_supported(item, depth=depth + 1, seen=seen)
                for key, item in value.items()
            )
        return len(value) <= 4096 and all(
            _mcp_attach_value_supported(item, depth=depth + 1, seen=seen) for item in value
        )
    finally:
        seen.remove(id(value))


@asynccontextmanager
async def _async_nullcontext():
    yield None

# `@lapis hi`, or `@lapis@devbox hi` for an agent on another computer.
_HUB_MENTION_RE = re.compile(
    r"^@([A-Za-z0-9][A-Za-z0-9_-]*(?:@[A-Za-z0-9][A-Za-z0-9-]*)?)\s+(.+)$", re.DOTALL
)
# The web composer's broadcast targets: this project, this computer, the network.
_HUB_BROADCASTS = {"broadcast", "local-broadcast", "global-broadcast"}


def _json_safe_web_value(value: Any) -> Any:
    """Keep command metadata JSON-safe without losing useful display text."""
    try:
        return json.loads(json.dumps(value, default=str))
    except (TypeError, ValueError):
        return str(value)


def parse_hub_mention(text: str) -> tuple[str, str] | None:
    """Parse the chat shorthand used to send a message through Hub.

    Only messages that start with an identity mention are intercepted. This
    keeps normal prose, emails, and code snippets on the regular LLM path.
    Matching outer quotes are treated as delimiters so the UI accepts both
    ``@broadcast hello`` and ``@broadcast 'hello'``.
    """
    match = _HUB_MENTION_RE.match((text or "").strip())
    if match is None:
        return None
    target, content = match.groups()
    content = content.strip()
    if len(content) >= 2 and content[0] == content[-1] and content[0] in "\"'":
        content = content[1:-1].strip()
    return (target, content) if content else None


def _needs_terminal_reply(command_name: str) -> str:
    """The one line a fullscreen command answers with where no terminal exists."""
    from kollabor.panels import PANEL_LOCATIONS, panel_for_command

    panel = panel_for_command(command_name)
    if panel is None:
        return f"/{command_name} needs the terminal UI"
    if command_name == "voice":
        return "/voice config opens in Settings → Voice in the web UI"
    return f"/{command_name} opens in {PANEL_LOCATIONS[panel]} in the web UI"


def _web_command_output(result: Any, command_name: str) -> str:
    """Render terminal UI command results as visible web-chat Markdown.

    The command registry is shared with the terminal, where ``ui_config`` is
    consumed by a status/modal renderer. The browser has no terminal renderer,
    so keep the same command result but project its structured sections into
    the assistant message instead of returning only "opened".
    """
    message = str(getattr(result, "message", "") or "")

    def escape_markdown_text(value: Any) -> str:
        text = " ".join(str(value or "").split())
        markdown_punctuation = frozenset("\\`*_{}[]()#+!<>|~")
        return "".join(
            f"\\{char}" if char in markdown_punctuation else char for char in text
        )

    ui_config = getattr(result, "ui_config", None)
    modal_config = getattr(ui_config, "modal_config", None)
    if not isinstance(modal_config, dict):
        return message or (
            f"/{command_name} completed."
            if getattr(result, "success", False)
            else f"/{command_name} failed."
        )

    title = str(
        modal_config.get("title")
        or getattr(ui_config, "title", "")
        or command_name.title()
    ).strip()
    lines = [f"### {title}"]
    rendered_section = False
    rendered_session_list_rows = False

    sections = modal_config.get("sections")
    if isinstance(sections, list):
        for section in sections:
            if not isinstance(section, dict):
                continue
            section_lines: list[str] = []

            session_items = section.get("sessions")
            if section.get("type") == "session_list" and isinstance(
                session_items, list
            ):
                hidden_session_rows = 0
                rendered_section_session_rows = 0
                for session in session_items:
                    if not isinstance(session, dict):
                        hidden_session_rows += 1
                        continue

                    metadata = session.get("metadata")
                    if not isinstance(metadata, dict):
                        metadata = {}
                    action = str(session.get("action") or "").strip()
                    session_id = metadata.get("session_id")
                    if not session_id and action != "branch_execute":
                        session_id = session.get("id")
                    if not isinstance(session_id, str) or not re.fullmatch(
                        r"[A-Za-z0-9][A-Za-z0-9_.-]{0,254}", session_id
                    ):
                        hidden_session_rows += 1
                        continue
                    row_title = escape_markdown_text(session.get("title"))
                    if not row_title:
                        row_title = escape_markdown_text(session_id)
                    subtitle = escape_markdown_text(session.get("subtitle"))
                    follow_up = ""

                    if action == "branch_select_session" and session_id:
                        follow_up = f"/branch {session_id}"
                    elif action == "branch_execute" and session_id:
                        message_index = metadata.get("message_index")
                        if (
                            isinstance(message_index, int)
                            and not isinstance(message_index, bool)
                            and message_index >= 0
                        ):
                            follow_up = f"/branch {session_id} {message_index}"
                    elif action == "resume_session" and session_id:
                        follow_up = f"/resume {session_id}"

                    if not follow_up:
                        hidden_session_rows += 1
                        continue

                    row = f"- **{row_title}**"
                    if subtitle:
                        row += f" — {subtitle}"
                    row += f" — run `{follow_up}`"
                    section_lines.append(row)
                    rendered_section_session_rows += 1
                    rendered_session_list_rows = True

                if hidden_session_rows and rendered_section_session_rows:
                    section_lines.append(
                        "Some session rows were hidden because they could not be run safely."
                    )

            commands = section.get("commands")
            if isinstance(commands, list):
                for command in commands:
                    if not isinstance(command, dict):
                        continue
                    name = str(command.get("name") or "").strip()
                    description = str(command.get("description") or "").strip()
                    if not name:
                        continue
                    suffix = f" — {description}" if description else ""
                    section_lines.append(f"- **`{name}`**{suffix}")

            widgets = section.get("widgets")
            if isinstance(widgets, list):
                for widget in widgets:
                    if not isinstance(widget, dict):
                        continue
                    label = str(widget.get("label") or "").strip()
                    value = str(widget.get("value") or "").strip()
                    if label:
                        section_lines.append(
                            f"- **{label}:** {value or 'not available'}"
                        )

            if not section_lines:
                continue
            section_title = str(section.get("title") or "").strip()
            if section_title:
                lines.append(f"#### {section_title}")
            lines.extend(section_lines)
            rendered_section = True

    if not rendered_section:
        return message or (
            f"/{command_name} completed."
            if getattr(result, "success", False)
            else f"/{command_name} failed."
        )

    footer = str(
        modal_config.get("footer") or getattr(ui_config, "footer", "") or ""
    ).strip()
    if footer and not rendered_session_list_rows:
        lines.extend(["", f"_{footer}_"])
    return "\n".join(lines)


_MIN_MATCH = 3  # words a later reply's start must share with the played text


def _played_cut(played: str, replies: list[str]) -> tuple[int, str] | None:
    """Where playback of a voice turn's replies stopped: (reply index, its heard part).

    `played` is what reached the speaker, the turn's replies in order, up to the
    talk-over. A later reply is found by its first words, at least _MIN_MATCH
    of them (all of a shorter one), so a common word at the very end of the
    played text never starts one. None when nothing was heard.
    """
    spans = list(re.finditer(r"\w+", played.lower()))
    heard = [m.group() for m in spans]
    cut: tuple[int, int] | None = None  # (reply index, played word it starts at)
    after = 0  # the first played word past the last reply found
    for index, reply in enumerate(replies):
        words = re.findall(r"\w+", reply.lower())
        if not words or not heard:
            continue  # a tool call with no prose says nothing
        start = 0  # playback starts with the first reply that speaks
        if cut is not None:

            def starts_at(i: int) -> bool:
                size = min(4, len(words), len(heard) - i)
                return heard[i : i + size] == words[:size]

            need = min(_MIN_MATCH, len(words))
            start = next((i for i in range(after, len(heard) - need + 1) if starts_at(i)), None)
            if start is None:
                break
        cut = (index, start)
        # The next reply starts past the words of this one that were heard, so a
        # repeated phrase or a short reply never matches inside it.
        said = 0
        while said < len(words) and start + said < len(heard) and heard[start + said] == words[said]:
            said += 1
        after = start + max(1, said)
    return None if cut is None else (cut[0], played[spans[cut[1]].start() :])


def _reply_text(message: Any) -> str:
    """What a reply shows and says: an XML tool reply keeps its tags in content."""
    shown = (message.metadata or {}).get("display_content")
    return shown if isinstance(shown, str) else content_to_text(message.content)


def _set_reply_text(message: Any, text: str) -> None:
    if "display_content" in (message.metadata or {}):
        message.metadata["display_content"] = text  # the tags stay for the model
    else:
        message.content = text


class LocalStateService(StateService):
    """In-process StateService backed by the existing kollabor services.

    Dependencies are injected at construction time. Callers must provide
    references to llm_service and profile_manager - other services are
    added in later phases.

    All methods are async for protocol compatibility with RemoteStateService,
    even though most of them don't actually await anything internally.
    """

    def __init__(
        self,
        llm_service: Any,
        profile_manager: Any,
        *,
        permission_manager: Any = None,
        agent_manager: Any = None,
        event_bus: Any = None,
        started_at: float | None = None,
        context_registry: ContextRegistry | None = None,
        context_identity: str | None = None,
        startup_status: Callable[[], tuple[str, str]] | None = None,
    ) -> None:
        import time as _time

        self._llm_service = llm_service
        self._profile_manager = profile_manager
        # Ownership token for the selected profile; this avoids taking a
        # stale activation failure rollback over a newer selection.
        self._profile_activation_generation = 0
        self._permission_manager = permission_manager
        self._agent_manager = agent_manager
        self._event_bus = event_bus
        self._started_at = started_at if started_at is not None else _time.monotonic()
        # Cached git branch: (value, monotonic_timestamp). The widget path
        # is sync and will call this many times per second, so we fork
        # git at most once per cache_ttl seconds.
        self._git_branch_cache: tuple[str, float] | None = None
        # Phase 4.5 step 6: context registry. Created lazily on first
        # access so tests that don't care about contexts can pass None
        # and existing code paths don't need to know it exists. The
        # identity string picks the persistence file name; defaults to
        # the daemon pid.
        self._context_registry: ContextRegistry | None = context_registry
        self._context_identity = context_identity
        self._startup_status = startup_status
        from .chat_stream import ChatStreamService

        self.chat_stream = ChatStreamService(self)

    def _code_settings(self) -> Any:
        """The Code, Git and Terminal settings for this request: the active agent's ``agent.json`` ``code`` object,
        then ``kollabor.code.*`` in the merged config (project over global), then the defaults
        (``code_service/settings.py``). A broken config or agent file never closes the door: the default applies."""
        from kollabor.code_service import settings as code_settings

        config = getattr(self._llm_service, "config", None)
        get = config.get if config is not None and hasattr(config, "get") else None
        agent_code = None
        try:
            agent = self._agent_manager.get_active_agent() if self._agent_manager is not None else None
            agent_code = code_settings.read_agent_code(getattr(agent, "directory", None))
        except Exception:
            agent_code = None
        return code_settings.resolve(get, agent_code)

    def _mcp_enabled(self) -> bool:
        config = getattr(self._llm_service, "config", None)
        if config is not None and hasattr(config, "get"):
            try:
                return bool(config.get("plugins.mcp.enabled", True))
            except Exception:
                return True
        return True

    # === Conversation ===

    async def get_conversation(
        self, since: int | None = None, anchor: str | None = None,
        expected_conversation_uid: str | None = None,
    ) -> ConversationSnapshot:
        """Return a snapshot of the current conversation.

        Reads llm_service.conversation_history (List[ConversationMessage])
        and converts each message to a MessageDto with ISO-string timestamps.
        ``since``/``anchor``: only what a reader's copy lacks
        (ConversationSnapshot.tail).
        """
        uid = self.get_conversation_uid()
        history = getattr(self._llm_service, "conversation_history", None) or []

        def _wire(m: Any) -> dict[str, Any]:
            """MessageDto.to_dict() shape, for anchor arithmetic."""
            timestamp_iso = ""
            ts = getattr(m, "timestamp", None)
            if isinstance(ts, datetime):
                timestamp_iso = ts.isoformat()
            elif ts is not None:
                timestamp_iso = str(ts)
            return {
                "role": getattr(m, "role", "") or "",
                "content": getattr(m, "content", "") or "",
                "timestamp": timestamp_iso,
                "metadata": dict(getattr(m, "metadata", None) or {}),
                "thinking": getattr(m, "thinking", None),
            }

        # The tail rule decides the cut BEFORE any DTO is built: a full
        # re-render of a 10k-message history for a reader holding all of it
        # is the busy-daemon cost this exists to avoid. The digest chain
        # needs only cheap wire dicts; DTOs are built for the returned slice
        # alone. Byte-for-byte the same anchor contract as snapshots.tail.
        want = (
            since
            if isinstance(since, int) and not isinstance(since, bool) and since > 0
            and (expected_conversation_uid is None or expected_conversation_uid == uid)
            else None
        )
        digest = ""
        prefix_digest = ""
        cut = len(history)
        matched = False
        for index, m in enumerate(history):
            if want is not None and index == want:
                prefix_digest = digest
            raw = json.dumps(
                _wire(m), sort_keys=True, default=str, separators=(",", ":")
            )
            digest = hashlib.sha256((digest + raw).encode()).hexdigest()
        if want is not None:
            if want == len(history):
                prefix_digest = digest
            matched = (
                isinstance(anchor, str) and bool(anchor) and prefix_digest == anchor
            )
            cut = want if matched else len(history)
        kept = history[cut:] if matched else history

        messages: list[MessageDto] = []
        for m in kept:
            wire = _wire(m)
            messages.append(
                MessageDto(
                    role=wire["role"],
                    content=wire["content"],
                    timestamp=wire["timestamp"],
                    metadata=wire["metadata"],
                    thinking=wire["thinking"],
                )
            )

        # Session id and started_at come from conversation_manager if present
        conv_mgr = getattr(self._llm_service, "conversation_manager", None)
        session_id = ""
        started_at = ""
        metadata: dict[str, Any] = {}
        if conv_mgr is not None:
            session_id = getattr(conv_mgr, "current_session_id", "") or ""
            conv_meta = getattr(conv_mgr, "conversation_metadata", None) or {}
            started_at = conv_meta.get("started_at", "") or ""
            metadata = dict(conv_meta)
        if uid:
            metadata["conversation_uid"] = uid

        snapshot = ConversationSnapshot(
            messages=messages,
            session_id=session_id,
            started_at=started_at,
            message_count=len(history),
            metadata=metadata,
        )
        snapshot.anchor = digest
        if matched:
            snapshot.since = want
        return snapshot

    def get_conversation_uid(self) -> str | None:
        """Durable conversation identity for the goal layer (spec 6.5).

        Survives `/resume` and session-ID rotation, unlike
        `current_session_id` which is deliberately rotated on resume.
        """
        conv_mgr = getattr(self._llm_service, "conversation_manager", None)
        getter = getattr(conv_mgr, "conversation_uid", None)
        if getter is None and conv_mgr is not None:
            meta = getattr(conv_mgr, "conversation_metadata", None) or {}
            return meta.get("conversation_uid")
        try:
            return getter() if callable(getter) else getter
        except Exception:
            return None

    def get_conversation_revision(self) -> int:
        """In-process generation advanced by fenced session transitions."""
        getter = getattr(self._llm_service, "get_conversation_revision", None)
        try:
            value = getter() if callable(getter) else 0
        except Exception:
            return 0
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return 0
        return value

    def get_conversation_identity(self) -> ConversationIdentity:
        uid = self.get_conversation_uid()
        if not isinstance(uid, str) or not uid:
            raise ValueError("canonical conversation identity is unavailable")
        return ConversationIdentity(uid, self.get_conversation_revision())

    async def submit_queue_message(
        self,
        message: Any,
        *,
        queue_handoff: Any,
        batch_lease: object | None = None,
    ) -> dict[str, Any]:
        """Trusted in-process worker seam; the handoff object is never RPC data."""
        from kollabor.llm.queue_handoff import QueueHandoffContext

        if not isinstance(queue_handoff, QueueHandoffContext):
            return {"status": "rejected", "reason": "invalid_queue_capability"}
        if queue_handoff.force_send and batch_lease is None:
            return {"status": "rejected", "reason": "invalid_queue_batch"}
        command_custody_id = (
            f"ordered-command-{queue_handoff.request_id}"
            if len(queue_handoff.request_id) <= 240
            else "command-"
            + hashlib.sha256(queue_handoff.request_id.encode("utf-8")).hexdigest()
        )
        if queue_handoff.force_send:
            authored = content_to_text(message).strip()
            if authored.startswith(("/", "@")):
                return {"status": "rejected", "reason": "force_send_command_unsupported"}

        # Queue slash commands use the same command parser and executor as the
        # ordinary message path. The private /goal capability travels only in
        # this trusted object and never enters the message or history metadata.
        from .goal_replies import is_goal_input

        if isinstance(message, list):
            authored_text = "\n".join(
                part["text"]
                for part in message
                if isinstance(part, dict)
                and str(part.get("type") or "").strip().lower() == "text"
                and isinstance(part.get("text"), str)
            ).strip()
        else:
            authored_text = message if isinstance(message, str) else content_to_text(message)
            authored_text = authored_text.strip()
        has_images = contains_image_content(message)
        if is_goal_input(authored_text) and queue_handoff.goal_reply_id is None:
            return {"status": "rejected", "reason": "private_goal_reply_required"}
        if queue_handoff.goal_reply_id is not None:
            if not is_goal_input(authored_text) or queue_handoff.force_send:
                return {"status": "rejected", "reason": "invalid_goal_reply"}
            if (
                queue_handoff.conversation_uid != self.get_conversation_uid()
                or queue_handoff.queue_scope_id is None
            ):
                return {"status": "rejected", "reason": "stale_conversation"}
            result = self._try_goal_command(
                authored_text,
                message,
                client_request_id=queue_handoff.request_id,
                private_reply=True,
                reply_id=queue_handoff.goal_reply_id,
                expected_uid=queue_handoff.conversation_uid,
                return_task=True,
            )
            if not isinstance(result, dict):
                return {"status": "rejected", "reason": "goal_command_unavailable"}
            if result.get("_queue_cancelled") is True:
                turn_id = self.chat_stream.begin_ordered_command(
                    queue_handoff.request_id,
                    queue_handoff.conversation_uid,
                    queue_handoff.queue_scope_id,
                )
                if turn_id is not None:
                    self.chat_stream.finish_ordered_command(
                        queue_handoff.request_id,
                        queue_handoff.conversation_uid,
                        turn_id,
                        "cancelled",
                    )
                queue_handoff.provider_custody_id = command_custody_id
                queue_handoff.recording_status = "recorded"
                return {"status": "accepted", "request_id": queue_handoff.request_id}
            if result.get("accepted") is not True:
                return {"status": "rejected", "reason": "goal_command_not_accepted"}
            task = result.get("_private_task")
            if not isinstance(task, asyncio.Task):
                return {"status": "rejected", "reason": "goal_command_unavailable"}
            turn_id = self.chat_stream.begin_ordered_command(
                queue_handoff.request_id,
                queue_handoff.conversation_uid,
                queue_handoff.queue_scope_id,
            )
            if turn_id is None:
                task.cancel()
                queue_handoff.provider_custody_id = command_custody_id
                if queue_handoff.images:
                    queue_handoff.recording_status = "recorded"
                return {"status": "accepted", "request_id": queue_handoff.request_id}
            queue_handoff.provider_custody_id = command_custody_id
            # Waiting for the private command preserves input order. asyncio.wait
            # does not propagate worker cancellation into the command; the owner
            # cancellation path cancels the mailbox task directly.
            await asyncio.wait({task})
            if task.cancelled():
                outcome = "cancelled"
            else:
                try:
                    command_result = task.result()
                except Exception:
                    command_result = {"success": False}
                outcome = (
                    "completed"
                    if isinstance(command_result, dict)
                    and command_result.get("success") is True
                    else "failed"
                )
            self.chat_stream.finish_ordered_command(
                queue_handoff.request_id,
                queue_handoff.conversation_uid,
                turn_id,
                outcome,
            )
            if queue_handoff.images:
                # _try_goal_command promotes and binds these bytes to the
                # daemon-owned GoalStore before it starts the command task.
                queue_handoff.recording_status = "recorded"
            return {"status": "accepted", "request_id": queue_handoff.request_id}

        parser = executor = None
        if not has_images and authored_text.startswith("/"):
            event_bus = getattr(self, "_event_bus", None)
            if event_bus is not None:
                try:
                    parser = event_bus.get_service("slash_parser")
                    executor = event_bus.get_service("command_executor")
                except Exception:
                    parser = executor = None
        if (
            parser is not None
            and executor is not None
            and callable(getattr(parser, "is_slash_command", None))
            and parser.is_slash_command(authored_text)
        ):
            if (
                queue_handoff.conversation_uid != self.get_conversation_uid()
                or queue_handoff.queue_scope_id is None
            ):
                return {"status": "rejected", "reason": "stale_conversation"}
            turn_id = self.chat_stream.begin_ordered_command(
                queue_handoff.request_id,
                queue_handoff.conversation_uid,
                queue_handoff.queue_scope_id,
            )
            if turn_id is None:
                return {"status": "rejected", "reason": "command_input_unavailable"}
            llm = self._llm_service
            create_task = getattr(llm, "create_background_task", None)
            command_coro = self._execute_slash_command(
                authored_text,
                parser,
                executor,
                request_id=queue_handoff.request_id,
                turn_id=turn_id,
                expected_conversation_uid=queue_handoff.conversation_uid,
            )
            try:
                task = (
                    create_task(command_coro, name="web_queue_slash_command")
                    if callable(create_task)
                    else asyncio.get_running_loop().create_task(command_coro)
                )
            except Exception:
                command_coro.close()
                self.chat_stream.finish_ordered_command(
                    queue_handoff.request_id,
                    queue_handoff.conversation_uid,
                    turn_id,
                    "failed",
                )
                return {"status": "rejected", "reason": "command_start_failed"}
            queue_handoff.provider_custody_id = command_custody_id
            await asyncio.wait({task})
            if task.cancelled():
                outcome = "cancelled"
            else:
                try:
                    command_result = task.result()
                except Exception:
                    command_result = {"success": False}
                outcome = (
                    "completed"
                    if isinstance(command_result, dict)
                    and command_result.get("success") is True
                    else "failed"
                )
            self.chat_stream.finish_ordered_command(
                queue_handoff.request_id,
                queue_handoff.conversation_uid,
                turn_id,
                outcome,
            )
            return {"status": "accepted", "request_id": queue_handoff.request_id}

        submit = getattr(self._llm_service, "submit_queued_human_input", None)
        if not callable(submit):
            return {"status": "rejected", "reason": "queue_admission_unavailable"}
        if batch_lease is None:
            return await submit(message, queue_handoff=queue_handoff)
        return await submit(
            message, queue_handoff=queue_handoff, batch_lease=batch_lease
        )

    async def begin_queue_handoff_batch(self, request: Any) -> object | None:
        """Begin a trusted in-process Send Now reservation for a claimed batch."""
        identity = self.get_conversation_identity()
        if (
            getattr(request, "conversation_uid", None) != identity.uid
            or getattr(request, "conversation_revision", None) != identity.revision
            or not isinstance(getattr(request, "request_ids", None), tuple)
            or not request.request_ids
        ):
            return None
        begin = getattr(self._llm_service, "begin_queue_handoff_batch", None)
        if not callable(begin):
            return None
        return await begin(
            conversation_uid=identity.uid,
            conversation_revision=identity.revision,
            queue_scope_id=request.queue_scope_id,
            queue_incarnation=request.queue_incarnation,
            batch_id=request.batch_id,
            claim_id=request.claim_id,
            request_ids=request.request_ids,
        )

    def finish_queue_handoff_batch(
        self,
        batch_lease: object,
        *,
        accepted_count: int,
        uncertain: bool,
    ) -> bool:
        finish = getattr(self._llm_service, "finish_queue_handoff_batch", None)
        if not callable(finish):
            return False
        return bool(
            finish(
                batch_lease,
                accepted_count=accepted_count,
                uncertain=uncertain,
            )
        )

    async def save_conversation(self, format: str = "transcript") -> str:
        """Format the conversation as a string.

        Args:
            format: One of "transcript", "markdown", "jsonl", "raw".

        Returns:
            The formatted conversation. The caller chooses the destination.

        Raises:
            ValueError: if the format is not recognized.
        """
        snapshot = await self.get_conversation()

        if format == "transcript":
            return self._format_as_transcript(snapshot)
        if format == "markdown":
            return self._format_as_markdown(snapshot)
        if format == "jsonl":
            return self._format_as_jsonl(snapshot)
        if format == "raw":
            return self._format_as_raw(snapshot)
        raise ValueError(f"unknown save format: {format!r}")

    # === Format helpers ===
    #
    # These mirror plugins/save_conversation_plugin.py _format_as_* methods
    # byte-for-byte. The phase 2 migration goal is that `/save` produces
    # byte-identical output before and after this code is wired in.

    def _format_as_transcript(self, snapshot: ConversationSnapshot) -> str:
        """Plain text format: role section headers and raw content.

        Matches plugins/save_conversation_plugin.py _format_as_transcript.
        """
        lines: list[str] = []

        for msg in snapshot.messages:
            role = msg.role or "unknown"
            content = msg.content or ""

            if role == "system":
                lines.append("--- system_prompt ---")
            elif role == "user":
                lines.append("\n--- user ---")
            elif role == "assistant":
                lines.append("\n--- llm ---")
            else:
                lines.append(f"\n--- {role} ---")

            lines.append(content)

        return "\n".join(lines)

    def _format_as_markdown(self, snapshot: ConversationSnapshot) -> str:
        """Markdown format with metadata block and numbered role headers.

        Matches plugins/save_conversation_plugin.py _format_as_markdown.
        """
        lines: list[str] = ["# Conversation Transcript", ""]

        messages = snapshot.messages
        if messages:
            first_timestamp = messages[0].timestamp or ""
            last_timestamp = messages[-1].timestamp or ""
            lines.append(f"**Started:** {first_timestamp}")
            lines.append(f"**Ended:** {last_timestamp}")
            lines.append(f"**Messages:** {len(messages)}")
            lines.append("")
            lines.append("---")
            lines.append("")

        for i, msg in enumerate(messages):
            role = msg.role or "unknown"
            content = msg.content or ""
            timestamp = msg.timestamp or ""

            if role == "system":
                lines.append("## System Prompt")
                lines.append("")
                lines.append(f"```\n{content}\n```")
            elif role == "user":
                lines.append(f"## User Message {i + 1}")
                if timestamp:
                    lines.append(f"*{timestamp}*")
                lines.append("")
                lines.append(content)
            elif role == "assistant":
                lines.append(f"## Assistant Response {i + 1}")
                if timestamp:
                    lines.append(f"*{timestamp}*")
                lines.append("")
                lines.append(content)
            else:
                lines.append(f"## {role.title()} {i + 1}")
                lines.append("")
                lines.append(content)

            lines.append("")
            lines.append("---")
            lines.append("")

        return "\n".join(lines)

    def _format_as_jsonl(self, snapshot: ConversationSnapshot) -> str:
        """JSON Lines: one JSON object per message, no trailing newline.

        Matches plugins/save_conversation_plugin.py _format_as_jsonl, which
        writes just `{"role": ..., "content": ..., "timestamp": ..., ...}`
        per line and joins with \\n (no trailing newline).
        """
        lines: list[str] = []
        for msg in snapshot.messages:
            # Build dict matching the original plugin's shape exactly.
            # Original emits role, content, timestamp, and optionally thinking.
            msg_dict: dict[str, Any] = {
                "role": msg.role,
                "content": msg.content,
                "timestamp": msg.timestamp or datetime.now().isoformat(),
            }
            if msg.thinking:
                msg_dict["thinking"] = msg.thinking
            lines.append(json.dumps(msg_dict))

        return "\n".join(lines)

    def _format_as_raw(self, snapshot: ConversationSnapshot) -> str:
        """Raw API-ready JSON payload with model, messages, temperature, metadata.

        Matches plugins/save_conversation_plugin.py _format_as_raw_api.
        Reads the active profile's model and temperature via get_model() and
        get_temperature() so env var overrides are honored.
        """
        # Build API messages: only role + content, matching the original.
        api_messages = [
            {"role": m.role, "content": m.content} for m in snapshot.messages
        ]

        # Read model + temperature from active profile via env-aware getters.
        model = "unknown"
        temperature: float = 0.7
        try:
            profile = self._profile_manager.get_active_profile()
            if profile is not None:
                if hasattr(profile, "get_model"):
                    model = profile.get_model() or "unknown"
                else:
                    model = getattr(profile, "model", "") or "unknown"
                if hasattr(profile, "get_temperature"):
                    temperature = float(profile.get_temperature())
                else:
                    temperature = float(getattr(profile, "temperature", 0.7))
        except Exception as e:
            logger.debug(f"could not read active profile for raw save: {e}")

        payload = {
            "model": model,
            "messages": api_messages,
            "temperature": temperature,
            "metadata": {
                "exported_at": datetime.now().isoformat(),
                "message_count": len(snapshot.messages),
                "format": "raw_api_payload",
            },
        }

        return json.dumps(payload, indent=2, ensure_ascii=False)

    # === Session stats ===

    async def get_session_stats(self) -> SessionStats:
        """Read llm_service.session_stats dict and wrap as SessionStats DTO."""
        stats = getattr(self._llm_service, "session_stats", None) or {}

        # Read session_id from conversation_manager for widget display
        conv_mgr = getattr(self._llm_service, "conversation_manager", None)
        _session_id = ""
        if conv_mgr is not None:
            _session_id = getattr(conv_mgr, "current_session_id", "") or ""

        return SessionStats(
            messages=int(stats.get("messages", 0) or 0),
            input_tokens=int(stats.get("input_tokens", 0) or 0),
            input_tokens_estimated=bool(stats.get("input_tokens_estimated", False)),
            output_tokens=int(stats.get("output_tokens", 0) or 0),
            total_input_tokens=int(stats.get("total_input_tokens", 0) or 0),
            total_output_tokens=int(stats.get("total_output_tokens", 0) or 0),
            cache_read_tokens=int(stats.get("cache_read_tokens", 0) or 0),
            cache_creation_tokens=int(stats.get("cache_creation_tokens", 0) or 0),
            total_cache_read_tokens=int(stats.get("total_cache_read_tokens", 0) or 0),
            total_cache_creation_tokens=int(
                stats.get("total_cache_creation_tokens", 0) or 0
            ),
            thinking_duration=float(stats.get("thinking_duration", 0.0) or 0.0),
            cost_usd=float(stats.get("cost_usd", 0.0) or 0.0),
            total_cost_usd=float(stats.get("total_cost_usd", 0.0) or 0.0),
            last_cost_model=str(stats.get("last_cost_model", "") or ""),
            session_id=_session_id,
            acp_usage=dict(stats.get("acp_usage") or {}),
            acp_turn_usage=dict(stats.get("acp_turn_usage") or {}),
        )

    # === Profile ===

    async def get_context_compaction_snapshot(
        self,
    ) -> ContextCompactionSnapshot:
        """Return context and compaction status from the registered plugin."""
        try:
            plugin = (
                self._event_bus.get_service("context_compaction_plugin")
                if self._event_bus is not None
                else None
            )
            if plugin is None:
                return ContextCompactionSnapshot(
                    available=False,
                    error="Context compaction status unavailable",
                )

            raw_snapshot = plugin.get_runtime_status_snapshot()
            if not isinstance(raw_snapshot, dict):
                raise TypeError("plugin runtime snapshot must be a dictionary")
            snapshot = ContextCompactionSnapshot.from_dict(raw_snapshot)
            snapshot.available = True
            snapshot.error = None
            return snapshot
        except Exception as exc:
            logger.warning(
                "Context compaction status unavailable (%s)",
                type(exc).__name__,
            )
            return ContextCompactionSnapshot(
                available=False,
                error="Context compaction status unavailable",
            )

    async def set_context_threshold(
        self, tokens: int | None, scope: str
    ) -> ContextCompactionSnapshot:
        """Update the daemon-owned session override or active loadout value."""
        plugin = self._event_bus.get_service("context_compaction_plugin") if self._event_bus else None
        if plugin is None:
            raise ValueError("Context compaction status unavailable")
        snapshot = await self.get_context_compaction_snapshot()
        if not snapshot.available:
            raise ValueError("Context compaction status unavailable")
        window = snapshot.model_context_window_tokens
        if not window:
            raise ValueError("Context window is unknown")
        if scope == "session":
            plugin._context_threshold_override_tokens = tokens
            return await self.get_context_compaction_snapshot()
        if scope != "loadout":
            raise ValueError("scope must be session or loadout")

        name = getattr(self._profile_manager, "active_loadout_name", None)
        active_profile = getattr(self._profile_manager, "active_profile_name", None)
        if not isinstance(name, str) or not name:
            raise ValueError("No active Profile")
        from kollabor_ai.loadout_manager import LoadoutManager

        manager = LoadoutManager(self._profile_manager, config=plugin.config)
        loadout = manager._explicit_loadouts().get(name)
        if loadout is None or loadout.provider_profile != active_profile:
            raise ValueError("No active Profile")
        value_k = 0 if tokens is None else round(tokens / 1000)
        if not manager.update(name, compaction_threshold_k=value_k):
            raise RuntimeError("Profile threshold save failed")
        plugin._context_threshold_override_tokens = None
        return await self.get_context_compaction_snapshot()

    async def get_active_profile(self) -> ProfileSnapshot:
        """Return the currently active profile as a snapshot."""
        try:
            active = self._profile_manager.get_active_profile()
        except Exception as e:
            logger.debug(f"could not read active profile: {e}")
            return ProfileSnapshot(name="", is_active=False)
        if active is None:
            return ProfileSnapshot(name="", is_active=False)
        snapshot = self._profile_to_snapshot(active, is_active=True)
        return self._overlay_acp_harness_state(snapshot)

    def _acp_active(self) -> bool:
        """Whether an ACP harness runs this session's turns."""
        try:
            acp = self._event_bus.get_service("acp_orchestrator") if self._event_bus else None
            return getattr(acp, "active", False) is True
        except Exception:
            logger.debug("ACP state unavailable", exc_info=True)
            return False

    def _acp_harness_model(self) -> str:
        """The active ACP harness's current model option, or "" when there is none."""
        try:
            acp = self._event_bus.get_service("acp_orchestrator") if self._event_bus else None
            if acp is None or getattr(acp, "active", False) is not True:
                return ""
            from kollabor_ai.acp_options import find_option

            option = find_option(acp.advertised_config_options(), "model")
            return str((option or {}).get("currentValue") or "")
        except Exception:
            logger.debug("ACP harness model unavailable", exc_info=True)
        return ""

    def _overlay_acp_harness_state(self, snapshot: ProfileSnapshot) -> ProfileSnapshot:
        """Overlay the live ACP harness's model/effort onto a snapshot.

        The provider profile object keeps its saved fields; a running
        harness is authoritative for its active options, so every
        snapshot that leaves the daemon reports what the harness runs.
        An option the harness does not advertise is reported as none,
        never as the profile's stored value: the web UI's 3 s poll would
        otherwise put a dropped pick back (#605, #553).
        """
        try:
            acp = self._event_bus.get_service("acp_orchestrator") if self._event_bus else None
            if acp is None or getattr(acp, "active", False) is not True:
                return snapshot
            from kollabor_ai.acp_options import find_option

            harness_model = self._acp_harness_model()
            options = acp.advertised_config_options()
            effort = find_option(options, "thought_level") or find_option(options, "effort")
            harness_effort = str(effort["currentValue"]) if (
                effort is not None and effort.get("currentValue") is not None
            ) else ""
            snapshot.model = harness_model
            snapshot.effort = harness_effort
        except Exception:
            logger.debug("ACP harness state unavailable", exc_info=True)
        return snapshot

    async def list_profiles(self) -> ProfileListSnapshot:
        """Return the full profile registry with the active one marked."""
        try:
            profiles = self._profile_manager.list_profiles() or []
        except Exception as e:
            logger.debug(f"could not list profiles: {e}")
            profiles = []
        active_name = getattr(self._profile_manager, "active_profile_name", "") or ""
        snapshots = [
            self._profile_to_snapshot(
                p,
                is_active=(getattr(p, "name", "") == active_name),
            )
            for p in profiles
        ]
        return ProfileListSnapshot(active=active_name, profiles=snapshots)

    async def list_model_choices(self, refresh: bool = False) -> dict[str, Any]:
        """The web UI model picker's rows for this daemon's own profiles (#2296).

        An engine on another computer that opened this agent asks here: a pick
        resolves against this computer's profiles. Same shape as
        ``GET /profiles/choices``; ``refresh`` probes the ACP harnesses again."""
        from kollabor.llm import acp_discovery
        from kollabor_ai.loadout_manager import LoadoutManager

        manager = LoadoutManager(self._profile_manager)
        profiles = manager.provider_profiles()
        try:  # a cold or expired catalog lists only each profile's own model
            await asyncio.wait_for(manager.refresh_catalogs(), 5.0)
        except Exception as exc:  # noqa: BLE001 - cached and bundled models still list
            logger.warning("model picker: catalog refresh failed: %s", type(exc).__name__)
        acp_discovery.warm_in_background(profiles, force=refresh)
        return acp_discovery.picker_answer(manager, acp_discovery.known_outcomes(profiles))

    # === Internal helpers ===

    def _profile_to_snapshot(
        self, profile: Any, is_active: bool = False
    ) -> ProfileSnapshot:
        """Build a ProfileSnapshot from an LLMProfile.

        Uses the env-var-aware getters when available (get_model,
        get_endpoint, get_provider, get_supports_tools, get_temperature)
        and falls back to raw attributes if a getter is missing or raises.
        """
        # model
        try:
            if hasattr(profile, "get_model"):
                model = profile.get_model()
            else:
                model = getattr(profile, "model", "")
        except Exception:
            model = getattr(profile, "model", "")

        # Endpoint snapshots may cross the state RPC boundary; never serialize
        # URL credentials, query parameters, or fragments.
        try:
            if hasattr(profile, "get_display_endpoint"):
                endpoint = profile.get_display_endpoint()
            elif hasattr(profile, "get_endpoint"):
                endpoint = redact_profile_endpoint(profile.get_endpoint())[0]
            else:
                endpoint = redact_profile_endpoint(
                    getattr(profile, "base_url", "")
                )[0]
        except Exception:
            endpoint = redact_profile_endpoint(
                getattr(profile, "base_url", "")
            )[0]

        # provider
        try:
            if hasattr(profile, "get_provider"):
                provider = profile.get_provider()
            else:
                provider = getattr(profile, "provider", "")
        except Exception:
            provider = getattr(profile, "provider", "")

        # supports_tools
        try:
            if hasattr(profile, "get_supports_tools"):
                supports_tools = profile.get_supports_tools()
            else:
                supports_tools = getattr(profile, "supports_tools", True)
        except Exception:
            supports_tools = getattr(profile, "supports_tools", True)

        # temperature (env-aware if possible)
        try:
            if hasattr(profile, "get_temperature"):
                temperature = float(profile.get_temperature())
            else:
                temperature = float(getattr(profile, "temperature", 0.7))
        except Exception:
            temperature = float(getattr(profile, "temperature", 0.7) or 0.7)

        # effort (env-aware and validated, so it is what the next request sends)
        try:
            if hasattr(profile, "get_effort"):
                effort = profile.get_effort()
            else:
                effort = getattr(profile, "effort", "")
        except Exception:
            effort = getattr(profile, "effort", "")

        provider_name = str(provider or "").lower()
        image_capability = (
            bool(supports_vision(model or "", provider_name))
            if provider_name != "acp"
            else False
        )
        if is_active and provider_name == "acp":
            supports_images = getattr(self._llm_service, "supports_image_input", None)
            image_capability = bool(callable(supports_images) and supports_images())

        def override_environment(field: str, effective: str) -> str:
            """Name the environment variable supplying a profile value, never its value."""
            def matches(value: Any) -> bool:
                if field == "EFFORT":
                    return str(value).strip().lower() == effective.strip().lower()
                return str(value) == effective

            profile_value = getattr(profile, "_get_env_value", None)
            profile_key = getattr(profile, "_get_env_key", None)
            profile_env = profile_value(field) if callable(profile_value) else None
            if profile_env and matches(profile_env):
                return str(profile_key(field)) if callable(profile_key) else ""
            global_value = getattr(profile, "_get_global_env_value", None)
            global_env = global_value(field) if callable(global_value) else None
            if global_env and matches(global_env):
                return f"KOLLAB_{field}"
            return ""

        return ProfileSnapshot(
            name=getattr(profile, "name", "") or "",
            model=(model or "") if model is not None else "",
            provider=(provider or "") if provider is not None else "",
            endpoint=(endpoint or "") if endpoint is not None else "",
            supports_tools=bool(supports_tools),
            supports_vision=image_capability,
            temperature=temperature,
            description=getattr(profile, "description", "") or "",
            is_active=is_active,
            effort=effort or "",
            model_override_env=override_environment("MODEL", model or ""),
            effort_override_env=override_environment("EFFORT", effort or ""),
        )

    # === Permissions ===

    async def get_permission_state(self) -> PermissionSnapshot:
        """Read permission manager state into a PermissionSnapshot.

        Accepts the permission manager from either the explicit
        constructor kwarg or the event bus. approval_mode may be an enum
        or a plain string depending on how it was stored; we normalize
        both to the enum .name when possible, str() otherwise.
        """
        pm = self._permission_manager
        if pm is None and self._event_bus is not None:
            try:
                pm = self._event_bus.get_service("permission_manager")
            except Exception as e:
                logger.debug(f"event_bus.get_service(permission_manager) error: {e}")
                pm = None
        if pm is None:
            return PermissionSnapshot()
        try:
            approval_mode = getattr(pm, "approval_mode", None)
            if approval_mode is None:
                mode_str = "TRUST_ALL"
            elif hasattr(approval_mode, "name"):
                mode_str = str(approval_mode.name)
            else:
                mode_str = str(approval_mode)

            session_approvals = getattr(pm, "session_approvals", None) or {}
            project_approvals = getattr(pm, "project_approvals", None) or {}
            raw_stats = getattr(pm, "stats", None) or {}
            # Coerce stats values to int defensively; widgets assume counters.
            stats: dict[str, int] = {}
            for k, v in raw_stats.items():
                try:
                    stats[str(k)] = int(v)
                except (TypeError, ValueError):
                    continue
            return PermissionSnapshot(
                approval_mode=mode_str,
                session_approvals_count=len(session_approvals),
                project_approvals_count=len(project_approvals),
                stats=stats,
            )
        except Exception as e:
            logger.debug(f"get_permission_state error: {e}")
            return PermissionSnapshot()

    # === MCP ===

    async def get_mcp_state(self) -> McpSnapshot:
        """Read MCP integration state from llm_service.mcp_integration.

        Reads server_connections (dict[name, Connection]) and tool_registry
        (dict[tool_name, {"server": str, "definition": ...}]) and folds
        them into per-server tool counts plus aggregate totals.
        """
        if not self._mcp_enabled():
            return McpSnapshot()

        mcp_integration = getattr(self._llm_service, "mcp_integration", None)
        if mcp_integration is None:
            return McpSnapshot()
        try:
            connections = getattr(mcp_integration, "server_connections", None) or {}
            server_configs = getattr(mcp_integration, "mcp_servers", None) or {}
            session_servers = getattr(mcp_integration, "session_servers", None) or {}
            tool_registry = getattr(mcp_integration, "tool_registry", None) or {}
            server_errors = getattr(mcp_integration, "server_errors", None) or {}

            # Build per-server tool name lists in a single pass instead of
            # N^2 scanning the registry for each server.
            tools_by_server: dict[str, list[str]] = {}
            details_by_server: dict[str, list[dict[str, str]]] = {}
            for tool_name, tool_entry in tool_registry.items():
                if not isinstance(tool_entry, dict) or not tool_entry.get("enabled", True):
                    continue
                server_name = tool_entry.get("server", "")
                if not server_name:
                    continue
                tools_by_server.setdefault(str(server_name), []).append(str(tool_name))
                raw_label = tool_entry.get("display_name", tool_entry.get("remote_name", tool_name))
                label = raw_label if isinstance(raw_label, str) and raw_label else str(tool_name)
                details_by_server.setdefault(str(server_name), []).append(
                    {"name": str(tool_name), "display_name": label}
                )

            servers: list[McpServerInfo] = []
            connected_count = 0
            # The chat's own servers (its session overlay) stay listed after a
            # disconnect, so the session panel shows them and Connect finds them.
            query_errors = [name for name, code in server_errors.items() if code == "secure_url_query_unavailable"]
            server_names = dict.fromkeys([*session_servers, *connections, *query_errors])
            for name in server_names:
                conn = connections.get(name)
                config = session_servers.get(name, server_configs.get(name, {}))
                is_initialized = bool(conn and getattr(conn, "initialized", False))
                if is_initialized:
                    connected_count += 1
                tool_names = sorted(tools_by_server.get(str(name), []))
                servers.append(
                    McpServerInfo(
                        name=str(name),
                        enabled=bool(config.get("enabled", True)),
                        connected=is_initialized,
                        tool_count=len(tool_names),
                        error_code=str(server_errors.get(name, "")),
                        capabilities=list(getattr(conn, "capabilities", []) or []),
                        protocol_version=getattr(conn, "protocol_version", None),
                        tool_details=sorted(details_by_server.get(str(name), []), key=lambda tool: tool["name"]),
                        content_revision=str(getattr(conn, "content_revision", "") or ""),
                        content_notifications_available=getattr(conn, "content_notifications_available", None),
                        resource_notifications_available=getattr(conn, "resource_notifications_available", None),
                        tools=tool_names,
                    )
                )

            return McpSnapshot(
                total_servers=len(server_names),
                total_tools=sum(len(tools) for tools in tools_by_server.values()),
                connected_servers=connected_count,
                servers=servers,
            )
        except Exception as e:
            logger.debug(f"get_mcp_state error: {e}")
            return McpSnapshot()

    async def get_mcp_server_details(self) -> dict[str, Any]:
        snapshot = await self.get_mcp_state()
        integration = getattr(self._llm_service, "mcp_integration", None)
        start_errors = getattr(integration, "start_errors", {})
        details = {
            server.name: {
                "connected": server.connected,
                "tool_ids": server.tools,
                "error_code": server.error_code,
                "capabilities": server.capabilities,
                "protocol_version": server.protocol_version,
                "tool_details": server.tool_details,
                "content_revision": server.content_revision,
                "content_notifications_available": server.content_notifications_available,
                "resource_notifications_available": server.resource_notifications_available,
                "start_error": start_errors.get(server.name, ""),
            }
            for server in snapshot.servers
        }
        for name, reason in start_errors.items():
            details.setdefault(name, {"connected": False, "tool_ids": [], "start_error": reason})
        return details

    @staticmethod
    def _cancel_mcp_attach_timer(integration: Any, operation: str) -> None:
        timers = getattr(integration, "_mcp_attach_timers", {})
        entry = timers.pop(operation, None)
        if entry is not None:
            entry[1].cancel()

    def _schedule_mcp_attach_timer(self, integration: Any, operation: str, delay: float) -> None:
        timers = getattr(integration, "_mcp_attach_timers", None)
        if timers is None:
            timers = integration._mcp_attach_timers = {}
        marker = object()

        async def expire() -> None:
            entry = timers.get(operation)
            if entry is None or entry[0] is not marker:
                return
            timers.pop(operation, None)
            try:
                async with integration._mcp_reload_lock():
                    tracker = integration._mcp_mutations
                    try:
                        remaining = tracker.remaining(operation)
                    except ValueError:
                        return
                    if remaining <= 0:
                        result = await self._reap_expired_mcp_attaches_unlocked(integration)
                        if result["conflicts"]:
                            logger.warning("Expired MCP attach cleanup preserved later changes or needs retry")
                    try:
                        remaining = tracker.remaining(operation)
                    except ValueError:
                        return
                    self._schedule_mcp_attach_timer(integration, operation, 30 if remaining <= 0 else remaining)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Expired MCP attach cleanup could not finish")
                try:
                    integration._mcp_mutations.remaining(operation)
                except ValueError:
                    return
                try:
                    self._schedule_mcp_attach_timer(integration, operation, 30)
                except Exception:
                    logger.warning("Expired MCP attach cleanup could not schedule a retry")

        handle = _schedule_mcp_attach_callback(delay, expire)
        self._cancel_mcp_attach_timer(integration, operation)
        timers[operation] = (marker, handle)

    @staticmethod
    def _capture_mcp_attach_records(integration: Any, names: list[str]) -> dict[str, Any]:
        records = {}
        for name in names:
            override = integration.session_servers.get(name)
            if override is not None and (
                not isinstance(override, dict) or not _mcp_attach_value_supported(override)
            ):
                raise ValueError("MCP session settings cannot be safely tracked")
            connection = integration.server_connections.get(name)
            records[name] = {
                "override": deepcopy(override), "original": connection,
                "expected": connection, "owned": None, "attempted": False,
            }
        return records

    async def reserve_mcp_attach(self, names: list[str]) -> str:
        """Reserve a retryable token without changing server state."""
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        return integration._mcp_mutations.reserve(names)

    async def mcp_attach_capabilities(self) -> bool:
        """Report whether this agent has an MCP integration for owned attaches."""
        integration = getattr(self._llm_service, "mcp_integration", None)
        return getattr(integration, "_mcp_mutations", None) is not None

    async def begin_reserved_mcp_attach(self, operation: str, names: list[str]) -> str:
        """Capture once for a reservation; retries never create another attach."""
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        async with integration._mcp_reload_lock():
            tracker = integration._mcp_mutations
            with tracker._lock:
                if tracker.reservation_state(operation, names) != "reserved":
                    return operation
                records = self._capture_mcp_attach_records(integration, names)
                tracker.activate_reservation(operation, names, data=records)
            try:
                self._schedule_mcp_attach_timer(integration, operation, 7200)
            except Exception:
                tracker.finish(operation)
                raise ValueError("MCP attach cleanup could not be scheduled") from None
            return operation

    async def begin_mcp_attach(self, names: list[str]) -> str:
        """Capture agent-local state for an owned attach without exporting settings."""
        if (not isinstance(names, list) or not names or len(names) > 128
                or any(not isinstance(name, str) or not name or len(name) > 64 for name in names)
                or len(set(names)) != len(names)):
            raise ValueError("Invalid MCP server names")
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        async with integration._mcp_reload_lock():
            tracker = integration._mcp_mutations
            # Capture the initial state and start observing it as one operation.
            with tracker._lock:
                records = self._capture_mcp_attach_records(integration, names)
                operation = tracker.begin(names, lifetime=7200, data=records, preserve_expired=True)
            try:
                self._schedule_mcp_attach_timer(integration, operation, 7200)
            except Exception:
                integration._mcp_mutations.finish(operation)
                raise ValueError("MCP attach cleanup could not be scheduled") from None
            return operation

    async def attach_mcp_server(self, operation: str, name: str) -> None:
        """Connect one server while attributing its writes to an attach."""
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        async with integration._mcp_reload_lock():
            tracker = integration._mcp_mutations
            records = tracker.data(operation)
            if not isinstance(name, str) or name not in records:
                raise ValueError("MCP attach is no longer available")
            record = records[name]
            if record["attempted"] or tracker.changed(operation, name):
                raise ValueError("MCP server changed during attach")
            if integration.server_connections.get(name) is not record["expected"]:
                raise ValueError("MCP server changed during attach")
            record["attempted"] = True
            try:
                with tracker.own(operation, name):
                    self._enable_mcp_session_unlocked(integration, name)
                    if not self._mcp_enabled() or not integration._mcp_enabled():
                        raise ValueError("MCP is switched off for this agent")
                    await integration._connect_mcp_server_without_reload(name)
                    connection = integration.server_connections.get(name)
                    if not connection or not connection.initialized:
                        raise ValueError("MCP server did not connect")
            finally:
                record["expected"] = integration.server_connections.get(name)
                if record["original"] is None:
                    record["owned"] = record["expected"]
                if operation in tracker.expired_operations():
                    await self._reap_expired_mcp_attaches_unlocked(integration)
            if tracker.changed(operation, name):
                raise ValueError("MCP server changed during attach")

    async def _restore_owned_mcp_records(
        self, integration: Any, operation: str, records: dict[str, Any], *, expired: bool,
    ) -> tuple[list[str], bool]:
        tracker = integration._mcp_mutations
        changed = tracker.changed_expired if expired else tracker.changed
        own = tracker.own_expired if expired else tracker.own
        conflicts: list[str] = []
        retry_needed = False
        for name, record in records.items():
            current = integration.server_connections.get(name)
            if (changed(operation, name) or current is not record["expected"]
                    or (record["original"] is not None and current is not record["original"])):
                conflicts.append(name)
                continue
            if not record["attempted"] or record.get("restored"):
                continue
            try:
                with own(operation, name):
                    pending = integration._pending_mcp_cleanup.get(name)
                    if pending is not None and pending is not record["owned"]:
                        conflicts.append(name)
                        continue
                    if record["original"] is None and (current is not None or pending is not None):
                        async with integration._server_connection_lock(name):
                            try:
                                if current is not None:
                                    def cleanup_allowed() -> bool:
                                        try:
                                            return not changed(operation, name)
                                        except ValueError:
                                            return False

                                    await integration._disconnect_mcp_server_unlocked(
                                        name, expected_connection=current, cleanup_guard=cleanup_allowed,
                                    )
                                else:
                                    await integration._reconcile_mcp_cleanup(name)
                            finally:
                                record["expected"] = integration.server_connections.get(name)
                        if integration._pending_mcp_cleanup.get(name) is not None:
                            conflicts.append(name)
                            retry_needed = True
                            continue
                        if record["expected"] is not None or changed(operation, name):
                            conflicts.append(name)
                            continue
                    if name in integration._pending_mcp_revocations:
                        await integration._revoke_mcp_session_grants(name)
                        if name in integration._pending_mcp_revocations:
                            conflicts.append(name)
                            retry_needed = True
                            continue
                    # The final ownership check and restore must be indivisible
                    # with tracked writes from other threads. Do not await here.
                    with tracker._lock:
                        if (changed(operation, name)
                                or integration.server_connections.get(name) is not record["expected"]):
                            conflicts.append(name)
                            continue
                        if record["override"] is None:
                            integration.session_servers.pop(name, None)
                            integration.mcp_servers.pop(name, None)
                            integration._load_mcp_config()
                        else:
                            integration.session_servers[name] = deepcopy(record["override"])
                            base = integration.configured_server(name) or integration.mcp_servers.get(name) or {}
                            integration.mcp_servers[name] = {**base, **record["override"]}
                        record["restored"] = True
            except Exception:
                conflicts.append(name)
                retry_needed = True
        return conflicts, retry_needed

    async def rollback_mcp_attach(self, operation: str) -> dict[str, list[str]]:
        """Restore only entries that still belong to this attach."""
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        async with integration._mcp_reload_lock():
            tracker = integration._mcp_mutations
            with tracker._lock:
                previous = tracker.status(operation)
                if previous["status"] == "rolled_back":
                    return {"conflicts": previous["conflicts"]}
                if previous["status"] == "reserved":
                    tracker.cancel_reservation(operation)
                    return {"conflicts": []}
            records = tracker.data(operation)
            conflicts, retry_needed = await self._restore_owned_mcp_records(
                integration, operation, records, expired=False,
            )
            if not retry_needed:
                tracker.finish(operation, outcome="rolled_back", conflicts=tuple(conflicts))
                self._cancel_mcp_attach_timer(integration, operation)
            return {"conflicts": conflicts}

    async def _reap_expired_mcp_attaches_unlocked(self, integration: Any) -> dict[str, Any]:
        tracker = integration._mcp_mutations
        reaped = pending = 0
        conflicts: list[str] = []
        for operation in tracker.expired_operations():
            records = tracker.expired_data(operation)
            found, retry_needed = await self._restore_owned_mcp_records(
                integration, operation, records, expired=True,
            )
            conflicts.extend(found)
            if retry_needed:
                pending += 1
            else:
                tracker.finish_expired(operation, outcome="expired", conflicts=tuple(found))
                self._cancel_mcp_attach_timer(integration, operation)
                reaped += 1
        return {"reaped": reaped, "pending": pending, "conflicts": conflicts}

    async def reap_expired_mcp_attaches(self) -> dict[str, Any]:
        """Retry expired agent-local attach cleanup without touching later work."""
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        async with integration._mcp_reload_lock():
            return await self._reap_expired_mcp_attaches_unlocked(integration)

    async def finish_mcp_attach(self, operation: str) -> None:
        """Retire an attach only after its requested connections are confirmed."""
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        async with integration._mcp_reload_lock():
            tracker = integration._mcp_mutations
            with tracker._lock:
                if tracker.status(operation)["status"] == "confirmed":
                    return
                records = tracker.data(operation)
                for name, record in records.items():
                    connection = integration.server_connections.get(name)
                    if (not record["attempted"] or tracker.changed(operation, name)
                            or connection is not record["expected"] or not connection or not connection.initialized):
                        raise ValueError("MCP attach is not confirmed")
                tracker.finish(operation, outcome="confirmed")
            self._cancel_mcp_attach_timer(integration, operation)

    async def get_mcp_attach_status(self, operation: str) -> dict[str, Any]:
        """Return the bounded agent-local outcome of an attach attempt."""
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        return integration._mcp_mutations.status(operation)

    async def capture_mcp_overrides(self, names: list[str]) -> dict[str, dict[str, bool | None]]:
        if len(names) > 128 or any(not isinstance(name, str) or not name or len(name) > 64 for name in names):
            raise ValueError("Invalid MCP server names")
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        async with integration._mcp_reload_lock():
            return {
                name: {
                    "override": bool(integration.session_servers[name].get("enabled", True))
                    if name in integration.session_servers else None,
                    "connected": bool(
                        (connection := integration.server_connections.get(name))
                        and connection.initialized
                    ),
                }
                for name in names
            }

    async def restore_mcp_overrides(self, overrides: dict[str, dict[str, bool | None]]) -> None:
        if len(overrides) > 128 or any(
            not isinstance(name, str) or not name or len(name) > 64
            or not isinstance(value, dict) or set(value) != {"override", "connected"}
            or (value["override"] is not None and not isinstance(value["override"], bool))
            or not isinstance(value["connected"], bool)
            for name, value in overrides.items()
        ):
            raise ValueError("Invalid MCP session settings")
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        async with integration._mcp_reload_lock():
            restored = dict(integration.session_servers)
            incomplete = False
            for name, previous in overrides.items():
                enabled = previous["override"]
                connection = integration.server_connections.get(name)
                if previous["connected"] and not (connection and connection.initialized):
                    incomplete = True
                if enabled is None:
                    restored.pop(name, None)
                    continue
                config = restored.get(name) or integration.mcp_servers.get(name)
                if not isinstance(config, dict):
                    raise ValueError("MCP session setting is no longer available")
                restored[name] = {**config, "enabled": enabled}
            for name, previous in overrides.items():
                if not previous["connected"] and integration.server_connections.get(name):
                    try:
                        async with integration._server_connection_lock(name):
                            await integration._disconnect_mcp_server_unlocked(name)
                    except Exception:
                        incomplete = True
            integration.session_servers.clear()
            integration.session_servers.update(restored)
            for name, previous in overrides.items():
                if previous["override"] is None:
                    integration.mcp_servers.pop(name, None)
            integration._load_mcp_config()
            integration.mcp_servers.update(restored)
            if incomplete:
                raise RuntimeError("MCP connection state could not be fully restored")

    # === Hub ===

    async def get_hub_state(self) -> HubSnapshot:
        """Read hub plugin state via event_bus.get_service('hub_plugin').

        Pulls _identity (AgentRuntime-like with .identity/.agent_id/
        .is_coordinator) and _roster (list of dicts with identity/state/
        current_task/is_coordinator). If the hub plugin is not present
        (plugins not loaded, or hub disabled), returns an empty snapshot.
        """
        if self._event_bus is None:
            return HubSnapshot()
        try:
            hub = self._event_bus.get_service("hub_plugin")
        except Exception as e:
            logger.debug(f"event_bus.get_service(hub_plugin) error: {e}")
            return HubSnapshot()
        if hub is None:
            return HubSnapshot()
        try:
            identity_obj = getattr(hub, "_identity", None)
            roster = getattr(hub, "_roster", None) or []

            my_identity = ""
            my_agent_id = ""
            my_is_coordinator = False
            if identity_obj is not None:
                my_identity = getattr(identity_obj, "identity", "") or ""
                my_agent_id = getattr(identity_obj, "agent_id", "") or ""
                my_is_coordinator = bool(getattr(identity_obj, "is_coordinator", False))

            peers: list[HubPeer] = []
            for entry in roster:
                if not isinstance(entry, dict):
                    continue
                peers.append(
                    HubPeer(
                        identity=str(entry.get("identity", "") or ""),
                        state=str(entry.get("state", "") or ""),
                        current_task=str(entry.get("current_task", "") or ""),
                        is_coordinator=bool(entry.get("is_coordinator", False)),
                    )
                )

            device, remote = "", []
            try:
                device, remote = await hub.network_agent_rows()
            except Exception as e:
                logger.debug(f"hub network rows error: {e}")

            return HubSnapshot(
                my_identity=my_identity,
                my_agent_id=my_agent_id,
                my_is_coordinator=my_is_coordinator,
                peer_count=len(peers),
                roster=peers,
                device=device,
                remote=remote,
            )
        except Exception as e:
            logger.debug(f"get_hub_state error: {e}")
            return HubSnapshot()

    async def set_hub_participation(self, enabled: bool) -> dict[str, Any]:
        """Flip the hub plugin's solo mode, then rebuild the system prompt,
        whose hub sections render only on the mesh."""
        hub = None
        if self._event_bus is not None:
            try:
                hub = self._event_bus.get_service("hub_plugin")
            except Exception as e:
                logger.debug(f"event_bus.get_service(hub_plugin) error: {e}")
        if hub is None or not hasattr(hub, "set_solo"):
            raise ValueError("this agent runs no hub")
        await hub.set_solo(not enabled)

        llm = self._llm_service
        if llm is not None and hasattr(llm, "rebuild_system_prompt"):
            try:
                import inspect as _inspect

                result = llm.rebuild_system_prompt()
                if _inspect.isawaitable(result):
                    await result
            except Exception as e:
                logger.warning(f"rebuild_system_prompt error: {e}")
        logger.info(f"hub participation {'on' if enabled else 'off'} via state_service")
        return {"hub": enabled}

    # === Processing ===

    async def get_processing_state(self) -> ProcessingSnapshot:
        """Read LLM processing / queue / task / circuit breaker state.

        Sources:
          - llm_service.is_processing
          - llm_service.status_service: queue_size, queue_max,
            dropped_messages, circuit_breaker_state
          - llm_service.task_manager._background_tasks
        """
        try:
            is_processing = bool(getattr(self._llm_service, "is_processing", False))

            queue_size = 0
            queue_max = 0
            dropped_messages = 0
            circuit_state = "closed"
            status_service = getattr(self._llm_service, "status_service", None)
            if status_service is not None:
                try:
                    queue_size = int(getattr(status_service, "queue_size", 0) or 0)
                except (TypeError, ValueError):
                    queue_size = 0
                try:
                    queue_max = int(getattr(status_service, "queue_max", 0) or 0)
                except (TypeError, ValueError):
                    queue_max = 0
                try:
                    dropped_messages = int(
                        getattr(status_service, "dropped_messages", 0) or 0
                    )
                except (TypeError, ValueError):
                    dropped_messages = 0
                circuit_state = str(
                    getattr(status_service, "circuit_breaker_state", "closed")
                    or "closed"
                )

            bg_count = 0
            task_mgr = getattr(self._llm_service, "task_manager", None)
            if task_mgr is not None:
                tasks = getattr(task_mgr, "_background_tasks", None) or []
                try:
                    bg_count = len(tasks)
                except TypeError:
                    bg_count = 0

            operation_reader = getattr(
                self._llm_service, "get_active_operation_snapshot", None
            )
            operation_data = operation_reader() if callable(operation_reader) else {}
            if not isinstance(operation_data, dict):
                operation_data = {}

            return ProcessingSnapshot(
                is_processing=is_processing,
                current_processing_tokens=int(
                    getattr(self._llm_service, "current_processing_tokens", 0) or 0
                ),
                queue_size=queue_size,
                queue_max=queue_max,
                dropped_messages=dropped_messages,
                bg_tasks_count=bg_count,
                circuit_breaker_state=circuit_state,
                active_operation=ActiveOperationSnapshot.from_dict(operation_data),
            )
        except Exception as e:
            logger.debug(f"get_processing_state error: {e}")
            return ProcessingSnapshot()

    async def is_provider_available(self) -> bool:
        """Whether this process has a provider that can run a turn.

        An ACP profile counts: its harness runs the turns, so the provider
        slot stays empty. Raises when the LLM service is not there to ask, so
        a caller never reads "cannot tell" as "nothing is set up".
        """
        active = self._profile_manager.get_active_profile()
        if str(getattr(active, "provider", "")).lower() == "acp":
            return True
        return bool(self._llm_service.api_service.is_provider_available())

    # === System ===

    async def get_system_info(self) -> SystemInfoSnapshot:
        """Read daemon-level system info.

        cwd / git branch describe the daemon's working directory (which
        in attach mode is what the client wants to see). terminal session
        count is from the TmuxPlugin service (subprocess-based, not actual
        tmux). pid + uptime come from the process itself. Phase 4.5 step 7
        adds python/platform/architecture and command-registry counts so
        the /status modal renders the daemon's view in attach mode.
        """
        import os as _os
        import platform as _platform
        import time as _time
        from pathlib import Path as _Path

        try:
            cwd = str(_Path.cwd())
        except Exception as e:
            logger.debug(f"get_system_info: cwd lookup failed: {e}")
            cwd = ""
        git_branch = self._resolve_git_branch(cwd) if cwd else ""

        tmux_count = 0
        if self._event_bus is not None:
            try:
                tmux_plugin = self._event_bus.get_service("tmux_plugin")
            except Exception as e:
                logger.debug(f"event_bus.get_service(tmux_plugin) error: {e}")
                tmux_plugin = None
            if tmux_plugin is not None:
                sessions = getattr(tmux_plugin, "sessions", None) or {}
                try:
                    tmux_count = len(sessions)
                except TypeError:
                    tmux_count = 0

        try:
            daemon_pid = int(_os.getpid())
        except Exception:
            daemon_pid = 0
        try:
            uptime = float(_time.monotonic() - self._started_at)
        except Exception:
            uptime = 0.0

        # Phase 4.5 step 7: platform / interpreter / registry stats
        try:
            python_version = _platform.python_version()
        except Exception:
            python_version = ""
        try:
            platform_name = _platform.system()
        except Exception:
            platform_name = ""
        try:
            platform_arch = _platform.machine()
        except Exception:
            platform_arch = ""

        total_commands = 0
        enabled_commands = 0
        command_categories = 0
        if self._event_bus is not None:
            try:
                command_registry = self._event_bus.get_service("command_registry")
            except Exception:
                command_registry = None
            if command_registry is not None and hasattr(
                command_registry, "get_registry_stats"
            ):
                try:
                    stats = command_registry.get_registry_stats() or {}
                    total_commands = int(stats.get("total_commands", 0))
                    enabled_commands = int(stats.get("enabled_commands", 0))
                    command_categories = int(stats.get("categories", 0))
                except Exception as e:
                    logger.debug(f"command_registry stats error: {e}")

        plugin_count = 0
        if self._event_bus is not None:
            try:
                plugin_registry = self._event_bus.get_service("plugin_registry")
            except Exception:
                plugin_registry = None
            if plugin_registry is not None:
                try:
                    plugins = getattr(plugin_registry, "plugins", None)
                    if plugins is not None:
                        plugin_count = len(plugins)
                except Exception as e:
                    logger.debug(f"plugin_registry count error: {e}")

        voice_requested = voice_running = False
        voice_activity = {}
        if self._event_bus is not None:
            try:
                voice_plugin = self._event_bus.get_service("voice_plugin")
                voice = voice_plugin.status() if voice_plugin is not None else {}
                voice_requested = bool(voice.get("requested"))
                voice_running = bool(voice.get("running"))
                voice_activity = dict(voice.get("activity") or {})
                transcript = voice.get("last_transcript") or {}
                if voice_requested and transcript.get("text"):
                    voice_activity["heard"] = transcript["text"]
            except Exception as e:
                logger.debug(f"voice status error: {e}")

        startup_state, startup_error = (
            self._startup_status() if self._startup_status is not None else ("", "")
        )
        return SystemInfoSnapshot(
            cwd=cwd,
            git_branch=git_branch,
            tmux_sessions_count=tmux_count,
            daemon_pid=daemon_pid,
            daemon_uptime_seconds=uptime,
            python_version=python_version,
            platform_name=platform_name,
            platform_arch=platform_arch,
            total_commands=total_commands,
            enabled_commands=enabled_commands,
            command_categories=command_categories,
            plugin_count=plugin_count,
            voice_requested=voice_requested,
            voice_running=voice_running,
            voice_activity=voice_activity,
            startup_state=startup_state,
            startup_error=startup_error,
        )

    # === Command catalog ===

    async def list_commands(self) -> list[dict[str, Any]]:
        """Return the daemon's visible command registry in JSON-safe form.

        The browser must discover the same core and plugin commands as the
        terminal. Keep this projection here instead of duplicating command
        names in the web client, and deliberately use ``get_all_commands`` so
        hidden commands retain the registry's existing visibility rules.
        """
        if self._event_bus is None:
            return []
        try:
            registry = self._event_bus.get_service("command_registry")
        except Exception as exc:
            logger.debug("command registry lookup failed: %s", exc)
            return []
        if registry is None or not hasattr(registry, "get_all_commands"):
            return []

        try:
            commands = registry.get_all_commands()
        except Exception as exc:
            logger.debug("command catalog lookup failed: %s", exc)
            return []

        catalog: list[dict[str, Any]] = []
        for command in commands or []:
            name = str(getattr(command, "name", "") or "").strip()
            if not name:
                continue

            aliases = getattr(command, "aliases", ()) or ()
            if isinstance(aliases, str):
                aliases = [aliases]
            else:
                aliases = list(aliases)

            subcommands: list[dict[str, str]] = []
            for subcommand in getattr(command, "subcommands", ()) or ():
                sub_name = str(getattr(subcommand, "name", "") or "").strip()
                if not sub_name or getattr(subcommand, "terminal_only", False):
                    continue
                subcommands.append(
                    {
                        "name": sub_name,
                        "args": str(getattr(subcommand, "args", "") or ""),
                        "description": str(
                            getattr(subcommand, "description", "") or ""
                        ),
                    }
                )

            parameters: list[dict[str, Any]] = []
            for parameter in getattr(command, "parameters", ()) or ():
                parameter_name = str(getattr(parameter, "name", "") or "").strip()
                if not parameter_name:
                    continue
                parameter_data: dict[str, Any] = {
                    "name": parameter_name,
                    "type": str(getattr(parameter, "type", "") or ""),
                    "description": str(getattr(parameter, "description", "") or ""),
                    "required": bool(getattr(parameter, "required", False)),
                }
                choices = getattr(parameter, "choices", None) or ()
                if choices:
                    parameter_data["choices"] = [str(choice) for choice in choices]
                default = getattr(parameter, "default", None)
                if default is not None:
                    parameter_data["default"] = _json_safe_web_value(default)
                validation = getattr(parameter, "validation", None)
                if validation:
                    parameter_data["validation"] = str(validation)
                parameters.append(parameter_data)

            category = getattr(command, "category", "")
            category = getattr(category, "value", category)
            mode = getattr(command, "mode", "")
            mode = getattr(mode, "value", mode)
            catalog.append(
                {
                    "name": name,
                    "description": str(getattr(command, "description", "") or ""),
                    "aliases": [str(alias) for alias in aliases if str(alias)],
                    "category": str(category or ""),
                    "plugin": str(getattr(command, "plugin_name", "") or ""),
                    "icon": str(getattr(command, "icon", "") or ""),
                    "mode": str(mode or ""),
                    "enabled": bool(getattr(command, "enabled", True)),
                    "parameters": parameters,
                    "subcommands": subcommands,
                    "terminal_only": bool(getattr(command, "terminal_only", False)),
                }
            )
        from kollabor.panels import command_surface, panel_for_command, screen_label

        offered: list[dict[str, Any]] = []
        for entry in catalog:
            panel = panel_for_command(entry["name"])
            surfaces = command_surface(entry["mode"], panel, entry.pop("terminal_only"))
            if surfaces == "terminal":
                # A fullscreen terminal view with no web screen has nothing to
                # show here; the web palette never offers it (#2671, #2676).
                continue
            if panel:
                entry["panel"] = panel
                entry["screen"] = screen_label(panel)
            entry["surfaces"] = surfaces
            offered.append(entry)
        return offered

    # === Panels (kollabor.panels) ===

    async def get_panel(
        self, name: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Describe one panel; this service is the panel's ``ctx``."""
        from kollabor.panels import require_panel

        return await require_panel(name).describe(self, params or {})

    async def panel_action(
        self, name: str, action: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Run one panel action through the same functions the terminal calls."""
        from kollabor.panels import require_panel

        return await require_panel(name).act(self, action, payload or {})

    async def code_call(self, op: str, params: dict[str, Any]) -> dict[str, Any]:
        """Files, git and the terminal of this daemon's folder (``kollabor.code_service``)."""
        from kollabor import code_service

        event_bus = getattr(self, "_event_bus", None)
        if event_bus is not None:
            try:
                from kollabor.code_service import terminal
                from kollabor_tui.display_tap import resolve_tap

                tap = resolve_tap(event_bus)
                terminal.set_event_publisher(tap.publish if tap is not None else None)
            except Exception:
                logger.debug("could not connect terminal output to the attach stream", exc_info=True)

        answer = await code_service.call(op, params, settings=self._code_settings())
        if op == "folders" and answer.get("status") == 200:
            # Only an unambiguous delivered assignment to this identity may pick a worktree.
            # Git discovery still determines which paths are valid on this daemon's machine.
            try:
                hub = self._resolve_hub_plugin()
                identity = getattr(getattr(hub, "_identity", None), "identity", "")
                ledger = getattr(hub, "_task_ledger", None)
                if identity and ledger:
                    import asyncio
                    import os

                    records = await asyncio.to_thread(ledger.get_in_flight_dispatches_for_assignee, identity)
                    data = answer["body"]["data"]
                    available = {entry["path"] for entry in data["folders"]}
                    paths = [item.get("worktree") for item in records]
                    if paths and all(isinstance(path, str) and os.path.isabs(path) for path in paths):
                        assigned = {os.path.realpath(path) for path in paths}
                        if len(assigned) == 1 and assigned <= available:
                            data["default"] = next(iter(assigned))
            except Exception:
                logger.debug("could not determine assigned code folder", exc_info=True)
        return answer

    async def open_generated_artifact(self, media_id: str) -> bool:
        """Open a generated image through the daemon-owned API service."""
        api_service = getattr(self._llm_service, "api_service", None)
        opener = getattr(api_service, "open_generated_artifact", None)
        if not callable(opener):
            return False
        return bool(opener(media_id))

    # === Writes (phase 4) ===

    @staticmethod
    async def _apply_acp_effort(orchestrator: Any, effort: str) -> None:
        """Send an effort the harness advertises; otherwise raise with the choices."""
        from kollabor.llm.acp_orchestrator import option_values
        from kollabor_ai.acp_options import find_option

        options = orchestrator.advertised_config_options()
        option = find_option(options, "thought_level") or find_option(options, "effort")
        offered = option_values(option)
        if option is None or effort not in offered:
            raise ValueError(
                f"ACP harness does not offer effort {effort!r}; "
                f"available: {', '.join(offered) or 'none'}"
            )
        try:
            options = await orchestrator.set_config_option(str(option["id"]), effort, persist=False)
        except Exception as exc:
            raise ValueError(f"ACP harness rejected effort {effort!r}: {exc}") from None
        reported = next((o.get("currentValue") for o in options or [] if o.get("id") == option["id"]), None)
        if reported != effort:
            raise ValueError(f"ACP harness accepted effort {effort!r} but reports {reported!r}")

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
        """Activate a profile while no other activation changes the provider.

        Shares the LLM service's provider transition with ``/model`` so the
        selected profile and the request provider cannot end up on different
        profiles when two activations overlap (#585).
        """
        transition = getattr(self._llm_service, "provider_transition", None)
        async with transition() if callable(transition) else nullcontext():
            return await self._set_active_profile_serialized(
                name, persist=persist, persist_local=persist_local,
                reload_profile=reload_profile, model=model, effort=effort,
            )

    async def _set_active_profile_serialized(
        self,
        name: str,
        *,
        persist: bool = False,
        persist_local: bool = False,
        reload_profile: bool = False,
        model: str | None = None,
        effort: str | None = None,
    ) -> ProfileSnapshot:
        """Keep ACP profile activation and rollback with one lifecycle owner."""
        bus = getattr(self, "_event_bus", None)
        orchestrator = bus.get_service("acp_orchestrator") if bus else None
        transition = getattr(orchestrator, "transition", None)
        if callable(transition):
            if getattr(orchestrator, "conversation_transitioning", False) is True:
                raise ValueError("ACP conversation change is in progress; retry when ready")
            if (getattr(orchestrator, "transitioning", False) is True
                    and getattr(orchestrator, "transition_owned_by_current_task", False) is not True):
                raise ValueError("ACP startup or profile change is in progress; retry when ready")
            pm = self._profile_manager
            current = pm.get_active_profile() if pm is not None else None
            target = pm.get_profile(name) if pm is not None else None

            def is_acp(profile: Any) -> bool:
                provider = (profile.get_provider() if hasattr(profile, "get_provider")
                            else getattr(profile, "provider", ""))
                return str(provider).lower() == "acp"

            if is_acp(current) or is_acp(target) or (target is None and reload_profile):
                with transition():
                    return await self._set_active_profile_owned(
                        name, persist=persist, persist_local=persist_local,
                        reload_profile=reload_profile, model=model, effort=effort,
                    )
        return await self._set_active_profile_owned(
            name, persist=persist, persist_local=persist_local,
            reload_profile=reload_profile, model=model, effort=effort,
        )

    async def _set_active_profile_owned(
        self,
        name: str,
        *,
        persist: bool = False,
        persist_local: bool = False,
        reload_profile: bool = False,
        model: str | None = None,
        effort: str | None = None,
    ) -> ProfileSnapshot:
        """Switch the active LLM profile and trigger a provider reinitialize.

        Mirrors the legacy `/profile set` behavior from the old system command
        handler: delegates to profile_manager.set_active_profile, then
        re-initializes the request provider before returning. The write is
        not complete until the next request will use the selected profile.

        Args:
            name: Profile name registered in the profile manager.
            persist: If True, also persist the profile to config (mirrors
                the legacy --save flag). Default False for the common
                case (/profile set).
            persist_local: If True with persist, save to local project
                config instead of global (mirrors --save --local).
                Default False. Ignored when persist is False.
            model: Optional model id from `--model`, applied to the profile
                before activation.
            effort: Optional reasoning effort from `--effort`, same.

        Raises ValueError if the profile name is not registered.
        Returns a ProfileSnapshot of the new active profile on success.
        """
        if self._profile_manager is None:
            raise ValueError("profile manager not available")
        # A client may have created or edited this profile in config while the
        # daemon's registry was already running. Reload before activation when
        # the caller explicitly asks for a hot reload (setup/model updates).
        reloaded = False
        if reload_profile and hasattr(self._profile_manager, "reload"):
            try:
                self._profile_manager.reload()
                reloaded = True
            except Exception as e:
                logger.debug("profile reload before activation failed: %s", e)

        # OAuth tokens can be refreshed/replaced while the daemon is already
        # running. Reload that registry entry before activation so an existing
        # ``openai-oauth`` profile also picks up the new token and model.
        if (
            name == "openai-oauth"
            and not reloaded
            and hasattr(self._profile_manager, "reload")
        ):
            try:
                self._profile_manager.reload()
                reloaded = True
            except Exception as e:
                logger.debug("OAuth profile reload before activation failed: %s", e)

        target_profile = self._profile_manager.get_profile(name)
        if target_profile is None and not reloaded and hasattr(
            self._profile_manager, "reload"
        ):
            # A client may have created the profile in config after the
            # daemon's registry loaded (session-only OAuth login attaches
            # this way). Reload once before deciding the name is absent --
            # and before any orchestrator teardown below.
            try:
                self._profile_manager.reload()
                reloaded = True
            except Exception as e:
                logger.debug("profile reload before activation failed: %s", e)
            target_profile = self._profile_manager.get_profile(name)
        loadout = None
        if target_profile is None:
            # ``--llm`` may name a loadout (a preset of provider profile +
            # model + params) rather than a profile. Resolve it here, before
            # any orchestrator teardown: an unresolvable name must fail with
            # its own error while a running ACP harness stays untouched.
            from kollabor_ai.loadout_manager import (
                LoadoutManager,
                acp_loadout_model,
            )

            loadout, _suggestions = LoadoutManager(
                self._profile_manager
            ).resolve(name)
            if loadout is not None:
                name = loadout.provider_profile
                target_profile = self._profile_manager.get_profile(name)
        if target_profile is None:
            # Resolve-then-close: fail before the branches below close a
            # running harness. Same error vocabulary as the legacy /profile
            # handler.
            try:
                available = list(self._profile_manager.get_profile_names())
            except Exception:
                available = []
            raise ValueError(
                f"profile not found: {name!r}"
                + (f" (available: {', '.join(available)})" if available else "")
            )
        target_provider = (
            target_profile.get_provider()
            if hasattr(target_profile, "get_provider")
            else getattr(target_profile, "provider", "")
        )
        if effort:
            # --effort that the provider never sends fails the launch, not a log
            # line, and before anything switches: the daemon keeps its profile.
            from kollabor_ai.profile_manager import effort_unsupported_reason

            effort_provider = (
                target_profile.get_effort_provider()
                if hasattr(target_profile, "get_effort_provider")
                else target_provider
            )
            reason = effort_unsupported_reason(effort_provider, effort)
            if reason:
                raise ValueError(reason)
        current_profile = self._profile_manager.get_active_profile()
        current_provider = (
            current_profile.get_provider()
            if hasattr(current_profile, "get_provider")
            else getattr(current_profile, "provider", "")
        ) if current_profile is not None else ""
        event_bus = getattr(self, "_event_bus", None)
        orchestrator = (
            event_bus.get_service("acp_orchestrator")
            if event_bus else None
        )
        closed_harness = None

        previous_profile_name = getattr(current_profile, "name", None)
        previous_is_acp = str(current_provider).lower() == "acp"
        previous_acp_active = (
            previous_is_acp
            and orchestrator is not None
            and getattr(orchestrator, "active", False) is True
        )
        previous_runner = (
            getattr(orchestrator, "runner", None) if previous_acp_active else None
        )
        previous_acp_binding = getattr(previous_runner, "binding", None)
        previous_acp_conversation = (
            getattr(orchestrator, "binding_conversation_id", None)
            if previous_acp_active
            else None
        )
        previous_acp_loadout = (
            getattr(orchestrator, "_loadout_override", None)
            if previous_acp_active
            else None
        )
        activation_generation: int | None = None

        async def restore_previous_profile() -> bool:
            """Restore both the selected profile and its request runtime."""
            if current_profile is None or not previous_profile_name:
                return False
            if (
                activation_generation is None
                or self._profile_activation_generation != activation_generation
            ):
                return False
            try:
                active_profile = self._profile_manager.get_active_profile()
                if getattr(active_profile, "name", None) != name:
                    return False
                restored_active = self._profile_manager.set_active_profile(
                    previous_profile_name
                )
                if restored_active is False:
                    return False
                # The restoration now owns the selected profile too.
                self._profile_activation_generation += 1
                if previous_is_acp:
                    if previous_acp_active:
                        if orchestrator is None:
                            return False
                        await orchestrator.close()
                        orchestrator._loadout_override = previous_acp_loadout
                        if previous_acp_binding is not None and previous_acp_conversation:
                            orchestrator.save_binding_for(
                                previous_acp_conversation, previous_acp_binding
                            )
                        await orchestrator.start(
                            current_profile,
                            resume_conversation=(
                                previous_acp_conversation
                                if previous_acp_binding is not None
                                else None
                            ),
                        )
                    return True

                api_service = getattr(self._llm_service, "api_service", None)
                reinitialize = getattr(api_service, "reinitialize_provider", None)
                if callable(reinitialize):
                    return await reinitialize(current_profile) is not False
                return True
            except Exception as restore_error:
                logger.error(
                    "Could not restore previous profile after provider failure (%s)",
                    type(restore_error).__name__,
                )
                return False
        if loadout is not None and str(target_provider).lower() != "acp":
            # Layer the loadout preset onto the provider profile in memory
            # only: an attach/launch switch must never rewrite the user's
            # saved config fields. Explicit --model/--effort flags are
            # applied on top further down, mirroring the fresh-start path.
            layer: dict[str, Any] = {
                "save_to_config": False,
                "model": loadout.model,
            }
            if loadout.temperature is not None:
                layer["temperature"] = loadout.temperature
            from kollabor_ai.loadout_manager import loadout_sendable_effort

            layer_effort = loadout_sendable_effort(self._profile_manager, loadout)
            if layer_effort:
                layer["effort"] = layer_effort
            if loadout.max_tokens is not None:
                layer["max_tokens"] = loadout.max_tokens
            try:
                self._profile_manager.update_profile(name, **layer)
            except Exception as e:
                logger.warning(
                    "Failed to apply loadout %r (%s)",
                    loadout.name,
                    type(e).__name__,
                )
        if str(target_provider).lower() == "acp":
            if model:
                raise ValueError("ACP profile owns model settings")
            if orchestrator is None:
                raise ValueError("ACP profile unavailable: orchestrator is not running")
            loadout_model = (
                acp_loadout_model(loadout, target_profile)
                if loadout is not None else None
            )
            loadout_effort = loadout.effort if loadout is not None else ""
            harness_entry = bool(
                loadout is not None and loadout.implicit and not loadout_model
            )
            running_same = (
                loadout is None
                and str(current_provider).lower() == "acp"
                and current_profile is not None
                and getattr(current_profile, "name", None) == name
                and getattr(orchestrator, "active", False) is True
            )
            if running_same and effort:
                # Effort only, on the running harness: no restart.
                await self._apply_acp_effort(orchestrator, effort)
                ok = True
            else:
                previous = (
                    current_profile
                    if str(current_provider).lower() == "acp" and getattr(orchestrator, "active", False) is True
                    else None
                )
                prior_runner = getattr(orchestrator, "runner", None) if previous is not None else None
                prior_binding = prior_runner.binding if prior_runner else None
                prior_conversation = (
                    getattr(orchestrator, "binding_conversation_id", None)
                    if previous is not None else None
                )
                prior_loadout = getattr(orchestrator, "_loadout_override", None)

                async def restore_previous() -> bool:
                    """Put the previous harness back; False when it did not come back."""
                    # The rejected loadout never stays as an override, even with
                    # no previous harness to restart (#651).
                    orchestrator._loadout_override = prior_loadout if previous is not None else None
                    try:
                        await orchestrator.close()
                        if previous is not None:
                            if prior_binding is not None and prior_conversation:
                                orchestrator.save_binding_for(prior_conversation, prior_binding)
                            await orchestrator.start(
                                previous,
                                resume_conversation=prior_conversation if prior_binding is not None else None,
                            )
                    except Exception:
                        logger.error("previous ACP profile did not restart after a rejected activation")
                        return False
                    return True

                not_restarted = "; the previous harness could not be restarted and none is running"

                try:
                    await orchestrator.close()
                    if harness_entry:
                        # An implicit loadout names the harness executable
                        # itself: start bare and drop any stale override.
                        orchestrator._loadout_override = None
                        await orchestrator.start(target_profile)
                    elif loadout is not None:
                        await orchestrator.start(
                            target_profile,
                            loadout=(loadout_model, loadout_effort),
                        )
                    else:
                        await orchestrator.start(target_profile)
                except BaseException as exc:
                    restored = await restore_previous()
                    if not isinstance(exc, Exception):
                        raise
                    logger.error(
                        "ACP profile activation failed for %r (%s)",
                        name,
                        type(exc).__name__,
                    )
                    detail = str(exc) or type(exc).__name__
                    raise ValueError(
                        f"ACP profile {name!r} could not be activated ({detail}); verify its "
                        "adapter command and profile settings."
                        + ("" if restored else not_restarted)
                    ) from None
                if loadout is not None:
                    # Mirror LoadoutManager.activate(): confirm the harness
                    # actually applied the loadout before the provider
                    # profile is persisted.
                    try:
                        from kollabor_ai.acp_options import find_option

                        options = orchestrator.advertised_config_options()
                        model_opt = find_option(options, "model")
                        effort_opt = find_option(options, "thought_level") or find_option(options, "effort")
                        if loadout_model and (
                            not model_opt
                            or model_opt.get("currentValue") != loadout_model
                        ):
                            raise ValueError(
                                "ACP harness did not apply the Profile model"
                            )
                        if loadout_effort and (
                            not effort_opt
                            or effort_opt.get("currentValue") != loadout_effort
                        ):
                            raise ValueError(
                                "ACP harness did not apply the Profile effort"
                            )
                    except BaseException as exc:
                        # A rejected loadout restores the previous harness.
                        if not await restore_previous() and isinstance(exc, Exception):
                            raise ValueError(f"{exc}{not_restarted}") from None
                        raise
                if effort:
                    try:
                        await self._apply_acp_effort(orchestrator, effort)
                    except BaseException as exc:
                        # A rejected or cancelled effort restores the previous harness.
                        if not await restore_previous() and isinstance(exc, Exception):
                            raise ValueError(f"{exc}{not_restarted}") from None
                        raise
                ok = bool(self._profile_manager.set_active_profile(name))
        else:
            if str(current_provider).lower() == "acp" and orchestrator is not None:
                await orchestrator.close()
                closed_harness = orchestrator
            ok = bool(self._profile_manager.set_active_profile(name))
        if not ok and hasattr(self._profile_manager, "reload"):
            # OAuth login stores tokens before it asks the daemon to activate
            # ``openai-oauth``.  In attach mode the daemon's ProfileManager
            # was initialized before that token file existed, so the profile
            # is absent from its in-memory registry.  Refresh once before
            # reporting "profile not found"; this keeps session-only login
            # on the daemon-owned state path without persisting a default.
            try:
                if not reloaded:
                    self._profile_manager.reload()
                ok = bool(self._profile_manager.set_active_profile(name))
            except Exception as e:
                logger.debug("profile reload before activation failed: %s", e)
        if not ok:
            # Match the error vocabulary used by the legacy /profile handler.
            try:
                available = list(self._profile_manager.get_profile_names())
            except Exception:
                available = []
            raise ValueError(
                f"profile not found: {name!r}"
                + (f" (available: {', '.join(available)})" if available else "")
            )

        # The manager selection above is synchronous. Record ownership before
        # the next await so any older failed activation can detect that it is
        # stale without serializing all concurrent profile activations.
        self._profile_activation_generation += 1
        activation_generation = self._profile_activation_generation

        # --model / --effort ride on top of the selected profile. Applied
        # before the provider reinitialize below so the next turn uses them,
        # and never written to config -- a launch flag must not rewrite the
        # user's saved profile (spec R3 / invariant I5).
        if (model or effort) and str(target_provider).lower() != "acp":
            overrides: dict[str, Any] = {"save_to_config": False}
            if model:
                overrides["model"] = model
            if effort is not None:
                # "" is the model's own default: it clears an earlier pick.
                overrides["effort"] = effort
            try:
                if not self._profile_manager.update_profile(name, **overrides):
                    logger.warning(
                        "failed to apply overrides to profile %r: %s", name, overrides
                    )
            except Exception as e:
                logger.warning(
                    "Failed to apply overrides to profile %r (%s)",
                    name,
                    type(e).__name__,
                )

        profile = self._profile_manager.get_active_profile()

        # Phase 4.5: honor --save / --save --local by persisting the profile
        # to config. Mirrors the legacy path in application.py:187-192.
        if persist and profile is not None:
            try:
                if hasattr(self._profile_manager, "save_profile_values_to_config"):
                    # save_profile_values_to_config signature varies between
                    # builds; we pass keyword-only when supported.
                    import inspect as _inspect

                    save_fn = self._profile_manager.save_profile_values_to_config
                    try:
                        sig = _inspect.signature(save_fn)
                        if "local" in sig.parameters:
                            save_fn(profile, local=persist_local)
                        else:
                            save_fn(profile)
                    except (TypeError, ValueError):
                        save_fn(profile)
                    logger.info(
                        f"Saved profile {name!r} to config (local={persist_local})"
                    )
            except Exception as e:
                logger.warning(
                    "Failed to persist profile %r (%s)", name, type(e).__name__
                )

        # Mirror the legacy profile-switch path: reinitialize the provider
        # synchronously so a chat turn sent immediately after the RPC cannot
        # race the switch and use the previous provider/error state. Reload
        # native tools in the background because that work is independent of
        # provider selection.
        llm = self._llm_service
        if str(target_provider).lower() != "acp" and llm is not None and hasattr(llm, "api_service"):
            reinitialize = getattr(llm.api_service, "reinitialize_provider", None)
            if callable(reinitialize):
                try:
                    initialized = await reinitialize(profile)
                    if initialized is False:
                        raise RuntimeError("provider initialization returned false")
                except asyncio.CancelledError:
                    await restore_previous_profile()
                    raise
                except Exception as activation_error:
                    restored = await restore_previous_profile()
                    logger.warning(
                        "Provider reinitialization failed (%s; restored=%s)",
                        type(activation_error).__name__,
                        restored,
                    )
                    raise ProfileActivationError(
                        previous_profile_restored=restored
                    ) from None
            if hasattr(llm, "_load_native_tools") and hasattr(
                llm, "create_background_task"
            ):
                try:
                    llm.create_background_task(
                        lambda: llm._load_native_tools(),
                        name="reload_native_tools",
                    )
                except Exception as e:
                    logger.debug(f"reload_native_tools background task error: {e}")

        if closed_harness is not None:
            # Peer messages the closed harness still held are in the
            # conversation; one native turn answers them.
            try:
                await closed_harness.hand_over_to_native()
            except Exception as e:
                logger.warning(
                    "Could not hand buffered ACP messages to profile %r (%s)",
                    name,
                    type(e).__name__,
                )

        snapshot = self._overlay_acp_harness_state(
            self._profile_to_snapshot(profile, is_active=True)
        )
        from kollabor_tui.display_tap import publish_semantic
        publish_semantic(self._event_bus, "profile_changed", profile=snapshot.to_dict())
        return snapshot

    async def set_approval_mode(
        self, mode: str, persist: bool = True
    ) -> PermissionSnapshot:
        """Change the tool permission approval mode and return the new snapshot.

        Accepts the canonical enum names ("DEFAULT", "CONFIRM_ALL",
        "AUTO_APPROVE_EDITS", "TRUST_ALL") plus the aliases "strict"
        (-> CONFIRM_ALL) and "trust" (-> TRUST_ALL) so the RPC path
        matches what /permissions strict and /permissions trust already
        send. Case-insensitive.

        With persist=False the mode applies to this session only; the
        saved default in the config is left alone (a session start must
        never move a person's saved choice, #1111).

        Raises ValueError if the mode name is not recognized or the
        permission manager is not available.
        """
        from kollabor_events.permissions_models import ApprovalMode

        pm = self._permission_manager
        if pm is None and self._event_bus is not None:
            pm = self._event_bus.get_service("permission_manager")
        if pm is None:
            raise ValueError("permission manager not available")

        raw = (mode or "").strip()
        if not raw:
            raise ValueError("approval mode cannot be empty")

        alias_map = {
            "DEFAULT": ApprovalMode.DEFAULT,
            "CONFIRM_ALL": ApprovalMode.CONFIRM_ALL,
            "CONFIRMALL": ApprovalMode.CONFIRM_ALL,
            "STRICT": ApprovalMode.CONFIRM_ALL,
            "AUTO_APPROVE_EDITS": ApprovalMode.AUTO_APPROVE_EDITS,
            "AUTO": ApprovalMode.AUTO_APPROVE_EDITS,
            "TRUST_ALL": ApprovalMode.TRUST_ALL,
            "TRUST": ApprovalMode.TRUST_ALL,
            "TRUSTALL": ApprovalMode.TRUST_ALL,
        }
        enum_val = alias_map.get(raw.upper())
        if enum_val is None:
            raise ValueError(
                f"unknown approval mode: {mode!r} (expected DEFAULT, CONFIRM_ALL, AUTO_APPROVE_EDITS, or TRUST_ALL)"
            )

        pm.set_approval_mode(enum_val, persist=persist)
        # Re-read to build the new snapshot -- set_approval_mode may
        # persist side-effects (config save) that we want reflected.
        return await self.get_permission_state()

    # === Agents (phase 4.5) ===

    def _sync_bundle_scope(self, agent) -> None:
        """Sync the active agent's tool list to the tool executor's bundle scope.

        When an agent has a 'tools' field in agent.json, only those tools
        are allowed. When agent is None or has no tools field, all tools
        are allowed (legacy default).

        Tools that were dynamically granted mid-session (tool-load) but are
        not in the new agent's scope are revoked so the notify path fires
        and native schemas stay consistent (issue #203).
        """
        if self._llm_service is None:
            return
        tool_executor = getattr(self._llm_service, "tool_executor", None)
        if tool_executor is None:
            return
        if not hasattr(tool_executor, "set_bundle_scope"):
            return

        if agent is None:
            tool_executor.clear_bundle_scope()
            return

        tools = get_agent_tool_scope(agent)
        if tools is not None:
            self._revoke_tools_outside_scope(tools)
            tool_executor.set_bundle_scope(tools)
        else:
            tool_executor.clear_bundle_scope()

    def _revoke_tools_outside_scope(self, tools: List[str]) -> None:
        """Revoke granted tools that fall outside the given scope (issue #203).

        Compares the executor's live bundle scope with the new agent scope
        and fires inject_tool_revoke for each granted tool that is being
        dropped, so notifications render and native schemas refresh. The
        subsequent set_bundle_scope call enforces the same change; this
        method exists for the user-visible notification contract.
        """
        tool_executor = getattr(self._llm_service, "tool_executor", None)
        revoke = getattr(self._llm_service, "inject_tool_revoke", None)
        if tool_executor is None or not callable(revoke):
            return

        current_scope = getattr(tool_executor, "_bundle_tools", None)
        if current_scope is None:
            return
        new_scope = set(tools)
        removed = [t for t in current_scope if t not in new_scope]
        if not removed:
            return

        coro = LocalStateService._revoke_tools_async(self, revoke, removed)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # No loop is running (a sync caller): finish the revokes on a
            # private loop, so the thread's current loop is left as it was.
            private = asyncio.new_event_loop()
            try:
                private.run_until_complete(coro)
            finally:
                private.close()
            return
        task = loop.create_task(coro)
        # Keep a reference so the task is not garbage-collected.
        self._pending_revokes = getattr(self, "_pending_revokes", [])
        self._pending_revokes.append(task)

    async def _revoke_tools_async(self, revoke, removed: List[str]) -> None:
        for tool_name in removed:
            try:
                await revoke(tool_name, reason="agent scope changed")
            except Exception as e:
                logger.warning("inject_tool_revoke failed for %s: %s", tool_name, e)

    async def _revoke_all_granted_tools(self) -> None:
        """Revoke every dynamically granted tool before scope clears (issue #203).

        When the active agent is cleared the executor falls back to
        no-scope (all tools). Any tools granted mid-session would
        otherwise remain callable; revoke them so notifications fire and
        native schemas drop them.
        """
        tool_executor = getattr(self._llm_service, "tool_executor", None)
        revoke = getattr(self._llm_service, "inject_tool_revoke", None)
        if tool_executor is None or not callable(revoke):
            return
        current_scope = getattr(tool_executor, "_bundle_tools", None)
        if not current_scope:
            return
        for tool_name in list(current_scope):
            try:
                await revoke(tool_name, reason="agent cleared")
            except Exception as e:
                logger.warning("inject_tool_revoke failed for %s: %s", tool_name, e)

    def _agent_to_snapshot(
        self, agent: Any, *, is_active: bool = False
    ) -> AgentSnapshot:
        """Build an AgentSnapshot from an AgentRuntime (or Agent).

        Tolerates both the legacy Agent dataclass and the AgentRuntime
        wrapper -- they expose the same field names for the subset
        the snapshot needs.
        """
        if agent is None:
            return AgentSnapshot(name="", is_active=False)

        name = getattr(agent, "name", "") or ""
        description = getattr(agent, "description", "") or ""
        profile = getattr(agent, "profile", "") or ""
        source = getattr(agent, "source", "") or ""

        # default_skills: names list (always a list of strings)
        try:
            defaults = list(getattr(agent, "default_skills", []) or [])
        except Exception:
            defaults = []

        # active_skills: names list
        try:
            actives = list(getattr(agent, "active_skills", []) or [])
        except Exception:
            actives = []

        # available skills: from the agent's skills dict (keys)
        try:
            skills_dict = getattr(agent, "skills", {}) or {}
            availables = list(skills_dict.keys())
        except Exception:
            availables = []

        return AgentSnapshot(
            name=name,
            description=description,
            profile=profile,
            active_skills=actives,
            available_skills=availables,
            default_skills=defaults,
            is_active=is_active,
            source=source,
        )

    async def get_active_agent(self) -> AgentSnapshot:
        """Return the active agent as a snapshot, empty snapshot if none."""
        if self._agent_manager is None:
            return AgentSnapshot(name="", is_active=False)
        try:
            agent = self._agent_manager.get_active_agent()
        except Exception as e:
            logger.debug(f"get_active_agent error: {e}")
            return AgentSnapshot(name="", is_active=False)
        if agent is None:
            return AgentSnapshot(name="", is_active=False)
        return self._agent_to_snapshot(agent, is_active=True)

    async def list_agents(self) -> AgentListSnapshot:
        """List all registered agents with the active one marked."""
        if self._agent_manager is None:
            return AgentListSnapshot(active="", agents=[])
        try:
            agents = self._agent_manager.list_agents() or []
        except Exception as e:
            logger.debug(f"list_agents error: {e}")
            agents = []
        try:
            active_name = getattr(self._agent_manager, "_active_agent_name", "") or ""
        except Exception:
            active_name = ""
        snapshots = [
            self._agent_to_snapshot(
                a, is_active=(getattr(a, "name", "") == active_name)
            )
            for a in agents
        ]
        return AgentListSnapshot(active=active_name, agents=snapshots)

    async def set_agent(self, name: str) -> AgentSnapshot:
        """Switch the active agent by name, rebuild the system prompt.

        Mirrors the existing /agent set behavior in kollabor/commands/
        system_commands/handlers/agent_actions.py: calls
        agent_manager.set_active_agent, then llm_service.rebuild_system_prompt
        so the new agent's prompt + default skills take effect without
        a restart.

        Raises ValueError if the agent name is not registered.
        """
        if self._agent_manager is None:
            raise ValueError("agent manager not available")
        if not name or not isinstance(name, str):
            raise ValueError("agent name is required")
        name = name.strip()
        if not name:
            raise ValueError("agent name is required")

        ok = bool(self._agent_manager.set_active_agent(name))
        if not ok:
            try:
                available = list(self._agent_manager.get_agent_names())
            except Exception:
                available = []
            raise ValueError(
                f"agent not found: {name!r}"
                + (f" (available: {', '.join(available)})" if available else "")
            )

        # Rebuild system prompt so the new agent's prompt + default skills
        # take effect for the NEXT turn. Mirrors agent_actions.py.
        llm = self._llm_service
        if llm is not None and hasattr(llm, "rebuild_system_prompt"):
            try:
                result = llm.rebuild_system_prompt()
                # rebuild_system_prompt may be sync or async depending on impl.
                # Await only if it returned a coroutine.
                import asyncio as _aio
                import inspect as _inspect

                if _inspect.iscoroutine(result):
                    await result
                elif _aio.isfuture(result):
                    await result
            except Exception as e:
                logger.warning(f"rebuild_system_prompt error: {e}")

        agent = self._agent_manager.get_active_agent()

        # Sync bundle scope to tool executor
        self._sync_bundle_scope(agent)

        return self._agent_to_snapshot(agent, is_active=True)

    async def reload_agent(self, name: str) -> AgentSnapshot:
        """Reload the active agent's definition without changing its prompt."""
        if self._agent_manager is None:
            raise ValueError("agent manager not available")
        active = self._agent_manager.get_active_agent()
        if active is None or getattr(active, "name", "") != name:
            raise ValueError(f"agent is not active: {name!r}")

        self._agent_manager._reload_agent(name)
        agent = self._agent_manager.get_active_agent()
        if agent is None:
            raise ValueError(f"agent not found after reload: {name!r}")
        self._sync_bundle_scope(agent)
        return self._agent_to_snapshot(agent, is_active=True)

    async def clear_agent(self) -> AgentSnapshot:
        """Clear the active agent and rebuild the system prompt.

        Returns the snapshot of the agent that was cleared (or an empty
        snapshot if none was active). After clearing, the next turn
        uses the default system prompt.
        """
        if self._agent_manager is None:
            return AgentSnapshot(name="", is_active=False)
        try:
            previous = self._agent_manager.get_active_agent()
        except Exception:
            previous = None
        self._agent_manager.clear_active_agent()

        # Clear bundle scope when agent is cleared. Dynamically granted
        # tools are revoked first so the notify path fires (issue #203);
        # clearing to no-scope alone would silently keep them callable.
        await self._revoke_all_granted_tools()
        self._sync_bundle_scope(None)

        llm = self._llm_service
        if llm is not None and hasattr(llm, "rebuild_system_prompt"):
            try:
                import asyncio as _aio
                import inspect as _inspect

                result = llm.rebuild_system_prompt()
                if _inspect.iscoroutine(result):
                    await result
                elif _aio.isfuture(result):
                    await result
            except Exception as e:
                logger.warning(f"rebuild_system_prompt error: {e}")

        return self._agent_to_snapshot(previous, is_active=False)

    # === Skills (phase 4.5) ===

    def _skill_to_info(self, skill: Any, *, active: bool = False) -> SkillInfo:
        """Build a SkillInfo from a Skill dataclass."""
        content = getattr(skill, "content", "") or ""
        return SkillInfo(
            name=getattr(skill, "name", "") or "",
            description=getattr(skill, "description", "") or "",
            active=active,
            source=getattr(skill, "source", "") or "",
            content_length=len(content),
        )

    async def list_skills(self, agent_name: str = "") -> SkillListSnapshot:
        """List skills for an agent (active agent if name is empty)."""
        if self._agent_manager is None:
            return SkillListSnapshot(agent_name="", skills=[])

        target_name = (agent_name or "").strip()
        agent: Any
        if target_name:
            agent = self._agent_manager.get_agent(target_name)
            if agent is None:
                return SkillListSnapshot(agent_name=target_name, skills=[])
        else:
            agent = self._agent_manager.get_active_agent()
            if agent is None:
                return SkillListSnapshot(agent_name="", skills=[])
            target_name = getattr(agent, "name", "") or ""

        # Build the skill list from agent.skills (Dict[str, Skill])
        try:
            skills_dict = getattr(agent, "skills", {}) or {}
            active_set = set(getattr(agent, "active_skills", []) or [])
        except Exception:
            skills_dict = {}
            active_set = set()

        infos: list[SkillInfo] = []
        for skill_name, skill in skills_dict.items():
            infos.append(self._skill_to_info(skill, active=(skill_name in active_set)))

        return SkillListSnapshot(agent_name=target_name, skills=infos)

    async def _inject_skill_content(
        self, skill_name: str, content: str, *, activate: bool
    ) -> None:
        """Inject a skill activation/deactivation marker into the conversation.

        When a skill is loaded, the agent needs to be told (as a new
        conversation turn) that a skill is now active, otherwise it
        has no way to know about the skill's instructions. This mirrors
        the existing pattern in /skills load which calls
        llm_service._add_conversation_message() directly, but we route
        through the canonical primitive and acquire the hub plugin's
        history lock (if present) to avoid racing hub message injection.
        """
        llm = self._llm_service
        if llm is None:
            return

        verb = "loaded" if activate else "unloaded"
        header = f"[skill {verb}: {skill_name}]"
        if activate and content:
            body = f"{header}\n\n{content}"
        else:
            body = header

        # Prefer the canonical inject_system_message primitive if present.
        inject_fn = getattr(llm, "inject_system_message", None)

        # Acquire the hub plugin's lock if available so we don't race hub
        # message injection (phase 4.5 inventory: hub.plugin:1777 appends
        # with _history_lock held; any new injection path that doesn't
        # take the same lock can interleave frames).
        hub_lock = None
        if self._event_bus is not None:
            try:
                hub_plugin = self._event_bus.get_service("hub_plugin")
                if hub_plugin is not None:
                    hub_lock = getattr(hub_plugin, "_history_lock", None)
            except Exception:
                hub_lock = None

        async def _do_inject() -> None:
            if inject_fn is not None:
                try:
                    result = inject_fn(body, subtype="skill_activation")
                    import inspect as _inspect

                    if _inspect.iscoroutine(result):
                        await result
                    return
                except Exception as e:
                    logger.debug(f"inject_system_message failed: {e}")

            # Fallback: direct append to conversation_history. This path
            # is exercised only if the daemon's llm_service doesn't expose
            # inject_system_message (older builds, test harnesses).
            history = getattr(llm, "conversation_history", None)
            if history is None:
                return
            try:
                from kollabor_events.data_models import ConversationMessage

                history.append(
                    ConversationMessage(
                        role="user",
                        content=body,
                        metadata={
                            "skill_activation": skill_name,
                            "subtype": "skill_activation",
                        },
                    )
                )
            except Exception as e:
                logger.debug(f"conversation_history append failed: {e}")

        if hub_lock is not None:
            async with hub_lock:
                await _do_inject()
        else:
            await _do_inject()

    async def activate_skill(self, name: str) -> SkillListSnapshot:
        """Load a skill on the active agent and inject its content."""
        if self._agent_manager is None:
            raise ValueError("agent manager not available")
        if not name or not isinstance(name, str):
            raise ValueError("skill name is required")
        name = name.strip()
        if not name:
            raise ValueError("skill name is required")

        agent = self._agent_manager.get_active_agent()
        if agent is None:
            raise ValueError("no active agent to load skill onto")

        skills_dict = getattr(agent, "skills", {}) or {}
        if name not in skills_dict:
            available = list(skills_dict.keys())
            raise ValueError(
                f"skill not found on active agent: {name!r}"
                + (f" (available: {', '.join(available)})" if available else "")
            )

        # load_skill is sync on AgentRuntime proxy. Returns bool.
        try:
            ok = bool(agent.load_skill(name))
        except Exception as e:
            raise ValueError(f"failed to load skill {name!r}: {e}") from e
        if not ok:
            raise ValueError(f"failed to load skill {name!r}")

        # Inject the skill content so the agent is aware of the skill.
        skill = skills_dict.get(name)
        content = getattr(skill, "content", "") if skill is not None else ""
        await self._inject_skill_content(name, content, activate=True)

        return await self.list_skills()

    async def deactivate_skill(self, name: str) -> SkillListSnapshot:
        """Unload a skill from the active agent and inject a marker."""
        if self._agent_manager is None:
            raise ValueError("agent manager not available")
        if not name or not isinstance(name, str):
            raise ValueError("skill name is required")
        name = name.strip()
        if not name:
            raise ValueError("skill name is required")

        agent = self._agent_manager.get_active_agent()
        if agent is None:
            raise ValueError("no active agent to unload skill from")

        active_set = set(getattr(agent, "active_skills", []) or [])
        if name not in active_set:
            raise ValueError(f"skill not active: {name!r}")

        try:
            ok = bool(agent.unload_skill(name))
        except Exception as e:
            raise ValueError(f"failed to unload skill {name!r}: {e}") from e
        if not ok:
            raise ValueError(f"failed to unload skill {name!r}")

        await self._inject_skill_content(name, "", activate=False)

        return await self.list_skills()

    # === System prompt (phase 4.5) ===

    async def get_system_prompt(self) -> SystemPromptSnapshot:
        """Return the currently active rendered system prompt."""
        llm = self._llm_service
        if llm is None:
            return SystemPromptSnapshot(source="default", content="", size_chars=0)

        # llm_service.get_current_system_prompt / system_prompt attribute
        # varies by build. Try several known shapes.
        content = ""
        source = "default"
        path = ""
        try:
            if hasattr(llm, "get_current_system_prompt"):
                result = llm.get_current_system_prompt()
                import inspect as _inspect

                if _inspect.iscoroutine(result):
                    content = str(await result) or ""
                else:
                    content = str(result) or ""
            elif hasattr(llm, "system_prompt"):
                content = str(getattr(llm, "system_prompt", "") or "")
        except Exception as e:
            logger.debug(f"get_system_prompt read error: {e}")
            content = ""

        if not content:
            # LLMCoordinator exposes neither shape - its prompt builder keeps
            # the prompt as the leading system message in the conversation, so
            # read it from there rather than reporting an empty prompt.
            try:
                for message in getattr(llm, "conversation_history", None) or []:
                    role = getattr(message, "role", None) or (
                        message.get("role") if isinstance(message, dict) else None
                    )
                    if role != "system":
                        break
                    body = getattr(message, "content", None) or (
                        message.get("content") if isinstance(message, dict) else ""
                    )
                    content = str(body or "")
                    break
            except Exception as e:
                logger.debug(f"get_system_prompt history fallback error: {e}")

        # Determine source via known attributes.
        try:
            if getattr(llm, "_cli_system_prompt_file", None):
                source = "file"
                path = str(llm._cli_system_prompt_file)
            elif getattr(llm, "_system_prompt_source", "") == "env":
                source = "env"
            elif self._agent_manager is not None:
                active = self._agent_manager.get_active_agent()
                if active is not None and getattr(active, "system_prompt", ""):
                    source = "agent"
        except Exception:
            pass

        return SystemPromptSnapshot(
            source=source,
            path=path,
            content=content,
            size_chars=len(content),
            rendered_tags=[],
        )

    async def set_system_prompt(
        self, content: str, *, source: str = "file", path: str = ""
    ) -> SystemPromptSnapshot:
        """Install a new system prompt on the daemon.

        Expects the caller to have already read the file content in the
        client's cwd. The daemon does not touch the filesystem here.
        """
        if content is None:
            raise ValueError("system prompt content is required")
        if not isinstance(content, str):
            raise ValueError(
                f"system prompt content must be a string, got {type(content).__name__}"
            )
        # Sanity limit: 1 MB. A legitimate system prompt is under 100 KB.
        MAX_SIZE = 1_048_576
        if len(content) > MAX_SIZE:
            raise ValueError(
                f"system prompt too large: {len(content)} bytes (max {MAX_SIZE})"
            )
        if not content.strip():
            raise ValueError("system prompt content is empty")

        llm = self._llm_service
        if llm is None:
            raise ValueError("llm service not available")

        # Install via the known llm_service surface. We try several shapes
        # because the exact API varies by build.
        installed = False
        try:
            if hasattr(llm, "set_system_prompt_content"):
                result = llm.set_system_prompt_content(content)
                import inspect as _inspect

                if _inspect.iscoroutine(result):
                    await result
                installed = True
        except Exception as e:
            logger.debug(f"set_system_prompt_content error: {e}")
        if not installed:
            try:
                if hasattr(llm, "system_prompt"):
                    llm.system_prompt = content
                    installed = True
            except Exception as e:
                logger.debug(f"system_prompt assign error: {e}")
        if not installed:
            # Last resort: poke into conversation history's system message
            # directly. If even that fails, surface the error.
            raise ValueError("llm_service does not expose a way to set system prompt")

        # Rebuild the system prompt so the conversation reflects the change.
        if hasattr(llm, "rebuild_system_prompt"):
            try:
                import asyncio as _aio
                import inspect as _inspect

                result = llm.rebuild_system_prompt()
                if _inspect.iscoroutine(result):
                    await result
                elif _aio.isfuture(result):
                    await result
            except Exception as e:
                logger.debug(f"rebuild_system_prompt error after set: {e}")

        return SystemPromptSnapshot(
            source=source,
            path=path,
            content=content,
            size_chars=len(content),
            rendered_tags=[],
        )

    # === Contexts (phase 4.5 step 6) ===

    def set_context_identity(self, identity: str) -> None:
        """Set the identity used to pick the context persistence file.

        Called by the hub plugin after it assigns a gem name, so the
        context registry uses a stable per-daemon filename
        (for example, ``contexts/jarvis.json`` under the active hub dir) instead of the
        pid-based fallback. Safe to call multiple times -- only the
        FIRST call that arrives before the registry is created has
        an effect. After the registry exists, changing identity
        would orphan the on-disk file, so subsequent calls are
        ignored with a debug log.
        """
        if not isinstance(identity, str) or not identity.strip():
            return
        identity = identity.strip()
        if self._context_registry is not None:
            logger.debug(
                "set_context_identity: registry already created with identity=%s, ignoring new identity=%s",
                self._context_identity,
                identity,
            )
            return
        self._context_identity = identity
        logger.info(f"state: context identity set to {identity!r}")

    def _get_or_create_registry(self) -> ContextRegistry:
        """Return the ContextRegistry, creating it on first access.

        Lazy initialization so tests and code paths that never touch
        contexts don't pay the cost of building the registry + loading
        from disk. The registry needs a reference to llm_service for
        its snapshot-and-swap operations, which is already held.
        """
        if self._context_registry is None:
            if self._llm_service is None:
                raise ValueError("cannot create context registry without llm_service")
            self._context_registry = ContextRegistry(
                self._llm_service,
                identity=self._context_identity,
            )
        return self._context_registry

    async def list_contexts(
        self, *, include_archived: bool = False
    ) -> ContextListSnapshot:
        """Delegate to the registry."""
        reg = self._get_or_create_registry()
        return reg.list_all(include_archived=include_archived)

    async def get_active_context(self) -> ConversationContext:
        """Return the currently live context snapshot."""
        reg = self._get_or_create_registry()
        ctx = reg.get_context(reg.get_active_name())
        if ctx is None:
            # Shouldn't happen -- registry always has at least main.
            raise ValueError(
                f"active context not found in registry: {reg.get_active_name()!r}"
            )
        return ctx

    async def create_context(
        self,
        name: str,
        *,
        profile_name: str = "",
        agent_name: str = "",
        system_prompt: str = "",
    ) -> ConversationContext:
        """Delegate to the registry.

        Raises ValueError on empty/duplicate/invalid name -- the
        handler catches these and returns an error envelope.
        """
        reg = self._get_or_create_registry()
        return await reg.create(
            name,
            profile_name=profile_name,
            agent_name=agent_name,
            system_prompt=system_prompt,
        )

    async def attach_to_context(self, name: str) -> ConversationContext:
        """Delegate to the registry.

        On success, also rebuilds the system prompt so the switched
        context's prompt takes effect for the next turn. Mirrors the
        pattern in set_active_profile / set_agent.
        """
        reg = self._get_or_create_registry()
        ctx = await reg.attach_to(name)

        # Rebuild the system prompt so the context's profile/agent
        # changes propagate to the next turn. Best-effort; errors
        # don't roll back the switch.
        llm = self._llm_service
        if llm is not None and hasattr(llm, "rebuild_system_prompt"):
            try:
                import asyncio as _aio
                import inspect as _inspect

                result = llm.rebuild_system_prompt()
                if _inspect.iscoroutine(result):
                    await result
                elif _aio.isfuture(result):
                    await result
            except Exception as e:
                logger.warning(
                    f"rebuild_system_prompt after context switch failed: {e}"
                )

        return ctx

    async def archive_context(self, name: str) -> ConversationContext:
        """Delegate to the registry."""
        reg = self._get_or_create_registry()
        return await reg.archive(name)

    # === Session management (phase 4.5 step 7) ===

    def _active_acp_profile(self) -> Any:
        pm = self._profile_manager
        current = pm.get_active_profile() if pm is not None else None
        provider = (current.get_provider() if hasattr(current, "get_provider")
                    else getattr(current, "provider", ""))
        return current if str(provider).lower() == "acp" else None

    def _conversation_uses_acp(self, acp: Any) -> bool:
        return bool(acp is not None and (getattr(acp, "active", False) is True or self._active_acp_profile()))

    async def _restore_conversation_acp(self, acp: Any, conversation_id: str | None = None) -> None:
        current = self._active_acp_profile()
        selected = getattr(acp, "_selected_profile", None)
        if current is not None and (selected is None or selected.name != current.name):
            await acp.start(current, resume_conversation=conversation_id)
        elif conversation_id is None:
            await acp.restore()
        else:
            await acp.restore(conversation_id)
        if getattr(acp, "active", False) is not True:
            raise ValueError("ACP harness did not reopen; retry the conversation change")

    @asynccontextmanager
    async def _conversation_ownership(self, action: str):
        bus = getattr(self, "_event_bus", None)
        acp = bus.get_service("acp_orchestrator") if bus else None
        transition = getattr(acp, "transition", None)
        if acp is None and self._active_acp_profile() is not None:
            raise ValueError(ACP_HARNESS_UNAVAILABLE)
        if callable(transition) and getattr(acp, "transitioning", False) is True:
            raise ValueError(ACP_CONVERSATION_BUSY)
        changed = False
        llm_transition = getattr(self._llm_service, "conversation_transition", None)
        fence_context = llm_transition() if callable(llm_transition) else _async_nullcontext()

        async with fence_context as mark_revision:
            def mark_changed() -> None:
                nonlocal changed
                changed = True
                if callable(mark_revision):
                    mark_revision()

            with transition() if callable(transition) else nullcontext():
                uses_acp = self._conversation_uses_acp(acp)
                if callable(transition):
                    acp._conversation_transition = True
                try:
                    yield acp, uses_acp, mark_changed
                except BaseException:
                    if changed and uses_acp:
                        try:
                            await acp.close()
                        except BaseException as cleanup_exc:
                            logger.warning("ACP conversation cleanup failed (%s)", type(cleanup_exc).__name__)
                        if hasattr(acp, "startup_error"):
                            acp.startup_error = f"Conversation {action} did not complete; retry."
                    raise
                finally:
                    if callable(transition):
                        acp._conversation_transition = False

    async def restart_agent(self) -> dict[str, Any]:
        """Restart this detached agent on the installed code, same conversation (#968)."""
        hub = self._event_bus.get_service("hub_plugin") if self._event_bus is not None else None
        if hub is None or not hasattr(hub, "restart_in_place"):
            raise ValueError("this agent is not on a hub, so it cannot restart itself")
        return await hub.restart_in_place()

    async def restart_session(self) -> ConversationSnapshot:
        async with self._conversation_ownership("restart") as (acp, uses_acp, mark_changed):
            return await self._restart_session_owned(acp, uses_acp, mark_changed)

    async def _restart_session_owned(
        self, acp: Any, uses_acp: bool, mark_changed: Callable[[], None]
    ) -> ConversationSnapshot:
        """Clear the live conversation and rebuild the system prompt.

        Mirrors kollabor/commands/system_commands/handlers/system.py
        handle_new: clears conversation_manager, re-initializes
        llm_service conversation, and returns the post-restart snapshot.

        Used by /new (and /clear) in both local and attach mode.

        Raises:
            ValueError: if llm_service is not available.
        """
        llm = self._llm_service
        if llm is None:
            raise ValueError("llm service not available")
        # Best-effort: save current conversation before clearing.
        conv_mgr = getattr(llm, "conversation_manager", None)
        if conv_mgr is not None:
            mark_changed()
            try:
                conv_mgr.clear_conversation()
                self._move_history_to(conv_mgr.current_session_id)
            except Exception as e:
                if uses_acp:
                    raise ValueError(f"could not clear conversation: {e}") from e
                logger.debug(f"restart_session: clear_conversation error: {e}")

        # Re-initialize conversation (clears history, rebuilds system prompt).
        # The method is async in llm_coordinator.
        if hasattr(llm, "_initialize_conversation"):
            mark_changed()
            try:
                import asyncio as _aio
                import inspect as _inspect

                result = llm._initialize_conversation()
                if _inspect.iscoroutine(result):
                    await result
                elif _aio.isfuture(result):
                    await result
            except Exception as e:
                if uses_acp:
                    raise ValueError(f"could not initialize conversation: {e}") from e
                logger.warning(f"restart_session: _initialize_conversation failed: {e}")
            conv_logger = getattr(conv_mgr, "conversation_logger", None)
            if conv_logger is not None:
                try:
                    await conv_logger.log_conversation_start()
                except Exception as e:
                    logger.warning(f"restart_session: conversation start not written to history: {e}")

        # Return a fresh conversation snapshot.
        if uses_acp:
            await self._restore_conversation_acp(acp)
        snapshot = await self.get_conversation()
        self._publish_chat_stream_reset()
        return snapshot

    def _move_history_to(self, session_id: str) -> None:
        """Point the history file and the model connection at the chat that is open now.

        The conversation manager, the file writer and the model connection each keep the
        id. When they differ, messages go to another chat's file (#26, #3592).
        """
        llm = self._llm_service
        conv_mgr = getattr(llm, "conversation_manager", None)
        conv_logger = getattr(conv_mgr, "conversation_logger", None) or getattr(
            llm, "conversation_logger", None
        )
        if conv_logger is not None and hasattr(conv_logger, "reset_session"):
            conv_logger.reset_session(session_id)
        api_service = getattr(llm, "api_service", None) or getattr(
            llm, "api_communication_service", None
        )
        if api_service is not None and hasattr(api_service, "set_session_id"):
            api_service.set_session_id(session_id)

    def _publish_chat_stream_reset(self) -> None:
        """Tell connected clients to fetch a snapshot after the conversation changes."""
        chat_stream = getattr(self, "chat_stream", None)
        publish_reset = getattr(chat_stream, "publish_conversation_reset", None)
        conversation_uid = self.get_conversation_uid()
        if (
            callable(publish_reset)
            and isinstance(conversation_uid, str)
            and conversation_uid
        ):
            publish_reset()

    # === MCP writes (phase 4.5 step 7) ===

    def _mcp_manager(self) -> Any:
        """Create a fresh MCPManager instance.

        MCPManager is stateless -- it wraps a settings file path and all
        operations re-read/re-write the file. Creating one per call is
        cheaper than holding a reference on the state service.
        """
        from kollabor_agent import MCPManager

        return MCPManager()

    @staticmethod
    def _enable_mcp_session_unlocked(integration: Any, name: str) -> None:
        load_config = getattr(integration, "_load_mcp_config", None)
        if callable(load_config):
            load_config()
        apply_overrides = getattr(integration, "apply_session_servers", None)
        if callable(apply_overrides):
            apply_overrides()
        known = name in integration.mcp_servers
        configured = getattr(integration, "configured_server", None)
        if not known and not (callable(configured) and configured(name) is not None):
            raise ValueError(f"MCP server {name!r} is not configured")
        integration.session_servers[name] = {**integration.session_servers.get(name, {}), "enabled": True}

    async def enable_mcp_server(self, name: str, *, persist: bool = True) -> McpSnapshot:
        """Enable an MCP server persistently or for this daemon only."""
        if persist:
            mgr = self._mcp_manager()
            result = await run_mcp_mutation(mgr.enable_server, name)
            if not result.get("success"):
                err = result.get("error") or f"failed to enable MCP server {name!r}"
                raise ValueError(err)
        else:
            integration = getattr(self._llm_service, "mcp_integration", None)
            if integration is None:
                raise ValueError("MCP integration is not available")
            async with integration._mcp_reload_lock():
                self._enable_mcp_session_unlocked(integration, name)
        logger.info("MCP server %r enabled via state_service (persist=%s)", name, persist)
        return await self.get_mcp_state()

    async def disable_mcp_server(self, name: str) -> McpSnapshot:
        """Disable an MCP server by flipping `enabled = False` in the settings file.

        Phase 4.5 step 7: no hot-unload -- caller surfaces "restart to
        apply" in the success message.
        """
        mgr = self._mcp_manager()
        result = await run_mcp_mutation(mgr.disable_server, name)
        if not result.get("success"):
            err = result.get("error") or f"failed to disable MCP server {name!r}"
            raise ValueError(err)
        logger.info(f"MCP server {name!r} disabled via state_service")
        return await self.get_mcp_state()

    async def disconnect_mcp_server(self, name: str) -> McpSnapshot:
        """Disconnect an MCP server from this daemon without saving settings."""
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        await integration.disconnect_mcp_server(name)
        logger.info("MCP server %r disconnected for this session", name)
        return await self.get_mcp_state()

    async def disconnect_mcp_identity(self, name: str, identity: str, scope: str, operation_id: str) -> str:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        return await integration.disconnect_mcp_identity(name, identity, scope, operation_id)

    async def connect_mcp_server(self, name: str) -> McpSnapshot:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        await self.enable_mcp_server(name, persist=False)
        if not self._mcp_enabled():
            if not hasattr(integration, "start_errors"):
                integration.start_errors = {}
            integration.start_errors[name] = (
                "MCP is switched off for this agent. Its switch is in Settings > Plugins > MCP."
            )
            return await self.get_mcp_state()
        await integration.connect_mcp_server(name)
        return await self.get_mcp_state()

    async def access_mcp_primitive(self, name: str, action: str, inputs: dict[str, Any]) -> dict[str, Any]:
        integration = getattr(self._llm_service, "mcp_integration", None)
        connection = getattr(integration, "server_connections", {}).get(name)
        if connection is None or not connection.initialized:
            raise ValueError("MCP server is not connected")
        actions = {
            "list_resources": ("resources", ()),
            "list_resource_templates": ("resources", ()),
            "list_prompts": ("prompts", ()),
        }
        if action == "read_resource":
            uri = inputs.get("uri")
            if not isinstance(uri, str) or not uri or len(uri) > 4096:
                raise ValueError("Invalid resource URI")
            capability, args = "resources", (uri,)
        elif action == "get_prompt":
            prompt, arguments = inputs.get("name"), inputs.get("arguments", {})
            if not isinstance(prompt, str) or not prompt or len(prompt) > 256:
                raise ValueError("Invalid prompt name")
            if not isinstance(arguments, dict) or len(arguments) > 32 or any(
                not isinstance(key, str) or not key or len(key) > 128
                or not isinstance(value, str) or len(value) > 8192
                for key, value in arguments.items()
            ):
                raise ValueError("Invalid prompt arguments")
            capability, args = "prompts", (prompt, arguments)
        elif action in actions:
            capability, args = actions[action]
        else:
            raise ValueError("Unsupported MCP operation")
        operation = getattr(connection, action, None)
        if capability not in getattr(connection, "capabilities", []) or not callable(operation):
            raise ValueError("This MCP capability is unavailable")
        revision_before = getattr(connection, "content_revision", None)
        try:
            interactive_timeout = getattr(connection, "_interaction_timeout", None)
            timeout_context = interactive_timeout(30) if callable(interactive_timeout) else asyncio.timeout(30)
            async with timeout_context:
                result = await operation(*args)
        except Exception:
            raise ValueError("MCP operation could not be completed") from None
        current = getattr(self._llm_service, "mcp_integration", None)
        if (current is not integration or getattr(current, "server_connections", {}).get(name) is not connection
                or not connection.initialized):
            raise ValueError("MCP connection changed; reconnect and try again")
        if isinstance(result, list):
            response = {"items": result}
        elif isinstance(result, dict):
            response = dict(result)
        else:
            response = result
        if isinstance(response, dict) and action == "read_resource":
            response.pop("_kollab_resource_monitoring", None)
            response.pop("_kollab_content_changed", None)
            monitoring = getattr(connection, "resource_notifications_available", None)
            revision_after = getattr(connection, "content_revision", None)
            if isinstance(monitoring, bool):
                response["_kollab_resource_monitoring"] = monitoring
            if isinstance(revision_before, str) and isinstance(revision_after, str):
                response["_kollab_content_changed"] = revision_before != revision_after
        if not isinstance(response, dict) or len(json.dumps(response, ensure_ascii=True).encode()) > 1_000_000:
            raise ValueError("MCP response exceeds the display limit")
        return response

    async def get_mcp_elicitations(self) -> list[dict[str, Any]]:
        integration = getattr(self._llm_service, "mcp_integration", None)
        broker = getattr(integration, "elicitation_broker", None)
        if broker is None:
            return []
        requests = []
        for name, connection in getattr(integration, "server_connections", {}).items():
            if getattr(connection, "initialized", False):
                requests.extend(item for item in broker.list_pending(connection) if item.get("server") == name)
        return requests

    async def respond_mcp_elicitation(self, name: str, request_id: str, action: str, content: Any) -> bool:
        integration = getattr(self._llm_service, "mcp_integration", None)
        connection = getattr(integration, "server_connections", {}).get(name)
        broker = getattr(integration, "elicitation_broker", None)
        if broker is None or connection is None or not getattr(connection, "initialized", False):
            return False
        if not any(item.get("id") == request_id and item.get("server") == name
                   for item in broker.list_pending(connection)):
            return False
        return broker.respond(connection, request_id, action, content)

    async def begin_mcp_authorization(self, name: str) -> dict[str, Any]:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        return await integration.begin_local_mcp_authorization(name)

    async def begin_remote_mcp_authorization(self, name: str, callback_uri: str) -> dict[str, Any]:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        return await integration.begin_remote_mcp_authorization(name, callback_uri)

    async def begin_fenced_remote_mcp_authorization(
        self, name: str, callback_uri: str, operation_id: str, endpoint_identity: str, recovery_scope: str,
    ) -> dict[str, Any]:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        return await integration.begin_fenced_remote_mcp_authorization(
            name, callback_uri, operation_id, endpoint_identity, recovery_scope
        )

    async def fenced_mcp_recovery_scope(self) -> str:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        return integration.fenced_mcp_recovery_scope()

    async def fenced_mcp_server_identity(self, name: str) -> str:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        return integration.fenced_mcp_server_identity(name)

    async def complete_fenced_remote_mcp_authorization(
        self, name: str, operation_id: str, endpoint_identity: str, state: str,
        issuer: str | None, code: str | None, error: str | None,
    ) -> dict[str, Any]:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        return await integration.complete_fenced_remote_mcp_authorization(
            name, operation_id, endpoint_identity, state, issuer, code, error
        )

    async def abandon_fenced_remote_mcp_authorization(self, name: str | None, operation_id: str) -> None:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        await integration.abandon_fenced_remote_mcp_authorization(name, operation_id)

    async def complete_remote_mcp_authorization(
        self, name: str, attempt_id: str, state: str, issuer: str | None,
        code: str | None, error: str | None,
    ) -> dict[str, Any]:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        return await integration.complete_remote_mcp_authorization(name, attempt_id, state, issuer, code, error)

    async def mcp_authorization_status(self, name: str, attempt_id: str) -> str:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        return integration.mcp_authorization_status(name, attempt_id)

    async def cancel_mcp_authorization(self, name: str, attempt_id: str) -> None:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is not None and integration.mcp_authorization_status(name, attempt_id) == "pending":
            await integration.cancel_mcp_authorization(attempt_id)

    async def abandon_mcp_authorization_start(self, name: str, attempt_id: str) -> None:
        integration = getattr(self._llm_service, "mcp_integration", None)
        if integration is None:
            raise ValueError("MCP integration is not available")
        await integration.abandon_mcp_authorization_start(name, attempt_id)

    async def test_mcp_server(self, name: str) -> dict[str, Any]:
        """Return live status for an MCP server.

        Mirrors MCPManager.get_server_status: reads the config file for
        enabled state and cross-references llm_service.mcp_integration
        for connection/tool-count. Raises ValueError if the server isn't
        configured, which the command handler translates into a readable
        error message matching the legacy path.
        """
        mgr = self._mcp_manager()
        mcp_integration = getattr(self._llm_service, "mcp_integration", None)
        status = mgr.get_server_status(name, mcp_integration)
        if not status.get("found"):
            err = status.get("error") or f"server {name!r} not found in configuration"
            raise ValueError(err)
        return status

    async def get_mcp_tools(
        self, server_filter: str | None = None
    ) -> dict[str, list[dict[str, Any]]]:
        """Return MCP tools grouped by server.

        Delegates to MCPManager.list_tools which already groups by server,
        shapes each tool into {name, description}, and honors the
        server_filter argument. The return type matches the legacy dict
        format so /mcp tools can render from it unchanged.
        """
        mgr = self._mcp_manager()
        mcp_integration = getattr(self._llm_service, "mcp_integration", None)
        if mcp_integration is None:
            return {}
        try:
            result = mgr.list_tools(mcp_integration, server_filter)
            tools_by_server = result.get("tools", {})
            if not isinstance(tools_by_server, dict):
                return {}
            # Defensive copy + shape normalization: ensure every value is
            # a list of dicts so remote callers can rely on the structure.
            normalized: dict[str, list[dict[str, Any]]] = {}
            for server_name, tools in tools_by_server.items():
                if not isinstance(tools, list):
                    continue
                normalized[str(server_name)] = [
                    dict(t) for t in tools if isinstance(t, dict)
                ]
            return normalized
        except Exception as e:
            logger.debug(f"get_mcp_tools error: {e}")
            return {}

    async def reload_mcp_servers(self) -> dict[str, Any]:
        """Hot-reload MCP config and reconnect enabled servers."""
        mcp_integration = getattr(self._llm_service, "mcp_integration", None)
        if mcp_integration is None:
            raise ValueError("MCP integration not available")

        if not self._mcp_enabled():
            await mcp_integration.shutdown()
            return {
                "configured": len(getattr(mcp_integration, "mcp_servers", {}) or {}),
                "discovered": 0,
                "reconnected": 0,
                "disabled": True,
            }

        if hasattr(mcp_integration, "reload_mcp_servers"):
            summary = await mcp_integration.reload_mcp_servers()
        else:
            await mcp_integration.shutdown()
            mcp_integration.mcp_servers.clear()
            mcp_integration._load_mcp_config()
            discovered = await mcp_integration.discover_mcp_servers()
            summary = {
                "configured": len(mcp_integration.mcp_servers),
                "discovered": len(discovered) if isinstance(discovered, dict) else 0,
                "reconnected": len(mcp_integration.server_connections),
            }

        snapshot = await self.get_mcp_state()
        result = dict(summary)
        result["snapshot"] = snapshot.to_dict()
        return result

    # === Permission writes + project reads (phase 4.5 step 7) ===

    def _resolve_permission_manager(self) -> Any:
        """Look up the active PermissionManager instance.

        Prefers the one handed in at construction time, falls back to
        event_bus.get_service('permission_manager') for the daemon path
        where the manager is registered after state_service init. This
        mirrors _resolve_permission_manager in set_approval_mode.
        """
        pm = self._permission_manager
        if pm is None and self._event_bus is not None:
            pm = self._event_bus.get_service("permission_manager")
        if pm is None:
            raise ValueError("permission manager not available")
        return pm

    async def clear_session_approvals(self) -> PermissionSnapshot:
        """Clear session-scoped approvals and return the updated snapshot.

        Phase 4.5 step 7: mirrors PermissionManager.clear_session_approvals.
        The post-clear snapshot is generated by re-reading state so the
        caller sees session_approvals_count = 0 without a follow-up rpc.
        """
        pm = self._resolve_permission_manager()
        try:
            pm.clear_session_approvals()
        except Exception as e:
            raise ValueError(f"failed to clear session approvals: {e}")
        logger.info("session approvals cleared via state_service")
        return await self.get_permission_state()

    async def clear_project_approvals(self) -> PermissionSnapshot:
        """Clear project-scoped approvals and return the updated snapshot.

        Phase 4.5 step 7: mirrors PermissionManager.clear_project_approvals.
        """
        pm = self._resolve_permission_manager()
        try:
            pm.clear_project_approvals()
        except Exception as e:
            raise ValueError(f"failed to clear project approvals: {e}")
        logger.info("project approvals cleared via state_service")
        return await self.get_permission_state()

    async def list_project_approvals(self) -> list[str]:
        """Return the list of project-scoped approval keys.

        Phase 4.5 step 7: mirrors PermissionManager.get_project_approvals.
        Returns an empty list if the manager can't be resolved rather
        than raising, so /permissions project renders "no approvals"
        instead of erroring when state_service is used in a stripped-
        down context.
        """
        try:
            pm = self._resolve_permission_manager()
        except ValueError:
            return []
        try:
            approvals = pm.get_project_approvals()
        except Exception as e:
            logger.debug(f"list_project_approvals error: {e}")
            return []
        if not isinstance(approvals, list):
            return []
        return [str(key) for key in approvals]

    # === Hub reads (phase 4.5 step 8) ===

    def _resolve_hub_plugin(self) -> Any:
        """Look up the hub plugin instance or return None.

        The hub plugin registers itself on the event bus as 'hub_plugin'
        during _initialize_plugins. Returns None if it isn't registered
        (hub disabled in config, or plugins haven't initialized yet).
        """
        if self._event_bus is None:
            return None
        try:
            return self._event_bus.get_service("hub_plugin")
        except Exception:
            return None

    async def get_hub_status_text(self) -> str:
        """Return HubPlugin._format_status output verbatim."""
        hub = self._resolve_hub_plugin()
        if hub is None:
            return ""
        fn = getattr(hub, "_format_status", None)
        if fn is None:
            return ""
        try:
            result = fn()
            return str(result) if result is not None else ""
        except Exception as e:
            logger.debug(f"hub _format_status error: {e}")
            return ""

    async def get_hub_whoami_text(self) -> str:
        """Return HubPlugin._format_whoami output verbatim."""
        hub = self._resolve_hub_plugin()
        if hub is None:
            return ""
        fn = getattr(hub, "_format_whoami", None)
        if fn is None:
            return ""
        try:
            result = fn()
            return str(result) if result is not None else ""
        except Exception as e:
            logger.debug(f"hub _format_whoami error: {e}")
            return ""

    async def get_hub_work_text(self) -> str:
        """Return HubPlugin._format_work output verbatim."""
        hub = self._resolve_hub_plugin()
        if hub is None:
            return ""
        fn = getattr(hub, "_format_work", None)
        if fn is None:
            return ""
        try:
            result = fn()
            return str(result) if result is not None else ""
        except Exception as e:
            logger.debug(f"hub _format_work error: {e}")
            return ""

    # === Hub writes (phase 4.6 — attach mode msg/broadcast) ===

    async def hub_enroll(self, domain: str, code: str) -> dict[str, str]:
        """Submit a private connect code to the Hub that owns this identity."""
        hub = self._resolve_hub_plugin()
        if hub is None:
            return {"error": "connect enrollment is unavailable"}
        handler = getattr(hub, "_run_connect_enrollment", None)
        if handler is None:
            return {"error": "connect enrollment is unavailable"}
        try:
            result = await handler(domain, code)
        except Exception:
            # The code must never reach logs or an RPC exception response.
            return {"error": "connect request could not be submitted"}
        return enrollment_result(result) or {
            "error": "connect request could not be submitted"
        }

    async def hub_enroll_status(self, receipt_id: str) -> dict[str, str]:
        """Where a submitted join request stands, from the Hub that runs it."""
        hub = self._resolve_hub_plugin()
        handler = getattr(hub, "_connect_enrollment_status", None)
        if handler is None:
            raise ValueError("connect enrollment is unavailable")
        result = enrollment_result(await handler(receipt_id), allow_failed=True)
        if result is None:
            raise ValueError("connect request status is unavailable")
        return result

    async def hub_enrollment_offer(self, domain: str) -> dict[str, str]:
        """Create a one-device code through the Hub that owns local identity."""
        hub = self._resolve_hub_plugin()
        if hub is None:
            return {"error": "connect enrollment is unavailable"}
        handler = getattr(hub, "_run_connect_enrollment_offer", None)
        if handler is None:
            return {"error": "connect enrollment is unavailable"}
        try:
            result = await handler(domain)
        except Exception:
            # The one-time code must never reach logs or an RPC exception.
            return {"error": "connect offer could not be created"}
        if not isinstance(result, dict) or result.get("error"):
            return offer_failure(result)
        offer_id = result.get("offer_id")
        expires_at = result.get("expires_at")
        code = result.get("code")
        if (
            result.get("status") == "offered"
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

    async def hub_connect_snapshot(self) -> dict[str, Any]:
        """The Connect screen's data from the Hub that owns the relay."""
        hub = self._resolve_hub_plugin()
        handler = getattr(hub, "_connect_snapshot", None)
        if handler is None:
            raise ValueError("connect screen is unavailable")
        return (await handler()).to_wire()

    def _halt_context(self) -> Any:
        """The halt panels' context for this daemon's folder (halt.sock or the network owner)."""
        from plugins.hub.halt_context import HaltContext

        hub = self._resolve_hub_plugin()
        folder = getattr(getattr(hub, "_relay_agent", None), "workspace", None) or os.getcwd()
        return HaltContext(str(folder))

    async def hub_halt_snapshot(self) -> dict[str, Any]:
        return await self._halt_context().hub_halt_snapshot()

    async def hub_halt_members(self) -> list[dict[str, Any]]:
        return await self._halt_context().hub_halt_members()

    async def hub_halt_act(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self._halt_context().hub_halt_act(action, payload)

    async def hub_connect_decide(self, enrollment_id: str, decision: str) -> str:
        """Accept or reject one join request through the Hub that issued the code."""
        hub = self._resolve_hub_plugin()
        handler = getattr(hub, "_decide_join_request", None)
        if handler is None:
            return "connect screen is unavailable"
        return str(await handler(enrollment_id, decision) or "")

    async def hub_knocks(self, action: str, args: dict[str, Any]) -> dict[str, Any]:
        """One knock action through the Hub that owns the relay."""
        hub = self._resolve_hub_plugin()
        handler = getattr(hub, "_knocks", None)
        if handler is None:
            return {"text": "connect: knocks are unavailable"}
        return await handler(action, args)

    async def hub_connect(self, command: str) -> str:
        hub = self._resolve_hub_plugin()
        if hub is None:
            return "beacon: Hub is not running in this daemon"
        handler = getattr(hub, "_run_connect_command", None)
        if handler is None:
            return "beacon: update the daemon to use /connect"
        return str(await handler(command))

    async def hub_send_msg(
        self, target: str, content: str, *, input_source: str | None = None
    ) -> str:
        """Delegate to HubPlugin._handle_msg_command."""
        hub = self._resolve_hub_plugin()
        if hub is None:
            return "hub: not connected"
        fn = getattr(hub, "_handle_msg_command", None)
        if fn is None:
            return "hub: msg handler not available"
        try:
            kwargs = (
                {"input_source": input_source}
                if input_source is not None
                else {}
            )
            return str(await fn(f"{target} {content}", **kwargs))
        except Exception as e:
            logger.debug(f"hub _handle_msg_command error: {e}")
            return f"hub msg error: {e}"

    async def list_hub_agents(self) -> list[dict[str, Any]]:
        """Return live and offline pool identities for the TUI @ menu."""
        hub = self._resolve_hub_plugin()
        if hub is None:
            return []
        fn = getattr(hub, "list_agent_targets", None)
        if fn is None:
            return []
        try:
            result = await fn()
        except Exception as e:
            logger.debug(f"hub list_agent_targets error: {e}")
            return []
        return result if isinstance(result, list) else []

    async def send_hub_user_message(self, target: str, content: str) -> str:
        """Send a direct human-origin Hub message or start an offline identity."""
        hub = self._resolve_hub_plugin()
        if hub is None:
            return "hub: not connected"
        fn = getattr(hub, "send_user_message", None)
        if fn is None:
            return "hub: direct agent messaging is unavailable"
        try:
            return str(await fn(target, content))
        except Exception as e:
            logger.debug(f"hub send_user_message error: {e}")
            return f"hub message error: {e}"

    async def hub_broadcast(self, content: str, force: bool = False) -> str:
        """Delegate to HubPlugin._handle_broadcast_command."""
        hub = self._resolve_hub_plugin()
        if hub is None:
            return "hub: not connected"
        fn = getattr(hub, "_handle_broadcast_command", None)
        if fn is None:
            return "hub: broadcast handler not available"
        try:
            return str(await fn(content, force=force))
        except Exception as e:
            logger.debug(f"hub _handle_broadcast_command error: {e}")
            return f"hub broadcast error: {e}"

    # === Cancel (phase 4.6) ===

    # === Input ===

    async def goal_command(self, text: str) -> dict[str, Any]:
        """Execute one /goal command daemon-side (goal spec 5 + 10.2).

        Attach clients route /goal input here via RPC: the daemon owns the
        conversation identity, the goal store, and the driver, and its
        goal.state_changed events stream back over the attach socket.
        Returns the CommandResult fields for client-side rendering.
        """
        from datetime import datetime as _dt

        from kollabor_events.models import SlashCommand

        try:
            registry = self._event_bus.get_service("command_registry")
        except Exception:
            registry = None
        definition = registry.get_command("goal") if registry is not None else None
        if definition is None or definition.handler is None:
            return {
                "success": False,
                "message": "goal command unavailable",
                "display_type": "error",
            }
        command = SlashCommand(
            name="goal",
            args=[],
            raw_input=text,
            timestamp=_dt.now(),
        )
        try:
            result = await definition.handler(command)
        except Exception as exc:
            logger.warning("daemon-side goal command failed: %s", exc)
            return {"success": False, "message": str(exc), "display_type": "error"}
        return {
            "success": bool(getattr(result, "success", False)),
            "message": str(getattr(result, "message", "") or ""),
            "display_type": str(getattr(result, "display_type", "info") or "info"),
        }

    async def compact_command(self, sub: str) -> str:
        """Run /compact daemon-side ("" asks the model, "now" compacts)."""
        from datetime import datetime as _dt

        from kollabor_events.models import SlashCommand

        registry = self._event_bus.get_service("command_registry")
        definition = registry.get_command("compact") if registry is not None else None
        if definition is None or definition.handler is None:
            return "compact command unavailable"
        command = SlashCommand(
            name="compact",
            args=[sub] if sub else [],
            raw_input=f"/compact {sub}".strip(),
            timestamp=_dt.now(),
        )
        return str(await definition.handler(command))

    async def set_client_approval_mode(self, mode: str) -> dict[str, Any]:
        from kollabor_events.permissions_models import ApprovalMode
        value = ApprovalMode[mode.upper()]
        self._permission_manager.set_approval_mode(value, persist=False)
        return {"mode": mode}

    async def configure_client_mcp(self, servers: list[dict[str, Any]]) -> dict[str, Any]:
        """Add client-requested MCP servers to this daemon's memory only."""
        integration = self._llm_service.mcp_integration
        async with integration._mcp_reload_lock():
            for server in servers:
                name = str(server.get("name") or "")
                command = server.get("command")
                if not name or not isinstance(command, str) or not command:
                    raise ValueError("client MCP servers must be named stdio commands")
                env = server.get("env") or []
                if isinstance(env, list):
                    env = {item["name"]: item["value"] for item in env}
                integration.session_servers[name] = {"type": "stdio", "command": command,
                    "args": list(server.get("args") or []), "env": dict(env), "enabled": True}
            integration.apply_session_servers()
            config = getattr(self._event_bus, "config", None)
            if isinstance(config, dict):
                config.setdefault("plugins", {}).setdefault("mcp", {})["enabled"] = True
            discovered = await integration.discover_mcp_servers()
            await integration._refresh_native_tools_after_reload()
            return {"servers": list(integration.session_servers), "connected": list(discovered)}

    async def submit_client_turn(self, message: str, request_id: str) -> dict[str, Any]:
        """Admit an external client's turn with a cancellable owner identity."""
        if not message.strip() or not request_id:
            return {"accepted": False, "reason": "message and request id are required"}
        bus = self._event_bus
        acp = bus.get_service("acp_orchestrator")
        if acp is not None and acp.active:
            admission = acp.admit(message, request_id=request_id, source="acp_client",
                                  origin={"operator": True, "acp_client": True})
            return {"accepted": True, "request_id": request_id, "turn_id": admission.turn_id}
        if bus.get_service("display_tap") is None:
            return {"accepted": False, "reason": "daemon event stream is unavailable"}
        broker = bus.get_service("client_turn_broker")
        if broker is None:
            from kollabor.llm.client_turns import ClientTurnBroker
            broker = ClientTurnBroker(self._llm_service, bus)
            bus.register_service("client_turn_broker", broker)
        return broker.submit(message, request_id)

    async def cancel_client_turn(self, request_id: str) -> dict[str, Any]:
        bus = self._event_bus
        acp = bus.get_service("acp_orchestrator")
        if acp is not None and acp.active:
            return await acp.cancel_request(request_id)
        broker = bus.get_service("client_turn_broker")
        return await broker.cancel(request_id) if broker else {"cancelled": False}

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
        force_next_turn: bool = False,
        _force_gate_held: bool = False,
        _force_reservation: object | None = None,
        _force_gate_token: object | None = None,
    ) -> dict[str, Any]:
        """Submit a user turn, running it in the background.

        The input pipeline only acknowledges admission to the LLM queue; model
        execution continues in the background and progress is followed on the
        DisplayTap. Awaiting admission lets the RPC report rejected input
        instead of acknowledging a turn that never entered the pipeline.
        """
        input_source = str(input_source or UserInputSource.STATE_RPC.value)
        if input_source not in HUMAN_USER_INPUT_SOURCES:
            return {"accepted": False, "reason": "invalid_input_source"}
        metadata = message if isinstance(message, dict) else {}
        input_context = origin_context or metadata.get("origin_context")
        claims_voice_origin = (
            isinstance(input_context, dict)
            and input_context.get("source") == "livekit_voice"
        )
        is_voice_origin = validate_voice_admission_context(input_context)
        if claims_voice_origin and not is_voice_origin:
            return {"accepted": False, "reason": "invalid voice admission capability"}
        text = content_to_text(message).strip()
        # Message normalization accepts case-insensitive part types. Preserve
        # authored goal text even when a client uses those accepted spellings.
        if isinstance(message, list):
            authored = "\n".join(
                part["text"]
                for part in message
                if isinstance(part, dict)
                and str(part.get("type") or "").strip().lower() == "text"
                and isinstance(part.get("text"), str)
            ).strip()
            if re.match(r"^/(?:goal|goals)(?:\s+|$)", authored, re.IGNORECASE):
                text = authored
        if not text:
            return {"accepted": False, "reason": "empty message"}

        if (
            not isinstance(force_next_turn, bool)
            or (_force_gate_held and not force_next_turn)
            or (not force_next_turn and (_force_reservation is not None or _force_gate_token is not None))
        ):
            return {"accepted": False, "reason": "invalid_force_send"}

        # Send Now is a provider-turn boundary. Commands handled outside the
        # provider queue cannot be mixed into that ordered admission batch.
        if force_next_turn and (text.startswith("/") or text.startswith("@")):
            return {"accepted": False, "reason": "force_send_command_unsupported"}

        llm = self._llm_service
        if llm is None:
            return {"accepted": False, "reason": "no llm service"}

        # Goal commands are daemon-side state operations (goal spec 5):
        # control subcommands must stay available while a turn is
        # processing, and image-bearing /goal input must still reach
        # command parsing with its attachments promoted durably.
        goal_handled = None if is_voice_origin else self._try_goal_command(
            text, message, client_request_id=request_id or metadata.get("request_id"),
            private_reply=private_goal_reply, reply_id=private_goal_reply_id,
            expected_uid=goal_conversation_uid,
        )
        if goal_handled is not None:
            return goal_handled

        if contains_image_content(message):
            supports_images = getattr(llm, "supports_image_input", None)
            if not callable(supports_images) or not supports_images():
                reason = getattr(llm, "image_input_rejection_reason", None)
                return {
                    "accepted": False,
                    "reason": reason() if callable(reason) else "active model does not accept image input",
                }

        # Hub mentions are an explicit transport command, not LLM prose. Keep
        # the syntax in the chat composer so messaging an online agent is as
        # direct as typing ``@lapis message here`` or ``@broadcast hello``.
        hub_mention = (
            parse_hub_mention(text)
            if not is_voice_origin and not contains_image_content(message)
            else None
        )
        if hub_mention is not None:
            target, content = hub_mention
            create_task = getattr(llm, "create_background_task", None)
            # The lineage is frozen at spawn: the detached task must never
            # read the shared pointer itself, because an ordinary turn may
            # complete between spawn and task start and the mention would
            # silently reparent onto it.
            hub_parent = getattr(self._llm_service, "current_parent_uuid", None)
            # The admission ticket is claimed at the same atomic point as
            # the lineage capture (#676 r7): cursor writes resolve by
            # admission order, so the later-admitted mention legitimately
            # owns the cursor even when its captured parent went stale.
            # A real coordinator has both methods; a serial-less publish is
            # rejected. Minimal doubles without publish_cursor keep the
            # compatibility fallback in _execute_hub_message.
            claim_serial = getattr(self._llm_service, "claim_turn_serial", None)
            hub_serial = claim_serial() if callable(claim_serial) else None
            hub_coro = self._execute_hub_message(
                text, target, content, parent_uuid=hub_parent, turn_serial=hub_serial
            )
            if callable(create_task):
                create_task(hub_coro, name="rpc_hub_message")
            else:
                asyncio.get_running_loop().create_task(hub_coro)
            return {"accepted": True, "reason": "hub message"}

        # Keep browser input on the same slash-command path as the terminal
        # client. The old web transport sent every string directly to the LLM,
        # so /help, /mcp, /profile, and plugin commands were treated as prose.
        parser = None
        executor = None
        event_bus = getattr(self, "_event_bus", None)
        if event_bus is not None:
            try:
                parser = event_bus.get_service("slash_parser")
                executor = event_bus.get_service("command_executor")
            except Exception:
                parser = executor = None
        if (
            not is_voice_origin
            and not contains_image_content(message)
            and parser is not None
            and executor is not None
            and callable(getattr(parser, "is_slash_command", None))
            and parser.is_slash_command(text)
        ):
            create_task = getattr(llm, "create_background_task", None)
            command_coro = self._execute_slash_command(
                text, parser, executor, input_source=input_source
            )
            if callable(create_task):
                create_task(command_coro, name="rpc_slash_command")
            else:
                asyncio.get_running_loop().create_task(command_coro)
            return {"accepted": True, "reason": "slash command"}

        try:
            submit_kwargs = {"source": UserInputSource(input_source)}
            if request_id is not None or metadata.get("request_id") is not None:
                submit_kwargs["request_id"] = request_id or metadata["request_id"]
            if thread_id is not None or metadata.get("thread_id") is not None:
                submit_kwargs["thread_id"] = thread_id or metadata["thread_id"]
            if input_context is not None:
                submit_kwargs["origin_context"] = dict(input_context)
            if isinstance(prompt_context, str) and len(prompt_context) <= 256:
                submit_kwargs["prompt_context"] = prompt_context
            if force_next_turn:
                submit_kwargs["force_next_turn"] = True
                if _force_gate_held:
                    submit_kwargs["_force_gate_held"] = True
                    submit_kwargs["_force_reservation"] = _force_reservation
                    submit_kwargs["_force_gate_token"] = _force_gate_token
            submission = await llm.submit_human_input(message, **submit_kwargs)
        except Exception as exc:
            logger.warning("state input submission failed (%s)", type(exc).__name__)
            return {"accepted": False, "reason": "input submission failed"}

        if isinstance(submission, dict) and submission.get("status") in {
            "queued",
            "submitted",
            "injected",
        }:
            accepted = {"accepted": True, "reason": ""}
            for key in ("request_id", "turn_id"):
                if submission.get(key) is not None:
                    accepted[key] = submission[key]
            return accepted

        reason = submission.get("reason") if isinstance(submission, dict) else None
        if not isinstance(reason, str) or not re.fullmatch(r"[a-z0-9_]{1,64}", reason):
            reason = "input not accepted"
        rejected = {"accepted": False, "reason": reason}
        if reason == "acp_unavailable" and isinstance(submission, dict):
            message = submission.get("message")
            if isinstance(message, str) and message:
                rejected["message"] = "".join(
                    char for char in message if char.isprintable() or char == "\n"
                )[:4096]
        return rejected

    async def send_message_batch(
        self,
        messages: list[dict[str, Any]],
        *,
        expected_active_request_ids: tuple[str, ...],
        input_source: str | None = None,
        on_attempt: Callable[[int], None] | None = None,
        on_admission: Callable[[int, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Admit a forced batch through the ordinary per-message state path."""
        llm = self._llm_service
        submit_batch = getattr(llm, "submit_forced_human_batch", None)
        if not callable(submit_batch) or not messages:
            return {
                "accepted": False,
                "complete": False,
                "accepted_count": 0,
                "reason": "force_send_unavailable",
                "results": [],
            }

        async def submit_one(index: int, reservation: object, gate_token: object):
            item = messages[index]
            if not isinstance(item, dict):
                return {"accepted": False, "reason": "invalid_force_batch"}
            if on_attempt is not None:
                on_attempt(index)
            result = await self.send_message(
                item.get("content"),
                request_id=item.get("request_id"),
                thread_id=item.get("thread_id"),
                input_source=input_source,
                prompt_context=item.get("prompt_context"),
                force_next_turn=True,
                _force_gate_held=True,
                _force_reservation=reservation,
                _force_gate_token=gate_token,
            )
            if on_admission is not None:
                on_admission(index, result)
            return result

        return await submit_batch(
            count=len(messages),
            expected_active_request_ids=expected_active_request_ids,
            submit_one=submit_one,
        )

    async def get_goal_state(self) -> dict[str, Any]:
        """Read persisted goal identity for the current conversation only."""
        uid = self.get_conversation_uid()
        service = self._goal_service()
        if not uid or service is None:
            raise RuntimeError("goal state unavailable")
        return {"conversation_uid": uid, "goal": service.store.conversation_goal_state(uid)}

    def _goal_service(self):
        event_bus = getattr(self, "_event_bus", None)
        if event_bus is None:
            return None
        try:
            return event_bus.get_service("goal_service")
        except Exception:
            return None

    def _stage_goal_attachments(self, message) -> list[dict[str, Any]]:
        """Promote pasted images into durable goal artifact storage (9.2).

        The EphemeralImageStore is process-local; a goal must never
        acknowledge creation with an attachment that dies with the process.
        """
        from kollabor_ai.message_content import DEFAULT_MAX_TOTAL_IMAGE_BYTES

        svc = self._goal_service()
        if svc is None:
            raise RuntimeError("goal storage unavailable")
        refs = []
        parts = message if isinstance(message, list) else []
        for part in parts:
            if not isinstance(part, dict):
                continue
            part_type = str(part.get("type") or "").strip().lower()
            if part_type == "image":
                url = part.get("image", "")
            elif part_type == "image_url":
                url = (part.get("image_url") or {}).get("url", "")
            else:
                continue
            if not isinstance(url, str) or not url.lower().startswith("data:image/"):
                raise ValueError("goal images must be image data URLs")
            refs.append(svc.promote_image_attachment(url))
            if sum(ref["size"] for ref in refs) > DEFAULT_MAX_TOTAL_IMAGE_BYTES:
                raise ValueError("goal images exceed the total image limit")
        if not refs:
            raise ValueError("no goal image was provided")
        return refs

    def _try_goal_command(
        self, text: str, message, *, client_request_id: str | None = None,
        private_reply: bool = False, reply_id: str | None = None,
        expected_uid: str | None = None, return_task: bool = False,
    ) -> dict[str, Any] | None:
        """Route /goal input ahead of the is_processing gate.

        Control subcommands (show/pause/resume/clear/history and bare
        /goal) are pure state operations and work during a busy turn;
        image-bearing /goal creates parse from the text projection with
        attachments promoted before acknowledgement. Returns an RPC result
        dict when handled, None to fall through to the normal path.
        """
        # The display projection inserts synthetic [imageN] markers. Command
        # parsing and the objective must contain authored text only.
        if isinstance(message, list):
            text = "\n".join(
                part["text"]
                for part in message
                if isinstance(part, dict)
                and str(part.get("type") or "").strip().lower() == "text"
                and isinstance(part.get("text"), str)
            ).strip()
        match = re.match(r"^/(?:goal|goals)(?:\s+|$)", text, re.IGNORECASE)
        if match is None:
            return None
        remainder = text[match.end():].strip()
        sub = remainder.split(None, 1)[0].lower() if remainder else ""
        is_control = sub in ("show", "pause", "resume", "clear", "history", "pending", "requests", "discard") or not sub
        has_images = isinstance(message, list) and any(
            isinstance(part, dict)
            and str(part.get("type") or "").strip().lower() in ("image", "image_url")
            for part in message
        )

        llm = self._llm_service
        busy = bool(getattr(llm, "is_processing", False))
        uid = self.get_conversation_uid()
        if not uid:
            return {"accepted": False, "reason": "no conversation identity available; open a session first"}
        if private_reply and (not expected_uid or expected_uid != uid):
            return {
                "accepted": False,
                "reason": "Conversation changed or is still syncing; refresh it and retry the goal.",
            }
        # A replay does not reserve a mailbox, but a supplied reply id still
        # has to satisfy the same wire contract as a new private command.
        if private_reply and reply_id:
            from kollabor.state.goal_replies import GOAL_REPLY_PATTERN

            if not isinstance(reply_id, str) or GOAL_REPLY_PATTERN.fullmatch(reply_id) is None:
                return {"accepted": False, "reason": "Goal reply is unavailable; retry with a new request."}
        request_id = None
        svc = None
        if has_images:
            from kollabor.state.goal_store import GoalSubmissionConflict

            def replay_result(saved: dict[str, Any]) -> dict[str, Any]:
                if saved["discarded"]:
                    return {
                        "accepted": False,
                        "reason": "This submission was discarded; use a new request to submit again.",
                    }
                request = saved["request_id"]
                goal = saved["goal_id"]
                notice = (
                    f"This submission already created goal {goal}."
                    if goal else
                    f"Images remain saved as {request}; use /goal retry {request} <objective> "
                    f"or /goal discard {request}."
                )
                return {"accepted": True, "completed": True, "replayed": True,
                        "request_id": request, "goal_request_id": request,
                        "goal_id": goal, "message": notice}

            def queue_replay_result(saved: dict[str, Any]) -> dict[str, Any]:
                replay = replay_result(saved)
                if not return_task or not private_reply:
                    return replay
                from kollabor.state.goal_replies import GoalReplyCancelled, GoalReplyMailbox

                mailbox = getattr(self, "_goal_reply_mailbox", None)
                if mailbox is None:
                    mailbox = self._goal_reply_mailbox = GoalReplyMailbox()
                try:
                    prepared_id = mailbox.prepare(reply_id)
                except GoalReplyCancelled:
                    return {"accepted": False, "_queue_cancelled": True}
                except (ValueError, RuntimeError):
                    return {"accepted": False, "reason": "Goal reply is unavailable; retry with a new request."}

                async def completed_replay() -> dict[str, Any]:
                    message_text = replay.get("message") or replay.get("reason")
                    result = {
                        "success": replay.get("accepted") is True
                        and bool(saved.get("goal_id")),
                        "message": message_text
                        if isinstance(message_text, str)
                        else "Goal submission is unavailable.",
                        "history_recorded": False,
                    }
                    for field in ("goal_id", "goal_request_id", "request_id"):
                        value = replay.get(field)
                        if isinstance(value, str):
                            result[field] = value
                    return result

                command_coro = completed_replay()
                create_task = getattr(llm, "create_background_task", None)
                try:
                    task = (
                        create_task(command_coro, name="rpc_goal_replay")
                        if callable(create_task)
                        else asyncio.get_running_loop().create_task(command_coro)
                    )
                    mailbox.register(uid, task, prepared_id)
                except Exception:
                    if "task" in locals():
                        task.cancel()
                    else:
                        command_coro.close()
                    return {"accepted": False, "reason": "Goal reply is unavailable; retry with a new request."}
                replay["accepted"] = True
                replay["goal_reply_id"] = prepared_id
                replay["_private_task"] = task
                return replay

            # A retry owns a response-local receipt, not the original command's
            # mailbox. Check it before reserving the supplied reply id, which
            # can still belong to the in-flight original request.
            if client_request_id is not None:
                try:
                    svc = self._goal_service()
                    if svc is None:
                        raise RuntimeError("goal storage unavailable")
                    from kollabor.goals.submission import submission_identity

                    key, fingerprint = submission_identity(client_request_id, text, message)
                    existing = svc.attachment_submission(key, uid, fingerprint)
                    if existing is not None:
                        return queue_replay_result(existing)
                except GoalSubmissionConflict:
                    return {
                        "accepted": False,
                        "reason": "Goal submission conflict; use a new request for different input or conversation.",
                    }
                except Exception as exc:
                    logger.warning("goal image admission failed (%s)", type(exc).__name__)
                    return {
                        "accepted": False,
                        "reason": "goal images could not be saved; check the images and resubmit them",
                    }

        if private_reply:
            from kollabor.state.goal_replies import GoalReplyCancelled, GoalReplyMailbox

            mailbox = getattr(self, "_goal_reply_mailbox", None)
            if mailbox is None:
                mailbox = self._goal_reply_mailbox = GoalReplyMailbox()
            try:
                reply_id = mailbox.prepare(reply_id)
            except GoalReplyCancelled:
                cancelled = {
                    "accepted": False,
                    "reason": "Goal command was cancelled before admission.",
                }
                if return_task:
                    cancelled["_queue_cancelled"] = True
                return cancelled
            except (ValueError, RuntimeError):
                return {"accepted": False, "reason": "Goal reply is unavailable; retry with a new request."}

        if has_images:
            try:
                if svc is None:
                    svc = self._goal_service()
                if svc is None:
                    raise RuntimeError("goal storage unavailable")
                refs = self._stage_goal_attachments(message)
                if client_request_id is None:
                    request_id = svc.stage_attachment_request(uid, text, refs)
                else:
                    saved = svc.stage_attachment_submission(key, uid, fingerprint, text, refs)
                    if not saved["created"]:
                        return queue_replay_result(saved)
                    request_id = saved["request_id"]
            except GoalSubmissionConflict:
                return {
                    "accepted": False,
                    "reason": "Goal submission conflict; use a new request for different input or conversation.",
                }
            except Exception as exc:
                logger.warning("goal image admission failed (%s)", type(exc).__name__)
                return {
                    "accepted": False,
                    "reason": "goal images could not be saved; check the images and resubmit them",
                }

        def retained(reason: str) -> dict[str, Any]:
            if request_id:
                reason += (
                    f" Images retained as {request_id}; use /goal retry {request_id} <objective>"
                    f" or /goal discard {request_id}."
                )
            return {"accepted": False, "reason": reason}

        if has_images and (is_control or sub == "retry"):
            return retained("Images require a goal objective; the command was not executed.")
        if not is_control and getattr(self, "_goal_command_in_flight", None) is not None:
            return retained("Another goal command is still processing; try again.")
        if busy and not is_control:
            return retained("Wait for the current turn to finish, then retry the goal.")

        event_bus = getattr(self, "_event_bus", None)
        parser = executor = None
        if event_bus is not None:
            try:
                parser = event_bus.get_service("slash_parser")
                executor = event_bus.get_service("command_executor")
            except Exception:
                parser = executor = None
        if parser is None or executor is None:
            return retained("Goal commands are unavailable right now.")
        owner = object() if not is_control else None
        if owner is not None:
            self._goal_command_in_flight = owner
        create_task = getattr(llm, "create_background_task", None)
        command_coro = self._execute_slash_command(
            text, parser, executor, goal_origin_uid=uid, goal_request_id=request_id,
            private_goal_reply=private_reply, request_id=client_request_id,
        )
        try:
            task = (
                create_task(command_coro, name="rpc_goal_command")
                if callable(create_task)
                else asyncio.get_running_loop().create_task(command_coro)
            )
            def release(_task):
                if owner is not None and getattr(self, "_goal_command_in_flight", None) is owner:
                    self._goal_command_in_flight = None
            task.add_done_callback(release)
            if private_reply:
                reply_id = mailbox.register(uid, task, reply_id)
        except Exception:
            if "task" in locals():
                task.cancel()
            else:
                command_coro.close()
            if owner is not None:
                self._goal_command_in_flight = None
            return retained("Goal command could not be started.")
        accepted = {"accepted": True, "reason": "goal command"}
        if request_id:
            accepted["goal_request_id"] = request_id
        if private_reply:
            accepted["goal_reply_id"] = reply_id
        if return_task:
            accepted["_private_task"] = task
        return accepted

    async def _execute_hub_message(
        self,
        text: str,
        target: str,
        content: str,
        *,
        parent_uuid: str | None = None,
        turn_serial: int | None = None,
    ) -> None:
        """Send one chat mention through Hub and publish a web turn.

        ``parent_uuid`` is the lineage captured by the caller at spawn time;
        reading the shared ``current_parent_uuid`` pointer inside this task
        would grab whatever ordinary turn happened to complete meanwhile.
        The captured conversation session fences detached completions after a
        restart from writing into or publishing on behalf of a new session.
        ``turn_serial`` is the admission ticket claimed at the same atomic
        point (#676 r7): completion writes publish through the coordinator's
        admission-serial protocol, so the later-admitted mention owns the
        cursor regardless of completion order.
        """
        from kollabor_tui.display_tap import publish_semantic

        conversation_logger = getattr(self._llm_service, "conversation_logger", None)
        conversation_session_id = getattr(conversation_logger, "session_id", None)

        def conversation_session_is_current() -> bool:
            current_logger = getattr(self._llm_service, "conversation_logger", None)
            return getattr(current_logger, "session_id", None) == conversation_session_id

        broadcast = target.lower() if target.lower() in _HUB_BROADCASTS else None
        is_broadcast = broadcast is not None
        metadata = {
            "hub_message": text,
            "hub_target": target,
            "hub_broadcast": is_broadcast,
        }
        add_message = getattr(self._llm_service, "_add_conversation_message", None)
        publish_cursor = getattr(self._llm_service, "publish_cursor", None)
        turn_parent = parent_uuid
        memory_user_uuid = None
        if callable(add_message):
            memory_user_uuid = add_message(
                "user", text, parent_uuid=turn_parent, metadata=metadata
            )
        user_uuid = await self._log_jsonl_turn_message(
            "user", text, parent_uuid=turn_parent
        )
        if not conversation_session_is_current():
            return

        try:
            # A broadcast takes the terminal's @ path (HubPlugin.send_user_message),
            # so both screens wake every agent and reach other computers alike.
            result = (
                await self.send_hub_user_message(broadcast, content)
                if broadcast
                else await self.hub_send_msg(target, content)
            )
            if not conversation_session_is_current():
                return  # the detached send finished after its session was replaced
            output = str(result or "hub message completed")
            success = not output.lower().startswith(("hub:", "hub ", "rejected:"))
            response_metadata = {**metadata, "hub_success": success}
            if callable(add_message):
                add_message(
                    "assistant",
                    output,
                    parent_uuid=memory_user_uuid,
                    metadata=response_metadata,
                )
            assistant_uuid = await self._log_jsonl_turn_message(
                "assistant", output, parent_uuid=user_uuid
            )
            if not conversation_session_is_current():
                return
            if assistant_uuid and callable(publish_cursor):
                # Ordinary LLM turns take their parent from this pointer
                # (pipeline parity), so the chain must continue after the
                # mention. The write publishes through the admission-serial
                # protocol (#676 r7): the later-admitted turn owns the
                # cursor regardless of completion order — a strictly
                # later-admitted completion that already wrote keeps it,
                # and this mention wins over anything admitted before it.
                # The mention's own chain stays intact through its per-turn
                # lineage either way.
                publish_cursor(assistant_uuid, turn_serial)
            elif assistant_uuid:
                # Minimal coordinator doubles without the protocol: plain
                # assignment, as before r7.
                self._llm_service.current_parent_uuid = assistant_uuid
            publish_semantic(self._event_bus, "token", text=output)
            publish_semantic(
                self._event_bus,
                "turn_complete",
                input_tokens=0,
                output_tokens=0,
                tool_calls=0,
                stop_reason="end_turn",
            )
        except Exception as exc:
            if not conversation_session_is_current():
                return  # do not publish an error from a replaced conversation
            logger.exception("hub mention execution failed for web transport")
            message = str(exc)
            if callable(add_message):
                add_message(
                    "assistant",
                    message,
                    parent_uuid=memory_user_uuid,
                    metadata={**metadata, "hub_success": False},
                )
            assistant_uuid = await self._log_jsonl_turn_message(
                "assistant", message, parent_uuid=user_uuid
            )
            if not conversation_session_is_current():
                return
            if assistant_uuid and callable(publish_cursor):
                # Same admission-serial publish as the success path (#676
                # r7): a later-admitted turn keeps the cursor, and the
                # failed mention — itself a legitimate admitted turn —
                # still wins over anything admitted before it.
                publish_cursor(assistant_uuid, turn_serial)
            elif assistant_uuid:
                self._llm_service.current_parent_uuid = assistant_uuid
            publish_semantic(self._event_bus, "error", message=message)
            publish_semantic(
                self._event_bus,
                "turn_complete",
                input_tokens=0,
                output_tokens=0,
                tool_calls=0,
                stop_reason="error",
            )

    async def _log_jsonl_turn_message(
        self, role: str, content: str, *, parent_uuid: str | None = None
    ) -> str | None:
        """Persist one hub-mention turn record to the session JSONL.

        Addressed LLM turns log through the input pipeline; hub mentions skip
        the pipeline entirely, so log here for the same parity. The JSONL
        feeds /resume and the engine's disk-seeded history.

        Mentions run as detached tasks, so the parent chain is passed in per
        turn instead of read from the shared ``current_parent_uuid`` pointer,
        which concurrent mentions would reparent mid-turn. The caller
        advances that pointer to the returned assistant uuid so ordinary
        turns keep following the mention. Fail-open: a logger error never
        fails the hub send.
        """
        logger_service = getattr(self._llm_service, "conversation_logger", None)
        log_message = getattr(logger_service, f"log_{role}_message", None)
        if not callable(log_message):
            return None
        try:
            return await log_message(content, parent_uuid=parent_uuid)
        except Exception:
            logger.warning(
                "could not log a hub mention %s record", role, exc_info=True
            )
            return None

    async def _run_web_slash_command(
        self, command: Any, executor: Any
    ) -> tuple[Any, str]:
        """Execute a command for the web; return (result, one reply string).

        The web has no terminal, so a command that tries to open a fullscreen
        view gets one line instead of hanging the turn forever.
        """
        from kollabor_tui.altview.stack_manager import (
            AltViewUnavailable,
            unavailable_attempts,
        )

        attempts: list[str] = []
        token = unavailable_attempts.set(attempts)
        result = None
        try:
            result = await executor.execute_command(command, self._event_bus)
        except AltViewUnavailable:
            pass  # push() already recorded the attempt
        finally:
            unavailable_attempts.reset(token)
        if not attempts:
            return result, _web_command_output(result, command.name)
        registry = getattr(executor, "command_registry", None)
        definition = registry.get_command(command.name) if registry else None
        return result, _needs_terminal_reply(
            getattr(definition, "name", None) or command.name
        )

    async def _execute_slash_command(
        self, text: str, parser: Any, executor: Any, *,
        goal_origin_uid: str | None = None, goal_request_id: str | None = None,
        private_goal_reply: bool = False, request_id: str | None = None,
        turn_id: str | None = None,
        expected_conversation_uid: str | None = None,
        input_source: str | None = None,
    ) -> dict[str, Any] | None:
        """Run a parsed slash command and publish its result as a web turn."""
        from kollabor_tui.display_tap import publish_semantic

        result = None
        try:
            if (
                expected_conversation_uid is not None
                and self.get_conversation_uid() != expected_conversation_uid
            ):
                return {"success": False, "message": "Conversation changed."}
            if goal_origin_uid is not None and self.get_conversation_uid() != goal_origin_uid:
                raise RuntimeError("conversation changed")
            command = parser.parse_command(text)
            if command is None:
                raise ValueError(f"Could not parse slash command: {text}")
            if input_source is not None:
                command._input_source = input_source
            if goal_origin_uid is None:
                result, output = await self._run_web_slash_command(command, executor)
                if (
                    expected_conversation_uid is not None
                    and self.get_conversation_uid() != expected_conversation_uid
                ):
                    return {"success": False, "message": "Conversation changed."}
            else:
                from kollabor_events.models import CommandResult, EventType, SlashCommand
                from kollabor_tui.altview.stack_manager import AltViewUnavailable, unavailable_attempts

                command._goal_origin_uid = goal_origin_uid
                if goal_request_id:
                    command._goal_attachment_request = (goal_origin_uid, goal_request_id)

                class GoalEventBus:
                    """Keep lifecycle hooks, but never broadcast private goal results."""
                    def __init__(self, bus):
                        self.bus = bus

                    def __getattr__(self, name):
                        return getattr(self.bus, name)

                    async def emit_with_hooks(self, event_type, data, source):
                        safe = dict(data)
                        subcommands = {
                            "show",
                            "pause",
                            "resume",
                            "clear",
                            "history",
                            "pending",
                            "requests",
                            "discard",
                            "retry",
                        }
                        first = command.args[0].lower() if command.args else ""
                        safe_args = [first] if first in subcommands else []
                        safe_text = "/" + command.name + (" " + first if safe_args else "")
                        if event_type == EventType.COMMAND_OUTPUT_DISPLAY:
                            safe["message"] = (
                                "Goal command completed; see the requesting client for details."
                                if safe.get("success")
                                else "Goal command failed; see the requesting client for details."
                            )
                            safe["data"] = {}
                        if "raw_input" in safe:
                            safe["raw_input"] = safe_text
                        if "args" in safe:
                            safe["args"] = safe_args
                        if "command" in safe:
                            safe["command"] = SlashCommand(name=command.name, args=safe_args, raw_input=safe_text)
                        if "result" in safe:
                            original = safe["result"]
                            safe["result"] = CommandResult(
                                success=bool(getattr(original, "success", False)),
                                display_type=getattr(original, "display_type", "info"),
                            )
                        return await self.bus.emit_with_hooks(event_type, safe, source)

                attempts: list[str] = []
                token = unavailable_attempts.set(attempts)
                try:
                    result = await executor.execute_command(command, GoalEventBus(self._event_bus))
                except AltViewUnavailable:
                    pass
                finally:
                    unavailable_attempts.reset(token)
                output = _needs_terminal_reply(command.name) if attempts else _web_command_output(result, command.name)
                # The executor can await hooks after the handler has produced a
                # result. Never record or publish it into a different session.
                if self.get_conversation_uid() != goal_origin_uid:
                    raise RuntimeError("conversation changed")
            # /connect refuses a join code typed as an argument; the saved
            # conversation must not keep the code either.
            recorded = text
            if command.name == "connect":
                from kollabor.logging.setup import redact_join_codes

                recorded = redact_join_codes(text)
            metadata = {
                "slash_command": recorded,
                "command_success": bool(getattr(result, "success", False)),
                **({"request_id": request_id} if request_id else {}),
                **({"turn_id": turn_id} if turn_id else {}),
            }
            add_message = getattr(self._llm_service, "_add_conversation_message", None)
            if callable(add_message):
                if private_goal_reply:
                    add_message(
                        "user",
                        recorded,
                        metadata={
                            "slash_command": recorded,
                            **({"request_id": request_id} if request_id else {}),
                        },
                        publish_user_event=False,
                    )
                else:
                    add_message(
                        "user",
                        recorded,
                        metadata={
                            "slash_command": recorded,
                            **({"request_id": request_id} if request_id else {}),
                            **({"turn_id": turn_id} if turn_id else {}),
                        },
                    )
                if not private_goal_reply:
                    add_message("assistant", output, metadata=metadata)
            if private_goal_reply:
                return {
                    "success": bool(getattr(result, "success", False)),
                    "message": output,
                    "history_recorded": False,
                }
            publish_semantic(
                self._event_bus,
                "token",
                text=output,
                **({"request_id": request_id} if request_id else {}),
                **({"turn_id": turn_id} if turn_id else {}),
            )
            publish_semantic(
                self._event_bus,
                "turn_complete",
                input_tokens=0,
                output_tokens=0,
                tool_calls=0,
                stop_reason="end_turn",
                **({"request_id": request_id} if request_id else {}),
                **({"turn_id": turn_id} if turn_id else {}),
            )
            return {"success": bool(getattr(result, "success", False)), "message": output}
        except Exception as exc:
            if (
                expected_conversation_uid is not None
                and self.get_conversation_uid() != expected_conversation_uid
            ):
                return {"success": False, "message": "Conversation changed."}
            if goal_origin_uid is not None:
                logger.warning("goal command execution failed (%s)", type(exc).__name__)
                if self.get_conversation_uid() != goal_origin_uid:
                    if private_goal_reply:
                        return {
                            "success": False,
                            "message": "Conversation changed; check the goal in its original conversation.",
                        }
                    return None
                message = (
                    "Goal command could not complete in its original conversation; "
                    "use /goal requests there to check it."
                )
            else:
                logger.exception("slash command execution failed for web transport")
                message = str(exc)
            if private_goal_reply:
                return {"success": False, "message": message}
            publish_semantic(self._event_bus, "error", message=message)
            publish_semantic(
                self._event_bus,
                "turn_complete",
                input_tokens=0,
                output_tokens=0,
                tool_calls=0,
                stop_reason="error",
                **({"request_id": request_id} if request_id else {}),
                **({"turn_id": turn_id} if turn_id else {}),
            )
            return {"success": False, "message": message}

    async def cancel_current_request(self, voice_turn_id: str | None = None) -> dict[str, Any]:
        """Cancel the currently processing LLM request.

        Delegates to LLMCoordinator.cancel_current_request(). Safe to
        call when nothing is processing -- it's a no-op in that case.
        With `voice_turn_id`, only that voice turn: a typed turn or a hub
        wake that started after it is not the voice turn's to stop.
        """
        llm = self._llm_service
        if llm is None:
            return {"cancelled": False, "reason": "no llm service"}
        if voice_turn_id is not None:
            bus = self._event_bus
            acp = bus.get_service("acp_orchestrator") if bus is not None else None
            if acp is not None and acp.active:
                if acp.runner.cancel_queued(voice_turn_id):  # it never started: nothing runs for it
                    return {"cancelled": True, "queued": True}
                running = getattr(getattr(acp.runner, "_active_context", None), "request_id", None)
            else:
                running = getattr(getattr(llm, "_queue_processor", None), "open_voice_turn", None)
            if running != voice_turn_id:
                return {"cancelled": False}
        was_processing = getattr(llm, "is_processing", False)
        if hasattr(llm, "cancel_current_request"):
            llm.cancel_current_request()
        return {"cancelled": was_processing}

    async def record_interrupted_voice_reply(
        self, turn_id: str, text: str
    ) -> dict[str, Any]:
        """Keep the part of a voice reply that was played before a talk-over.

        The worker posts what reached the speaker, possibly nothing. Once the
        talked-over turn has finished unwinding, the history holds what the
        listener heard, once per voice turn: the reply playback stopped in is cut
        to it and marked interrupted, and the prose after it goes (a later tool
        call stays, its tools ran). The conversation log gets the same cut.

        Never waits on the turn: RPCs answer in order, so a Stop or an approval
        answer sent after this one would wait too. The cut is queued on the turn
        ({"recorded": False, "pending": True}) and lands once no round of it is
        left, before any later round; open windows hear `voice_reply_cut`.
        """
        llm = self._llm_service
        text = (text or "").strip()
        if llm is None or not turn_id:
            return {"recorded": False}
        approvals = getattr(getattr(llm, "tool_executor", None), "yes_approvals", None)
        if isinstance(approvals, YesApprovals):
            approvals.reply_cut(turn_id)  # its ask was never heard whole: no yes answers it
        # Capture lineage and ticket at RPC admission, before an after_turn
        # callback or logger await can observe a different conversation cursor.
        turn_serial = getattr(llm, "_continue_serial", None)
        admitted_parent_uuid = llm.current_parent_uuid
        queue = getattr(llm, "_queue_processor", None)
        if queue is None:
            return await self._cut_voice_reply(
                llm,
                turn_id,
                text,
                admitted_parent_uuid=admitted_parent_uuid,
                turn_serial=turn_serial,
            )

        def conversation():  # the live one: /resume and a new session change it
            return getattr(getattr(llm, "conversation_logger", None), "session_id", None)

        session = conversation()

        async def cut() -> None:
            if conversation() != session:
                return  # the talked-over turn is not in this conversation
            if (
                await self._cut_voice_reply(
                    llm,
                    turn_id,
                    text,
                    admitted_parent_uuid=admitted_parent_uuid,
                    turn_serial=turn_serial,
                )
            ).get("recorded"):
                from kollabor_tui.display_tap import publish_semantic

                publish_semantic(self._event_bus, "voice_reply_cut", turn_id=turn_id)

        # Under the turn lock, so the cut never lands between a tool call and its result.
        queue.after_turn(turn_id, cut)
        return {"recorded": False, "pending": True}

    async def _cut_voice_reply(
        self,
        llm: Any,
        turn_id: str,
        text: str,
        *,
        admitted_parent_uuid: str | None,
        turn_serial: int | None,
    ) -> dict[str, Any]:
        from kollabor_events.data_models import ConversationMessage

        history = llm.conversation_history
        if any(
            m.role == "assistant" and (m.metadata or {}).get("turn_id") == turn_id
            for m in history
        ):
            return {"recorded": False, "duplicate": True}
        said = [
            m
            for m in history
            if m.role == "assistant" and (m.metadata or {}).get("voice_turn_id") == turn_id
        ]
        if said:
            cut = _played_cut(text, [_reply_text(m) for m in said])
            edits: dict[int, str | None] = {}  # reply position: its new text, None drops it
            for position, message in enumerate(said):
                metadata = message.metadata or {}
                if cut is not None and position < cut[0]:
                    continue  # heard whole
                if cut is not None and position == cut[0]:
                    _set_reply_text(message, cut[1])
                    message.metadata = {**metadata, "interrupted": True, "turn_id": turn_id}
                    edits[position] = cut[1]
                elif metadata.get("tool_calls") or metadata.get("xml_tool_calls"):
                    _set_reply_text(message, "")  # never heard, but its tools ran
                    edits[position] = ""
                else:
                    history.remove(message)  # never heard
                    edits[position] = None
            rewrite = getattr(llm.conversation_logger, "rewrite_voice_turn", None)
            if edits and callable(rewrite):
                try:  # /resume and the engine's disk-seeded history read the log
                    dropped = await rewrite(turn_id, len(said), edits) or {}
                except Exception:
                    logger.warning("could not log a voice talk-over cut", exc_info=True)
                    dropped = {}
                # The next record threads under what is left, never a dropped one.
                # Keep the admission ticket across the await so an older cut
                # cannot overwrite a cursor published by a newer turn.
                while llm.current_parent_uuid in dropped:
                    next_parent_uuid = dropped[llm.current_parent_uuid]
                    if not llm.publish_cursor(next_parent_uuid, turn_serial):
                        break
            return {"recorded": bool(edits), "replaced": bool(edits)}
        if not text:
            return {"recorded": False}
        llm._add_conversation_message(
            ConversationMessage(
                role="assistant",
                content=text,
                metadata={"interrupted": True, "source": "voice", "turn_id": turn_id},
            ),
            parent_uuid=admitted_parent_uuid,
        )
        try:  # the JSONL feeds /resume and the engine's disk-seeded history
            logged_uuid = await llm.conversation_logger.log_assistant_message(
                text,
                parent_uuid=admitted_parent_uuid,
                model=getattr(getattr(llm, "api_service", None), "model", None),
            )
            llm.publish_cursor(logged_uuid, turn_serial)
        except Exception:
            logger.warning("could not log an interrupted voice reply", exc_info=True)
        return {"recorded": True}

    # === Resume (phase 4.5 step 7) ===

    async def resume_conversation(self, session_id: str) -> dict[str, Any]:
        async with self._conversation_ownership("resume") as (acp, uses_acp, mark_changed):
            return await self._resume_conversation_owned(session_id, acp, uses_acp, mark_changed)

    async def branch_conversation(
        self, session_id: str, branch_index: int
    ) -> dict[str, Any]:
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("session_id is required")
        if isinstance(branch_index, bool) or not isinstance(branch_index, int):
            raise ValueError("branch_index must be an integer")
        if branch_index < 0:
            raise ValueError("branch_index must be non-negative")
        if bool(getattr(self._llm_service, "is_processing", False)):
            raise ValueError("Cannot branch while a conversation turn is running.")

        async with self._conversation_ownership("branch") as (
            acp,
            uses_acp,
            mark_changed,
        ):
            return await self._branch_conversation_owned(
                session_id.strip(), branch_index, acp, uses_acp, mark_changed
            )

    async def _branch_conversation_owned(
        self,
        session_id: str,
        branch_index: int,
        acp: Any,
        uses_acp: bool,
        mark_changed: Callable[[], None],
    ) -> dict[str, Any]:
        llm = self._llm_service
        if llm is None:
            raise ValueError("llm service not available")

        conv_mgr = getattr(llm, "conversation_manager", None)
        if conv_mgr is None:
            raise ValueError("conversation manager not available")

        old_session_id = getattr(conv_mgr, "current_session_id", "") or ""
        previous_state = {
            name: getattr(conv_mgr, name, None)
            for name in (
                "current_session_id",
                "messages",
                "message_index",
                "context_window",
                "current_parent_uuid",
                "conversation_metadata",
            )
        }
        conv_logger = getattr(conv_mgr, "conversation_logger", None) or getattr(
            llm, "conversation_logger", None
        )
        api_service = getattr(llm, "api_service", None) or getattr(
            llm, "api_communication_service", None
        )
        logger_state = getattr(conv_logger, "__dict__", None)
        api_state = getattr(api_service, "__dict__", None)
        logger_state = dict(logger_state) if isinstance(logger_state, dict) else None
        api_state = dict(api_state) if isinstance(api_state, dict) else None
        history = getattr(llm, "conversation_history", None)
        history_state = list(history) if history is not None else None
        session_stats = getattr(llm, "session_stats", None)
        stats_state = dict(session_stats) if isinstance(session_stats, dict) else None

        def restore_object_state(target: Any, snapshot: dict[str, Any] | None) -> None:
            target_state = getattr(target, "__dict__", None)
            if snapshot is None or not isinstance(target_state, dict):
                return
            target_state.clear()
            target_state.update(snapshot)

        try:
            has_messages = bool(getattr(conv_mgr, "messages", None))
            if has_messages and hasattr(conv_mgr, "save_conversation"):
                conv_mgr.save_conversation()
                logger.info("branch: auto-saved session %r", old_session_id)
        except Exception as e:
            raise ValueError(
                f"failed to save current conversation before branching: {e}"
            ) from e

        try:
            result = conv_mgr.branch_session(session_id, branch_index)
        except Exception as e:
            result = {"success": False, "error": str(e)}

        if not isinstance(result, dict) or result.get("success") is not True:
            changed = (
                getattr(conv_mgr, "current_session_id", "") != old_session_id
                or getattr(conv_mgr, "messages", None) is not previous_state["messages"]
            )
            if changed:
                restored = False
                if old_session_id and hasattr(conv_mgr, "load_session"):
                    try:
                        restored = bool(conv_mgr.load_session(old_session_id))
                    except Exception:
                        restored = False
                if not restored:
                    for name, value in previous_state.items():
                        if hasattr(conv_mgr, name):
                            setattr(conv_mgr, name, value)
            error = result.get("error", "unknown error") if isinstance(result, dict) else "invalid response"
            raise ValueError(f"failed to branch session {session_id!r}: {error}")

        try:
            mark_changed()
            new_session_id = result.get("session_id")
            if not isinstance(new_session_id, str) or not new_session_id:
                raise ValueError("branch did not return a session id")

            conv_mgr.current_session_id = new_session_id
            raw_messages = getattr(conv_mgr, "messages", None) or []

            self._move_history_to(new_session_id)
        except Exception as e:
            for name, value in previous_state.items():
                if hasattr(conv_mgr, name):
                    setattr(conv_mgr, name, value)
            if history is not None and history_state is not None:
                if hasattr(history, "clear") and hasattr(history, "extend"):
                    history.clear()
                    history.extend(history_state)
                else:
                    llm.conversation_history = history_state
            if isinstance(session_stats, dict) and stats_state is not None:
                session_stats.clear()
                session_stats.update(stats_state)
            restore_object_state(conv_logger, logger_state)
            restore_object_state(api_service, api_state)
            if isinstance(e, ValueError) and str(e) == "branch did not return a session id":
                raise
            raise ValueError(f"failed to name branch session: {e}") from e

        from kollabor_ai.response_channels import turn_display_texts
        from kollabor_events.data_models import ConversationMessage

        loaded_messages: list[Any] = []
        display_messages: list[dict[str, Any]] = []
        raw_messages = [msg for msg in raw_messages if isinstance(msg, dict)]
        for msg, shown in zip(raw_messages, turn_display_texts(raw_messages)):
            role = str(msg.get("role", "user"))
            content = deepcopy(msg.get("content") or "")
            metadata = deepcopy(msg.get("metadata") or {})
            if msg.get("tool_uses") and not metadata.get("tool_calls") and not metadata.get("xml_tool_calls"):
                metadata["xml_tool_calls"] = [
                    {
                        "id": tool.get("id"),
                        "name": tool.get("name"),
                        "input": deepcopy(tool.get("input", {})),
                    }
                    for tool in msg["tool_uses"]
                    if isinstance(tool, dict)
                ]
            timestamp = msg.get("timestamp")
            if isinstance(timestamp, str):
                try:
                    timestamp = datetime.fromisoformat(timestamp)
                except ValueError:
                    timestamp = None
            timestamp_args = {"timestamp": timestamp} if isinstance(timestamp, datetime) else {}
            loaded_messages.append(
                ConversationMessage(
                    role=role,
                    content=content,
                    metadata=metadata,
                    thinking=msg.get("thinking"),
                    **timestamp_args,
                )
            )
            if role in ("user", "assistant") and shown != "" and not metadata.get("tool_output_batch"):
                visible = content if shown is None else shown
                display_messages.append({"role": role, "content": visible})

        history = getattr(llm, "conversation_history", None)
        if history is None:
            raise ValueError("llm.conversation_history missing")
        if hasattr(history, "clear") and hasattr(history, "extend"):
            history.clear()
            history.extend(loaded_messages)
        else:
            logger.warning(
                "branch: conversation_history is not mutable; direct assignment loses list identity"
            )
            llm.conversation_history = loaded_messages

        if hasattr(llm, "session_stats"):
            try:
                llm.session_stats["messages"] = len(loaded_messages)
            except Exception as e:
                logger.debug("branch: session_stats update error: %s", e)

        if uses_acp:
            try:
                await self._restore_conversation_acp(acp, session_id)
            except Exception as e:
                for name, value in previous_state.items():
                    if hasattr(conv_mgr, name):
                        setattr(conv_mgr, name, value)
                if hasattr(history, "clear") and hasattr(history, "extend"):
                    history.clear()
                    history.extend(history_state or [])
                elif history_state is not None:
                    llm.conversation_history = history_state
                if isinstance(session_stats, dict) and stats_state is not None:
                    session_stats.clear()
                    session_stats.update(stats_state)
                restore_object_state(conv_logger, logger_state)
                restore_object_state(api_service, api_state)
                raise ValueError(f"failed to restore ACP conversation: {e}") from e

        self._publish_chat_stream_reset()

        header = f"--- Branched from {session_id} at message {branch_index} ---"
        success_message = f"[ok] Created branch: {new_session_id}. Continue below."
        return {
            "old_session_id": old_session_id,
            "new_session_id": new_session_id,
            "branch_point": result.get("branch_point", branch_index),
            "message_count": len(loaded_messages),
            "header": header,
            "success_message": success_message,
            "messages": display_messages,
        }

    async def _resume_conversation_owned(
        self, session_id: str, acp: Any, uses_acp: bool, mark_changed: Callable[[], None]
    ) -> dict[str, Any]:
        """Load a saved session and swap it into the live conversation.

        Phase 4.5 step 7: daemon-side resume. Mirrors the legacy
        ResumeConversationPlugin _load_conversation + _load_and_display_session
        flow but uses the in-place list replacement so QueueProcessor,
        SessionManager, and the hub plugin keep their cached references
        valid (the bug fixed in commit 4b42a6f).

        Returns a plain dict rather than a typed ConversationSnapshot
        because the caller needs extra metadata (old/new session ids,
        display-ready header/success lines) that don't belong on the
        generic snapshot shape.
        """
        llm = self._llm_service
        if llm is None:
            raise ValueError("llm service not available")

        conv_mgr = getattr(llm, "conversation_manager", None)
        if conv_mgr is None:
            raise ValueError("conversation manager not available")

        # Auto-save current conversation if it has messages.
        old_session_id = getattr(conv_mgr, "current_session_id", "") or ""
        try:
            has_messages = bool(getattr(conv_mgr, "messages", None))
            if has_messages and hasattr(conv_mgr, "save_conversation"):
                conv_mgr.save_conversation()
                logger.info(f"resume: auto-saved session {old_session_id!r}")
        except Exception as e:
            logger.debug(f"resume: auto-save error (non-fatal): {e}")

        # Load the target session.
        previous_messages = getattr(conv_mgr, "messages", None)
        try:
            loaded = conv_mgr.load_session(session_id)
        except Exception as e:
            if (getattr(conv_mgr, "current_session_id", "") != old_session_id
                    or getattr(conv_mgr, "messages", None) is not previous_messages):
                mark_changed()
            raise ValueError(f"failed to load session {session_id!r}: {e}")
        if not loaded:
            if (getattr(conv_mgr, "current_session_id", "") != old_session_id
                    or getattr(conv_mgr, "messages", None) is not previous_messages):
                mark_changed()
            raise ValueError(f"failed to load session {session_id!r}")
        mark_changed()

        raw_messages = getattr(conv_mgr, "messages", None) or []

        # Generate a fresh session id for the resumed conversation, then move the
        # session id across all three subsystems in lockstep (#26 cause B):
        #   - conversation_manager.current_session_id (in-memory state)
        #   - conversation_logger.session_id (names the live append-only .jsonl)
        #   - api_service session id
        # Setting only conv_mgr leaves new turns appending to the ORIGINAL .jsonl
        # and the widget showing a name with no matching file. We do NOT call
        # conv_mgr.reset_session here because that wipes the messages we just
        # loaded -- we set the id directly to preserve the resumed history.
        try:
            from kollabor_ai.session_naming import generate_session_name

            new_session_id = generate_session_name()
            conv_mgr.current_session_id = new_session_id
            self._move_history_to(new_session_id)
        except Exception as e:
            raise ValueError(f"failed to name resumed session: {e}") from e

        # Convert raw dicts to ConversationMessage objects.
        try:
            from kollabor_events.data_models import ConversationMessage
        except Exception as e:
            raise ValueError(f"ConversationMessage import failed: {e}")

        from kollabor_ai.response_channels import turn_display_texts

        loaded_messages: list[Any] = []
        display_messages: list[dict[str, Any]] = []
        raw_messages = [msg for msg in raw_messages if isinstance(msg, dict)]
        for msg, shown in zip(raw_messages, turn_display_texts(raw_messages)):
            role = str(msg.get("role", "user"))
            content = deepcopy(msg.get("content") or "")
            metadata = deepcopy(msg.get("metadata") or {})
            if msg.get("tool_uses") and not metadata.get("tool_calls") and not metadata.get("xml_tool_calls"):
                # JSONL loads text-only model history. Keep its logged calls
                # for cards without fabricating provider-native tool calls.
                metadata["xml_tool_calls"] = [
                    {"id": tool.get("id"), "name": tool.get("name"),
                     "input": deepcopy(tool.get("input", {}))}
                    for tool in msg["tool_uses"] if isinstance(tool, dict)
                ]
            timestamp = msg.get("timestamp")
            if isinstance(timestamp, str):
                try:
                    timestamp = datetime.fromisoformat(timestamp)
                except ValueError:
                    timestamp = None
            timestamp_args = {"timestamp": timestamp} if isinstance(timestamp, datetime) else {}
            loaded_messages.append(
                ConversationMessage(
                    role=role,
                    content=content,
                    metadata=metadata,
                    thinking=msg.get("thinking"),
                    **timestamp_args,
                )
            )
            if role in ("user", "assistant") and shown != "" and not metadata.get("tool_output_batch"):
                visible = content if shown is None else shown
                display_messages.append({"role": role, "content": visible})

        # Replace history IN PLACE (list-identity preservation).
        history = getattr(llm, "conversation_history", None)
        if history is None:
            raise ValueError("llm.conversation_history missing")
        if hasattr(history, "clear") and hasattr(history, "extend"):
            history.clear()
            history.extend(loaded_messages)
        else:
            # Shouldn't happen in production; log and assign.
            logger.warning(
                "resume: conversation_history is not a mutable list; direct assignment (list identity lost)"
            )
            llm.conversation_history = loaded_messages  # type: ignore[misc]

        # Update session_stats so widgets reading it see the new count.
        if hasattr(llm, "session_stats"):
            try:
                llm.session_stats["messages"] = len(loaded_messages)
            except Exception as e:
                logger.debug(f"resume: session_stats update error: {e}")

        # The ACP stable handle now points at this new native conversation ID.
        # Persist its restored base before reporting success, so another
        # process can reopen it even if no new prompt has run yet.
        if not conv_mgr.save_session(new_session_id):
            raise ValueError(f"failed to persist resumed session {new_session_id!r}")

        if uses_acp:
            # Read the original harness binding, but open/save the continued
            # session only after all native conversation owners have its new ID.
            await self._restore_conversation_acp(acp, session_id)

        self._publish_chat_stream_reset()

        header = f"--- Resumed: {session_id[:20]}... as {new_session_id} ---"
        success_message = f"[ok] Resumed: {new_session_id}. Continue below."

        return {
            "old_session_id": old_session_id,
            "new_session_id": new_session_id,
            "message_count": len(loaded_messages),
            "header": header,
            "success_message": success_message,
            "messages": display_messages,
        }

    def _resolve_git_branch(self, cwd: str, cache_ttl: float = 60.0) -> str:
        """Cached git branch lookup. Returns empty string on failure.

        Runs `git rev-parse --abbrev-ref HEAD` in a subprocess with a 1
        second timeout. Result is cached for ``cache_ttl`` seconds so
        repeated calls from the refresher loop don't fork git every tick.
        """
        import subprocess as _sub
        import time as _time

        now = _time.monotonic()
        if self._git_branch_cache is not None:
            cached_value, cached_at = self._git_branch_cache
            if now - cached_at < cache_ttl:
                return cached_value

        branch = ""
        try:
            result = _sub.run(
                ["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"],
                capture_output=True,
                text=True,
                timeout=1.0,
            )
            if result.returncode == 0:
                branch = (result.stdout or "").strip()
        except Exception as e:
            logger.debug(f"_resolve_git_branch subprocess error: {e}")
            branch = ""

        self._git_branch_cache = (branch, now)
        return branch
