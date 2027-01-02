"""Queue processing for Kollab LLM service.

Handles message queue management, overflow strategies, and LLM turn execution.
Extracted from LLMService as part of the llm_service.py decomposition.
"""

import asyncio
import hashlib
import json
import logging
import re
import sys
import time
import traceback
import uuid
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

from kollabor_agent.execution_context import remote_task_id
from kollabor_agent.tool_executor import ToolExecutionResult
from kollabor_ai.cost_calculator import calculate_cost
from kollabor_ai.message_content import (
    MessageContent,
    combine_message_contents,
    content_to_text,
    prepend_text,
    redact_error_media,
)
from kollabor_ai.providers.errors import (
    StructuredErrorInfo,
    is_model_not_supported_error,
    structured_error_info,
)
from kollabor_ai.providers.errors import (
    is_context_overflow as is_context_overflow_info,
)
from kollabor_events.chat_stream import ROOM_INPUT, outcome_for_stop_reason
from kollabor_events.data_models import ConversationMessage
from kollabor_events.models import EventType
from kollabor_tui.display_tap import publish_semantic
from kollabor_tui.status.core_widgets import get_token_io_state
from kollabor_tui.turn_context import current_turn

from .spend_limit import SpendLimit
from .tool_call_contract import is_text_written_call, resolve_text_tool_call
from .tool_output_budget import (
    build_tool_output_store,
    pack_tool_history_and_results,
)
from .voice_admission import (
    DEVICE_VOICE_SOURCE,
    is_voice_origin,
    revoke_voice_admission_context,
    validate_voice_admission_context,
    validate_voice_origin,
)
from .yes_approval import YesApprovals

logger = logging.getLogger(__name__)

CancellationOrigin = Literal["human", "remote_task", "external"]


def _native_chat_stream_parts(content: Any) -> list[dict[str, Any]]:
    """Return restart-safe transcript parts for one native input.

    Managed uploads intentionally remain process-local. Their live projection
    resolves from the per-input content while the daemon is running; only
    HTTPS image references are stored in JSONL.
    """
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    if not isinstance(content, list):
        return []

    parts: list[dict[str, Any]] = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "text":
            text = item.get("text")
            if isinstance(text, str) and text:
                parts.append({"type": "text", "text": text})
            continue
        if item.get("type") not in {"image", "image_url"}:
            continue
        source = item.get("source")
        url = source.get("url") if isinstance(source, dict) and source.get("kind") == "url" else None
        if url is None and item.get("type") == "image_url":
            image_url = item.get("image_url")
            url = image_url.get("url") if isinstance(image_url, dict) else image_url
        if url is None:
            url = item.get("image")
        if isinstance(url, str) and url.lower().startswith("https://"):
            parts.append({"type": "image", "url": url})
    return parts


def publish_turn_error(
    renderer: Any, message: str, info: "StructuredErrorInfo"
) -> None:
    """Emit the turn's error event with its structured classification.

    The message is display data; the structured fields are the signal every
    downstream consumer (engine, web UI, ACP clients) classifies by (#720).
    """

    publish_semantic(
        renderer,
        "error",
        message=message,
        error_class=info.error_class,
        code=info.error_code,
        provider=info.provider,
        retryable=info.retryable,
        cause=info.cause,
    )


@dataclass
class TaggedInput:
    """Typed input a client follows by request id (#551).

    Not a QueuedInput: overflow may drop it like any typed message. Its turn's
    events carry ``request_ids``, so the client's stream ends on this turn's
    completion, not on one that was already running when the input arrived.
    """

    content: MessageContent
    request_ids: tuple[str, ...]
    # Admission serial frozen at admission (#676 r7): the monotonic ticket
    # this turn claimed when it was admitted. Cursor writes resolve by
    # admission order, so the ticket travels with the item like parent_uuid.
    admission_serial: int | None = None
    # Chain position frozen at admission (#676): the parent this turn's user
    # row was logged under. The queue must parent from this, not from the
    # mutable ``current_parent_uuid`` pointer a detached completion (hub
    # mention, voice reply) may advance while the input sits queued.
    parent_uuid: str | None = None
    # Authenticated operator words carried to the resulting history message.
    operator_inputs: tuple[dict[str, str], ...] = ()
    # Exact durable user row created for this queued input, when admission
    # persisted one. Kept distinct from parent_uuid, which is also a chain link.
    history_row_uuid: str | None = field(default=None, kw_only=True)
    # Authored display text when the model payload also contains hidden
    # context/media that must not become part of the transcript input row.
    stream_display_content: str | None = field(default=None, kw_only=True)
    # The stream can route queue controls only for explicitly marked plugin
    # admissions; ordinary native and daemon handoff inputs keep their own API.
    stream_origin: str | None = field(default=None, kw_only=True)


@dataclass
class QueueHandoffInput(TaggedInput):
    """A daemon queue item already in native provider custody.

    The request and dispatch-attempt IDs bind Stop retention to the exact
    worker attempt. It remains a TaggedInput for event correlation, but unlike
    page-local typed input it must not be swept when the active model turn is
    stopped.
    """

    queue_request_id: str = ""
    attempt_id: str = ""
    room_prompt: str | None = field(default=None, repr=False)
    membership_context: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.queue_request_id, str)
            or not self.queue_request_id
            or self.request_ids != (self.queue_request_id,)
        ):
            raise ValueError("queue handoff request identity is invalid")
        if not isinstance(self.attempt_id, str) or not self.attempt_id:
            raise ValueError("queue handoff attempt identity is invalid")


def batch_request_ids(messages: List[Any]) -> tuple[str, ...]:
    """The request ids a batch answers (#551)."""
    return tuple(i for m in messages if isinstance(m, (TaggedInput, QueuedInput)) for i in m.request_ids)


@dataclass
class QueuedInput:
    """A user message with routing metadata preserved through queue batching."""

    content: MessageContent
    voice: dict
    origin_context: dict[str, Any] | None = None
    # Authenticated model-only context for this input, such as the phone locale.
    prompt_context: str | None = None
    # Marks a system-initiated corrective nudge (first-turn stall revival,
    # #453): never resets the nudge budget, so it cannot loop.
    is_system_nudge: bool = False
    # Admission serial frozen at admission (#676 r7); see
    # TaggedInput.admission_serial. Nudges leave it None; cursor writes for
    # batches without an admission ticket are rejected by LLMService.
    admission_serial: int | None = None
    # Chain position frozen at admission (#676); see TaggedInput.parent_uuid.
    # Nudges leave it None and keep the pointer fallback.
    parent_uuid: str | None = None
    # Authenticated operator words carried to the resulting history message.
    operator_inputs: tuple[dict[str, str], ...] = ()
    # Exact durable user row created for this queued input, when admission
    # persisted one. Kept distinct from parent_uuid, which is also a chain link.
    history_row_uuid: str | None = field(default=None, kw_only=True)
    request_ids: tuple[str, ...] = field(default=(), kw_only=True)


_UNFINISHED_TAG_RE = re.compile(r"<([a-zA-Z_][\w-]*)>?\s*$")


def first_turn_stall_signature(response_text: str) -> tuple[str, str] | None:
    """Detect a reply that stalled instead of acting (#453).

    Returns (kind, detail) when the reply ends in one of the two stall
    shapes seen in detached first turns, else None:
    - ("unfinished_tool_tag", "<tag>") — trailing unclosed or truncated
      tool tag with no matching closer anywhere in the reply.
    - ("announced_no_action", "") — reply ends with ':' right after
      announcing the next step, the todo-plan-then-idle shape.
    """
    text = (response_text or "").rstrip()
    if not text:
        return None
    match = _UNFINISHED_TAG_RE.search(text)
    if match:
        tag = match.group(1)
        if f"</{tag}>" not in text:
            return ("unfinished_tool_tag", f"<{tag}>")
    if text.endswith(":"):
        return ("announced_no_action", "")
    return None


def _same_live_room(older: Any, newer: Any) -> bool:
    """Two grants that hold, from one LiveKit room: its user went on talking (#3506)."""
    return (
        validate_voice_admission_context(older)
        and validate_voice_admission_context(newer)
        and all(
            older.get(key) == newer.get(key)
            for key in ("voice_session_id", "generation", "voice_tool_policy")
        )
    )


def merge_livekit_origin_contexts(messages: List[Any]) -> dict[str, Any] | None:
    contexts = [
        item.origin_context
        for item in messages
        if isinstance(item, QueuedInput)
        and isinstance(item.origin_context, dict)
        and item.origin_context.get("source") == "livekit_voice"
    ]
    if not contexts:
        return None

    def fail_closed() -> dict[str, Any]:
        for context in contexts:
            revoke_voice_admission_context(context)
        # No grant, but the newest voice turn's id: its reply stream takes only
        # events stamped with it, and would never end.
        return _invalid_voice_context(_voice_turn_id(contexts[-1]))

    # Any plain or untrusted item mixed into the batch invalidates voice
    # authority for the combined LLM turn.
    if len(contexts) != len(messages):
        return fail_closed()
    if not all(_same_live_room(contexts[0], context) for context in contexts):
        return fail_closed()

    selected_context = dict(contexts[-1])
    selected_capability = selected_context.get("admission_capability")
    for context in contexts[:-1]:
        if context.get("admission_capability") != selected_capability:
            revoke_voice_admission_context(context)
    return selected_context


def merge_device_voice_contexts(messages: List[Any]) -> dict[str, Any] | None:
    """The /voice plugin's batch: its turn's grant, or fail closed (every tool refused).

    Any /voice item makes the turn a voice turn, so the voice policy applies
    whether or not its grant holds: one without a valid capability (never
    admitted, mixed with typed input, or two turns at once) runs no tool.
    """
    items = [
        m
        for m in messages
        if isinstance(m, QueuedInput)
        and (m.voice or (m.origin_context or {}).get("source") == DEVICE_VOICE_SOURCE)
    ]
    if not items:
        return None
    contexts = [item.origin_context for item in items]
    if (
        len(items) == len(messages)
        and all(validate_voice_origin(c) and c.get("source") == DEVICE_VOICE_SOURCE for c in contexts)
        and len({c.get("turn_id") for c in contexts}) == 1
    ):
        return dict(contexts[-1])
    for context in contexts:
        revoke_voice_admission_context(context)
    return _invalid_device_voice_context()


def merge_voice_origin_contexts(messages: List[Any]) -> dict[str, Any] | None:
    """The tool context of a batch: a LiveKit room's turn, a /voice turn, or none."""
    return merge_livekit_origin_contexts(messages) or merge_device_voice_contexts(messages)


def _config_int(config: Any, key: str, default: int) -> int:
    """Read an integer setting without letting test doubles leak into policy."""
    if config is None:
        return default
    if hasattr(config, "get"):
        try:
            value = config.get(key, default)
        except Exception:
            return default
    else:
        value = getattr(config, key, default)
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return default
    return default


# Hard ceiling on continuation turns in one uninterrupted chain. LOOP 2 here and
# the hub wake loop (kollabor/llm/message_handler.py) share it. Runaway
# backstop, NOT a work limit: it sits far above any healthy investigation depth
# (lapis's real chain was 34 turns). It only stops a no-progress spin
# (turn_completed never flips) from looping forever; one such spin grew a hung
# process to 5.7GB (2026-07-03). Replaces the old 300s wall-clock deadline that
# guillotined healthy multi-turn chains.
MAX_CONTINUATION_TURNS = 500

# Identical failing tool batches in a row before a chain is stopped.
MAX_CONSECUTIVE_ERRORS = 3

# Stop-hook blocks honored per user turn (#357). Each honored block costs one
# extra model round; a hook that blocks unconditionally would otherwise loop to
# MAX_CONTINUATION_TURNS. Hooks that respect the `stop_hook_active` stdin flag
# never hit this.
MAX_STOP_HOOK_CONTINUATIONS = 3

# Tokens of system prompt + tool schemas that never shrink, taken off the window
# before tool output is budgeted (`kollabor.llm.context_overhead_tokens`).
# Measured 2026-10-02 from the first-turn prompt_tokens of 169 real sessions
# (~134 tool schemas): median 33,718, p90 37,253, max 45,316. 48,000 clears the
# max; the old 60,000 guess ate 47% of a 128K window.
DEFAULT_CONTEXT_OVERHEAD_TOKENS = 48000

# Shown when a provider chokes on a reply that is not the JSON object it expects
# (`'str' object has no attribute 'get'`): the profile's provider type or
# endpoint does not match what is actually answering.
_API_FORMAT_MISMATCH_MESSAGE = (
    "API format mismatch. The endpoint's reply does not match this profile's "
    "provider type.\n"
    "Check the profile's provider and base_url in ~/.kollab/config.json "
    "(or re-run /setup), then restart."
)


class RepeatedToolErrorBreaker:
    """Spots a chain that keeps hitting the same failing tool call.

    Shared by the queue drain (LOOP 2) and the hub wake loop. Feed it
    ``QueueProcessor._last_tool_error_sig`` after every turn; it trips once
    ``limit`` consecutive turns carry an identical signature. A turn with no
    failure, or a different one, starts the count over.
    """

    def __init__(self, limit: int = MAX_CONSECUTIVE_ERRORS) -> None:
        self.limit = limit
        self.count = 0
        self._sig: Optional[str] = None

    def observe(self, sig: Optional[str]) -> bool:
        """Record one turn's error signature; True when the chain is stuck."""
        sig = sig if isinstance(sig, str) and sig else None
        self.count = (self.count + 1 if sig == self._sig else 1) if sig else 0
        self._sig = sig
        return self.count >= self.limit


def tool_error_signature(
    failed: List[ToolExecutionResult],
    inputs_by_id: Dict[str, Any],
) -> Optional[str]:
    """Only the same call failing the same way repeats a signature (#452)."""
    if not failed:
        return None
    parts = []
    for result in failed:
        digest = hashlib.sha1(
            json.dumps(
                inputs_by_id.get(result.tool_id), sort_keys=True, default=str
            ).encode()
        ).hexdigest()[:12]
        parts.append(f"{result.tool_type}:{digest}:{(result.error or '')[:80]}")
    return "|".join(parts)


def _should_ingest(result: ToolExecutionResult) -> bool:
    """Check if a tool result is worth ingesting into the context ledger."""
    output = result.output if result.success else result.error
    return bool(output) and len(output.encode("utf-8", errors="replace")) >= 8192


def _tool_results_requiring_followup(
    results: List[ToolExecutionResult],
) -> List[ToolExecutionResult]:
    """Return tool results that need another LLM turn.

    Every result does, so the model sees what came back. The exception is a
    tool that ends the turn on purpose: hub_msg / hub_reply with wait="true"
    means "send, then stop", and its result says so with metadata["end_turn"].
    That releases the whole batch, provided nothing in it failed: an error is
    something the model has to see.
    """
    if all(r.success for r in results) and any(
        r.metadata.get("end_turn") is True for r in results
    ):
        return []
    return list(results)


def _cap_tool_output(text: str, max_chars: int) -> str:
    """Bound a single tool result so one command can't flood the context.

    The universal net for everything that returns content into history — shell
    output, grep, find, MCP results, and any future tool. (File reads are
    already capped at the source with file-specific guidance.) Truncates on a
    line boundary and appends a note telling the agent how to narrow the call.
    """
    if not text or max_chars <= 0 or len(text) <= max_chars:
        return text
    head = text[:max_chars]
    newline = head.rfind("\n")
    if newline > max_chars // 2:
        head = head[:newline]
    omitted = len(text) - len(head)
    return (
        head
        + f"\n\n[output truncated — ~{max(1, omitted // 3500)}K+ tokens omitted to "
        "protect the context window. Re-run more narrowly (head/tail, a tighter "
        "grep pattern, or a more specific path) to see the rest.]"
    )


def _last_provider_reasoning(api_service: Any) -> Optional[Dict[str, Any]]:
    """The last response's provider-native reasoning dict, or None."""
    getter = getattr(api_service, "get_last_provider_reasoning", None)
    reasoning = getter() if callable(getter) else None
    return reasoning if isinstance(reasoning, dict) and reasoning else None


def _assistant_history_usage_metadata(
    session_stats: Dict[str, Any],
    thinking_duration: float,
    provider_reasoning: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Return the metadata shared by native and XML assistant history writes.

    ``provider_reasoning`` rides on the assistant message so the next request
    can hand the model its own reasoning back.
    """
    metadata: Dict[str, Any] = {
        "usage": {
            "input_tokens": session_stats.get("input_tokens", 0),
            "output_tokens": session_stats.get("output_tokens", 0),
            "thinking_duration": thinking_duration,
        }
    }
    if provider_reasoning:
        metadata["provider_reasoning"] = provider_reasoning
    return metadata


def _xml_tool_call_entries(all_tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return XML tool calls in the display-only history shape.

    ``{id, name, input}`` mirrors the JSONL logger's entries. The key stays
    ``xml_tool_calls`` (never ``tool_calls``) so ``_prepare_messages`` cannot
    send providers assistant tool_calls they never issued; the engine's
    history mirror renames it for the web UI.
    """
    entries = []
    for index, tool in enumerate(all_tools):
        # A call written as text (resolve_text_tool_call) carries its
        # arguments as ``input``, like a native call.
        arguments = tool.get("input")
        if not isinstance(arguments, dict):
            arguments = {
                key: value
                for key, value in tool.items()
                if key not in ("type", "id", "raw", "_position")
            }
        entries.append(
            {
                "id": tool.get("id", f"xml_{index}"),
                "name": tool.get("type", "unknown"),
                "input": arguments,
            }
        )
    return entries


def _unique_xml_tool_call_ids(
    history: List[Any],
    tools: List[Dict[str, Any]],
    reserved_ids: List[str] | None = None,
) -> List[Dict[str, Any]]:
    """Give parser-generated XML IDs a session-wide unique display identity.

    The response parser restarts ordinal IDs such as ``terminal_0`` on each
    model response. Tool events use these IDs while a call is live, and the
    same IDs are persisted with their assistant/result records, so a collision
    would merge two cards both live and after reload.
    """
    used_ids = {value for value in reserved_ids or [] if isinstance(value, str) and value}
    for message in history:
        metadata = (
            message.get("metadata")
            if isinstance(message, dict)
            else getattr(message, "metadata", None)
        )
        if not isinstance(metadata, dict):
            continue
        for key in ("tool_calls", "xml_tool_calls"):
            calls = metadata.get(key)
            if not isinstance(calls, list):
                continue
            used_ids.update(
                call["id"]
                for call in calls
                if isinstance(call, dict)
                and isinstance(call.get("id"), str)
                and call["id"]
            )

    unique_tools = []
    for index, tool in enumerate(tools):
        if not isinstance(tool, dict):
            unique_tools.append(tool)
            continue
        tool_id = tool.get("id")
        if not isinstance(tool_id, str) or not tool_id:
            tool_id = f"xml_{index}"
        if tool_id in used_ids:
            base_id = tool_id
            while True:
                tool_id = f"{base_id}_{uuid.uuid4().hex}"
                if tool_id not in used_ids:
                    break
            tool = {**tool, "id": tool_id}
        used_ids.add(tool_id)
        unique_tools.append(tool)
    return unique_tools


def _voice_turn_id(origin: Any) -> str | None:
    """The LiveKit voice turn an origin context belongs to, if any."""
    if isinstance(origin, dict) and origin.get("source") == "livekit_voice":
        turn_id = origin.get("turn_id")
        if isinstance(turn_id, str) and turn_id:
            return turn_id
    return None


_TIMEOUT_EXCEPTION_NAMES = frozenset(
    {
        "APITimeoutError",  # openai / anthropic-style SDKs
        "TimeoutError",
        "ReadTimeout",
        "ConnectTimeout",
        "ConnectTimeoutError",
        "ConnectionTimeoutError",
    }
)
def _is_timeout_exception(exc: BaseException) -> bool:
    """Timeout classification across provider SDKs, by type only.

    The SDKs raise unrelated timeout hierarchies, so match on the class
    name and the structured boundary classification instead of importing
    them all. Rendered message text is display data (#549, #720): an
    untyped exception whose text says "timed out" is not a timeout, and
    retrying on that guess duplicates side effects.
    """
    if type(exc).__name__ in _TIMEOUT_EXCEPTION_NAMES:
        return True
    return structured_error_info(exc).error_class == "timeout"



def _invalid_voice_context(turn_id: str | None) -> dict[str, Any]:
    """A voice batch that failed closed: every tool refused, its events still stamped."""
    context: dict[str, Any] = {"source": "livekit_voice", "voice_tool_policy": "invalid"}
    if turn_id:
        context["turn_id"] = turn_id
    return context


def _invalid_device_voice_context() -> dict[str, Any]:
    """A /voice batch that failed closed: every tool refused."""
    return {"source": DEVICE_VOICE_SOURCE, "voice_tool_policy": "invalid"}


def _xml_display_metadata(
    all_tools: List[Dict[str, Any]],
    response: str,
    clean_response: str,
    hid_text_calls: bool = False,
) -> Dict[str, Any]:
    """Display-only history metadata for a reply with XML tool tags.

    The stored content stays the reply as the model wrote it: providers get it
    back on every later request, so the model sees its own calls. The web UI
    reads these keys instead, which ``_prepare_messages`` never sends to a
    provider: ``display_content`` (the reply without its tags) and
    ``xml_tool_calls``. The engine's history mirror turns them into the text
    and tool cards it renders (kollabor_engine.history_xml_tools). A reply whose
    only tags were echoes of its native calls (``hid_text_calls``) gets just
    ``display_content``.
    """
    if not all_tools and not hid_text_calls:
        return {}
    metadata: Dict[str, Any] = {}
    if all_tools:
        metadata["xml_tool_calls"] = _xml_tool_call_entries(all_tools)
    if clean_response != response:
        metadata["display_content"] = clean_response or ""
    return metadata


def _xml_tool_result_entry(result: Any, content: str) -> Dict[str, Any]:
    """One XML tool result, display-only, for its web tool card.

    The batched results message joins every result into one text, and a single
    result can span many lines, so the web pairs each card with its result by id.
    """
    entry: Dict[str, Any] = {
        "id": result.tool_id,
        "content": content,
        "tool_execution_time": round(float(result.execution_time or 0), 3),
    }
    if not result.success:
        entry["is_error"] = True
    metadata = {
        key: deepcopy(value) for key, value in (result.metadata or {}).items()
        if key in {"diffs", "diff_info"} or key.startswith("tool_output_")
    }
    if metadata:
        entry["metadata"] = metadata
    return entry


class _SpendLimitReached(Exception):
    """A provider retry was blocked because the conversation reached its spend limit."""


class QueueProcessor:
    """Handles queue processing and LLM turn execution.

    Responsibilities:
    - Message queue management with overflow strategies
    - Batch message processing
    - Conversation continuation (agentic turns)
    - Deduped LLM turn execution (_execute_llm_turn)
    - Queue state management (is_processing, turn_completed, etc.)

    Key Design:
    - _execute_llm_turn() deduplicates _process_message_batch and _continue_conversation
    - Only difference: _process_message_batch adds user message first
    - All queue state owned by this class (accessed via properties on LLMService)
    """

    # Set by the coordinator (#3506): whether the user listens to this agent right now.
    voice_mode: Any = None
    _unsaid_answer: str | None = None  # the next round's reminder to say the answer
    _said_it_all: bool = False  # the last round ended on a spoken line, and no more was promised
    _spoken_turn: bool | None = None  # the running turn began with the user's voice

    # This agent's spend limit (#2168), set by the app. None: nothing limits it.
    spend_limit: SpendLimit | None = None
    on_spend_pause: Callable[[], None] | None = None  # work waits for the limit
    _cut_origin: dict[str, Any] | None = None  # the voice grant of the spoken turn that the limit cut
    _goes_on: bool = False  # after a raise, until what is left of the cut turn has ended

    def __init__(
        self,
        conversation_history: List[ConversationMessage],
        session_stats: Dict[str, Any],
        stats: Dict[str, Any],
        queue_metrics: Dict[str, Any],
        task_config,
        api_service,
        tool_executor,
        response_parser,
        message_display_service,
        renderer,
        config,
        event_bus,
        conversation_logger,
        streaming_handler,
        native_tools_handler,
        add_message_fn: Callable,
        max_queue_size: int,
    ):
        """Initialize queue processor.

        Args:
            conversation_history: Shared conversation history list (mutable reference)
            session_stats: Shared session stats dict (mutable reference)
            stats: Shared stats dict (mutable reference)
            queue_metrics: Shared queue metrics dict (mutable reference)
            task_config: LLMTaskConfig for queue settings
            api_service: APICommunicationService instance
            tool_executor: ToolExecutor instance
            response_parser: ResponseParser instance
            message_display_service: MessageDisplayService instance
            renderer: TerminalRenderer instance
            config: Config service instance
            event_bus: EventBus instance
            conversation_logger: KollaborConversationLogger instance
            streaming_handler: StreamingHandler instance
            native_tools_handler: NativeToolsHandler instance
            add_message_fn: Callback to add message to conversation (LLMService._add_conversation_message)
            max_queue_size: Maximum queue size
        """
        # Shared mutable containers (passed by reference)
        self.conversation_history = conversation_history
        self.session_stats = session_stats
        self.stats = stats
        self._queue_metrics = queue_metrics

        # Configuration and dependencies
        self.task_config = task_config
        self.api_service = api_service
        self.tool_executor = tool_executor
        self.response_parser = response_parser
        self.message_display_service = message_display_service
        self.renderer = renderer
        self.config = config
        self.event_bus = event_bus
        self.conversation_logger = conversation_logger
        self._streaming_handler = streaming_handler
        self._native_tools_handler = native_tools_handler
        self._add_message_fn = add_message_fn
        self._native_stream_inputs: dict[str, dict[str, Any]] = {}
        self._native_stream_messages: dict[str, list[ConversationMessage]] = {}
        self._persisted_native_stream_ids: set[str] = set()

        # Tool output has a producer-level spill boundary and a batch-level
        # packing boundary. The artifact root is session/project scoped so the
        # model can reopen the exact output after this turn.
        self._tool_output_store = build_tool_output_store(
            config,
            conversation_logger,
        )
        self._tool_output_max_chars = _config_int(
            config,
            "kollabor.llm.max_tool_output_chars",
            80000,
        )
        self._tool_output_preview_chars = _config_int(
            config,
            "kollabor.llm.tool_output_preview_chars",
            12000,
        )
        self._tool_output_batch_override = _config_int(
            config,
            "kollabor.llm.max_tool_batch_output_chars",
            0,
        )
        configure_output = getattr(tool_executor, "configure_tool_output_store", None)
        if callable(configure_output):
            configure_output(
                self._tool_output_store,
                max_result_chars=self._tool_output_max_chars,
                preview_chars=self._tool_output_preview_chars,
            )

        # Queue state (owned by QueueProcessor, accessed via properties)
        self.processing_queue: asyncio.Queue[Any] = asyncio.Queue(
            maxsize=max_queue_size
        )
        self.max_queue_size = max_queue_size
        self._chain_idle_event = asyncio.Event()
        self._chain_idle_event.set()
        self._forced_send_lock = asyncio.Lock()
        self._forced_send_clear = asyncio.Event()
        self._forced_send_clear.set()
        self._forced_send_owner: object | None = None
        self._forced_priority_count = 0
        self._forced_plugin_batch_request_id: str | None = None
        self._published_plugin_stream_ids: set[str] = set()
        # Trusted multi-step admissions reserve capacity while writing the
        # matching durable user row. Ordinary producers count reservations as
        # occupied, so they cannot steal a promised slot during an await.
        self._admission_reservations: dict[object, int] = {}
        # Exact daemon queue handoffs remain protected while queued and while
        # the drain temporarily owns them in a local batch.
        self._queue_handoffs: dict[str, tuple[QueueHandoffInput, str]] = {}
        self._drained_batch_messages: tuple[Any, ...] = ()
        self._drained_handoff_items: tuple[QueueHandoffInput, ...] = ()
        self._drained_handoff_started = False
        self._active_turn_handoff_attempts: tuple[str, ...] = ()
        self.dropped_messages = 0
        self.is_processing = False
        self.turn_completed = False
        # Pipe runs may bound provider requests without changing interactive,
        # service, or unattended agent turns.
        self.pipe_turn_limit: int | None = None
        self.pipe_turn_count = 0
        self.pipe_turn_limit_reached = False
        # Stop-hook block state (#357): `stop_hook_active` marks a Stop event
        # fired on a continuation the hook itself requested (Claude Code
        # parity, hooks read it on stdin), the counter caps blocks per turn.
        self._stop_hook_active = False
        self._stop_hook_continuations = 0
        # First-turn stall revival budget (#453): one corrective system
        # nudge per real inbound batch. Only process_message_batch resets
        # it, and never for a batch that is itself a nudge.
        self._first_turn_nudge_budget = 0
        self.active_origin_context: dict[str, Any] | None = None
        self._turn_token: Any = None  # current_turn stamp (_stamp_turn)
        self.active_request_ids: tuple[str, ...] = ()  # what the running batch answers (#551)
        self._queued_terminal_tasks: set[asyncio.Task] = set()
        self._cancel_processing = False
        self._cancel_generation = 0
        self._cancel_origin: CancellationOrigin | None = None
        self._last_cleared_cancellation: tuple[int, CancellationOrigin] | None = None
        self._active_drain_cancellation: tuple[int, CancellationOrigin] | None = None
        self.cancellation_message_shown = False
        # Last provider/turn error, for typed outcomes (goal spec 8.6):
        # the goal driver pauses on provider errors instead of burning
        # turns against a dead endpoint. Cleared at turn start.
        self.last_turn_error: str | None = None
        self.last_turn_error_code: str | None = None
        self.last_turn_error_class: str | None = None

        # Mutex to prevent concurrent _execute_llm_turn calls. Without this,
        # _hub_continue and process_queue can interleave turns (evidence:
        # turn counters 37,1,38,2,39,3 in logs), corrupting shared qp state.
        self._turn_lock = asyncio.Lock()

        # Processing state (owned by QueueProcessor)
        self.current_processing_tokens = 0
        self.processing_start_time: Optional[float] = None
        self._last_tool_error_sig: Optional[str] = None
        # Watchdog heartbeat: monotonic timestamp of the last real forward
        # progress (a turn executed, a message processed). The TurnWatchdog
        # compares now - last_progress_at against a stuck threshold to detect
        # a wedged session (is_processing stuck True with nothing advancing).
        # Bumped by mark_progress(); starts "now" so a fresh processor is not
        # instantly flagged.
        self.last_progress_at = time.monotonic()

    @property
    def spend_paused(self) -> bool:
        """At its spend limit the agent makes no model call, and new messages wait in the queue (#2168)."""
        return self.spend_limit is not None and self.spend_limit.paused

    @property
    def _cut_by_limit(self) -> bool:
        """The limit ended a turn that still owed the model a call. Kept with the chat's counters."""
        return self.spend_limit is not None and bool(self.session_stats.get("cut_by_spend_limit"))

    def _wait_for_limit(self, *, cut: bool = False) -> None:
        if self.voice_mode is not None:
            self.voice_mode.paused(cut=cut)
        if self.on_spend_pause is not None:
            self.on_spend_pause()

    def _publish_spend(self) -> None:
        """Windows show how much of its limit the agent used."""
        if self.spend_limit is not None and self.spend_limit.limit_usd is not None:
            publish_semantic(self.renderer, "spend_limit", state=self.spend_limit.state())

    def take_up_after_limit(self) -> bool:
        """True when a drain has work that waited for the limit. A cut turn is open again, so the drain finishes it."""
        cut = self.session_stats.pop("cut_by_spend_limit", 0)
        if cut:
            self.turn_completed = False
            self._goes_on = True
            current_turn.set({})  # whoever asked for the cut turn or follows it was told that it ended
        if cut == 2:  # it stays under the voice rules; after a restart its grant is gone, so its tools are refused
            self.active_origin_context, self._cut_origin = self._cut_origin or _invalid_voice_context(None), None
        return bool(cut) or not self.processing_queue.empty()

    async def _end_turn_at_limit(self) -> None:
        """End the turn instead of calling the model. The tool calls before it have their results already."""
        if not self._cut_by_limit:
            self.message_display_service.display_system_message(self.spend_limit.pause_text)
            self._cut_origin = None  # a new chat may have dropped the turn it belonged to
        if is_voice_origin(self.active_origin_context):
            self._cut_origin = self.active_origin_context
        spoken = self._cut_origin is not None or self.session_stats.get("cut_by_spend_limit") == 2
        self.session_stats["cut_by_spend_limit"] = 2 if spoken else 1
        self.turn_completed = True
        self.active_voice = None
        self.active_origin_context = None
        await self._persist_native_input_outcomes(self.active_request_ids, "spend_limit")
        self._publish_spend()
        self._publish_turn_end(stop_reason="spend_limit")
        self.active_request_ids = ()
        self._stamp_turn(None)
        self._wait_for_limit(cut=True)

    @property
    def is_processing(self) -> bool:
        """True while a chain (a queue drain, a hub continuation, a goal turn) runs."""
        return getattr(self, "_is_processing", False)

    @is_processing.setter
    def is_processing(self, value: bool) -> None:
        # Lowering it is the one place every chain ends, whoever lowers it (a
        # driver's finally, the goal driver, the watchdog's heal), so a remote
        # request's turn can never be left open by a path that forgot to say so.
        was = self.is_processing
        self._is_processing = value
        idle_event = getattr(self, "_chain_idle_event", None)
        if idle_event is not None:
            if value:
                idle_event.clear()
            else:
                idle_event.set()
        if was and not value:
            approvals = getattr(getattr(self, "tool_executor", None), "yes_approvals", None)
            if isinstance(approvals, YesApprovals):
                approvals.on_reply_done()  # its reply is finished: a yes answers what it asked
            self.note_chain_end()

    @property
    def cancel_processing(self) -> bool:
        """Whether the current queue drain has been cancelled."""
        return self._cancel_processing

    @cancel_processing.setter
    def cancel_processing(self, value: bool) -> None:
        # Direct legacy writes are treated as external cancellation requests.
        # This still advances the generation, so they supersede a relay-owned
        # token rather than being cleared by an older relay cancellation.
        if value:
            self.request_cancellation(origin="external")
        else:
            if not hasattr(self, "_cancel_generation"):
                self._cancel_generation = 0
            cancel_origin = getattr(self, "_cancel_origin", None)
            if getattr(self, "_cancel_processing", False) and cancel_origin is not None:
                self._last_cleared_cancellation = (
                    getattr(self, "_cancel_generation", 0),
                    cancel_origin,
                )
            self._cancel_processing = False
            self._cancel_origin = None

    @property
    def cancel_generation(self) -> int:
        return self._cancel_generation

    @property
    def cancel_origin(self) -> CancellationOrigin | None:
        return self._cancel_origin

    @property
    def voice_model_origin(self) -> dict[str, Any] | None:
        """The origin context whose voice settings pick the running turn's model.

        Only a turn that began with the user's voice has one: spoken words that join a
        typed turn never change its model halfway (#3506).
        """
        return self.active_origin_context if self._spoken_turn else None

    def request_cancellation(
        self, *, origin: CancellationOrigin, preserve_queued: bool = False
    ) -> int:
        """Set the cancellation latch and return its supersession generation.

        Human Stop keeps admitted inputs queued for the next drain. The
        ``preserve_queued`` flag also keeps them queued for a force-send
        handover, so its item can be inserted ahead of older work after the
        current turn settles.
        """
        if origin not in {"human", "remote_task", "external"}:
            raise ValueError("invalid cancellation origin")
        if not isinstance(preserve_queued, bool):
            raise ValueError("preserve_queued must be a bool")
        self._cancel_generation += 1
        self._cancel_processing = True
        self._cancel_origin = origin
        if (
            self.is_processing
            and getattr(self, "_active_drain_cancellation", None) is None
        ):
            self._active_drain_cancellation = (self._cancel_generation, origin)
        retain_queued = origin == "human" or preserve_queued
        self._restore_unstarted_queue_handoffs(preserve_queued=retain_queued)
        if not retain_queued:
            self._end_queued_chat()
        return self._cancel_generation

    def _clear_cancellation_if_current(
        self, generation: int, origin: CancellationOrigin
    ) -> bool:
        """Clear only the cancellation token still owned by this drain."""
        if (
            isinstance(generation, bool)
            or not isinstance(generation, int)
            or self.is_processing
            or not self._cancel_processing
            or self._cancel_origin != origin
            or self._cancel_generation != generation
        ):
            return False
        self._last_cleared_cancellation = (generation, origin)
        self._cancel_processing = False
        self._cancel_origin = None
        return True

    def clear_stale_cancellation(self, generation: int) -> bool:
        """Release an idle cancellation before it can cancel a later drain."""
        if (
            isinstance(generation, bool)
            or not isinstance(generation, int)
            or self.is_processing
            or not self._cancel_processing
            or self._cancel_generation != generation
            or self._cancel_origin == "remote_task"
        ):
            return False
        origin = self._cancel_origin
        if origin is not None:
            self._last_cleared_cancellation = (generation, origin)
        self._cancel_processing = False
        self._cancel_origin = None
        logger.info(
            "Cleared stale cancellation latch (origin=%s generation=%d)",
            origin or "unknown",
            generation,
        )
        return True

    async def begin_forced_send(self) -> object:
        """Block ordinary input while a forced stop/admission transaction runs."""
        lock = getattr(self, "_forced_send_lock", None)
        if not isinstance(lock, asyncio.Lock):
            lock = self._forced_send_lock = asyncio.Lock()
        await lock.acquire()
        token = object()
        self._forced_send_owner = token
        self._forced_priority_count = 0
        event = getattr(self, "_forced_send_clear", None)
        if event is None:
            event = self._forced_send_clear = asyncio.Event()
            event.set()
        event.clear()
        return token

    def end_forced_send(self, token: object) -> bool:
        """Release only the transaction that owns the forced-send gate."""
        if token is not getattr(self, "_forced_send_owner", None):
            lock = getattr(self, "_forced_send_lock", None)
            # Make cleanup retryable after this token already released the
            # gate. A different owner or a still-locked gate remains a hard
            # failure; possessing a stale token cannot unlock it.
            return (
                getattr(self, "_forced_send_owner", None) is None
                and (not isinstance(lock, asyncio.Lock) or not lock.locked())
            )
        self._forced_send_owner = None
        self._forced_priority_count = 0
        event = getattr(self, "_forced_send_clear", None)
        if event is not None:
            event.set()
        lock = getattr(self, "_forced_send_lock", None)
        if isinstance(lock, asyncio.Lock) and lock.locked():
            lock.release()
        return True

    def owns_forced_send(self, token: object) -> bool:
        return (
            token is getattr(self, "_forced_send_owner", None)
            and token is not None
        )

    async def wait_for_forced_send(self) -> None:
        """Wait before ordinary admission can clear a forced-stop latch."""
        event = getattr(self, "_forced_send_clear", None)
        if event is not None:
            await event.wait()

    async def wait_until_idle(self) -> None:
        """Wait until the current queue drain has completed its terminal path."""
        if not self.is_processing:
            return
        event = getattr(self, "_chain_idle_event", None)
        if event is None:
            raise RuntimeError("queue drain settlement signal is unavailable")
        await event.wait()

    def clear_force_cancellation(self, generation: int) -> bool:
        """Clear a force-send Stop only if it still owns the idle chain."""
        if (
            isinstance(generation, bool)
            or not isinstance(generation, int)
            or self.is_processing
            or self._cancel_generation != generation
        ):
            return False
        if not self._cancel_processing:
            # The owning drain may already have released this exact Stop.
            return (
                self._cancel_origin is None
                and getattr(self, "_last_cleared_cancellation", None)
                == (generation, "human")
            )
        if self._cancel_origin != "human":
            return False
        self._last_cleared_cancellation = (generation, "human")
        self._cancel_processing = False
        self._cancel_origin = None
        return True

    def reserve_admission_slot(self) -> object | None:
        """Reserve one bounded queue slot for a trusted admission path."""
        queue = getattr(self, "processing_queue", None)
        max_size = getattr(self, "max_queue_size", 0)
        if queue is None or isinstance(max_size, bool) or not isinstance(max_size, int) or max_size <= 0:
            return None
        reservations = getattr(self, "_admission_reservations", None)
        if not isinstance(reservations, dict):
            reservations = self._admission_reservations = {}
        local_reserved = (
            len(getattr(self, "_drained_batch_messages", ()))
            if not getattr(self, "_drained_handoff_started", False)
            else 0
        )
        if queue.qsize() + len(reservations) + local_reserved >= max_size:
            return None
        token = object()
        reservations[token] = getattr(self, "_cancel_generation", 0)
        return token

    def release_admission_slot(self, reservation: object) -> bool:
        """Release an uncommitted reservation; tokens are one-use."""
        reservations = getattr(self, "_admission_reservations", None)
        return isinstance(reservations, dict) and reservations.pop(
            reservation, None
        ) is not None

    def refresh_admission_slot(
        self, reservation: object, *, expected_generation: int
    ) -> bool:
        """Carry a reservation only across its owner's exact Stop generation."""
        reservations = getattr(self, "_admission_reservations", None)
        if not isinstance(reservations, dict) or reservation not in reservations:
            return False
        if (
            isinstance(expected_generation, bool)
            or not isinstance(expected_generation, int)
            or getattr(self, "_cancel_generation", 0) != expected_generation
        ):
            return False
        queue = getattr(self, "processing_queue", None)
        max_size = getattr(self, "max_queue_size", 0)
        if (
            queue is None
            or isinstance(max_size, bool)
            or not isinstance(max_size, int)
            or queue.qsize()
            + len(reservations)
            + (
                len(getattr(self, "_drained_batch_messages", ()))
                if not getattr(self, "_drained_handoff_started", False)
                else 0
            )
            > max_size
        ):
            return False
        reservations[reservation] = expected_generation
        return True

    def owns_admission_slot(self, reservation: object) -> bool:
        reservations = getattr(self, "_admission_reservations", None)
        return isinstance(reservations, dict) and reservation in reservations

    def owns_current_admission_slot(self, reservation: object) -> bool:
        """Whether a reservation still belongs to the current Stop generation."""
        reservations = getattr(self, "_admission_reservations", None)
        return (
            isinstance(reservations, dict)
            and reservation in reservations
            and reservations[reservation] == getattr(self, "_cancel_generation", 0)
        )

    def commit_admission_slot(
        self, reservation: object, message: Any, *, priority: bool = False
    ) -> bool:
        """Consume a reservation and enqueue without an intervening await.

        Stop advances the cancellation generation. A stale token is consumed
        and refused before the message can enter the provider queue.
        """
        reservations = getattr(self, "_admission_reservations", None)
        if not isinstance(reservations, dict) or reservation not in reservations:
            return False
        if not isinstance(priority, bool):
            return False
        handoff_ledger = getattr(self, "_queue_handoffs", None)
        if isinstance(message, QueueHandoffInput) and isinstance(handoff_ledger, dict):
            if message.attempt_id in handoff_ledger:
                reservations.pop(reservation, None)
                return False
        generation = reservations.pop(reservation)
        if generation != getattr(self, "_cancel_generation", 0):
            return False
        queue = getattr(self, "processing_queue", None)
        if queue is None:
            return False
        try:
            queue.put_nowait(message)
        except asyncio.QueueFull:
            return False
        if priority:
            # put_nowait accounts for unfinished work and wakes a waiting
            # getter. Rotation/insertion is synchronous, so that getter cannot
            # observe the item before it has moved ahead of older queued work.
            if getattr(self, "_forced_send_owner", None) is not None:
                # Every item in one held forced-send transaction belongs ahead
                # of the pre-existing queue, in the order it was admitted.
                # Repeated appendleft/rotate would reverse a multi-message
                # batch, so put the new item after the prior forced prefix.
                priority_count = max(
                    0, int(getattr(self, "_forced_priority_count", 0))
                )
                queue._queue.pop()
                queue._queue.insert(min(priority_count, len(queue._queue)), message)
                self._forced_priority_count = priority_count + 1
            else:
                queue._queue.rotate(1)
        if isinstance(message, QueueHandoffInput):
            if not isinstance(handoff_ledger, dict):
                handoff_ledger = self._queue_handoffs = {}
            handoff_ledger[message.attempt_id] = (message, "queued")
        self.mark_progress()
        metrics = getattr(self, "_queue_metrics", None)
        if isinstance(metrics, dict):
            metrics["total_enqueue_attempts"] = metrics.get("total_enqueue_attempts", 0) + 1
            metrics["total_enqueue_successes"] = metrics.get("total_enqueue_successes", 0) + 1
        return True

    def rollback_committed_admission(self, message: Any) -> bool:
        """Remove one exact, not-yet-consumed admission during its sync commit.

        Queue handoff calls this only before yielding back to the event loop,
        while the just-enqueued object cannot yet have been consumed by the
        drain task. Identity matching keeps a rollback from removing an equal
        older message.
        """
        queue = getattr(self, "processing_queue", None)
        entries = getattr(queue, "_queue", None)
        if queue is None or entries is None:
            return False
        for index, current in enumerate(entries):
            if current is message:
                del entries[index]
                queue.task_done()
                queue._wakeup_next(queue._putters)
                if isinstance(message, QueueHandoffInput):
                    handoffs = getattr(self, "_queue_handoffs", None)
                    if isinstance(handoffs, dict):
                        owned = handoffs.get(message.attempt_id)
                        if owned is not None and owned[0] is message:
                            handoffs.pop(message.attempt_id, None)
                return True
        return False

    def _has_unreserved_capacity(self) -> bool:
        queue = getattr(self, "processing_queue", None)
        max_size = getattr(self, "max_queue_size", 0)
        reservations = getattr(self, "_admission_reservations", None)
        reserved = len(reservations) if isinstance(reservations, dict) else 0
        local_reserved = (
            len(getattr(self, "_drained_batch_messages", ()))
            if not getattr(self, "_drained_handoff_started", False)
            else 0
        )
        return (
            queue is not None
            and isinstance(max_size, int)
            and not isinstance(max_size, bool)
            and queue.qsize() + reserved + local_reserved < max_size
        )

    def _end_queued_chat(self) -> None:
        """End request-tagged queued work for cancellation that abandons the queue."""
        queue = getattr(self, "processing_queue", None)
        for item in [
            i
            for i in getattr(queue, "_queue", ())
            if (
                isinstance(i, TaggedInput)
                and not isinstance(i, QueueHandoffInput)
            )
            or (isinstance(i, QueuedInput) and bool(i.request_ids))
        ]:
            self._end_queued(item)

    def has_queued_queue_handoffs(self) -> bool:
        """Whether a not-yet-started daemon handoff needs a QP drain."""
        queue = getattr(self, "processing_queue", None)
        handoffs = getattr(self, "_queue_handoffs", {})
        return bool(
            isinstance(handoffs, dict)
            and any(status == "queued" for _item, status in handoffs.values())
        ) or bool(
            queue is not None
            and any(isinstance(item, QueueHandoffInput) for item in queue._queue)
        )

    def _finish_active_queue_handoffs(self) -> None:
        """Release QP's in-flight custody records after a terminal drain path."""
        attempts = getattr(self, "_active_turn_handoff_attempts", ())
        handoffs = getattr(self, "_queue_handoffs", None)
        if isinstance(handoffs, dict):
            for attempt_id in attempts:
                handoffs.pop(attempt_id, None)
        self._active_turn_handoff_attempts = ()

    def _restore_unstarted_queue_handoffs(
        self, *, preserve_queued: bool = False
    ) -> None:
        """Restore unstarted local work when it must remain queued."""
        if getattr(self, "_drained_handoff_started", False):
            return
        messages = tuple(getattr(self, "_drained_batch_messages", ()))
        if not messages:
            return
        handoffs = tuple(
            item for item in messages if isinstance(item, QueueHandoffInput)
        )
        if not handoffs and not preserve_queued:
            return
        queue = getattr(self, "processing_queue", None)
        entries = getattr(queue, "_queue", None)
        if queue is None or entries is None:
            return
        if not preserve_queued:
            for item in messages:
                if isinstance(item, TaggedInput) and not isinstance(item, QueueHandoffInput):
                    self._schedule_end_dropped_persisted(
                        item, "Stopped before this message ran. Send it again."
                    )
                elif isinstance(item, QueuedInput) and item.request_ids:
                    self._schedule_end_dropped_persisted(
                        item, "Stopped before this message ran. Send it again."
                    )
        # The messages were removed from this queue moments ago. Reinsert all
        # queued work for Stop/force-send, or only protected handoffs and
        # untagged voice input for other cancellation origins. Preserve order
        # and keep them ahead of work admitted while the local batch was held.
        retained = tuple(
            item
            for item in messages
            if preserve_queued
            or isinstance(item, QueueHandoffInput)
            or (isinstance(item, QueuedInput) and not item.request_ids)
        )
        for item in reversed(retained):
            if not any(current is item for current in entries):
                entries.appendleft(item)
            if isinstance(item, QueueHandoffInput):
                handoffs_by_attempt = getattr(self, "_queue_handoffs", {})
                if isinstance(handoffs_by_attempt, dict):
                    handoffs_by_attempt[item.attempt_id] = (item, "queued")
        self._drained_batch_messages = ()
        self._drained_handoff_items = ()
        self._drained_handoff_started = False

    def _end_queued(self, item: Any) -> None:
        """Take a chat message out of the queue unrun, and end its stream."""
        queue = self.processing_queue
        queue._queue.remove(item)
        queue.task_done()
        queue._wakeup_next(queue._putters)
        self._schedule_end_dropped_persisted(
            item, "Stopped before this message ran. Send it again."
        )

    def clear_remote_task_cancellation(self, generation: int) -> bool:
        """Clear an idle relay cancellation only if no newer request replaced it."""
        if (
            isinstance(generation, bool)
            or not isinstance(generation, int)
            or self.is_processing
            or self._cancel_generation != generation
        ):
            return False
        if not self._cancel_processing:
            # The owning drain may already have released this exact token.
            return (
                self._cancel_origin is None
                and getattr(self, "_last_cleared_cancellation", None)
                == (generation, "remote_task")
            )
        if self._cancel_origin != "remote_task":
            return False
        self._last_cleared_cancellation = (generation, "remote_task")
        self._cancel_processing = False
        self._cancel_origin = None
        return True

    def mark_progress(self) -> None:
        """Record that forward progress just happened (watchdog heartbeat).

        Called at the start of every LLM turn and whenever work is enqueued.
        A session that stops calling this while is_processing stays True is
        wedged, and the TurnWatchdog will recover it.
        """
        self.last_progress_at = time.monotonic()

    def _resolve_text_tool_calls(
        self,
        tools: List[Dict[str, Any]],
        has_native_tools: bool = False,
        reserved_tool_ids: List[str] | None = None,
        native_tool_calls: List[Any] | None = None,
    ) -> List[Dict[str, Any]]:
        """Send each call written as text (<tool_call>, <functions.NAME>) to
        the tool it names, with the names the native path uses.

        Beside native calls such a block echoes one of them (gpt-5.6-luna
        repeated its hub_msg arguments as <tool_call>): it never runs, so no
        call runs twice. Other tags run unless they match a native call.
        """
        if has_native_tools:
            echoes = [tool for tool in tools if is_text_written_call(tool)]
            if echoes:
                logger.info("Not running %d text-written call(s) beside native calls", len(echoes))
                tools = [tool for tool in tools if not is_text_written_call(tool)]
        if native_tool_calls:
            native_inputs = []
            for call in native_tool_calls:
                name = getattr(call, "name", "")
                arguments = getattr(call, "input", None)
                if isinstance(arguments, dict):
                    arguments = {key: value for key, value in arguments.items() if value is not None}
                    if name == "terminal" and arguments.get("background") is False:
                        arguments.pop("background")
                    if name == "hub_msg":
                        arguments = {key: value for key, value in arguments.items() if value != ""}
                    native_inputs.append((name, arguments))
            kept = []
            for tool in tools:
                name = tool.get("type")
                arguments = {
                    key: value for key, value in tool.items()
                    if key not in {"type", "id", "raw", "_position"} and value is not None
                }
                if name == "terminal" and arguments.get("background") is False:
                    arguments.pop("background")
                if name == "hub_msg":
                    arguments = {
                        {"target": "to", "content": "message", "wait_attr": "wait",
                         "force_attr": "force"}.get(key, key): value
                        for key, value in arguments.items() if value != ""
                    }
                if not any(name == native_name and arguments == native_args
                           for native_name, native_args in native_inputs):
                    kept.append(tool)
            tools = kept
        if any(tool.get("type") == "mcp_tool" for tool in tools):
            mcp = getattr(self._native_tools_handler, "mcp_integration", None)
            mcp_names = set(getattr(mcp, "tool_registry", None) or {})
            plugin_names = set(
                getattr(self.tool_executor, "plugin_handlers", None) or {}
            )
            tools = [
                resolve_text_tool_call(
                    tool,
                    mcp_tool_names=mcp_names,
                    plugin_handler_names=plugin_names,
                )
                for tool in tools
            ]
        return _unique_xml_tool_call_ids(
            self.conversation_history, tools, reserved_tool_ids
        )

    def _drain_env_block(self) -> str:
        """Drain pending env events and render as an [env: N events] block.

        Returns an empty string when the queue plugin isn't loaded or
        no events are pending. Never raises.
        """
        try:
            event_bus = getattr(self, "_event_bus", None) or getattr(
                self, "event_bus", None
            )
            if event_bus is None:
                return ""
            queue = event_bus.get_service("env_queue")
            if queue is None:
                return ""
            from kollabor_ai.notifications import render_env_block

            return render_env_block(queue.drain())
        except Exception:
            return ""

    def _attach_context(self, blocks: List[Tuple[str, str]]) -> None:
        """Give the model this request's context blocks without editing history.

        Blocks ride on the newest user or tool message, one no provider has
        seen yet, in ``metadata["injected_context"]``; the API service puts them
        in front of that message on this and every later request. A message the
        model saw never changes, so every provider's prompt-prefix cache holds
        across tool loops and user turns. (Moving the blocks to each new user
        message rewrote the previous one: the cache fell to the system prompt.)

        A keyed block is state (session context, hub status): it is sent again
        only when its text changed or the message carrying it left the history
        (compaction, resume). A block keyed "" is a one-shot notice.
        """
        history = self.conversation_history
        carried = getattr(self, "_carried_context", {})
        fresh = [
            (key, text)
            for key, text in blocks
            if text
            and not (
                key in carried
                and carried[key][1] == text
                and any(m is carried[key][0] for m in history)
            )
        ]
        target = next(
            (m for m in reversed(history) if getattr(m, "role", "") in ("user", "tool")),
            None,
        )
        if not fresh or target is None:
            return
        block = "\n\n---\n\n".join(text for _, text in fresh)
        prior = target.metadata.get("injected_context")
        target.metadata["injected_context"] = (
            f"{prior}\n\n---\n\n{block}" if prior else block
        )
        for key, text in fresh:
            if key:
                carried[key] = (target, text)
        self._carried_context = carried

    def _is_unattended_runtime(self) -> bool:
        """True when this processor runs inside a detached daemon (#453).

        Interactive and attach sessions have a human watching the reply;
        only an unattended daemon turn needs the corrective nudge.
        """
        if not self.event_bus:
            return False
        layout = self.event_bus.get_service("layout_manager")
        return str(getattr(layout, "runtime_mode", "") or "") == "daemon"

    async def _maybe_nudge_first_turn_stall(
        self, response_text: str
    ) -> None:
        """Queue one corrective nudge for a stalled first turn (#453).

        A zero-tool reply that ends mid-tool-tag or right after announcing
        a next step leaves a detached agent idle with nobody watching. The
        nudge is a plain queued message, so the existing drain loop handles
        the revival exactly like a peer nudge. One per real inbound batch;
        a nudge batch never re-arms the budget, so it cannot loop.
        """
        if self._first_turn_nudge_budget <= 0:
            return
        if not self._is_unattended_runtime():
            return
        signature = first_turn_stall_signature(response_text)
        if signature is None:
            return
        kind, detail = signature
        self._first_turn_nudge_budget = 0
        if kind == "unfinished_tool_tag":
            content = (
                f"Your last reply ended with an unfinished tool tag {detail} "
                "and no tool ran. Finish the tool call now — emit the "
                "complete tag with its closing marker — or state plainly "
                "that no tool is needed and complete the task."
            )
        else:
            content = (
                "Your last reply announced the next step but made no tool "
                "call. Take that step now using your tools, or report the "
                "task complete."
            )
        logger.info(
            "First-turn stall detected (%s); queueing corrective nudge (#453)",
            kind,
        )
        await self.enqueue(
            QueuedInput(content=content, voice={}, is_system_nudge=True)
        )

    async def enqueue(self, message: MessageContent) -> bool:
        """Enqueue message with overflow strategy.

        Returns True only when the message entered the queue and will run. False
        means it never will: the strategy dropped it, or a Stop fenced it while
        it waited for room. Its stream has already ended, so callers must not
        report it as accepted (#589).
        """
        self._track_native_stream_input(message)
        # Watchdog heartbeat: new work arriving is activity — keeps a session
        # that just received a message from being flagged as wedged.
        self.mark_progress()
        if isinstance(message, QueuedInput):
            # Voice admission must never acknowledge a message silently dropped
            # by an overflow strategy. Reject before modifying the queue.
            if not self._has_unreserved_capacity():
                await self._end_dropped_persisted(message)
                raise asyncio.QueueFull
            self.processing_queue.put_nowait(message)
            self._list_waiting_words(message)
            return True
        self._queue_metrics["total_enqueue_attempts"] += 1

        if self.task_config.queue.log_queue_events:
            logger.debug(
                f"Attempting to enqueue message (queue size: {self.processing_queue.qsize()}/{self.max_queue_size})"
            )

        # Try immediate enqueue
        try:
            if not self._has_unreserved_capacity():
                raise asyncio.QueueFull
            self.processing_queue.put_nowait(message)
            await self._publish_plugin_stream_input(message)
            self._queue_metrics["total_enqueue_successes"] += 1
            if self.task_config.queue.log_queue_events:
                logger.debug("Message enqueued successfully")
            return True
        except asyncio.QueueFull:
            pass

        strategy = self.task_config.queue.overflow_strategy
        generation = getattr(self, "_cancel_generation", 0)

        try:
            if strategy == "drop_oldest":
                admitted = await self._drop_oldest_strategy(message)
            elif strategy == "drop_newest":
                self._drop_newest_strategy()  # always raises: the new message is refused
                admitted = False
            elif strategy == "block":
                admitted = await self._block_strategy(
                    message, cancellation_generation=generation
                )
            else:
                admitted = await self._unknown_strategy(message)
        except RuntimeError:
            await self._end_dropped_persisted(message)
            raise
        if not admitted:
            return False
        if (
            getattr(self, "_cancel_generation", 0) != generation
            and isinstance(message, TaggedInput)
            and message in self.processing_queue._queue
        ):
            # A Stop swept the queue while this waited for room: no drain runs it
            # until the next message, so it ends as the swept ones did.
            await self._end_queued_persisted(message)
            return False
        await self._publish_plugin_stream_input(message)
        return True

    def _list_waiting_words(self, item: QueuedInput) -> None:
        """While a turn runs, the chat lists spoken words that wait for its next step (#3506)."""
        origin = item.origin_context
        if (
            not self.is_processing
            or len(item.request_ids) != 1
            or not isinstance(origin, dict)
            or not is_voice_origin(origin)
            or origin.get("voice_hidden") is True
        ):
            return
        words = content_to_text(item.content)
        publish_semantic(
            self.renderer,
            "user_message",
            role="user",
            text=words,
            display_text=words,
            request_id=item.request_ids[0],
            input_id=item.request_ids[0],
            chat_stream_trigger_llm=True,
        )

    async def _publish_plugin_stream_input(self, item: Any) -> None:
        """Publish a triggered plugin row only after its queue outcome is known."""
        if (
            not isinstance(item, TaggedInput)
            or isinstance(item, QueueHandoffInput)
            or item.stream_origin != "plugin"
            or len(item.request_ids) != 1
            or not isinstance(item.request_ids[0], str)
            or not item.request_ids[0]
            or not isinstance(item.stream_display_content, str)
            or not item.stream_display_content.strip()
        ):
            return
        request_id = item.request_ids[0]
        published = getattr(self, "_published_plugin_stream_ids", None)
        if not isinstance(published, set):
            published = self._published_plugin_stream_ids = set()
        if request_id in published:
            return
        pending_record = getattr(self, "_native_stream_inputs", {}).get(request_id)
        logger_service = getattr(self, "conversation_logger", None)
        update_metadata = getattr(
            logger_service, "update_user_message_metadata", None
        )
        row_uuid = item.history_row_uuid
        target_outcome = next(
            (
                message.metadata.get("chat_stream_outcome")
                for message in getattr(self, "conversation_history", ())
                if isinstance(getattr(message, "metadata", None), dict)
                and message.metadata.get("chat_stream_pending_input_id")
                == request_id
                and message.metadata.get("chat_stream_outcome")
                in {"completed", "failed", "cancelled"}
            ),
            None,
        )
        for message in getattr(self, "conversation_history", ()):
            metadata = getattr(message, "metadata", None)
            if (
                not isinstance(metadata, dict)
                or metadata.get("chat_stream_pending_input_id") != request_id
            ):
                continue
            metadata.pop("chat_stream_pending_input_id", None)
            metadata.update(
                {
                    "input_id": request_id,
                    "request_id": request_id,
                    "chat_stream_display_text": item.stream_display_content,
                    "chat_stream_trigger_llm": True,
                    "status": target_outcome or "queued",
                }
            )
        published.add(request_id)
        publish_semantic(
            self.renderer,
            "user_message",
            role="user",
            text=content_to_text(item.content),
            request_id=request_id,
            input_id=request_id,
            chat_stream_trigger_llm=True,
            display_text=item.stream_display_content,
        )
        if (
            isinstance(pending_record, dict)
            and pending_record.get("plugin_pending_admission") is True
            and isinstance(row_uuid, str)
            and row_uuid
            and callable(update_metadata)
        ):
            updates = {
                "input_id": request_id,
                "request_id": request_id,
                "chat_stream_display_text": item.stream_display_content,
                "chat_stream_trigger_llm": True,
            }
            if target_outcome is not None:
                updates["chat_stream_outcome"] = target_outcome
                updates["status"] = target_outcome
            else:
                updates["status"] = "queued"
            try:
                persisted = await update_metadata(
                    row_uuid,
                    expected_metadata={
                        "chat_stream_pending_input_id": request_id
                    },
                    updates=updates,
                    remove_metadata_keys=("chat_stream_pending_input_id",),
                )
            except Exception:
                logger.exception(
                    "Could not persist plugin input admission %s", request_id
                )
            else:
                if persisted is not True:
                    logger.warning(
                        "Plugin input admission row did not match %s", request_id
                    )

    def _track_native_stream_input(self, item: Any) -> None:
        """Register a durable single-input row before overflow can end it."""
        if not isinstance(item, (TaggedInput, QueuedInput)):
            return
        request_ids = item.request_ids
        row_uuid = item.history_row_uuid
        if (
            len(request_ids) != 1
            or not isinstance(request_ids[0], str)
            or not request_ids[0]
            or not isinstance(row_uuid, str)
            or not row_uuid
        ):
            return
        native_inputs = getattr(self, "_native_stream_inputs", None)
        if not isinstance(native_inputs, dict):
            native_inputs = self._native_stream_inputs = {}
        native_inputs[request_ids[0]] = {
            "history_row_uuid": row_uuid,
            "content": deepcopy(
                item.stream_display_content
                if isinstance(item, TaggedInput)
                and isinstance(item.stream_display_content, str)
                else item.content
            ),
            "chat_stream_input_count": 1,
            "plugin_pending_admission": (
                isinstance(item, TaggedInput)
                and item.stream_origin == "plugin"
            ),
        }

    def _queued_plugin_input(self, request_id: str) -> TaggedInput | QueuedInput | None:
        """Find one exact input the chat lists as queued: a plugin's, or spoken words."""
        queue = getattr(self, "processing_queue", None)
        entries = getattr(queue, "_queue", None)
        if entries is None:
            return None
        return next(
            (
                item
                for item in entries
                if getattr(item, "request_ids", None) == (request_id,)
                and not isinstance(item, QueueHandoffInput)
                and (isinstance(item, QueuedInput) or item.stream_origin == "plugin")
            ),
            None,
        )

    async def cancel_queued_plugin_input(self, request_id: str) -> bool:
        """Cancel one exact, queued input (_queued_plugin_input) and persist its outcome."""
        if not isinstance(request_id, str) or not request_id:
            return False
        item = self._queued_plugin_input(request_id)
        if item is None:
            return False
        queue = self.processing_queue
        queue._queue.remove(item)
        queue.task_done()
        queue._wakeup_next(queue._putters)
        if isinstance(item, QueuedInput):
            revoke_voice_admission_context(item.origin_context)
        await self._persist_native_input_outcomes((request_id,), "cancelled")
        return True

    def prioritize_queued_plugin_input(self, request_id: str) -> bool:
        """Move one exact input forward and reserve its isolated next batch."""
        if not isinstance(request_id, str) or not request_id:
            return False
        forced_batch_id = getattr(self, "_forced_plugin_batch_request_id", None)
        if forced_batch_id not in (None, request_id):
            return False
        item = self._queued_plugin_input(request_id)
        if item is None:
            return False
        queue = self.processing_queue
        entries = queue._queue
        if entries[0] is item:
            self._forced_plugin_batch_request_id = request_id
            return True
        entries.remove(item)
        entries.appendleft(item)
        self._forced_plugin_batch_request_id = request_id
        return True

    def clear_forced_plugin_batch(self, request_id: str) -> bool:
        """Release an isolated batch reservation whose Send Now did not commit."""
        if getattr(self, "_forced_plugin_batch_request_id", None) != request_id:
            return False
        self._forced_plugin_batch_request_id = None
        return True

    async def _end_dropped_persisted(
        self,
        item: Any,
        why: str = "The agent's queue was full, so this message was dropped. Send it again.",
    ) -> None:
        """Persist a durable admission's outcome before publishing its end."""
        request_ids = getattr(item, "request_ids", ())
        if isinstance(request_ids, tuple) and request_ids:
            await self._persist_native_input_outcomes(request_ids, "error")
        await self._publish_plugin_stream_input(item)
        self._end_dropped(item, why)

    def _schedule_end_dropped_persisted(
        self,
        item: Any,
        why: str = "The agent's queue was full, so this message was dropped. Send it again.",
    ) -> None:
        """Persist a sync cancellation's queued outcomes before its end event."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # Preserve persist-before-end semantics for synchronous callers as
            # well; there is no running app loop here to own the persistence task.
            asyncio.run(self._end_dropped_persisted(item, why))
            return

        pending = getattr(self, "_queued_terminal_tasks", None)
        if not isinstance(pending, set):
            pending = self._queued_terminal_tasks = set()
        task = loop.create_task(self._end_dropped_persisted(item, why))
        pending.add(task)

        def release_task(done: asyncio.Task) -> None:
            pending.discard(done)
            if done.cancelled():
                return
            error = done.exception()
            if error is not None:
                logger.error(
                    "Could not persist queued input cancellation outcome",
                    exc_info=(type(error), error, error.__traceback__),
                )

        task.add_done_callback(release_task)

    async def _end_queued_persisted(self, item: Any) -> None:
        """Remove one queued item and persist its terminal outcome first."""
        queue = self.processing_queue
        queue._queue.remove(item)
        queue.task_done()
        queue._wakeup_next(queue._putters)
        await self._end_dropped_persisted(
            item, "Stopped before this message ran. Send it again."
        )

    def _end_dropped(
        self,
        item: Any,
        why: str = "The agent's queue was full, so this message was dropped. Send it again.",
    ) -> None:
        """A chat message that never runs: its stream ends, saying why (#551)."""
        if isinstance(item, TaggedInput):
            ids = list(item.request_ids)
        elif isinstance(item, QueuedInput):
            if not item.request_ids:
                return
            ids = list(item.request_ids)
        else:
            return
        publish_semantic(self.renderer, "error", request_ids=ids, message=why)
        publish_semantic(
            self.renderer, "turn_complete", stop_reason="error", request_ids=ids
        )

    async def _end_requests(self, why: str) -> None:
        """A chain stopped short of its turn's completion still ends the requests
        it answers: their streams wait for one, and the next turn would name them."""
        if not self.active_request_ids and not self._goes_on:
            return
        request_ids = self.active_request_ids
        await self._persist_native_input_outcomes(request_ids, "error")
        self._publish_ended(request_ids, why)
        self.active_request_ids = ()
        self._stamp_turn(None)

    def _publish_ended(self, request_ids: tuple[str, ...], why: str) -> None:
        ids = list(request_ids)
        publish_semantic(self.renderer, "error", request_ids=ids, message=why)
        self._publish_turn_end(stop_reason="error", request_ids=ids)

    def _publish_turn_end(self, **fields: Any) -> None:
        self._goes_on = False
        publish_semantic(self.renderer, "turn_complete", **fields)

    async def _drop_oldest_strategy(self, message: MessageContent) -> bool:
        """Drop oldest task to make room. False when a rival took the freed slot (#589)."""
        if self.task_config.queue.log_queue_events:
            logger.debug("Applying drop_oldest strategy")

        # Find oldest task by start_time from task manager
        # Note: We need access to task_manager metadata here
        # For now, we'll drop from queue directly
        try:
            await self._end_dropped_persisted(self._pop_oldest_droppable())
            self._queue_metrics["drop_oldest_count"] += 1
            if self.task_config.queue.log_queue_events:
                logger.info("Dropped oldest message from queue")
        except asyncio.QueueEmpty:
            pass

        await asyncio.sleep(0.01)

        try:
            if not self._has_unreserved_capacity():
                raise asyncio.QueueFull
            self.processing_queue.put_nowait(message)
            self._queue_metrics["total_enqueue_successes"] += 1
            return True
        except asyncio.QueueFull:
            self.dropped_messages += 1
            await self._end_dropped_persisted(message)
            return False

    def _pop_oldest_droppable(self) -> Any:
        """Remove the oldest ordinary queue item, skipping protected handoffs."""
        queue = self.processing_queue
        for item in tuple(queue._queue):
            if isinstance(item, QueuedInput):
                raise RuntimeError(
                    "Queue is full; cannot discard an admitted voice request"
                )
            if isinstance(item, QueueHandoffInput):
                continue
            queue._queue.remove(item)
            queue.task_done()
            queue._wakeup_next(queue._putters)
            return item
        raise asyncio.QueueEmpty

    def _drop_newest_strategy(self) -> None:
        """Raise error when queue is full."""
        self._queue_metrics["drop_newest_count"] += 1
        if self.task_config.queue.log_queue_events:
            logger.debug("Applying drop_newest strategy - raising RuntimeError")
        raise RuntimeError(
            f"Queue is full (max size: {self.max_queue_size}) and overflow strategy is 'drop_newest'"
        )

    async def _block_strategy(
        self, message: MessageContent, *, cancellation_generation: int
    ) -> bool:
        """Block until space, timeout, or Stop fences the pending admission."""
        self._queue_metrics["block_count"] += 1
        if self.task_config.queue.log_queue_events:
            logger.debug(
                f"Applying block strategy (timeout: {self.task_config.queue.block_timeout}s)"
            )

        start_time = time.time()
        poll_interval = 0.01

        while True:
            if getattr(self, "_cancel_generation", 0) != cancellation_generation:
                await self._end_dropped_persisted(
                    message, "Stopped before this message ran. Send it again."
                )
                return False
            if self._has_unreserved_capacity():
                try:
                    self.processing_queue.put_nowait(message)
                    self._queue_metrics["total_enqueue_successes"] += 1
                    return True
                except asyncio.QueueFull:
                    pass

            elapsed = time.time() - start_time
            if (
                self.task_config.queue.block_timeout is not None
                and elapsed >= self.task_config.queue.block_timeout
            ):
                self._queue_metrics["block_timeout_count"] += 1
                if self.task_config.queue.log_queue_events:
                    logger.warning(
                        f"Block timeout after {elapsed:.2f}s, dropping message"
                    )
                self.dropped_messages += 1
                await self._end_dropped_persisted(message)
                return False

            await asyncio.sleep(poll_interval)

    async def _unknown_strategy(self, message: MessageContent) -> bool:
        """Handle unknown overflow strategy."""
        logger.warning(
            f"Unknown overflow strategy '{self.task_config.queue.overflow_strategy}', defaulting to drop_oldest"
        )
        try:
            await self._end_dropped_persisted(self._pop_oldest_droppable())
            if not self._has_unreserved_capacity():
                raise asyncio.QueueFull
            self.processing_queue.put_nowait(message)
            self._queue_metrics["total_enqueue_successes"] += 1
            return True
        except (asyncio.QueueEmpty, asyncio.QueueFull):
            self.dropped_messages += 1
            await self._end_dropped_persisted(message)
            return False

    def note_chain_end(self) -> None:
        """Tell the hub a whole chain just ended (a remote request's turn ends here).

        Every exit reports, through `is_processing` falling: a chain that
        finished, one the user cancelled, and one that died (a turn that raised,
        an exception leaving the driver). Only the dead one is failed. Nothing
        left to do means no message queued behind it and no other turn
        mid-flight; a chain that yielded to a queued message is not over, the one
        that takes over reports instead. A bare `is_processing` is false for a
        moment between a tool result and the next model call, so only its
        falling edge, with an empty queue and a free turn lock, is the signal.
        """
        try:
            if self.processing_queue.empty() and not self._turn_lock.locked():
                hub = self.event_bus.get_service("hub_plugin") if self.event_bus else None
                if hub is not None:
                    # A chain that leaves without completing died: an exception
                    # still in flight (this runs from a finally), the watchdog's
                    # heal, any exit nobody recorded. A user cancel is not a failure.
                    died = not self.cancel_processing and (
                        not self.turn_completed or self._cut_by_limit or sys.exc_info()[0] is not None
                    )
                    hub.network_chain_ended(failed=bool(self.last_turn_error) or died)
        except Exception as exc:
            logger.debug(f"note_chain_end error: {exc}")

    async def process_queue(
        self,
        task_manager,
        process_message_batch_fn: Callable,
        continue_conversation_fn: Callable,
    ):
        """Drain local input without inheriting a scheduling peer's authority."""
        if self.spend_paused:
            return self._wait_for_limit()
        token = remote_task_id.set(None)
        try:
            return await self._drain_queue(task_manager, process_message_batch_fn, continue_conversation_fn)
        finally:
            remote_task_id.reset(token)

    async def _drain_queue(
        self,
        task_manager,
        process_message_batch_fn: Callable,
        continue_conversation_fn: Callable,
    ):
        """Process queued messages.

        Args:
            task_manager: BackgroundTaskManager for accessing task metadata
            process_message_batch_fn: Callable to process message batch
            continue_conversation_fn: Callable to continue conversation
        """
        if self.cancel_processing:
            self.clear_stale_cancellation(self.cancel_generation)
        self._active_drain_cancellation = None
        if not self._goes_on:  # what is left of a cut turn keeps its model
            self._spoken_turn = None
        self.is_processing = True
        self.current_processing_tokens = 0
        self.processing_start_time = time.time()
        logger.info("Started processing queue")

        native_turn_id: str | None = None
        native_turn_context_tokens: list[Any] = []

        def clear_native_turn_context() -> None:
            nonlocal native_turn_id
            if self._goes_on and native_turn_id is not None:  # stopped between two calls: nothing else tells its end
                self._publish_turn_end(stop_reason=self._terminal_stop_reason())
            while native_turn_context_tokens:
                token = native_turn_context_tokens.pop()
                try:
                    current_turn.reset(token)
                except (RuntimeError, ValueError):
                    pass
            native_turn_id = None

        def start_native_input_turn(messages: list[Any]) -> None:
            nonlocal native_turn_id
            request_ids = batch_request_ids(messages)
            if not request_ids:
                return

            context = current_turn.get()
            origin = context.get("origin")
            goal_owned = isinstance(origin, dict) and origin.get("kind") == "goal"
            acp_owned = (
                context.get("input_source") == "acp_client"
                or "_client_completion" in context
            )
            if goal_owned or acp_owned:
                return

            if native_turn_id is None:
                inherited_turn_id = context.get("turn_id")
                native_turn_id = (
                    str(inherited_turn_id)
                    if isinstance(inherited_turn_id, (str, int))
                    and not isinstance(inherited_turn_id, bool)
                    and str(inherited_turn_id)
                    else f"native-{uuid.uuid4().hex}"
                )

            request_id = request_ids[0]
            native_turn_context_tokens.append(
                current_turn.set(
                    {
                        **context,
                        "turn_id": native_turn_id,
                        "request_id": request_id,
                        "request_ids": list(request_ids),
                        "input_source": "native",
                    }
                )
            )
            publish_semantic(
                self.renderer,
                "turn_start",
                request_id=request_id,
                request_ids=list(request_ids),
                turn_id=native_turn_id,
                input_source="native",
            )

        try:
            if self._goes_on:
                # What is left of a cut turn is a turn of its own, or no window shows that it runs (#3744).
                native_turn_id = f"native-{uuid.uuid4().hex}"
                native_turn_context_tokens.append(
                    current_turn.set({"turn_id": native_turn_id, "input_source": "native"})
                )
                publish_semantic(self.renderer, "turn_start")

            # Outer loop: re-check queue after each conversation completes.
            # Messages can arrive (user typing, hub peers) while LOOP 2
            # continues the conversation.  Without this outer loop those
            # messages sit in the queue forever.
            while not self.cancel_processing:
                # LOOP 1 — drain queued messages
                while not self.processing_queue.empty() and not self.cancel_processing and not self.spend_paused:
                    try:
                        messages = []
                        forced_request_id = getattr(
                            self, "_forced_plugin_batch_request_id", None
                        )
                        if isinstance(forced_request_id, str):
                            selected = self._queued_plugin_input(forced_request_id)
                            self._forced_plugin_batch_request_id = None
                            if selected is not None:
                                self.processing_queue._queue.remove(selected)
                                self.processing_queue._wakeup_next(
                                    self.processing_queue._putters
                                )
                                messages.append(selected)

                        if not messages:
                            while not self.processing_queue.empty():
                                # A room answer must have exactly one source. Never join
                                # it to a private input, a Hub wake or another send.
                                if messages and (
                                    getattr(messages[0], "room_prompt", None)
                                    or getattr(self.processing_queue._queue[0], "room_prompt", None)
                                ):
                                    break
                                message = await self.processing_queue.get()
                                messages.append(message)
                                self._drained_batch_messages = tuple(messages)
                                self._drained_handoff_items = tuple(
                                    item
                                    for item in messages
                                    if isinstance(item, QueueHandoffInput)
                                )
                                self._drained_handoff_started = False

                        if messages:
                            self._drained_batch_messages = tuple(messages)
                            self._drained_handoff_items = tuple(
                                item
                                for item in messages
                                if isinstance(item, QueueHandoffInput)
                            )
                            self._drained_handoff_started = False

                        if messages and not self.cancel_processing:
                            attempts = tuple(
                                item.attempt_id
                                for item in messages
                                if isinstance(item, QueueHandoffInput)
                            )
                            handoffs = getattr(self, "_queue_handoffs", {})
                            if isinstance(handoffs, dict):
                                for attempt_id in attempts:
                                    owned = handoffs.get(attempt_id)
                                    if owned is not None:
                                        handoffs[attempt_id] = (owned[0], "started")
                            self._drained_handoff_started = True
                            self._active_turn_handoff_attempts = attempts
                            try:
                                start_native_input_turn(messages)
                                await process_message_batch_fn(messages)
                            finally:
                                self._drained_batch_messages = ()
                                self._drained_handoff_items = ()
                                self._drained_handoff_started = False
                        elif messages:
                            # Cancellation while the messages were moved from
                            # the deque but before the batch started is a
                            # proven no-start. Return only protected handoffs;
                            # ordinary tagged streams are ended by Stop.
                            self._restore_unstarted_queue_handoffs()

                    except Exception as e:
                        logger.error(f"Queue processing error: {e}")
                        error_msg = str(e)
                        # Typed classification only: the parse boundary raises
                        # APIFormatMismatchError, never a text guess (#720).
                        if structured_error_info(e).error_class == "api_format_mismatch":
                            error_msg = _API_FORMAT_MISMATCH_MESSAGE
                        self.last_turn_error = error_msg
                        self.message_display_service.display_error_message(error_msg)
                        break

                # LOOP 2 — continue conversation until turn completes
                turn_count = 0
                # The turn that led here counts toward the identical-error run.
                stuck = RepeatedToolErrorBreaker()
                stuck.observe(self._last_tool_error_sig)
                # Wall-clock checkpoints only — never kill a working chain.
                # Force-completing on a timer orphaned the last turn's tool
                # results and left the session silent (the "agent stops
                # mid-tool-call" bug, 2026-07-03). Chains end via: the model
                # completing the turn, user input (break below), ESC, or the
                # error circuit breaker. Checkpoints log progress every 5min.
                loop_start = time.monotonic()
                checkpoint_at = loop_start + 300
                while not self.turn_completed and not self.cancel_processing:
                    # User input takes priority: if a new message arrived
                    # while we're continuing, break out so LOOP 1 processes
                    # it as a fresh turn. At the spend limit it waits, and
                    # the next call below ends the turn.
                    if not self.processing_queue.empty() and not self.spend_paused:
                        logger.info(
                            "New message arrived during continuation, breaking to process"
                        )
                        break

                    if time.monotonic() > checkpoint_at:
                        elapsed = int(time.monotonic() - loop_start)
                        logger.warning(
                            f"LOOP 2: continuation still working after "
                            f"{elapsed}s ({turn_count} turns) — not killing; "
                            f"ESC or new input interrupts"
                        )
                        checkpoint_at = time.monotonic() + 300

                    if turn_count >= MAX_CONTINUATION_TURNS:
                        # No-progress spin backstop (replaces the old 300s
                        # wall-clock kill). A healthy chain completes or
                        # yields to user input long before this; hitting it
                        # means turn_completed never flipped, so stop rather
                        # than loop forever and eat the machine.
                        logger.error(
                            f"LOOP 2: hit MAX_CONTINUATION_TURNS "
                            f"({MAX_CONTINUATION_TURNS}) without completing — "
                            f"stopping runaway chain"
                        )
                        why = (
                            f"Continuation stopped after {MAX_CONTINUATION_TURNS} turns without "
                            f"completing. This is a safety backstop."
                        )
                        self.message_display_service.display_error_message(why)
                        self.turn_completed = True
                        await self._end_requests(why)
                        break

                    try:
                        turn_count += 1
                        # DEBUG, not INFO: fires every continuation turn. Its
                        # hub-side twin was 98.8% of a 4.3GB/day log
                        # (2026-07-03). The 5-min checkpoint WARNING surfaces
                        # progress; per-turn detail belongs at DEBUG.
                        logger.debug(
                            f"Turn not completed - continuing conversation (turn {turn_count})"
                        )
                        await continue_conversation_fn()

                        # Detect stuck loops (model repeating identical broken calls)
                        if stuck.observe(self._last_tool_error_sig):
                            logger.warning(
                                f"Circuit breaker: {stuck.count} identical "
                                f"tool errors in a row, breaking loop"
                            )
                            why = f"Stuck loop detected: same tool error repeated {stuck.count} times. Breaking."
                            self.message_display_service.display_error_message(why)
                            self.turn_completed = True
                            await self._end_requests(why)
                            break

                    except Exception as e:
                        logger.error(
                            f"Continued conversation error (turn {turn_count}): {e}"
                        )
                        self.last_turn_error = (
                            f"conversation failed on turn {turn_count}: {e}"
                        )
                        self.message_display_service.display_error_message(
                            f"conversation failed on turn {turn_count}: {e}"
                        )
                        self.turn_completed = True
                        await self._end_requests(self.last_turn_error)
                        break

                if self.turn_completed or self.cancel_processing:
                    # Its grant ends with it. Only a turn cut off by new input
                    # carries on, merged fail-closed in process_message_batch.
                    revoke_voice_admission_context(self.active_origin_context)
                    self.active_origin_context = None

                if self.turn_completed or self.cancel_processing:
                    clear_native_turn_context()

                # Nothing left -- exit outer loop
                if self.turn_completed or self.cancel_processing:
                    self._finish_active_queue_handoffs()
                if self.processing_queue.empty() or self.cancel_processing:
                    break
                if self.spend_paused:
                    self._wait_for_limit()
                    break

                # Messages arrived during LOOP 2 -- reset for next batch
                self.turn_completed = False
                logger.info("Re-entering queue drain after mid-turn message arrival")

        finally:
            drain_cancellation = self._active_drain_cancellation
            cancelled = self.cancel_processing
            cancellation_origin = self.cancel_origin
            cancellation_generation = self.cancel_generation
            clear_native_turn_context()
            self._finish_active_queue_handoffs()
            self._drained_batch_messages = ()
            self._drained_handoff_items = ()
            self._drained_handoff_started = False
            self.is_processing = False  # ends the chain (note_chain_end)
            self.current_processing_tokens = 0
            self.processing_start_time = None

            if cancelled:
                logger.info(
                    "Processing cancelled; origin=%s generation=%d",
                    cancellation_origin or "unknown",
                    cancellation_generation,
                )
                # A remote-task Stop is released only by its relay cleanup.
                if (
                    drain_cancellation is not None
                    and drain_cancellation[1] != "remote_task"
                ):
                    self._clear_cancellation_if_current(*drain_cancellation)
                if not self.cancellation_message_shown:
                    self.cancellation_message_shown = True
                    self.message_display_service.display_cancellation_message()
            else:
                logger.info("Finished processing queue")
                # Settle-driven wake (goal-command spec 10.3): goal loops
                # that yielded to user input wait for exactly this moment
                # — queue drained, no continuation pending. Idempotent
                # and cheap when no goal layer is attached.
                on_settle = getattr(self, "on_turn_settled", None)
                if on_settle is not None:
                    try:
                        on_settle()
                    except Exception as settle_exc:
                        logger.debug(f"on_turn_settled hook error: {settle_exc}")
            self._active_drain_cancellation = None

            # Ensure render state is clean so the input box reappears.
            # Multi-tool sequences can leave writing_messages or the
            # render cache in a stale state if async render tasks
            # didn't fire before the next turn started.
            coordinator = getattr(self.renderer, "message_coordinator", None)
            if coordinator and hasattr(coordinator, "force_ready"):
                coordinator.force_ready()

    def _voice_rules_in_context(self, voice: dict) -> bool:
        """Whether this voice session's full rules are still in the conversation.

        They ride the session's first voice turn (appended once, so the prompt
        cache holds). A new session (epoch), or a history that compaction has
        emptied of them, gets them again.
        """
        from kollabor_voice.voice_context import VOICE_RULES_MARK

        for message in reversed(self.conversation_history):
            sent = (getattr(message, "metadata", None) or {}).get("voice")
            if (
                message.role == "user"
                and sent
                and sent.get("epoch") == voice.get("epoch")
                and VOICE_RULES_MARK in content_to_text(message.content)
            ):
                return True
        return False

    async def process_message_batch(
        self,
        messages: List[MessageContent],
        current_parent_uuid: str,
        request_ids: tuple[str, ...] | None = None,
        stream_inputs: tuple[dict[str, Any], ...] | None = None,
        stream_input_count: int | None = None,
    ) -> str:
        """Process a batch of messages.

        Args:
            messages: List of user messages to process
            current_parent_uuid: Current parent UUID for message threading
            request_ids: What the batch answers, when the caller merged its
                TaggedInputs away; else read from ``messages``
            stream_inputs: Original input content and durable row identities,
                captured before a caller merges HUD context into the batch.
            stream_input_count: Number of original batch items before a
                caller merges or combines them. This is persisted as evidence
                for legacy transcript image attribution.

        Returns:
            Updated parent UUID
        """
        # A new user message starts a fresh turn chain: stop-hook budget and
        # continuation flag reset. A turn that died mid-block (cancel, error,
        # new input breaking LOOP 2) must not leak stop_hook_active: true
        # into the next turn's Stop payload, where a well-behaved hook would
        # read it as its own continuation and skip blocking.
        self._stop_hook_continuations = 0
        self._stop_hook_active = False
        # Real (non-nudge) inbound input re-arms the one-per-batch
        # first-turn stall nudge (#453); a nudge batch never does.
        self._first_turn_nudge_budget = 0 if any(
            getattr(m, "is_system_nudge", False) for m in messages
        ) else 1
        # Taken up once this batch's turn holds the lock (#551): a turn still
        # running clears what it answered as it ends, never these.
        batch_ids = batch_request_ids(messages) if request_ids is None else request_ids
        if (
            not isinstance(stream_input_count, int)
            or isinstance(stream_input_count, bool)
            or stream_input_count < 1
        ):
            stream_input_count = max(
                len(messages), len(batch_ids), len(stream_inputs or ())
            )
        if stream_inputs is None:
            stream_inputs = tuple(
                {
                    "request_id": request_id,
                    "history_row_uuid": getattr(item, "history_row_uuid", None),
                    "content": deepcopy(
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
        native_stream_inputs = [
            {
                "request_id": record.get("request_id"),
                "content": deepcopy(record.get("content")),
            }
            for record in stream_inputs
            if isinstance(record, dict)
            and isinstance(record.get("request_id"), str)
            and record.get("request_id")
            and "content" in record
        ]
        if not hasattr(self, "_native_stream_inputs"):
            self._native_stream_inputs = {}
        if not hasattr(self, "_native_stream_messages"):
            self._native_stream_messages = {}
        if not hasattr(self, "_persisted_native_stream_ids"):
            self._persisted_native_stream_ids = set()
        else:
            self._persisted_native_stream_ids.clear()
        for record in stream_inputs:
            if not isinstance(record, dict):
                continue
            input_id = record.get("request_id")
            row_uuid = record.get("history_row_uuid")
            if not isinstance(input_id, str) or not input_id:
                continue
            self._native_stream_inputs[input_id] = {
                "history_row_uuid": row_uuid if isinstance(row_uuid, str) else None,
                "content": deepcopy(record.get("content")),
                "chat_stream_input_count": stream_input_count,
            }
        try:
            voice_inputs = [m for m in messages if isinstance(m, QueuedInput)]
            self.active_voice = voice_inputs[-1].voice if voice_inputs else None
            merged_origin_context = merge_voice_origin_contexts(messages)
            previous_origin_context = self.active_origin_context
            if (
                is_voice_origin(previous_origin_context)
                and (
                    not isinstance(merged_origin_context, dict)
                    or merged_origin_context.get("admission_capability")
                    != previous_origin_context.get("admission_capability")
                )
            ):
                carries_on = _same_live_room(previous_origin_context, merged_origin_context)
                revoke_voice_admission_context(previous_origin_context)
                if not carries_on:
                    if isinstance(merged_origin_context, dict):
                        revoke_voice_admission_context(merged_origin_context)
                    turn_id = _voice_turn_id(merged_origin_context) or _voice_turn_id(previous_origin_context)
                    merged_origin_context = (
                        _invalid_voice_context(turn_id)
                        if turn_id or previous_origin_context.get("source") != DEVICE_VOICE_SOURCE
                        else _invalid_device_voice_context()
                    )
            self.active_origin_context = merged_origin_context
            if self._spoken_turn is None:
                self._spoken_turn = _voice_turn_id(merged_origin_context) is not None
            combined_message = combine_message_contents(
                [m.content if isinstance(m, (QueuedInput, TaggedInput)) else m for m in messages]
            )
            if self.active_voice:
                from kollabor_voice.voice_context import voice_preamble

                combined_message = prepend_text(
                    voice_preamble(
                        self.active_voice, self._voice_rules_in_context(self.active_voice)
                    ),
                    combined_message,
                )

            metadata: dict[str, Any] = (
                {"source": "voice", "voice": self.active_voice} if self.active_voice else {}
            )
            approvals = getattr(self.tool_executor, "yes_approvals", None)
            if isinstance(approvals, YesApprovals) and (note := approvals.take_note()):
                metadata["injected_context"] = note  # what the user's yes approved, model-only

            prompt_contexts = [
                context
                for item in messages
                if (context := (
                    item.prompt_context if isinstance(item, QueuedInput)
                    else (item.room_prompt or item.membership_context) if isinstance(item, QueueHandoffInput) else None
                )) and isinstance(context, str)
            ]
            if prompt_contexts:
                prior = metadata.get("injected_context")
                prompt_context = "\n\n---\n\n".join(dict.fromkeys(prompt_contexts))
                metadata["injected_context"] = (
                    f"{prior}\n\n---\n\n{prompt_context}" if prior else prompt_context
                )

            # Operator provenance was authenticated at the coordinator's input
            # boundary. Copy it through the batch without interpreting content.
            operator_inputs = [
                {
                    "source": record["source"],
                    "timestamp": record["timestamp"],
                    "text": record["text"],
                    # The send these words came in, when the client named it (#1359).
                    **(
                        {"request_id": record["request_id"]}
                        if isinstance(record.get("request_id"), str) and record["request_id"]
                        else {}
                    ),
                }
                for item in messages
                if isinstance(item, (QueuedInput, TaggedInput))
                for record in item.operator_inputs
                if isinstance(record, dict)
                and all(
                    isinstance(record.get(field), str)
                    for field in ("source", "timestamp", "text")
                )
            ]
            if operator_inputs:
                metadata["operator_inputs"] = operator_inputs

            # These explicit empty fields fence DisplayTap's current-turn
            # defaults for untracked TUI input. Without them, an id-less
            # message can inherit the previous batch's request ID and be
            # rendered as an update to that input row.
            metadata["request_id"] = batch_ids[0] if batch_ids else ""
            metadata["request_ids"] = list(batch_ids)
            if stream_input_count > 0:
                metadata["chat_stream_input_count"] = stream_input_count
            if native_stream_inputs:
                metadata["chat_stream_inputs"] = native_stream_inputs
            active_turn_id = current_turn.get().get("turn_id")
            if (
                isinstance(active_turn_id, (str, int))
                and not isinstance(active_turn_id, bool)
                and str(active_turn_id)
            ):
                metadata["turn_id"] = str(active_turn_id)

            # Add user message to conversation history
            stream_message = ConversationMessage(
                role="user", content=combined_message, metadata=metadata
            )
            for record in native_stream_inputs:
                self._native_stream_messages.setdefault(
                    record["request_id"], []
                ).append(stream_message)
            self._add_message_fn(
                stream_message,
                parent_uuid=current_parent_uuid,
            )
        except Exception as exc:
            # No turn took its requests up: they end here, or their streams
            # wait for a completion that never comes (#551).
            if batch_ids:
                await self._persist_native_input_outcomes(batch_ids, "error")
                self._publish_ended(batch_ids, str(exc) or type(exc).__name__)
            raise

        # Execute LLM turn with user message
        try:
            if self.active_origin_context is not None:
                result = await self._execute_llm_turn(
                    user_message_provided=True,
                    current_parent_uuid=current_parent_uuid,
                    execution_context=self.active_origin_context,
                    request_ids=batch_ids,
                )
            else:
                result = await self._execute_llm_turn(
                    user_message_provided=True,
                    current_parent_uuid=current_parent_uuid,
                    request_ids=batch_ids,
                )
        finally:
            # The real turn path persists before publishing turn_complete.
            # This fallback also covers injected/test turn drivers that do not
            # own the terminal event lifecycle.
            is_terminal = bool(
                getattr(self, "turn_completed", False)
                or getattr(self, "_cancel_processing", False)
                or getattr(self, "last_turn_error", None)
            )
            pending_ids = tuple(
                input_id
                for input_id in batch_ids
                if input_id not in self._persisted_native_stream_ids
            )
            if is_terminal and pending_ids:
                await self._persist_native_input_outcomes(
                    pending_ids, self._terminal_stop_reason()
                )
            if is_terminal:
                for input_id in batch_ids:
                    getattr(self, "_native_stream_inputs", {}).pop(input_id, None)
                    getattr(self, "_native_stream_messages", {}).pop(input_id, None)
                    self._persisted_native_stream_ids.discard(input_id)
        return result

    async def _persist_native_input_outcomes(
        self, request_ids: tuple[str, ...], stop_reason: str
    ) -> None:
        """Persist native input outcomes on each exact admission row.

        The per-input rows are written before the terminal event is published,
        so a reconnect or daemon restart observes the same result as a live
        subscriber. Combined turn history is updated too for the live
        projection.
        """
        outcome = outcome_for_stop_reason(stop_reason)
        turn_id = current_turn.get().get("turn_id")
        updates_base: dict[str, Any] = {"chat_stream_outcome": outcome}
        if isinstance(turn_id, (str, int)) and not isinstance(turn_id, bool) and str(turn_id):
            updates_base["turn_id"] = str(turn_id)

        for input_id in request_ids:
            for message in getattr(self, "_native_stream_messages", {}).get(
                input_id, ()
            ):
                message.metadata["chat_stream_outcome"] = outcome
                if "turn_id" in updates_base:
                    message.metadata["turn_id"] = updates_base["turn_id"]
            for message in getattr(self, "conversation_history", ()):
                metadata = getattr(message, "metadata", None)
                if (
                    not isinstance(metadata, dict)
                    or metadata.get("chat_stream_pending_input_id") != input_id
                ):
                    continue
                metadata["chat_stream_outcome"] = outcome
                if "turn_id" in updates_base:
                    metadata["turn_id"] = updates_base["turn_id"]

        logger_service = getattr(self, "conversation_logger", None)
        update_metadata = getattr(logger_service, "update_user_message_metadata", None)
        for input_id in request_ids:
            record = getattr(self, "_native_stream_inputs", {}).get(input_id)
            if not isinstance(record, dict):
                continue
            row_uuid = record.get("history_row_uuid")
            if isinstance(row_uuid, str) and row_uuid and callable(update_metadata):
                updates = dict(updates_base)
                input_count = record.get("chat_stream_input_count")
                if (
                    isinstance(input_count, int)
                    and not isinstance(input_count, bool)
                    and input_count > 0
                ):
                    updates["chat_stream_input_count"] = input_count
                content = record.get("content")
                has_managed_upload = isinstance(content, list) and any(
                    isinstance(part, dict)
                    and part.get("type") == "image"
                    and isinstance(part.get("source"), dict)
                    and part["source"].get("kind") == "managed_upload"
                    for part in content
                )
                # Native admission writes durable managed media refs before
                # queueing. Keep those exact refs when the terminal outcome is
                # persisted; regenerating this metadata from process-local IDs
                # would erase the image from history after the turn.
                if not has_managed_upload:
                    parts = _native_chat_stream_parts(content)
                    if parts:
                        updates["chat_stream_parts"] = parts
                plugin_pending = record.get("plugin_pending_admission") is True
                expected_metadata = {"request_id": input_id}
                if plugin_pending:
                    expected_metadata = {
                        "chat_stream_pending_input_id": input_id
                    }
                    updates.update(
                        {
                            "input_id": input_id,
                            "request_id": input_id,
                            "chat_stream_display_text": content_to_text(content),
                            "chat_stream_trigger_llm": True,
                        }
                    )
                expected_options = [expected_metadata]
                if plugin_pending:
                    # Admission may already have atomically retired the
                    # private pending marker before this terminal update
                    # acquired the JSONL lock. Accept either exact phase.
                    expected_options.append({"request_id": input_id})
                for attempt in range(3):
                    try:
                        persisted = False
                        for expected in expected_options:
                            persisted = await update_metadata(
                                row_uuid,
                                expected_metadata=expected,
                                updates=updates,
                                remove_metadata_keys=(
                                    ("chat_stream_pending_input_id",)
                                    if plugin_pending
                                    else ()
                                ),
                            )
                            if persisted:
                                break
                    except Exception as exc:
                        if attempt < 2:
                            continue
                        logger.warning(
                            "Could not persist native input outcome for %s after "
                            "%s attempts",
                            input_id,
                            attempt + 1,
                            exc_info=(type(exc), exc, exc.__traceback__),
                        )
                        try:
                            self.message_display_service.display_error_message(
                                "Could not save this input's result to "
                                f"conversation history: {exc}"
                            )
                        except Exception:
                            logger.exception(
                                "Could not display native input history warning"
                            )
                        break
                    else:
                        if persisted is not True:
                            logger.warning(
                                "Native input outcome row did not match admission %s",
                                input_id,
                            )
                        else:
                            getattr(self, "_persisted_native_stream_ids", set()).add(
                                input_id
                            )
                            getattr(self, "_native_stream_inputs", {}).pop(
                                input_id, None
                            )
                            getattr(self, "_native_stream_messages", {}).pop(
                                input_id, None
                            )
                        break
            else:
                # No durable admission row exists, but the live combined row
                # was still stamped above and there is nothing to retry.
                getattr(self, "_persisted_native_stream_ids", set()).add(input_id)
                getattr(self, "_native_stream_inputs", {}).pop(input_id, None)
                getattr(self, "_native_stream_messages", {}).pop(input_id, None)

    async def _goal_scoped_call_llm(self, **kwargs):
        # Only the owning queue's provider calls may use goal image parts;
        # tool callbacks and other tasks do not inherit that request grant.
        from kollabor_ai.goal_image_scope import goal_image_request_scope

        with goal_image_request_scope(self):
            try:
                return await self._streaming_handler.call_llm(**kwargs)
            finally:
                # Each call resets the service's flag, so a timeout retry that
                # fails before streaming would hide what the first try showed.
                if getattr(getattr(self, "api_service", None), "last_call_streamed", False) is True:
                    self._reply_streamed = True

    async def continue_conversation(self, current_parent_uuid: str) -> str:
        """Continue an ongoing conversation (no new user message).

        Args:
            current_parent_uuid: Current parent UUID for message threading

        Returns:
            Updated parent UUID
        """
        if self.active_origin_context is not None:
            return await self._execute_llm_turn(
                user_message_provided=False,
                current_parent_uuid=current_parent_uuid,
                execution_context=self.active_origin_context,
            )
        return await self._execute_llm_turn(
            user_message_provided=False,
            current_parent_uuid=current_parent_uuid,
        )

    async def _execute_tool_with_context(
        self,
        tool_data: dict[str, Any],
        execution_context: dict[str, Any] | None,
    ) -> ToolExecutionResult:
        if execution_context is None:
            return await self.tool_executor.execute_tool(tool_data)
        return await self.tool_executor.execute_tool(
            tool_data,
            execution_context=execution_context,
        )

    async def _call_llm_retry_once_on_timeout(self, **kwargs: Any) -> Any:
        """Call the provider, retrying once on a timeout-class failure.

        The streaming layer deliberately does not retry once visible output
        was emitted (a replay would duplicate the partial content), so a
        provider timeout ends the turn outright and a detached agent goes
        silently quiet (#452). No partial reply is committed to history on
        that exception, so one identical retry is safe. A non-timeout
        failure is re-raised untouched, and so is a second timeout.
        """
        if self.pipe_turn_limit is not None:
            self.pipe_turn_count += 1
        try:
            response = await self._goal_scoped_call_llm(**kwargs)
        except Exception as exc:
            if not _is_timeout_exception(exc):
                raise
            if (
                self.pipe_turn_limit is not None
                and self.pipe_turn_count >= self.pipe_turn_limit
            ):
                self.pipe_turn_limit_reached = True
                raise
            logger.warning(
                "Provider call timed out (%s); retrying the identical request once",
                type(exc).__name__,
            )
            if self.pipe_turn_limit is not None:
                self.pipe_turn_count += 1
            if self.spend_paused:
                raise _SpendLimitReached from exc
            try:
                response = await self._goal_scoped_call_llm(**kwargs)
            except Exception as retry_exc:
                if (
                    _is_timeout_exception(retry_exc)
                    and self.pipe_turn_limit is not None
                    and self.pipe_turn_count >= self.pipe_turn_limit
                ):
                    self.pipe_turn_limit_reached = True
                raise
        if self.pipe_turn_limit is not None:
            self.pipe_turn_limit_reached = (
                self.pipe_turn_count >= self.pipe_turn_limit
            )
        return response


    async def _execute_llm_turn(
        self,
        user_message_provided: bool,
        current_parent_uuid: str,
        execution_context: dict[str, Any] | None = None,
        request_ids: tuple[str, ...] = (),
    ) -> str:
        """Execute a single LLM turn (deduped from process_message_batch and continue_conversation).

        The ONLY difference between the two call sites:
        - process_message_batch: adds user message to history first (user_message_provided=True)
        - continue_conversation: skips user message step (user_message_provided=False)

        Args:
            user_message_provided: True if user message was just added to history
            current_parent_uuid: Current parent UUID for message threading

        Returns:
            Updated parent UUID

        Raises:
            asyncio.CancelledError: If request was cancelled by user
        """
        # Guard against concurrent _execute_llm_turn calls. _hub_continue and
        # process_queue can race — if both call this method simultaneously,
        # they interleave turns and corrupt shared qp state (evidence:
        # interleaved turn counters 37,1,38,2,39,3 in production logs).
        # The lock serializes turns; the second caller waits for the first
        # to finish rather than running concurrently.
        async with self._turn_lock:
            self.last_turn_error = None
            self.last_turn_error_code = None
            self.last_turn_error_class = None
            # Stamped under the lock: a turn still running when this one was
            # queued clears its own stamp as it ends, never this one's. A chain
            # this batch cuts into still owes its requests their completion, so
            # this turn's names them too (#551).
            self.active_request_ids = tuple(
                dict.fromkeys((*self.active_request_ids, *request_ids))
            )
            self._stamp_turn(_voice_turn_id(execution_context), self.active_request_ids)
            if self.spend_paused:
                await self._end_turn_at_limit()
                return current_parent_uuid
            if self._cut_by_limit:
                del self.session_stats["cut_by_spend_limit"]
            if not user_message_provided:
                publish_semantic(
                    getattr(self, "renderer", None), "reply_segment_start"
                )
            try:
                if execution_context is not None:
                    parent_uuid = await self._execute_llm_turn_inner(
                        user_message_provided,
                        current_parent_uuid,
                        execution_context=execution_context,
                    )
                else:
                    parent_uuid = await self._execute_llm_turn_inner(
                        user_message_provided, current_parent_uuid
                    )
            except _SpendLimitReached:
                await self._end_turn_at_limit()
                parent_uuid = current_parent_uuid
            except BaseException as exc:
                # The one place every driver's turn passes through: a turn that
                # raises (a denied pre-request hook, a crash before the provider
                # call) kills its chain, whichever driver then swallows it.
                if not self.cancel_processing:
                    self.last_turn_error = str(exc) or type(exc).__name__
                    turn_exc_info = structured_error_info(exc)
                    self.last_turn_error_code = turn_exc_info.error_code
                    self.last_turn_error_class = turn_exc_info.error_class
                if self.active_request_ids:
                    # It died before its body could answer them: their streams
                    # end on this turn, not on whichever turn runs next (#551).
                    if self.last_turn_error:
                        publish_semantic(
                            self.renderer,
                            "error",
                            message=self.last_turn_error,
                            error_class=getattr(self, "last_turn_error_class", None),
                            code=getattr(self, "last_turn_error_code", None),
                            retryable=False,
                        )
                    stop_reason = self._terminal_stop_reason()
                    await self._persist_native_input_outcomes(
                        self.active_request_ids, stop_reason
                    )
                    self._publish_turn_end(stop_reason=stop_reason)
                    self.active_request_ids = ()
                    self._stamp_turn(None)
                raise
            self._publish_spend()
            if (
                getattr(self, "turn_completed", False)
                and not getattr(self, "cancel_processing", False)
                and not getattr(self, "last_turn_error", None)
            ):
                try:
                    event_bus = getattr(self, "event_bus", None)
                    get_service = getattr(event_bus, "get_service", None)
                    profile_manager = (
                        get_service("profile_manager")
                        if callable(get_service)
                        else None
                    )
                    profile_name = getattr(profile_manager, "active_profile_name", None)
                    record_completed_turn = getattr(
                        profile_manager, "record_completed_turn", None
                    )
                    api_service = getattr(self, "api_service", None)
                    model = getattr(api_service, "model", None)
                    provider = getattr(api_service, "_provider", None)
                    provider_config = getattr(provider, "config", None)
                    effort = getattr(provider_config, "effort", "")
                    if profile_name and model and callable(record_completed_turn):
                        if not record_completed_turn(profile_name, model, effort):
                            logger.warning("Could not persist completed model history")
                except Exception as exc:
                    logger.warning(
                        "Could not persist completed model history (%s)",
                        type(exc).__name__,
                    )
            return parent_uuid

    def _mark_unsupported_model_if_needed(self, error: BaseException) -> None:
        model = getattr(getattr(self, "api_service", None), "model", None)
        if not is_model_not_supported_error(error, model):
            return
        try:
            event_bus = getattr(self, "event_bus", None)
            get_service = getattr(event_bus, "get_service", None)
            profile_manager = (
                get_service("profile_manager") if callable(get_service) else None
            )
            profile_name = getattr(profile_manager, "active_profile_name", None)
            mark_model_unsupported = getattr(
                profile_manager, "mark_model_unsupported", None
            )
            if profile_name and callable(mark_model_unsupported):
                if not mark_model_unsupported(profile_name, model):
                    logger.warning("Could not persist an unsupported model marker")
        except Exception as exc:
            logger.warning(
                "Could not persist an unsupported model marker (%s)",
                type(exc).__name__,
            )

    def _native_tools_for_turn(self) -> list[dict[str, Any]] | None:
        """Overlay the room schema on this invitation, never on the cached role.

        While the user listens, the speak tool comes along (#3506).
        """
        tools = self._native_tools_handler.tools
        ids = self.active_request_ids
        if tools is None:
            return None
        if len(ids) != 1 or not ROOM_INPUT.fullmatch(ids[0]):
            if self.voice_mode is not None and self.voice_mode.on:
                tools = [*tools, self.voice_mode.tool()]
            return tools or None
        if any(tool["name"] == "room_reply" for tool in tools):
            return tools
        schema = self._native_tools_handler.mcp_integration.room_reply_schema()
        return [*tools, schema] if schema else tools or None

    async def _execute_llm_turn_inner(
        self,
        user_message_provided: bool,
        current_parent_uuid: str,
        execution_context: dict[str, Any] | None = None,
    ) -> str:
        """Inner implementation of _execute_llm_turn (called under _turn_lock)."""
        # Watchdog heartbeat: a turn is actually executing = forward progress.
        self.mark_progress()
        # Whether any of this turn's provider calls showed part of its reply:
        # the model fallback never asks a new model for a reply seen in part (#548).
        self._reply_streamed = False

        # The last reply answered spoken words only in writing (#3506). Words that
        # came since take its place: the agent answers those.
        unsaid, self._unsaid_answer = self._unsaid_answer, None
        if unsaid and not user_message_provided:
            self._add_message_fn(
                ConversationMessage(role="user", content=unsaid, metadata={"hidden": True}),
                parent_uuid=current_parent_uuid,
            )
        said_it_all, self._said_it_all = self._said_it_all and not user_message_provided, False

        # Context service: signal new turn for curator throttling
        context_svc = None
        if self.event_bus:
            _cs = self.event_bus.get_service("context_service")
            if (
                _cs is not None
                and type(_cs).__module__ != "unittest.mock"
                and hasattr(_cs, "increment_turn")
            ):
                context_svc = _cs
        if context_svc is not None:
            context_svc.increment_turn()

        # Start thinking animation - Sending phase
        self.renderer.update_thinking(True, "Sending...")
        thinking_start = time.time()

        # Estimate input tokens for status display
        total_input_chars = sum(
            len(content_to_text(msg.content)) for msg in self.conversation_history[-3:]
        )
        estimated_input_tokens = total_input_chars // 4
        self.current_processing_tokens = estimated_input_tokens

        # Trigger token I/O upload animation
        get_token_io_state().start_upload(estimated_input_tokens)

        # Switch to Waiting phase before API call
        self.renderer.update_thinking(True, "Waiting...")
        get_token_io_state().start_waiting()

        # Emit LLM_REQUEST_PRE directly (POST emitted separately after API call)
        pre_request = await self.event_bus.emit_with_hooks(
            EventType.LLM_REQUEST_PRE,
            {
                "model": getattr(self.api_service, "model", "unknown"),
                "message_count": len(self.conversation_history),
            },
            "llm_service",
        )
        if pre_request and pre_request.get("cancelled", False):
            # Security hooks may revoke a queued remote conversation while it
            # waits for the model. A cancelled pre-request must not reach the
            # provider; tool guards alone are too late for this boundary.
            raise asyncio.CancelledError("Model request denied by pre-request hook")
        # A pre-request hook may withhold tools for this request (a relay event
        # turn answers in text; offering tools it would refuse shows errors).
        tools_withheld = any(
            (pre_request or {}).get(phase, {}).get("final_data", {}).get("withhold_tools")
            for phase in ("pre", "main", "post")
        )

        response = None
        parent_uuid = current_parent_uuid
        shown_reply = ""  # on screen, not yet in history: a Stop during tools keeps it

        try:
            # Context service: attach context blocks (curator, snapshot,
            # confirmation, live state) before the API call.
            context_svc = None
            if self.event_bus:
                _svc = self.event_bus.get_service("context_service")
                # Guard against MagicMock from test fixtures
                if (
                    _svc is not None
                    and type(_svc).__module__ != "unittest.mock"
                    and hasattr(_svc, "build_curator_injection")
                ):
                    context_svc = _svc
            if context_svc is not None:
                # (key, block): a keyed block is state, sent only when it
                # changed; "" is a one-shot notice. See _attach_context.
                injections: list[tuple[str, str]] = []

                # Curator prompt has highest priority
                curator = context_svc.build_curator_injection()
                if curator:
                    injections.append(("", curator))
                else:
                    # Snapshot and confirmation only when curator isn't active
                    snapshot = context_svc.build_context_snapshot()
                    if snapshot:
                        injections.append(("", snapshot))
                    confirmation = context_svc.build_confirmation_injection()
                    if confirmation:
                        injections.append(("", confirmation))
                    if hasattr(context_svc, "build_divergence_warnings"):
                        divergence = context_svc.build_divergence_warnings()
                        if divergence:
                            injections.append(("", divergence))

                if hasattr(context_svc, "drain_ephemeral_injections"):
                    injections.extend(context_svc.drain_ephemeral_injections())

                # The legacy keyword service is owned by LLMService rather
                # than registered under the ledger's service name. Drain its
                # fallback only when the ledger rail was unavailable.
                if self.event_bus:
                    _llm = self.event_bus.get_service("llm_service")
                    if _llm is not None and type(_llm).__module__ != "unittest.mock":
                        legacy = getattr(_llm, "context_service", None)
                        if (
                            legacy is not None
                            and legacy is not context_svc
                            and hasattr(legacy, "drain_pending_injections")
                        ):
                            injections.extend(
                                ("", block)
                                for block in legacy.drain_pending_injections()
                            )

                # Stable-prefix mode: the system message has had its volatile
                # trenders (session-context, hub roster/vault/queue, active_llm)
                # stripped so its byte prefix is identical across sessions for
                # oMLX KV-cache reuse. They come back here as keyed blocks so
                # nothing is lost. Empty when stable_prefix is off.
                if self.event_bus:
                    _llm_vol = self.event_bus.get_service("llm_service")
                    if (
                        _llm_vol is not None
                        and type(_llm_vol).__module__ != "unittest.mock"
                    ):
                        build_vol = getattr(_llm_vol, "build_volatile_context", None)
                        if callable(build_vol):
                            injections.extend(build_vol() or [])

                # Env notification queue drains regardless of curator state —
                # capability / peer events shouldn't wait for the curator.
                env_block = self._drain_env_block()
                if env_block:
                    injections.append(("", env_block))

                self._attach_context(injections)

            if self.voice_mode is not None:
                started = self.processing_start_time
                self._attach_context([
                    ("voice", self.voice_mode.state_note(
                        native_tools=self._native_tools_handler.tools is not None
                    )),
                    *(("", note) for note in self.voice_mode.once_notes(
                        working_for=time.time() - started if started else 0.0
                    )),
                ])

            # Call LLM API via streaming handler (with auto-continuation on truncation)
            MAX_CONTINUATIONS = 3
            continuation_count = 0
            accumulated_response = ""
            reply_cut_off = False
            accumulated_tokens = {
                "prompt": 0,
                "completion": 0,
                "cache_creation": 0,
                "cache_read": 0,
                "authoritative_prompt": 0,
                "authoritative_completion": 0,
                "authoritative_cache_creation": 0,
                "authoritative_cache_read": 0,
                "cost_by_model": {},
                "estimated_cost_by_model": {},
                "estimated": False,
            }

            starting_costs = {
                "total_cost_usd": self.session_stats.get("total_cost_usd", 0.0),
                "total_estimated_cost_usd": self.session_stats.get("total_estimated_cost_usd", 0.0),
            }

            def last_call_identity() -> tuple[str, str]:
                identity = getattr(self.api_service, "last_call_identity", None)
                if not isinstance(identity, tuple) or len(identity) != 2:
                    # Lightweight service doubles and older call adapters do
                    # not expose a request snapshot; retain their prior path.
                    provider = getattr(
                        self.api_service,
                        "effective_provider_type",
                        getattr(self.api_service, "provider_type", ""),
                    )
                    model = getattr(
                        self.api_service,
                        "effective_model",
                        getattr(self.api_service, "model", "unknown"),
                    )
                else:
                    provider, model = identity
                return str(provider or ""), str(model or "unknown")

            def last_call_reaches_limit() -> bool:
                # Its cost is counted further down, once it is known whether the reply goes on.
                if self.spend_limit is None:
                    return False
                usage = self.api_service.get_last_token_usage() or {}
                return self.spend_limit.paused_after(calculate_cost(
                    *last_call_identity(), usage.get("prompt_tokens", 0),
                    usage.get("completion_tokens", 0), usage.get("cache_read_tokens", 0),
                ))

            def accumulate_cost_usage(usage: dict, *, estimated: bool) -> None:
                key = last_call_identity()
                cost_key = "estimated_cost_by_model" if estimated else "cost_by_model"
                bucket = accumulated_tokens[cost_key].setdefault(key, [0, 0, 0])
                bucket[0] += usage.get("prompt_tokens", 0)
                bucket[1] += usage.get("completion_tokens", 0)
                bucket[2] += usage.get("cache_read_tokens", 0)
                total_key = "total_estimated_cost_usd" if estimated else "total_cost_usd"
                turn_cost = sum(
                    calculate_cost(provider, model, prompt, completion, cached)
                    for (provider, model), (prompt, completion, cached)
                    in accumulated_tokens[cost_key].items()
                )
                self.session_stats[total_key] = starting_costs[total_key] + turn_cost

            usage_fields_known = {"prompt_tokens": True, "completion_tokens": True}

            # turn_id binds the initial call and any auto-continuations
            # together in the raw log so a truncated-then-continued
            # response is stitchable. The initial call gets a fresh id;
            # each continuation references it as parent.
            root_turn_id = str(uuid.uuid4())
            # Discovery may replace the list while a request is waiting.
            tool_provider = None if tools_withheld else self._native_tools_for_turn

            response = await self._call_llm_retry_once_on_timeout(
                conversation_history=self.conversation_history,
                native_tools=tool_provider() if tool_provider else None,
                mcp_discovery_complete=self._native_tools_handler.discovery_complete,
                is_cancelled_fn=lambda: self.cancel_processing,
                native_tools_provider=tool_provider,
                turn_id=root_turn_id,
                **({"may_be_empty": True} if said_it_all else {}),
            )
            # Auto-continue if response was truncated (stop_reason=length)
            continuation_msg_count = 0
            while (
                getattr(self.api_service, "last_stop_reason", "") == "length"
                and continuation_count < MAX_CONTINUATIONS
                and not self.cancel_processing
                and not self.pipe_turn_limit_reached
                and not last_call_reaches_limit()
            ):
                continuation_count += 1

                # Accumulate token usage from the truncated call
                trunc_usage = self.api_service.get_last_token_usage()
                for key in usage_fields_known:
                    usage_fields_known[key] &= bool(
                        trunc_usage and trunc_usage.get(key) is not None
                        and trunc_usage.get(f"{key}_known", True)
                    )
                if trunc_usage:
                    trunc_estimated = (
                        getattr(
                            self.api_service, "last_token_usage_is_estimated", False
                        )
                        is True
                    )
                    if trunc_estimated:
                        accumulated_tokens["estimated"] = True
                        accumulate_cost_usage(trunc_usage, estimated=True)
                    accumulated_tokens["prompt"] += trunc_usage.get("prompt_tokens", 0)
                    accumulated_tokens["completion"] += trunc_usage.get(
                        "completion_tokens", 0
                    )
                    accumulated_tokens["cache_creation"] += trunc_usage.get(
                        "cache_creation_tokens", 0
                    )
                    accumulated_tokens["cache_read"] += trunc_usage.get(
                        "cache_read_tokens", 0
                    )
                    if not trunc_estimated:
                        accumulated_tokens["authoritative_prompt"] += trunc_usage.get(
                            "prompt_tokens", 0
                        )
                        accumulated_tokens[
                            "authoritative_completion"
                        ] += trunc_usage.get("completion_tokens", 0)
                        accumulated_tokens[
                            "authoritative_cache_creation"
                        ] += trunc_usage.get("cache_creation_tokens", 0)
                        accumulated_tokens[
                            "authoritative_cache_read"
                        ] += trunc_usage.get("cache_read_tokens", 0)
                        accumulate_cost_usage(trunc_usage, estimated=False)

                logger.warning(
                    f"Response truncated (stop_reason=length), "
                    f"auto-continuing ({continuation_count}/{MAX_CONTINUATIONS})"
                )
                accumulated_response += response or ""

                # Add partial response as assistant, then ask to continue
                truncated_reasoning = _last_provider_reasoning(self.api_service)
                self.conversation_history.append(
                    ConversationMessage(
                        role="assistant",
                        content=response or "",
                        metadata=(
                            {"provider_reasoning": truncated_reasoning}
                            if truncated_reasoning
                            else {}
                        ),
                    )
                )
                self.conversation_history.append(
                    ConversationMessage(
                        role="user",
                        content=(
                            "[system] Your response was truncated due to output "
                            "token limits. Continue exactly where you left off."
                        ),
                        # For the model only: the chat never shows it as the user's message.
                        metadata={"hidden": True},
                    )
                )
                continuation_msg_count += 2

                self.renderer.update_thinking(
                    True, f"Continuing... ({continuation_count})"
                )
                response = await self._call_llm_retry_once_on_timeout(
                    conversation_history=self.conversation_history,
                    native_tools=tool_provider() if tool_provider else None,
                    mcp_discovery_complete=self._native_tools_handler.discovery_complete,
                    is_cancelled_fn=lambda: self.cancel_processing,
                    native_tools_provider=tool_provider,
                    parent_turn_id=root_turn_id,
                )
            # If we continued, merge response and clean up history fragments
            if accumulated_response:
                # Still cut after the retries, or the continue request came
                # back empty: the reply ends mid-sentence, so say so below.
                last_piece = (response or "").strip()
                reply_cut_off = getattr(
                    self.api_service, "last_stop_reason", ""
                ) == "length" or (
                    not last_piece and not self.api_service.has_pending_tool_calls()
                )
                response = accumulated_response + (response or "")
                logger.info(
                    f"Auto-continuation complete after {continuation_count} retries, "
                    f"merged response length: {len(response)}"
                )
                # Remove the intermediate fragment messages from history
                # (partial assistant + "[system] continue" pairs)
                if continuation_msg_count > 0:
                    del self.conversation_history[-continuation_msg_count:]

            # Update session stats with actual token usage (accumulated across continuations)
            token_usage = self.api_service.get_last_token_usage() or {}
            for key in usage_fields_known:
                usage_fields_known[key] &= (
                    token_usage.get(key) is not None
                    and token_usage.get(f"{key}_known", True)
                )
            prompt_tokens = accumulated_tokens["prompt"]
            completion_tokens = accumulated_tokens["completion"]
            cache_creation_tokens = accumulated_tokens["cache_creation"]
            cache_read_tokens = accumulated_tokens["cache_read"]
            final_usage_estimated = (
                getattr(self.api_service, "last_token_usage_is_estimated", False)
                is True
            )
            usage_is_estimated = (
                bool(accumulated_tokens["estimated"]) or final_usage_estimated
            )
            # A cut reply's earlier calls were billed even when the last call
            # came back without a usage trailer, so they still count (#421).
            if token_usage or prompt_tokens or completion_tokens or (
                cache_creation_tokens or cache_read_tokens
            ):
                prompt_tokens += token_usage.get("prompt_tokens", 0)
                completion_tokens += token_usage.get("completion_tokens", 0)
                cache_creation_tokens += token_usage.get("cache_creation_tokens", 0)
                cache_read_tokens += token_usage.get("cache_read_tokens", 0)
                if final_usage_estimated:
                    accumulate_cost_usage(token_usage, estimated=True)
                else:
                    accumulated_tokens["authoritative_prompt"] += token_usage.get(
                        "prompt_tokens", 0
                    )
                    accumulated_tokens["authoritative_completion"] += token_usage.get(
                        "completion_tokens", 0
                    )
                    accumulated_tokens[
                        "authoritative_cache_creation"
                    ] += token_usage.get("cache_creation_tokens", 0)
                    accumulated_tokens["authoritative_cache_read"] += token_usage.get(
                        "cache_read_tokens", 0
                    )
                    accumulate_cost_usage(token_usage, estimated=False)

                # Finalize token I/O with actual counts
                token_io = get_token_io_state()
                token_io.upload_target = prompt_tokens
                token_io.upload_tokens = prompt_tokens
                token_io.upload_display = prompt_tokens
                token_io.finish(completion_tokens)

                # Store and accumulate stats. input_tokens is the context size:
                # the last request already carried the whole conversation, so
                # a continuation's summed prompts would count it twice (#396)
                if token_usage:
                    self.session_stats["input_tokens"] = token_usage.get(
                        "prompt_tokens", 0
                    )
                    self.session_stats["input_tokens_estimated"] = (
                        final_usage_estimated
                    )
                self.session_stats["output_tokens"] = completion_tokens
                # Cache metrics (anthropic + openai)
                self.session_stats["cache_creation_tokens"] = cache_creation_tokens
                self.session_stats["cache_read_tokens"] = cache_read_tokens

                authoritative_prompt = accumulated_tokens["authoritative_prompt"]
                authoritative_completion = accumulated_tokens[
                    "authoritative_completion"
                ]
                authoritative_cache_creation = accumulated_tokens[
                    "authoritative_cache_creation"
                ]
                authoritative_cache_read = accumulated_tokens[
                    "authoritative_cache_read"
                ]
                has_authoritative_usage = bool(
                    authoritative_prompt
                    or authoritative_completion
                    or authoritative_cache_creation
                    or authoritative_cache_read
                )
                if has_authoritative_usage:
                    self.session_stats["total_input_tokens"] += authoritative_prompt
                    self.session_stats[
                        "total_output_tokens"
                    ] += authoritative_completion
                    self.session_stats["total_cache_creation_tokens"] = (
                        self.session_stats.get("total_cache_creation_tokens", 0)
                        + authoritative_cache_creation
                    )
                    self.session_stats["total_cache_read_tokens"] = (
                        self.session_stats.get("total_cache_read_tokens", 0)
                        + authoritative_cache_read
                    )

                    # Estimated portions are excluded from billing totals.
                    turn_cost = sum(
                        calculate_cost(provider, model, prompt, completion, cached)
                        for (provider, model), (prompt, completion, cached)
                        in accumulated_tokens["cost_by_model"].items()
                    )
                    self.session_stats["cost_usd"] = turn_cost
                    priced_models = sorted(
                        f"{provider}/{model}"
                        for provider, model in accumulated_tokens["cost_by_model"]
                    )
                    self.session_stats["last_cost_model"] = (
                        priced_models[0] if len(priced_models) == 1 else "mixed"
                    )
                else:
                    self.session_stats["cost_usd"] = 0.0
                    self.session_stats["last_cost_model"] = ""

                logger.debug(
                    f"Token usage{' (estimated)' if usage_is_estimated else ''}: "
                    f"{prompt_tokens} input, {completion_tokens} output, "
                    f"cache_write={cache_creation_tokens}, cache_read={cache_read_tokens}"
                )

            # Emit LLM_REQUEST_POST with actual token data
            # Also read from session_stats which may have been set by streaming
            final_in = prompt_tokens or self.session_stats.get("input_tokens", 0)
            final_out = completion_tokens or self.session_stats.get("output_tokens", 0)
            used_session_stats = bool(
                (not prompt_tokens and final_in)
                or (not completion_tokens and final_out)
            )
            # "none" means no counts were reported and no session-stat fallback
            # supplied the emitted input/output values (usage ledger, #723).
            if used_session_stats:
                usage_source = (
                    "estimated"
                    if usage_is_estimated
                    or self.session_stats.get("input_tokens_estimated", False)
                    else "session_stats"
                )
            elif (prompt_tokens or completion_tokens or cache_read_tokens or cache_creation_tokens
                  or any(usage_fields_known.values())):
                usage_source = "estimated" if usage_is_estimated else "provider"
            else:
                usage_source = "none"
            await self.event_bus.emit_with_hooks(
                EventType.LLM_REQUEST_POST,
                {
                    "model": getattr(self.api_service, "model", "unknown"),
                    "provider": getattr(self.api_service, "provider_type", "") or "",
                    "message_count": len(self.conversation_history),
                    "input_tokens": final_in,
                    "output_tokens": final_out,
                    "reported_input_tokens": prompt_tokens if usage_fields_known["prompt_tokens"] else None,
                    "reported_output_tokens": completion_tokens if usage_fields_known["completion_tokens"] else None,
                    "input_tokens_known": usage_fields_known["prompt_tokens"],
                    "output_tokens_known": usage_fields_known["completion_tokens"],
                    "cache_creation_tokens": cache_creation_tokens,
                    "cache_read_tokens": cache_read_tokens,
                    "usage_source": usage_source,
                    "cost_usd": self.session_stats.get("cost_usd", 0.0),
                    "total_cost_usd": self.session_stats.get("total_cost_usd", 0.0),
                    "input_tokens_estimated": bool(
                        self.session_stats.get("input_tokens_estimated", False)
                    ),
                },
                "llm_service",
            )

            # ----------------------------------------------------------
            # UNIFIED PIPELINE: single path for native + XML + plugin tools
            # ----------------------------------------------------------

            # Step 1: Extract native tool calls (if any)
            has_native_tools = (
                self._native_tools_handler.tool_calling_enabled
                and self.api_service.has_pending_tool_calls()
            )
            raw_tool_calls = []
            if has_native_tools:
                logger.info("Processing native tool calls from API response")
                raw_tool_calls = self.api_service.get_last_tool_calls()
            if self.pipe_turn_limit_reached:
                # The capped provider reply is the last visible reply. Do not
                # execute tools whose result would require another model call.
                has_native_tools = False
                raw_tool_calls = []
            if said_it_all and not has_native_tools and not (response or "").strip():
                response = "."  # as a model that was asked for a period ends its turn (SAID)

            # Step 2: Parse ALL tags from response text (always runs)
            thinking_duration = time.time() - thinking_start
            self.renderer.update_thinking(False)

            # Brief pause for clean transition
            await asyncio.sleep(self.config.get("kollabor.llm.processing_delay", 0.1))

            parsed_response = self.response_parser.parse_response(response)
            clean_response = parsed_response["content"]
            parsed_tools = self.response_parser.get_all_tools(parsed_response)
            reserved_tool_ids = [
                tool_id
                for tool_call in raw_tool_calls
                if isinstance((tool_id := getattr(tool_call, "id", None)), str)
                and tool_id
            ]
            all_tools = self._resolve_text_tool_calls(
                parsed_tools,
                has_native_tools,
                reserved_tool_ids=reserved_tool_ids,
                native_tool_calls=raw_tool_calls,
            )
            if self.pipe_turn_limit_reached:
                all_tools = []
            # Echoes left out of the run still leave the shown text clean.
            hid_text_calls = len(all_tools) < len(parsed_tools)

            # Step 3: Emit LLM_THINKING (merge native reasoning + XML thinking)
            thinking_blocks = parsed_response.get("components", {}).get("thinking", [])
            native_thinking = self.api_service.last_thinking_content
            if native_thinking and native_thinking not in thinking_blocks:
                thinking_blocks.append(native_thinking)
            if thinking_blocks and self.event_bus:
                await self.event_bus.emit_with_hooks(
                    EventType.LLM_THINKING,
                    {
                        "content": thinking_blocks[0][:200] if thinking_blocks else "",
                        "thinking": thinking_blocks,
                        "block_count": len(thinking_blocks),
                    },
                    "llm_service",
                )

            # Update turn completion and stats. response_parser counts XML
            # tools only (terminal_commands, tool_calls, file_operations,
            # plugin_tools), not native API tool_use blocks. If the model
            # returned native tools, the turn is NOT done -- the model
            # still needs to see the tool results.
            self.turn_completed = parsed_response["turn_completed"]
            if self.pipe_turn_limit_reached:
                self.turn_completed = True
            if has_native_tools:
                self.turn_completed = False
            # First-turn stall revival (#453): a zero-tool reply ending
            # mid-tool-tag or on an announced-but-unstarted step leaves a
            # detached agent idle with nobody watching. Queue one
            # corrective nudge; no-op unless unattended with budget left.
            if (
                not has_native_tools
                and not all_tools
                and self.turn_completed
                and not self.cancel_processing
            ):
                await self._maybe_nudge_first_turn_stall(response)
            self.stats["total_thinking_time"] += thinking_duration
            self.session_stats["messages"] += 1

            # Show "Receiving..." briefly before displaying
            if clean_response.strip() or all_tools or has_native_tools:
                estimated_tokens = len(clean_response) // 4 if clean_response else 0
                self.current_processing_tokens = estimated_tokens
                self.renderer.update_thinking(
                    True, f"Receiving... ({estimated_tokens} tokens)"
                )
                await asyncio.sleep(self.config.get("kollabor.llm.thinking_delay", 0.3))
                self.renderer.update_thinking(False)

            # Step 4: Emit LLM_RESPONSE (hooks can rewrite clean_response, set
            # suppress_display, or end the turn with turn_complete)
            clean_response, suppress_display, turn_complete = (
                await self._emit_llm_response_and_handle(
                    response,
                    clean_response,
                    thinking_duration,
                    all_tools=all_tools,
                    has_native_tools=has_native_tools,
                    parent_uuid=parent_uuid,
                )
            )
            pipe_budget_stop = getattr(self, "_response_pipe_budget_stop", False)
            self._response_pipe_budget_stop = False
            if turn_complete:
                self.turn_completed = True
                logger.debug("Plugin requested turn completion")
            elif (
                self.voice_mode is not None
                and self.turn_completed
                and not self.cancel_processing
                and not self.pipe_turn_limit_reached
                and clean_response.strip(" .\n")
                and self.processing_queue.empty()  # their next words come first
            ):
                self._unsaid_answer = self.voice_mode.unsaid_answer()
                if self._unsaid_answer:
                    self.turn_completed = False  # one more round, to say it

            # A reply with XML tool tags: its streamed tokens carried the raw
            # tags, so non-terminal clients get its clean text too. The engine
            # swaps its streamed text for this before the tool cards arrive
            # (kollabor_engine routes/messages).
            if (all_tools or hid_text_calls) and clean_response != response:
                publish_semantic(self.renderer, "response", text=clean_response)

            # Step 5: Display clean text (before tool results)
            # Pipe mode must emit only the terminal response for a logical
            # turn.  A tool-bearing response is an intermediate model turn;
            # displaying it here and then displaying the continuation emits
            # the same user-facing text twice on stdout.
            pipe_mode = getattr(self.renderer, "pipe_mode", False) is True
            tool_execution_pending = bool(has_native_tools) or bool(all_tools)
            intermediate_pipe_response = pipe_mode and (
                (tool_execution_pending and not pipe_budget_stop)
                or (not self.turn_completed and not pipe_budget_stop)
            )
            if suppress_display:
                logger.info("Hub consumed response, display suppressed")
            elif (
                (getattr(self, "active_voice", None) or (self.voice_mode is not None and self.voice_mode.on))
                and clean_response.strip() == "."
                and not tool_execution_pending
            ):
                # Voice instructions: "return exactly one period (.) ... A lone
                # period is silent." It was silent for speech but still drew a
                # bare "." on screen for every ignored utterance.
                suppress_display = True
                logger.info("Voice ignore reply, display suppressed")
            if intermediate_pipe_response:
                logger.debug(
                    "Pipe mode suppressed intermediate response before tool continuation"
                )
            if not suppress_display and not intermediate_pipe_response:
                self.message_display_service.display_complete_response(
                    thinking_duration=thinking_duration,
                    response=clean_response,
                    tool_results=None,
                    thinking_content=thinking_blocks,
                )
                shown_reply = clean_response
                voice = getattr(self, "active_voice", None)
                has_spoken_text = clean_response.strip() or parsed_response.get("spoken_text")
                if voice and has_spoken_text and not self.cancel_processing:
                    # Visible assistant prose is spoken before tools run. The
                    # same reply ID spans updates and the final answer so the
                    # device can serialize and deduplicate their sentences.
                    await self.event_bus.emit_with_hooks(
                        "voice_response_ready",
                        {
                            "voice": voice,
                            "display_text": clean_response,
                            "spoken_text": parsed_response.get("spoken_text"),
                        },
                        "llm_service",
                    )

            if reply_cut_off:
                logger.warning("Reply still cut off after auto-continue")
                self.message_display_service.display_system_message(
                    "The reply hit the model's output limit and could not be "
                    "continued, so it may be incomplete."
                )

            # Step 6: Execute native tools (batch via native_tools_handler)
            native_results = []
            if has_native_tools and not pipe_budget_stop:
                tool_count = len(raw_tool_calls)
                tool_desc = (
                    raw_tool_calls[0].name if tool_count == 1 else f"{tool_count} tools"
                )
                self.renderer.update_thinking(True, f"Executing {tool_desc}...")

                if execution_context is None:
                    native_results = await self._native_tools_handler.execute_tool_calls(
                        self.tool_executor
                    )
                else:
                    native_results = await self._native_tools_handler.execute_tool_calls(
                        self.tool_executor,
                        execution_context=execution_context,
                    )
                self.renderer.update_thinking(False)

                # Display native tool results
                # NOTE: Native tool results are ALWAYS displayed, even when
                # suppress_display is True.  suppress_display controls text
                # content (the hub plugin sets it when clean_response is empty
                # after stripping hub XML tags).  But native tool calls arrive
                # via a separate channel (API tool_use blocks, not text), so
                # an empty clean_response is expected when the LLM only emits
                # tool calls.  The user must see tool boxes regardless.
                if native_results:
                    original_tools_for_display = [
                        {"name": tc.name, "arguments": tc.input}
                        for tc in raw_tool_calls
                    ]
                    self.message_display_service.display_tool_results(
                        native_results, original_tools_for_display
                    )

            # Step 7: Execute XML tools (incremental)
            xml_tool_results = []
            if all_tools and not pipe_budget_stop:
                if not suppress_display:
                    # Execute tools one at a time and display each result
                    # incrementally so the user sees progress in real time.
                    for i, tool_data in enumerate(all_tools):
                        if self.tool_executor.is_cancelled():
                            # Add cancelled results for remaining tools
                            for remaining in all_tools[i:]:
                                xml_tool_results.append(
                                    ToolExecutionResult(
                                        tool_id=remaining.get("id", "unknown"),
                                        tool_type=remaining.get("type", "unknown"),
                                        success=False,
                                        error="Cancelled by user",
                                        metadata={"cancelled": True},
                                    )
                                )
                            break

                        tool_count = len(all_tools)
                        tool_desc = tool_data.get("type", "tool")
                        self.renderer.update_thinking(
                            True,
                            f"Executing {tool_desc}... ({i + 1}/{tool_count})",
                        )

                        result = await self._execute_tool_with_context(tool_data, execution_context)
                        xml_tool_results.append(result)

                        self.renderer.update_thinking(False)

                        self.message_display_service.display_tool_results(
                            [result], [tool_data]
                        )

                        # Yield to event loop so the render task
                        # (scheduled by message_coordinator) can redraw
                        # the input bar and status widgets before the
                        # next tool's thinking animation starts.
                        await asyncio.sleep(0)
                else:
                    # suppress_display: execute XML tools but still display results.
                    # suppress_display only controls text content rendering (hub
                    # plugin sets it when clean_response is empty after stripping
                    # XML tags).  Tool execution results must always be visible so
                    # the user can see what the agent is doing.
                    logger.info(
                        f"[TOOL-DISPLAY-DEBUG] suppress_display else branch: "
                        f"all_tools={len(all_tools)}, "
                        f"cancel={self.cancel_processing}"
                    )
                    for i, tool_data in enumerate(all_tools):
                        if self.cancel_processing:
                            break
                        result = await self._execute_tool_with_context(tool_data, execution_context)
                        xml_tool_results.append(result)
                        logger.info(
                            f"[TOOL-DISPLAY-DEBUG] calling display_tool_results "
                            f"for {result.tool_type}:{result.tool_id} "
                            f"success={result.success}"
                        )
                        self.message_display_service.display_tool_results(
                            [result], [tool_data]
                        )
                        await asyncio.sleep(0)

            # First apply the per-result spill boundary, then pack the whole
            # native/XML batch against the remaining request budget. This is
            # deliberately before history append: once oversized content has
            # entered history, the provider guard can only trim whole messages
            # and may lose the native call owner.
            all_tool_results = [*native_results, *xml_tool_results]
            self._said_it_all = self.voice_mode is not None and self.voice_mode.said_it_all(all_tool_results)
            history_limit = self._tool_history_limit_chars(
                response=response,
                raw_tool_calls=raw_tool_calls,
                xml_tool_calls=all_tools,
            )
            history_stats, output_stats = pack_tool_history_and_results(
                self.conversation_history,
                all_tool_results,
                self._tool_output_store,
                max_chars=history_limit,
                max_result_chars=self._tool_output_max_chars,
                preview_chars=self._tool_output_preview_chars,
            )
            if output_stats.result_count or history_stats.result_count:
                logger.info(
                    "Tool output budget: history=%s batch=%s",
                    history_stats.as_dict(),
                    output_stats.as_dict(),
                )

            # Step 9: Conversation logging + history
            # Build tool call entries for JSONL logging
            tool_call_entries = None
            if has_native_tools:
                # Native tools: structured entries from API response
                tool_call_entries = [
                    {"id": tc.id, "name": tc.name, "input": tc.input}
                    for tc in raw_tool_calls
                ]
            if all_tools:
                # Inline XML/plugin calls may run beside native calls.
                tool_call_entries = [*(tool_call_entries or []), *_xml_tool_call_entries(all_tools)]

            # Log assistant response. A failed write keeps the chain on the previous
            # record; the reply still goes into the in-memory history below.
            thinking_list = thinking_blocks if thinking_blocks else None
            try:
                parent_uuid = await self.conversation_logger.log_assistant_message(
                    clean_response or response,
                    parent_uuid=parent_uuid,
                    model=self.api_service.model,
                    usage_stats={
                        "input_tokens": self.session_stats.get("input_tokens", 0),
                        "output_tokens": self.session_stats.get("output_tokens", 0),
                        "thinking_duration": thinking_duration,
                    },
                    thinking_content=thinking_list,
                    tool_calls=tool_call_entries,
                    provider_reasoning=_last_provider_reasoning(self.api_service),
                    display_content=(
                        clean_response
                        if clean_response != response or all_tools or hid_text_calls
                        else None
                    ),
                    turn_id=self._turn_history_metadata().get("turn_id"),
                    voice_turn_id=self._voice_turn_metadata().get("voice_turn_id"),
                )
            except Exception as exc:
                logger.error("Assistant reply not written to history: %s", exc)
                self.message_display_service.display_system_message(
                    "Conversation history not saved for this reply."
                )

            # Add assistant message to conversation history
            # BRANCH POINT: history format differs between native and XML paths
            if has_native_tools:
                # Native path: store tool_calls in metadata so Responses API
                # can rebuild function_call items with proper call_ids
                assistant_metadata = _assistant_history_usage_metadata(
                    self.session_stats,
                    thinking_duration,
                    _last_provider_reasoning(self.api_service),
                )
                assistant_metadata.update(self._turn_history_metadata())
                if raw_tool_calls:
                    assistant_metadata["tool_calls"] = [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": (
                                    json.dumps(tc.input)
                                    if isinstance(tc.input, dict)
                                    else str(tc.input or "{}")
                                ),
                            },
                        }
                        for tc in raw_tool_calls
                    ]
                # A native reply can still carry inline XML tags (plugin tags,
                # mostly): display-only metadata, as on the XML path below.
                assistant_metadata.update(
                    _xml_display_metadata(all_tools, response, clean_response, hid_text_calls)
                )
                assistant_metadata.update(self._voice_turn_metadata())
                self._add_message_fn(
                    ConversationMessage(
                        role="assistant",
                        content=response,
                        metadata=assistant_metadata,
                    ),
                    parent_uuid=parent_uuid,
                )
                shown_reply = ""

                # Native tool results: add to history in native API format
                # so provider can reconstruct tool_result turns correctly
                for result in native_results:
                    output_text = result.output if result.success else result.error
                    result_entry = _xml_tool_result_entry(result, output_text)
                    try:
                        await self.conversation_logger.log_system_message(
                            f"Executed {result.tool_type} ({result.tool_id}): {output_text}",
                            parent_uuid=parent_uuid,
                            subtype="tool_result",
                            tool_use_id=result.tool_id,
                            tool_result=result_entry,
                        )
                    except Exception as exc:
                        logger.error("Tool result not written to history: %s", exc)
                    tool_calls_list = self.api_service.get_last_tool_calls()
                    for tc in tool_calls_list:
                        if tc.id == result.tool_id:
                            msg = self.api_service.format_tool_result(
                                tc.id,
                                output_text,
                                is_error=not result.success,
                            )
                            native_msg = ConversationMessage(
                                role=msg.get("role", "tool"),
                                content=str(msg.get("content", result.output)),
                                metadata={
                                    "tool_call_id": tc.id,
                                    # The assistant message is written after
                                    # its tools ran, so history timestamps
                                    # cannot recover how long each one took.
                                    "tool_execution_time": round(
                                        float(result.execution_time or 0), 3
                                    ),
                                    # A failed call stays failed after a reload;
                                    # the web history reads this flag.
                                    **({} if result.success else {"is_error": True}),
                                    **result_entry.get("metadata", {}),
                                },
                            )
                            self.conversation_history.append(native_msg)
                            # Heavy native results enter the ledger too, so the
                            # model can curate them (XML results did, native
                            # ones never did).
                            self._ingest_tool_results(
                                [result], tc.id, message=native_msg
                            )
                            break
                    self._track_file_interaction(result)

                # Plugin/XML tool results from same response: batched user message
                history_results = list(xml_tool_results)
                if history_results:
                    batched = []
                    display_results = []
                    for result in history_results:
                        output = result.output if result.success else result.error
                        tool_context = self.tool_executor.format_result_for_conversation(result)
                        result_entry = _xml_tool_result_entry(result, tool_context)
                        try:
                            await self.conversation_logger.log_system_message(
                                f"Executed {result.tool_type} ({result.tool_id}): {output}",
                                parent_uuid=parent_uuid,
                                subtype="tool_result",
                                tool_use_id=result.tool_id,
                                tool_result=result_entry,
                            )
                        except Exception as exc:
                            logger.error("Tool result not written to history: %s", exc)
                        batched.append(f"Tool result: {tool_context}")
                        display_results.append(result_entry)
                        self._track_file_interaction(result)
                    if batched:
                        import uuid as _uuid

                        tool_msg_uuid = str(_uuid.uuid4())
                        tool_msg = ConversationMessage(
                            role="user",
                            content="\n".join(batched),
                            metadata={
                                "tool_output_batch": True,
                                "xml_tool_results": display_results,
                            },
                        )
                        self.conversation_history.append(tool_msg)
                        self._ingest_tool_results(
                            history_results,
                            tool_msg_uuid,
                            message=tool_msg,
                        )
            else:
                # XML path: simple assistant message + batched tool results.
                # The content keeps the tags, so the model sees its own calls;
                # the web UI reads the display-only metadata.
                xml_metadata = _assistant_history_usage_metadata(
                    self.session_stats,
                    thinking_duration,
                    _last_provider_reasoning(self.api_service),
                )
                xml_metadata.update(self._turn_history_metadata())
                xml_metadata.update(
                    _xml_display_metadata(all_tools, response, clean_response, hid_text_calls)
                )
                xml_metadata.update(self._voice_turn_metadata())
                self._add_message_fn(
                    ConversationMessage(
                        role="assistant",
                        content=response,
                        metadata=xml_metadata,
                    ),
                    parent_uuid=parent_uuid,
                )
                shown_reply = ""

                history_results_xml = list(xml_tool_results)
                if history_results_xml:
                    batched_tool_results = []
                    display_results = []
                    for result in history_results_xml:
                        output = result.output if result.success else result.error
                        tool_context = self.tool_executor.format_result_for_conversation(result)
                        result_entry = _xml_tool_result_entry(result, tool_context)
                        try:
                            await self.conversation_logger.log_system_message(
                                f"Executed {result.tool_type} ({result.tool_id}): {output}",
                                parent_uuid=parent_uuid,
                                subtype="tool_result",
                                tool_use_id=result.tool_id,
                                tool_result=result_entry,
                            )
                        except Exception as exc:
                            logger.error("Tool result not written to history: %s", exc)
                        batched_tool_results.append(f"Tool result: {tool_context}")
                        display_results.append(result_entry)
                        self._track_file_interaction(result)
                    if batched_tool_results:
                        import uuid as _uuid

                        tool_msg_uuid = str(_uuid.uuid4())
                        tool_msg = ConversationMessage(
                            role="user",
                            content="\n".join(batched_tool_results),
                            metadata={
                                "tool_output_batch": True,
                                "xml_tool_results": display_results,
                            },
                        )
                        self.conversation_history.append(tool_msg)
                        self._ingest_tool_results(
                            history_results_xml,
                            tool_msg_uuid,
                            message=tool_msg,
                        )

            # Build error signature for circuit breaker (detect stuck loops)
            all_results = native_results + xml_tool_results
            failed = [r for r in all_results if not r.success]
            inputs_by_id: Dict[str, Any] = {}
            for tc in raw_tool_calls:
                inputs_by_id[getattr(tc, "id", None)] = getattr(tc, "input", None)
            for tool_data in all_tools:
                inputs_by_id[tool_data.get("id", "unknown")] = tool_data.get(
                    "input", tool_data
                )
            self._last_tool_error_sig = tool_error_signature(failed, inputs_by_id)

            # Goal evidence provenance hook (goal-command spec 8.5): the
            # runtime records every tool result of the batch so the model
            # can only cite evidence the runtime itself observed.
            on_goal_batch = getattr(self, "on_tool_batch", None)
            if on_goal_batch is not None and all_results:
                try:
                    on_goal_batch(all_results)
                except Exception as hook_exc:
                    logger.debug(f"on_tool_batch hook error: {hook_exc}")

            # Step 10: Determine continuation
            # If tools executed, the LLM MUST see their results back. Natural
            # turn completion happens when the model returns no tool calls, or
            # when a tool ended the turn on purpose (hub_msg wait="true"): the
            # results wait in history and the reply starts the next turn.
            if pipe_budget_stop:
                self.turn_completed = True
            elif self.cancel_processing:
                # A Stop or Send Now landed while the tools ran: the cut-off
                # tool still returns a result, but no model call follows it.
                self.turn_completed = True
            elif _tool_results_requiring_followup(all_results):
                self.turn_completed = False
            elif all_results:
                self.turn_completed = True

        except asyncio.CancelledError:
            logger.info("Message processing cancelled by user")
            thinking_duration = time.time() - thinking_start
            self.renderer.update_thinking(False)
            self.renderer.clear_active_area()

            if not self.cancellation_message_shown:
                self.cancellation_message_shown = True
                self.message_display_service.display_cancellation_message()

            self.turn_completed = True
            self.stats["total_thinking_time"] += thinking_duration
            await self._keep_interrupted_reply(parent_uuid, shown_reply)

        except Exception as e:
            # Frames only: the message is redacted above and must not be logged again raw (#2036).
            logger.error(
                "Error processing message: %s: %s\n%s",
                type(e).__name__,
                redact_error_media(str(e)),
                "".join(traceback.format_tb(e.__traceback__)),
            )
            self.renderer.update_thinking(False)
            error_msg = redact_error_media(str(e)) or f"{type(e).__name__} (no details)"
            # Typed classification only: the parse boundary raises
            # APIFormatMismatchError; rendered text is display data (#720).
            info = structured_error_info(e)
            self._mark_unsupported_model_if_needed(e)
            if info.error_class == "api_format_mismatch":
                error_msg = _API_FORMAT_MISMATCH_MESSAGE
            elif "'str' object has no attribute 'get'" in error_msg:
                # Bounded base-text fallback (restored from 72f6bc1d for
                # #754): a payload-shape AttributeError past the parse
                # boundaries still maps to the actionable mismatch message
                # for display. Typed errors take precedence; this covers
                # only that one exact shape-failure signature.
                error_msg = _API_FORMAT_MISMATCH_MESSAGE

            # Publish a typed failure separately from the generic UI error.
            # Compaction hooks can react to context overflow, but the failed
            # request is never resubmitted automatically. Classification reads
            # the structured type/code snapshot only — never the rendered
            # message, which carries provider names and hints (#549, #720).
            error_code = info.error_code
            context_window_exceeded = is_context_overflow_info(info)
            retry = False
            # Part of a reply already streamed would read as the start of the
            # new model's answer, so such a turn is never asked again.
            streamed = getattr(self, "_reply_streamed", False) is True
            event_bus = getattr(self, "event_bus", None)
            if event_bus is not None:
                try:
                    hooked = await event_bus.emit_with_hooks(
                        EventType.LLM_REQUEST_ERROR,
                        {
                            "error_type": type(e).__name__,
                            "error_class": info.error_class,
                            "error_code": error_code,
                            "provider": info.provider,
                            "retryable": info.retryable,
                            "context_window_exceeded": context_window_exceeded,
                            "message": error_msg,
                            "streamed": streamed,
                            "job": "voice" if self.voice_model_origin else "default",
                        },
                        "llm_service",
                    )
                    final = (hooked or {}).get("main", {}).get("final_data") or {}
                    retry = final.get("retry") is True
                except Exception:
                    logger.exception("Failed to dispatch LLM request error hooks")

            if retry and not streamed and not self.cancel_processing and not getattr(self, "_error_retried", False):
                # Asked inside this turn, so its request's stream gets the new
                # model's answer. Once per turn, whatever a hook asks, and never
                # after a Stop: no loop runs the retry then, so the turn ends here.
                self._error_retried = True
                self.turn_completed = False  # the turn's loop sends the request again
            else:
                self.message_display_service.display_error_message(error_msg)
                # Web clients follow the turn through semantic events, not the
                # terminal's red line; without this a failed turn ends silently.
                # Structured fields let consumers classify it without parsing
                # display text (#720).
                publish_turn_error(self.renderer, error_msg, info)
                self.last_turn_error = error_msg
                self.last_turn_error_code = error_code
                self.last_turn_error_class = info.error_class
                self.turn_completed = True

        # A turn is only done once no tool results need to go back to the model.
        # Publishing earlier would tell remote clients the turn ended while its
        # tools were still running, and they would stop reading the stream.
        if self.turn_completed:
            self.active_voice = None
            revoke_voice_admission_context(self.active_origin_context)
            self.active_origin_context = None
            self._spoken_turn = None
            self._error_retried = False
            stop_reason = self._terminal_stop_reason()
            await self._persist_native_input_outcomes(
                self.active_request_ids, stop_reason
            )
            self.active_request_ids = ()  # stamped already; a later chain answers none
            provider_config = getattr(getattr(self.api_service, "_provider", None), "config", None)
            context_size = _config_int(provider_config, "context_window", 0) if provider_config is not None else 0
            if context_size > 0 and not self.last_turn_error:
                publish_semantic(self.renderer, "usage_update", payload={
                    "sessionUpdate": "usage_update",
                    "used": int(self.session_stats.get("input_tokens", 0) or 0)
                            + int(self.session_stats.get("output_tokens", 0) or 0),
                    "size": context_size,
                    "cost": {"amount": float(self.session_stats.get("total_cost_usd", 0.0) or 0.0), "currency": "USD"},
                    "_meta": {"estimated": bool(self.session_stats.get("input_tokens_estimated", False))},
                })
            self._publish_turn_end(
                input_tokens=self.session_stats.get("input_tokens", 0),
                output_tokens=self.session_stats.get("output_tokens", 0),
                tool_calls=self.tool_executor.take_executed_count(),
                stop_reason=stop_reason,
            )
            self._stamp_turn(None)

        return parent_uuid

    def _stamp_turn(self, turn_id: str | None, request_ids: tuple[str, ...] = ()) -> None:
        """Every event of a turn carries the ids it answers, its turn_complete last.

        A client follows its message by its id: a voice turn's is request_id, a
        chat message's sent while another turn runs is in request_ids (#551).
        """
        token, self._turn_token = self._turn_token, None
        if token is not None:
            try:
                current_turn.reset(token)
            except ValueError:  # set in another task: nothing of it is here
                pass
        fields = {
            **({"request_id": turn_id} if turn_id else {}),
            **({"request_ids": list(request_ids)} if request_ids else {}),
        }
        if fields:
            self._turn_token = current_turn.set({**current_turn.get(), **fields})

    def _voice_turn_metadata(self) -> dict[str, Any]:
        """Marks a reply to a user who listens: its lone "." is never shown (turn_display_texts)."""
        turn_id = _voice_turn_id(self.active_origin_context)
        if turn_id is None and self.voice_mode is not None and self.voice_mode.on:
            turn_id = "voice-mode"  # typed words, or a hub message
        return {"voice_turn_id": turn_id} if turn_id else {}

    @staticmethod
    def _turn_history_metadata() -> dict[str, Any]:
        """Keep durable native rows attached to the turn that streamed them."""
        turn_id = current_turn.get().get("turn_id")
        if isinstance(turn_id, (str, int)) and not isinstance(turn_id, bool) and str(turn_id):
            return {"turn_id": str(turn_id)}
        return {}

    def _terminal_stop_reason(self) -> str:
        """Separate a user Stop from a provider's normal `stop` finish reason."""
        if getattr(self, "_cancel_processing", False):
            return "cancelled"
        if getattr(self, "last_turn_error", None):
            return "error"
        reason = str(
            getattr(getattr(self, "api_service", None), "last_stop_reason", "")
            or ""
        ).strip().lower()
        if reason in {"", "stop", "tool_calls"}:
            return "end_turn"
        return reason

    async def _keep_interrupted_reply(self, parent_uuid: str, shown: str = "") -> None:
        """Keep the reply text a Stop cut off, marked interrupted.

        The user watched it stream; without it the next turn answers a question
        the model no longer remembers asking. A Stop during the call cuts its
        stream; one while tools run leaves `shown`, the reply on screen.
        """
        take = getattr(self._streaming_handler, "take_interrupted_text", None)
        text = take() if callable(take) else ""
        text = text if isinstance(text, str) and text.strip() else shown
        if not isinstance(text, str) or not text.strip():
            return
        voice = self._voice_turn_metadata()
        turn = self._turn_history_metadata()
        # History first: a second cancel can land on the await below, and the
        # engine reads history when turn_complete goes out.
        self._add_message_fn(
            ConversationMessage(
                role="assistant",
                content=text,
                metadata={"interrupted": True, **turn, **voice},
            ),
            parent_uuid=parent_uuid,
        )
        try:
            await self.conversation_logger.log_assistant_message(
                text,
                parent_uuid=parent_uuid,
                model=getattr(self.api_service, "model", None),
                turn_id=turn.get("turn_id"),
                voice_turn_id=voice.get("voice_turn_id"),
            )
        except Exception:
            logger.exception("Could not log the interrupted reply")

    # ------------------------------------------------------------------
    # Shared helpers (used by both native and XML tool paths)
    # ------------------------------------------------------------------

    # Minimum chars the in-flight tool-output batch always retains, even when
    # the derived context budget hits zero. Large enough for the one-line
    # spill pointer per result (see _bounded_omission); small enough to be a
    # rounding error against any real window.
    _TOOL_BATCH_POINTER_FLOOR_CHARS = 2000

    def _tool_history_limit_chars(
        self,
        *,
        response: str,
        raw_tool_calls: list[Any],
        xml_tool_calls: list[Any],
    ) -> Optional[int]:
        """Calculate one shared budget for retained and current tool output."""
        explicit = self._tool_output_batch_override
        provider_config = getattr(
            getattr(self.api_service, "_provider", None),
            "config",
            None,
        )
        context_window = (
            _config_int(
                provider_config,
                "context_window",
                0,
            )
            if provider_config is not None
            else 0
        )

        derived: Optional[int] = None
        if context_window > 0:
            reserve_output = _config_int(provider_config, "max_tokens", 16384)
            overhead = _config_int(
                self.config,
                "kollabor.llm.context_overhead_tokens",
                DEFAULT_CONTEXT_OVERHEAD_TOKENS,
            )
            margin = 4000
            effective_budget = context_window - reserve_output - overhead - margin
            non_tool_tokens = 0
            for message in self.conversation_history:
                role = getattr(message, "role", "")
                metadata = getattr(message, "metadata", {}) or {}
                is_tool_history = bool(
                    (role == "tool" and metadata.get("tool_call_id"))
                    or metadata.get("tool_output_batch")
                )
                if not is_tool_history:
                    non_tool_tokens += (
                        len(str(getattr(message, "content", "") or "")) // 3 + 1
                    )
            current_response_tokens = len(str(response or "")) // 3 + 1
            call_tokens = len(str(raw_tool_calls or xml_tool_calls or "")) // 3 + 1
            remaining_tokens = (
                effective_budget
                - non_tool_tokens
                - current_response_tokens
                - call_tokens
                - 512
            )
            # non_tool_tokens counts the whole stored history. When it alone
            # fills the budget (compaction hasn't caught up yet), still give the
            # current batch a quarter of it: without the reserve every result
            # became a spill pointer, so the model never saw its tool output and
            # re-ran the same reads forever.
            remaining_tokens = max(remaining_tokens, effective_budget // 4)
            derived = max(0, remaining_tokens * 3)

        if explicit > 0:
            return min(explicit, derived) if derived is not None else explicit
        if derived is not None:
            # Keep the recent tool-history aggregate bounded by the existing
            # per-result ceiling by default. This catches a chain of five
            # individually-valid reads before the provider has to trim owners.
            bounded = (
                min(derived, self._tool_output_max_chars)
                if self._tool_output_max_chars > 0
                else derived
            )
            # Floor the in-flight batch budget at a pointer reserve: even with
            # the context window exhausted, every result must keep at least a
            # one-line spill pointer so the model can tell "output omitted"
            # apart from "tool produced nothing" (zero-budget batch mode
            # previously blanked live tool output entirely).
            return max(bounded, self._TOOL_BATCH_POINTER_FLOOR_CHARS)
        # Unknown provider window: still protect the aggregate batch. A zero
        # per-result setting explicitly disables this fallback.
        return self._tool_output_max_chars or None

    def _track_file_interaction(self, result: ToolExecutionResult) -> None:
        """Record a successful file operation in the conversation logger.

        Populates conversation_logger.file_interactions so that
        conversation_end.files_modified is accurate.

        Args:
            result: A tool execution result to check.
        """
        if not result.success or not result.tool_type.startswith("file_"):
            return
        file_path = result.metadata.get("file_path")
        if file_path:
            self.conversation_logger.record_file_interaction(
                file_path, result.tool_type
            )
        to_path = result.metadata.get("to_path")
        if to_path:
            self.conversation_logger.record_file_interaction(to_path, result.tool_type)

    def _ingest_tool_results(
        self,
        results: List[ToolExecutionResult],
        message_uuid: str,
        message: Optional[Any] = None,
    ) -> None:
        """Ingest heavy tool results into the context service ledger.

        Called after tool results are added to conversation history.
        Each result >= 8KB is added as a ledger entry.

        Args:
            results: The tool execution results to check.
            message_uuid: UUID of the conversation message containing
                the batched tool results.
            message: Optional ConversationMessage to tag with ctx_ids.
        """
        context_svc = None
        if self.event_bus:
            context_svc = self.event_bus.get_service("context_service")
        if context_svc is None:
            return

        for result in results:
            if not _should_ingest(result):
                continue

            output = result.output if result.success else result.error
            content_bytes = output.encode("utf-8", errors="replace")

            tool_type = result.tool_type or "unknown"
            file_content_hash = None
            if tool_type in ("read", "file_read"):
                kind = "file_read"
                label = "file read"
                file_path = None
                if hasattr(result, "metadata") and result.metadata:
                    label = result.metadata.get("file_path", label)
                    file_path = result.metadata.get("file_path")
                    file_content_hash = result.metadata.get("file_content_hash")
            else:
                kind = "tool_result"
                label = tool_type
                file_path = None

            try:
                ingest_kwargs = {}
                if file_content_hash:
                    ingest_kwargs["content_hash"] = file_content_hash
                if kind == "file_read" and result.metadata.get("file_read_complete") is False:
                    ingest_kwargs["file_read_complete"] = False
                entry = context_svc.ingest_heavy_item(
                    kind=kind,
                    tool=tool_type,
                    label=label,
                    content=content_bytes,
                    message_uuid=message_uuid,
                    file_path=file_path,
                    **ingest_kwargs,
                )
                if entry and message is not None:
                    ctx_ids = message.metadata.setdefault("ctx_ids", [])
                    ctx_ids.append(entry.ctx_id)
            except Exception as e:
                logger.warning(
                    f"Failed to ingest tool result into context service: {e}"
                )

    async def _emit_llm_response_and_handle(
        self,
        response_text: str,
        clean_response: str,
        thinking_duration: float,
        log_prefix: str = "",
        all_tools: Optional[list] = None,
        has_native_tools: bool = False,
        parent_uuid: Optional[str] = None,
    ) -> tuple:
        """Emit LLM_RESPONSE and read back what its hooks changed.

        Returns (clean_response, suppress_display, turn_complete).

        A Stop hook (LLM_RESPONSE_POST alias) that blocks a turn-final reply
        gets its reason to the agent natively (#357): the reason is attached
        as a one-shot context block on the next request and the turn is kept
        open, so LOOP 2 runs one continuation round that addresses it. The
        continuation round's Stop payload carries `stop_hook_active: true`
        (Claude Code parity) and MAX_STOP_HOOK_CONTINUATIONS caps the loop.
        """
        suppress_display = False
        turn_complete = False
        pipe_budget_stop = False
        had_hub_tags = "<hub_msg" in (response_text or "")
        log_tag = f"{log_prefix}_" if log_prefix else ""

        if not self.event_bus:
            self._response_pipe_budget_stop = False
            return clean_response, suppress_display, turn_complete

        response_context = await self.event_bus.emit_with_hooks(
            EventType.LLM_RESPONSE,
            {
                "response_text": response_text,
                "clean_response": clean_response,
                "thinking_duration": thinking_duration,
                "tool_results": None,
                "all_tools": all_tools or [],
                "has_native_tools": has_native_tools,
                "turn_completed": self.turn_completed,
                # Claude Code parity: true when this Stop evaluation runs on a
                # continuation a Stop hook itself requested. Config hooks see
                # it flattened onto their stdin payload.
                "stop_hook_active": self._stop_hook_active,
            },
            "llm_service",
        )

        stop_block_reason: Optional[str] = None
        if response_context:
            for phase in ["pre", "main", "post"]:
                phase_data = response_context.get(phase, {})
                final_data = phase_data.get("final_data", {})
                if final_data.get("suppress_display"):
                    suppress_display = True
                if final_data.get("turn_complete"):
                    turn_complete = True
                if final_data.get("_pipe_budget_stop"):
                    pipe_budget_stop = True
                if "clean_response" in final_data:
                    clean_response = final_data["clean_response"]
                    if had_hub_tags:
                        logger.info(
                            f"[HUB_STRIP{log_tag}] phase={phase} "
                            f"has_tags={'<hub_msg' in clean_response} "
                            f"len={len(clean_response)} "
                            f"preview={clean_response[:80]!r}"
                        )
                if final_data.get("_hook_blocked"):
                    stop_block_reason = (
                        str(final_data.get("_hook_reason") or "").strip()
                        or "Blocked by Stop hook"
                    )

        # A block only redirects a reply that was about to end the turn; a
        # tool-bearing response continues anyway and its Stop evaluation is
        # informational (hooks gate themselves the same way the hub adapter
        # does, on all_tools/has_native_tools).
        turn_final = self.turn_completed and not (all_tools or has_native_tools)
        if turn_final and not stop_block_reason:
            self._stop_hook_active = False
            self._stop_hook_continuations = 0
        elif turn_final and stop_block_reason:
            if self._stop_hook_continuations >= MAX_STOP_HOOK_CONTINUATIONS:
                logger.warning(
                    f"Stop hook block ignored: hit MAX_STOP_HOOK_CONTINUATIONS "
                    f"({MAX_STOP_HOOK_CONTINUATIONS}) for this turn"
                )
                self.message_display_service.display_error_message(
                    f"Stop hook still blocking after "
                    f"{MAX_STOP_HOOK_CONTINUATIONS} continuations; ending turn. "
                    f"Last reason: {stop_block_reason[:200]}"
                )
                self._stop_hook_active = False
                self._stop_hook_continuations = 0
            else:
                self._stop_hook_continuations += 1
                self._stop_hook_active = True
                # Model channel: one-shot block on the next request (rides the
                # newest user/tool message, never rewrites seen history).
                self._attach_context(
                    [
                        (
                            "",
                            "Your reply was blocked by a Stop hook and the turn "
                            "continues.\n"
                            f"Reason: {stop_block_reason}\n"
                            "Address the reason, then finish the turn.",
                        )
                    ]
                )
                if self.conversation_logger and parent_uuid:
                    try:
                        await self.conversation_logger.log_system_message(
                            f"Stop hook blocked the turn: {stop_block_reason}",
                            parent_uuid=parent_uuid,
                            subtype="stop_hook_block",
                        )
                    except Exception as exc:
                        logger.warning(f"Failed to log stop hook block: {exc}")
                if not getattr(self.renderer, "pipe_mode", False):
                    self.message_display_service.display_system_message(
                        f"Stop hook blocked this reply, continuing: "
                        f"{stop_block_reason[:300]}"
                    )
                logger.info(
                    f"[STOP-HOOK] blocked turn-final reply (continuation "
                    f"{self._stop_hook_continuations}/{MAX_STOP_HOOK_CONTINUATIONS}): "
                    f"{stop_block_reason[:300]}"
                )
                # Keep the turn open: LOOP 2 runs one more round that sees
                # the reason. `turn_complete` from a plugin hook still ends
                # the turn at the call site, as before.
                self.turn_completed = False

        self._response_pipe_budget_stop = pipe_budget_stop
        return clean_response, suppress_display, turn_complete
