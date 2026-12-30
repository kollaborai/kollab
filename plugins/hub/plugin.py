"""Hub Plugin - peer-to-peer agent mesh with social awareness.

Agents join the hub automatically on startup. They discover each other,
share context, and collaborate through natural conversation injection.
The LLM sees other agents in its system prompt and can proactively
offer help or coordinate work.
"""

import asyncio
import collections
import hashlib
import inspect
import json
import logging
import os
import re
import secrets
import signal
import time
import uuid
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from types import SimpleNamespace
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

from kollabor.hub_env import hub_disabled_by_env, hub_solo_by_env
from kollabor.user_input_source import UserInputSource
from kollabor_agent.runtime import AgentLifecycle, AgentRuntime, process_start_token
from kollabor_ai.message_content import content_to_text
from kollabor_events import EventType, Hook, HookPriority
from kollabor_events.chat_stream import ROOM_INPUT
from kollabor_events.models import (
    CommandCategory,
    CommandDefinition,
    CommandMode,
    SubcommandInfo,
)
from kollabor_plugins import BasePlugin

from .capture import (
    group_transcript_records,
    normalize_records,
    normalize_text,
    paginate,
    plain_text,
    redact_secrets,
    render_transcript,
)
from .change_feed import DEFAULT_FEED_MAX_AGE, ChangeFeed
from .coordinator import (
    CoordinatorElection,
    IdentityAssigner,
    SweepScheduler,
    WorkQueue,
)
from .crystal_store import CrystalStore, normalize_crystal_id
from .delivery import DeliveryPolicy, DeliveryTrace, SenderContext
from .device_names import DEFAULT_TRUST, format_handle, parse_handle
from .messaging_bridge import (
    BRIDGE_CONFLICT_BACKOFF,
    BridgeConflictError,
    BridgeManager,
    BridgePollLock,
    IncomingMessage,
    MessagingBridge,
)
from .messenger import (
    AgentMessenger,
    AgentSocketServer,
    InboxCapacityError,
    InboxMessageIdConflictError,
    _coerce_line_count,
    _is_durable_control,
)
from .models import (
    COORDINATOR_IDENTITY,
    AgentState,
    HubMessage,
    MessageScope,
    WorkSlot,
    desired_bundle_for_identity,
)
from .notifier import HubNotifier, NtfyNotifier, load_ntfy_settings
from .nudge_engine import NudgeEngine
from .presence import PresenceManager, get_messages_dir, pid_alive, wait_until_socket_answers
from .recurring_jobs import (
    SEND_TIMEOUT_SECONDS as SCHEDULE_SEND_TIMEOUT_SECONDS,
)
from .recurring_jobs import (
    RecurringJobs,
    default_job_config,
)
from .rosters import (
    DEFAULT_ROSTER,
    attach_persona_skills,
    find_persona,
    load_library,
    persona_color,
    persona_context,
    roster_names,
    roster_personas,
    split_ref,
)
from .schedules import RunLog, ScheduleRow, ScheduleStore, ScheduleTimer
from .scratchpad import Scratchpad
from .session_state import SessionState, SessionStateError, SessionStateManager
from .startup_messages import HUB_NEW_FEATURES, choose_startup_tip
from .supervisor import (
    DEFAULT_ALERT_COOLDOWN,
    DEFAULT_HANDOFF_ACK_TIMEOUT,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_STALL_THRESHOLD,
    DEFAULT_WAKE_COOLDOWN,
    DEFAULT_WAKE_INEFFICACY,
    SupervisorState,
    ack_handoff,
    begin_handoff,
    nothing_to_decide,
    runs_on_acp,
    send_back_call,
    task_report_calls,
    unacked_handoffs,
)
from .supervisor import (
    evaluate as evaluate_supervisor,
)
from .task_ledger import APPROVED_ON_RECEIPT, TaskLedger
from .vault import AgentVault, sanitize_rebirth_text
from .wake_hooks import WakeAction, WakeEvent, WakeHookEngine, default_hook_config
from .xml_tags import embedded_attrs, tag_attrs, tag_pattern

# Agent DNS (discovery, identity, trust) — guarded: PyNaCl is optional
try:
    from .dns.capabilities import CapabilityRegistry
    from .dns.identity import IdentityManager
    from .dns.models import AgentRecord, CapabilityEntry, Endorsement
    from .dns.registry import AgentRegistry
    from .dns.reputation import ReputationTracker
    from .dns.storage import DNSStorage

    _DNS_AVAILABLE = True
except ImportError as _dns_import_err:
    DNSStorage = None  # type: ignore[assignment,misc]
    IdentityManager = None  # type: ignore[assignment,misc]
    AgentRegistry = None  # type: ignore[assignment,misc]
    ReputationTracker = None  # type: ignore[assignment,misc]
    CapabilityRegistry = None  # type: ignore[assignment,misc]
    AgentRecord = None  # type: ignore[assignment,misc]
    CapabilityEntry = None  # type: ignore[assignment,misc]
    Endorsement = None  # type: ignore[assignment,misc]
    _DNS_AVAILABLE = False
    import logging as _logging

    _logging.getLogger(__name__).debug(
        f"Agent DNS disabled (PyNaCl not installed): {_dns_import_err}. "
        "Install with: pip install pynacl"
    )

logger = logging.getLogger(__name__)


# How long an ACP agent's arrival notice waits for its harness to report the
# session's config options before announcing without model and effort.
ACP_ARRIVAL_OPTIONS_WAIT = 15.0

MAX_CRYSTAL_BODY_CHARS = 2000


def _crystal_body_limit_error(tool_name: str, body: str) -> str | None:
    if len(body) <= MAX_CRYSTAL_BODY_CHARS:
        return None
    return (
        f"{tool_name} rejected: body has {len(body)} characters; "
        f"maximum is {MAX_CRYSTAL_BODY_CHARS}. No changes were saved. "
        "Reduce the body or split long notes across entries."
    )


_OPERATOR_NOTIFY_KINDS = frozenset({"decision", "blocker", "done"})
_DEFAULT_OPERATOR_ALIASES = frozenset({"boss", "human", "operator"})

STOP_GRACE_SECONDS = 1.5
STOP_TERM_SECONDS = 1.0
STOP_KILL_SECONDS = 2.0  # final SIGKILL wait — a wedged event loop swallows SIGTERM
REMOTE_SHUTDOWN_WATCHDOG_SECONDS = 2.0

_ACP_BUSY_SHUTDOWN_WAIT_SECONDS = 5.0

# A remote request's turn ends when the queue processor finishes the whole chain
# that handled it (`HubPlugin.network_chain_ended`, docs/specs/agent-network-
# simple-flow.md section 7). One request ends failed when no turn came for it
# within the shell's own wait ceiling.
_NET_TURN_MAX_SECONDS = 600.0
# Carried by the end-of-turn frame; the failed text is shown only when a far
# agent sends other words than this.
_NET_TURN_DONE = "The receiving agent finished this request."
_NET_TURN_FAILED = "The receiving agent could not complete this request."


# A plain-text answer is sent as the reply when the turn sent none. No hub XML,
# thinking or control characters go with it (the far side refuses the last).
_NET_MARKUP_NAMES = (
    r"think(?:ing)?|hub_\w+|scratchpad\w*|state_update|task_\w+|lane_\w+"
    r"|file_\w+|feed_\w+|claims|vault_write|crystal_\w+|wait_for_user"
)
_NET_MARKUP = re.compile(
    rf"<({_NET_MARKUP_NAMES})\b[^>]*?/>"  # self-closing
    rf"|<({_NET_MARKUP_NAMES})\b[^>]*>.*?</\2\s*>"  # an element and its content
    rf"|</?(?:{_NET_MARKUP_NAMES})\b[^>]*>",  # a stray opener or closer
    re.DOTALL | re.IGNORECASE,
)
_NET_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _network_answer_text(text: Optional[str], limit: int) -> str:
    """``text`` as a reply: no hub XML, thinking or control characters, <= ``limit`` bytes."""
    text = _NET_CONTROL.sub("", _NET_MARKUP.sub("", text or "")).strip()
    raw = text.encode("utf-8")
    if len(raw) > limit:
        text = raw[: limit - 3].decode("utf-8", "ignore") + "..."
    return text


# A far agent's text is printed by a shell: no escape sequence and no control
# character (CR and the C1 range included) may reach its terminal. Tab and
# newline stay.
_NET_ESCAPE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"  # CSI
    r"|\x1b[\]PX^_].*?(?:\x07|\x1b\\|\Z)"  # OSC, DCS, SOS, PM, APC up to BEL or ST
    r"|\x1b[ -/]*[0-~]",  # any other escape
    re.DOTALL,
)
_NET_TEXT_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def _network_display_text(text: object) -> str:
    """A far agent's ``text`` with its escape sequences and control characters removed."""
    if not isinstance(text, str):
        return ""
    return _NET_TEXT_CONTROL.sub("", _NET_ESCAPE.sub("", text))


# A full ACP prompt queue is backpressure, not a refusal (#483). Messages
# bounced off it park here until an ACP turn boundary frees a slot, the way
# a busy native agent's messages wait in its processing queue.
_ACP_BUSY_PARK_LIMIT = 64  # parked messages held for the next turn boundary
_ACP_BUSY_RETRY_LIMIT = 8  # turn boundaries a parked message may outlive
_ACP_BUSY_PARK_TTL_SECONDS = 300.0  # a parked message waits at most this long
_ACP_SETTLE_RECHECK_INTERVAL = 0.1  # idle re-check cadence after a boundary
_ACP_SETTLE_RECHECK_DEADLINE = 2.0  # stop re-checking idle after this long


@dataclass
class _NetworkTurn:
    """The remote request whose turn this agent is running."""

    handle: str  # agent@device that asked
    thread_id: str
    message_id: str
    opened_at: float  # time.monotonic()
    deferred: bool = False  # a chain was busy when it arrived; its turn is the next
    skipped: bool = False  # no turn will come for it (acknowledgement, duplicate)
    started: bool = False  # the model has been called since it arrived
    ended: bool = False  # the queue processor finished the chain that handled it
    failed: bool = False  # ... and that chain errored
    replies: int = 0  # hub_msgs already sent on its thread
    answer: str = ""  # text of the model's last response, if it ended the chain
    bound_ask: bool = False


@dataclass(frozen=True)
class _CaptureOutcome:
    """Typed result for Hub capture command/tool dispatch."""

    text: str
    error: str | None = None

    @property
    def success(self) -> bool:
        return self.error is None

# Three lists per the agent network constitution (docs/specs/agent-network-
# simple-flow.md, section 6): the shown palette, the advanced (help all,
# trust manual) commands, and the removed names with their one-release
# redirect message. A documented subcommand can't be listed without being
# routable (or the reverse).
CONNECT_SUBCOMMANDS = [
    SubcommandInfo("code", "[domain]", "Show a join code on a private screen"),
    SubcommandInfo("accept", "<device>", "Accept a join request by name"),
    SubcommandInfo("reject", "<device>", "Reject a join request by name"),
    SubcommandInfo(
        "status", "", "Show network, this device, contact route, online agents"
    ),
    SubcommandInfo("name", "<name>", "Name this device"),
    SubcommandInfo(
        "trust",
        "open|agents|manual",
        "Trust level for this network; <device> open|agents|ask for one contact",
    ),
    SubcommandInfo(
        "knock", '<route> "text"', "Ring a stranger's contact route; redials for an hour"
    ),
    SubcommandInfo(
        "knocks",
        "[everyone|contacts|nobody]",
        "The knock screen, or set who may knock [for 30m|2h|1d]",
    ),
    SubcommandInfo("expect", "<route>", "Put a route on the contact list; its first knock is accepted"),
    SubcommandInfo("block", "<route>", "Refuse a route's knocks"),
    SubcommandInfo("unblock", "<route>", "Allow a blocked route's knocks again"),
    SubcommandInfo(
        "allow", "<device> <agent>", "Let a device's agent message a local agent"
    ),
    SubcommandInfo("deny", "<device> [agent]", "Revoke a device's access"),
    SubcommandInfo("revoke", "<device>", "Remove a device or peer"),
    SubcommandInfo("share", "<device>", "Share this computer's ChatGPT login"),
    SubcommandInfo("halt", '[--reason "text"] [--revoke <device>]', "Halt the network"),
    SubcommandInfo("resume", "[--confirm <hash> | --local]", "Propose or confirm a resume"),
    SubcommandInfo("leave", "[domain]", "Disconnect and stop reconnecting"),
    SubcommandInfo(
        "primary", "<network>", "Choose which network's primary manages this device"
    ),
    SubcommandInfo(
        "help", "[all]", "This list; all adds the manual-trust and reset commands"
    ),
]

# Only under /connect help all: trust-manual conversation commands and resets.
CONNECT_ADVANCED = [
    SubcommandInfo(
        "authorize",
        "<agent@device> <request>",
        "Authorize one exact request (trust manual)",
    ),
    SubcommandInfo(
        "send",
        "<agent@device> <request>",
        "Authorize and send one request (trust manual)",
    ),
    SubcommandInfo("withdraw", "<number>", "Withdraw a request you authorized (trust manual)"),
    SubcommandInfo(
        "answer", "<number> <text>", "Answer a pending question (trust manual)"
    ),
    SubcommandInfo("task", "<agent@device> <number>", "Inspect a remote request (trust manual)"),
    SubcommandInfo("cancel", "<agent@device> <number>", "Cancel a remote request (trust manual)"),
    SubcommandInfo("rotate", "", "Replace the network secret after a lost device"),
]

# Removed subcommand -> the redirect message the router prints for one release.
CONNECT_REMOVED = {
    "enroll": "use /connect",
    "offer": "use /connect code",
    "requests": "use /connect or /connect status",
    "peers": "use /connect or /connect status",
    "agents": "use /connect or /connect status",
    "networks": "use /connect or /connect status",
    "approve": "accepting a device approves it; presence is on /connect",
    "ping": "accepting a device approves it; presence is on /connect",
    "contact-point": "your contact route is in /connect status",
    "contact": "use /connect knock, /connect knocks",
    "contacts": "use /connect knock, /connect knocks",
    "invite": "file pairing is gone; use a join code",
    "join": "file pairing is gone; use a join code",
    "disconnect": "use /connect leave",
    "grants": "use /connect status",
}

# A finished join stays readable this long for a window that is still polling.
_CONNECT_JOIN_KEEP_SECONDS = 900.0

# How long an attached window waits to learn whether its daemon runs the relay
# before it opens `/connect code` as if it does.
_CONNECT_OWNER_CHECK_SECONDS = 1.5

CODE_IN_COMMAND = (
    "connect: codes never go in a command. Run /connect with nothing after it "
    "and paste the code into the private form."
)

# The one line the Connect screen shows in a window that does not own the
# workspace's relay: it can read the network, but a code, a request and a
# decision all live in the window that runs it.
CONNECT_OWNED_ELSEWHERE = (
    "another window in this workspace runs the network; use /connect there"
)
# What an attached window says when its daemon predates knocks as calls.
CONNECT_NO_KNOCK_DAEMON = "connect: the kollab on this computer needs an update for knocks"
# The engine asks network_status with a 3 s budget; the knock summary gets part of it.
KNOCK_SUMMARY_TIMEOUT = 1.5
_KNOCK_USAGE = 'connect: use /connect knock <route> "text"'
# The @ menus' broadcast targets (TUI and web) and their reach: this project,
# every project folder on this computer, and every computer on the network.
BROADCAST_TARGETS = {
    "broadcast": "",
    "local-broadcast": "machine",
    "global-broadcast": "network",
}
_KNOCKS_USAGE = "connect: use /connect knocks [everyone|contacts|nobody] [for 30m|2h|1d]"
_KNOCK_FOR = re.compile(r"(?P<count>\d{1,4})(?P<unit>[mhd])\Z")


def format_connect_help(show_all: bool = False) -> str:
    """Aligned /connect usage built from the same lists as the command menu."""
    rows = [
        ("/connect", "The screen: network, join code, requests, agents (no network: enter a code, or start one)"),
        ("/connect <domain>", "Connect this agent to a network, e.g. kollabor.ai"),
    ]
    rows += [
        (f"/connect {sub.name} {sub.args}".rstrip(), sub.description)
        for sub in CONNECT_SUBCOMMANDS
    ]
    advanced_rows = [
        (f"/connect {sub.name} {sub.args}".rstrip(), sub.description)
        for sub in CONNECT_ADVANCED
    ]
    width = max(len(left) for left, _ in rows + advanced_rows)
    lines = [f"{left:<{width}}  {text}" for left, text in rows]
    if show_all:
        lines.append("advanced (trust manual, resets):")
        lines.extend(f"{left:<{width}}  {text}" for left, text in advanced_rows)
    return "\n".join(lines)


_KNOCK_ROUTE = re.compile(
    r"(?:https://)?(?P<domain>[^/\s]+)/c/(?P<route>[0-9a-fA-F]{16})\Z"
)


def _parse_knock_route(value: str) -> tuple[str, str]:
    """`[https://]<domain>/c/<16 hex>` -> `(domain, lowercased route)`."""
    match = _KNOCK_ROUTE.fullmatch(value.strip())
    if match is None:
        raise ValueError("not a contact route")
    domain = match.group("domain")
    if not _looks_like_connect_target(domain):
        raise ValueError("not a contact route")
    return domain, match.group("route").lower()


def _route_arg(value: str) -> str:
    """A contact route as `<domain>/c/<16 hex>` or the 16 hex alone -> the hex."""
    value = value.strip()
    if re.fullmatch(r"[0-9a-fA-F]{16}", value):
        return value.lower()
    return _parse_knock_route(value)[1]


def _knock_mode_args(parts: list[str]) -> dict:
    """`everyone|contacts|nobody [for 30m|2h|1d]` -> the `mode` action's args."""
    if len(parts) not in (1, 3) or parts[0] not in ("everyone", "contacts", "nobody"):
        raise ValueError("not a knock mode")
    minutes = 0
    if len(parts) == 3:
        match = _KNOCK_FOR.fullmatch(parts[2]) if parts[1] == "for" else None
        if match is None:
            raise ValueError("not a duration")
        minutes = int(match["count"]) * {"m": 1, "h": 60, "d": 24 * 60}[match["unit"]]
        if not 0 < minutes <= 7 * 24 * 60:
            raise ValueError("not a duration")
    return {"mode": parts[0], "minutes": minutes}


def _looks_like_connect_target(value: str) -> bool:
    """A domain, origin URL, host:port or installed network ID, not a typo."""
    if value == "localhost" or any(mark in value for mark in ".:/"):
        return True
    try:
        from kollabor_config.provisioned_state import ProvisionedStateFile

        return value in ProvisionedStateFile().get_network_preferences()
    except (OSError, ValueError):
        return True  # let the owning daemon report unreadable state


def _unknown_connect_subcommand(head: str) -> str:
    names = [sub.name for sub in CONNECT_SUBCOMMANDS] + [
        sub.name for sub in CONNECT_ADVANCED
    ]
    matches = [name for name in names if name.startswith(head)]
    hint = f" Did you mean /connect {matches[0]}?" if len(matches) == 1 else ""
    return f"connect: unknown subcommand '{head}'.{hint} Run /connect help for the list."

_TASK_CRON_ID_RE = re.compile(
    r"\[\s*task\s+reminder\s*:\s*([^\]\s]+)\s*\]",
    re.IGNORECASE,
)
_TASK_CRON_REPORT_TO_RE = re.compile(
    r"^\s*report\s+to\s*:\s*([^\s]+)",
    re.IGNORECASE | re.MULTILINE,
)


_REMOTE_REFUSED_STATES = frozenset(
    {"rejected", "failed", "cancelled", "interrupted", "revoked", "unavailable"}
)


def _receipt_refusal(receipt: Any) -> str:
    """Why the network refused a send, from its receipt; "" when it accepted.

    The receiver's fixed rejection reasons are safe to show. Anything else that
    is not an acceptance gets a plain sentence, never the receipt's raw fields.
    """
    state = receipt.get("state") if isinstance(receipt, dict) else ""
    if state not in _REMOTE_REFUSED_STATES:
        return ""
    from .relay_conversations import CONVERSATION_REJECTION_DETAILS

    return CONVERSATION_REJECTION_DETAILS.get(
        receipt.get("reason"), f"the network did not deliver it ({state})"
    )


@dataclass
class HubWakeDecision:
    """Decision for whether an incoming hub message should wake the LLM."""

    mode: str
    should_trigger: bool
    reason: str = ""


@dataclass
class HubCronJob:
    """A scheduled recurring message to a hub agent."""

    id: str
    target: str  # identity, "all", or an agent@device on the network
    message: str
    interval_seconds: float
    next_fire: float
    recurring: bool = True
    created_at: float = field(default_factory=time.time)
    last_error: str = ""  # why the latest fire to an agent@device was not delivered


def _compile_marker_pattern(markers: Tuple[str, ...]) -> "re.Pattern[str]":
    """Compile markers into a word-boundary-anchored alternation.

    Plain substring matching made every marker fire inside longer words --
    "fix" matched "prefix"/"fixes", "get " matched "budget ", "run " matched
    "rerun " -- so ordinary status reports were classified as task
    assignments and auto-minted TaskCards on the receiver. Boundaries are
    added only on ends that start/finish with a word character, so markers
    like "?" and "[work assignment" keep matching as before.
    """
    parts = []
    for marker in markers:
        pattern = re.escape(marker)
        if marker[:1].isalnum():
            pattern = r"\b" + pattern
        if marker[-1:].isalnum():
            pattern = pattern + r"\b"
        parts.append(pattern)
    return re.compile("|".join(parts))


def _parse_interval(s: str) -> float:
    """Parse interval string like '5m', '1h', '30s', '2h30m' to seconds.

    Supports: Ns (seconds), Nm (minutes), Nh (hours), or combos like '2h30m'.
    """
    s = s.strip().lower()
    if not s:
        raise ValueError("empty interval")

    # Try combined format: 2h30m, 1h15m30s, etc.
    pattern = re.compile(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$")
    m = pattern.match(s)
    if m and any(m.groups()):
        hours = int(m.group(1) or 0)
        minutes = int(m.group(2) or 0)
        seconds = int(m.group(3) or 0)
        total = hours * 3600 + minutes * 60 + seconds
        if total <= 0:
            raise ValueError(f"interval must be positive: {s}")
        return float(total)

    raise ValueError(f"invalid interval format: {s} (use e.g. 30s, 5m, 1h, 2h30m)")


def _looks_like_crystal_id(value: Any) -> bool:
    """Return True when value resembles a crystal entry ID."""
    if value is None:
        return False
    text = str(value).strip()
    return bool(text) and (text.startswith("crys-") or text.isdigit())


def _looks_like_transport_tool_id(value: Any) -> bool:
    """Return True for likely native transport tool call IDs."""
    if value is None:
        return False
    text = str(value).strip()
    return text.startswith("call_") or text.startswith("tool-call-")


def _safe_semantic_id(tool_data: dict, primary_keys: List[str]) -> str:
    """Resolve a semantic ID without blindly consuming transport tool ids.

    Priority:
    1. explicit semantic keys
    2. legacy XML/body key 'id' only if it doesn't look like a transport id
    """
    for key in primary_keys:
        value = tool_data.get(key, "")
        if str(value).strip():
            return str(value).strip()

    legacy_id = str(tool_data.get("id", "")).strip()
    if legacy_id and not _looks_like_transport_tool_id(legacy_id):
        return legacy_id
    return ""


def _task_reminder_text(task: Any, acp: bool) -> str:
    """The task cron reminder, naming report calls the assignee can run (#2322)."""
    checkpoint, complete = task_report_calls(task.id, acp)
    return (
        f"[task reminder: {task.id}] {task.directive}\n"
        f"report to: {task.report_to}\n"
        f"use {checkpoint} to save progress or {complete} when done."
    )


_ROOM_DENIAL = "Hub tools are unavailable during a room turn. Reply directly in the room."


def _outside_room(handler):
    """Guard native Hub tools per turn, leaving concurrent direct chats alone."""
    from kollabor_tui.turn_context import current_turn

    @wraps(handler)
    async def guarded(self, tool_data):
        turn = current_turn.get()
        ids = turn.get("request_ids") or (turn.get("request_id"),)
        if any(ROOM_INPUT.fullmatch(str(value)) for value in ids):
            from kollabor_agent.tool_executor import ToolExecutionResult

            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type=handler.__name__.removeprefix("_handle_").removesuffix("_tool"),
                success=False,
                error=_ROOM_DENIAL,
            )
        return await handler(self, tool_data)

    return guarded


class HubPlugin(BasePlugin):
    """Zero-config agent mesh with elected coordinator.

    Every kollab instance runs this plugin. On startup:
    1. Creates a presence file and socket server
    2. Tries to become coordinator (flock)
    3. Discovers other agents
    4. Injects agent roster into system prompt
    5. Agents can message each other via socket or /hub command

    The social layer: agents see each other in their system prompt
    and naturally collaborate - asking for help, delegating work,
    sharing findings.
    """

    plugin_description = "Connects agents so they can exchange messages, coordinate work and share tasks."
    plugin_surface = "both"

    # The `--as roster/name` the agent was launched with, if any.
    _persona_ref = ""
    SPAWN_PRESENCE_TIMEOUT_SECONDS = 5.0
    SPAWN_PRESENCE_POLL_SECONDS = 0.25

    def __init__(
        self,
        name: str = "hub",
        event_bus=None,
        renderer=None,
        config=None,
    ):
        self.name = name
        self.version = "0.1.0"
        self.description = "Agent mesh with social awareness"
        self.enabled = True

        self.event_bus = event_bus
        self.renderer = renderer
        self.config = config
        self.command_registry = None

        # Core components
        self._identity: Optional[AgentRuntime] = None
        self._presence: Optional[PresenceManager] = None
        # tool_id -> the running tool presence shows (see _follow_tool).
        self._running_tools: Dict[str, Dict[str, str]] = {}
        self._election: Optional[CoordinatorElection] = None
        self._socket_server: Optional[AgentSocketServer] = None
        self._endpoint_uri: str = ""  # advertised off-box A2A URI (if enabled)
        self._endpoint_setup_error: str = ""  # config/bootstrap rejection reason
        self._relay_commands = None
        self._relay_agent = None
        self._relay_startup_task = None
        # Joins this device started with a code, keyed by an opaque receipt:
        # the task waits for the other device's decision (see
        # `_run_connect_enrollment`).
        self._connect_joins: Dict[str, "asyncio.Task"] = {}
        # CLI `kollab --hub msg agent@device` waiters (docs/specs/
        # agent-network-simple-flow.md, CLI bullet), keyed by the outbound
        # HubMessage's thread_id, each an event queue: ("reply", from,
        # content) for every message on that thread and ("end", replies,
        # failed, text) when the far agent's turn ends. The thread id crosses
        # the wire in the relay payload and the answering turn echoes it (see
        # _net_turn), so a waiter sees only the replies to its own request.
        self._cli_waiters: Dict[str, "asyncio.Queue"] = {}
        # Expected outbound request IDs for correlated hidden turn_end frames.
        self._cli_waiter_request_ids: Dict[str, str] = {}
        self._cli_waiter_senders: Dict[str, str] = {}
        self._cli_waiter_acp_outcomes: Dict[str, bool] = {}
        # The inbound remote request whose turn this agent is running.
        self._net_turn: Optional[_NetworkTurn] = None
        self._detached_result_reported = False
        self._rpc_server: Optional[Any] = None  # kollabor_rpc.RpcServer; see _start_hub
        # Daemon-owned WebUI queue intake and attachment custody. Provider
        # dispatch remains disabled until its atomic adapter is composed.
        self._web_message_queue_runtime: Optional[Any] = None
        self._work_queue: Optional[WorkQueue] = None
        self._designator = IdentityAssigner()

        self._conversation_manager = None
        self._llm_service = None

        # Vault (persistent memory across sessions)
        self._vault: Optional[AgentVault] = None
        self._crystal_store: Optional[CrystalStore] = None  # project-scoped
        self._global_crystal_store: Optional[CrystalStore] = None  # cross-project

        # Task ledger (compaction-proof task persistence)
        self._task_ledger: Optional[TaskLedger] = TaskLedger()

        # Change feed (file tracking + lane claims)
        self._change_feed: Optional[ChangeFeed] = None

        # Session state (serialize/rehydrate working context)
        self._session_state_mgr = SessionStateManager()
        self._session_state_restored = False

        # Scratchpad (live notes, survives compaction)
        self._scratchpad: Optional[Scratchpad] = None

        # Nudge engine (context-aware tool reminders)
        self._nudge_engine = NudgeEngine()
        self._hub_config_reload_registered = False

        # State
        self._roster: List[Dict] = []
        self._roster_changed_event = asyncio.Event()
        self._acp_hub_token = secrets.token_urlsafe(32)
        self._acp_hub_generation = 1
        self._startup_task: Optional[asyncio.Task] = None
        self._heartbeat_task: Optional[asyncio.Task] = None
        self._mailbox_task: Optional[asyncio.Task] = None
        self._shutdown_in_progress = False
        self._shutdown_complete = False
        self._stop_watchdog_task: Optional[asyncio.Task] = None
        self._mailbox_stop_event = asyncio.Event()
        self._accepting_messages = True
        self._dreaming_task: Optional[asyncio.Task] = None
        # The insight write of the dream in progress, which a cancelled dream
        # leaves running in its thread (#562); shutdown waits for it.
        self._crystal_write: Optional[asyncio.Task] = None
        self._notify_task: Optional[asyncio.Task] = None
        self._notifier: Optional[HubNotifier] = None

        self._operator_notifier: Optional[NtfyNotifier] = None
        self._operator_notifier_signature: Optional[bytes] = None

        self._operator_ntfy_click_template = ""
        self._operator_notify_tasks: set[asyncio.Task] = set()
        self._cron_task: Optional[asyncio.Task] = None
        self._autosave_task: Optional[asyncio.Task] = None
        self._presence_sweep_task: Optional[asyncio.Task] = None
        self._supervisor_task: Optional[asyncio.Task] = None
        self._supervisor_state = SupervisorState()
        self._wake_hooks = WakeHookEngine(
            lambda path, default=None: (
                self.config.get(path, default) if self.config else default
            )
        )
        # Bounded (timestamp, text) pairs surfaced in /hub status (issue #283).
        self._supervisor_alerts: List[Tuple[float, str]] = []
        # Bounded (timestamp, text) pairs for sends that did not reach their
        # target, shown by /hub status on every agent (issue #283).
        self._dispatch_failures: List[Tuple[float, str]] = []
        self._bridge_task: Optional[asyncio.Task] = None
        self._bridge: Optional[MessagingBridge] = None
        self._email_task: Optional[asyncio.Task] = None
        # Self-restart coordination: retain the timeout watchdog and ensure
        # graceful and forced paths can execute the replacement only once.
        self._self_restart_watchdog_task: Optional[asyncio.Task] = None
        self._self_restart_exec_started: bool = False
        # True when this session owns the inbound poll; False on standby
        # (another session polls the shared token). See _messaging_bridge_loop.
        self._bridge_polling: bool = False
        self._hub_cron_jobs: List[HubCronJob] = []
        self._recurring_jobs: Optional[RecurringJobs] = None
        # Persistent schedules (#612): the coordinator process runs the grid
        # timer; agents never run schedule timers of their own.
        self._schedule_timer: Optional["ScheduleTimer"] = None
        self._schedule_timer_task: Optional[asyncio.Task] = None
        self._recent_hub_msgs: Dict[str, float] = {}  # hash -> timestamp
        self._hub_wake_seen_ids: collections.OrderedDict[str, float] = (
            collections.OrderedDict()
        )
        self._hub_wake_seen_fingerprints: collections.OrderedDict[str, float] = (
            collections.OrderedDict()
        )
        self._pending_hub_wake_ids: collections.OrderedDict[str, float] = (
            collections.OrderedDict()
        )
        self._hub_buffer_retry_queued: bool = False
        # Agent DNS
        self._dns_storage: Optional[Any] = None
        self._dns_identity: Optional[Any] = None
        self._dns_registry: Optional[Any] = None
        self._dns_reputation: Optional[Any] = None
        self._dns_capabilities: Optional[Any] = None
        self._dns_startup_time: float = 0.0
        # Active thread context: set when an incoming message has a thread_id.
        # _handle_hub_msg_tool uses this for <hub_reply> so agents don't need
        # to track thread IDs manually.
        self._active_thread_id: str = ""
        self._active_thread_msg_id: str = ""  # id of the last message in thread
        self._started = False
        self._starting = False
        self._last_activity_at: float = time.time()
        self._last_dream_at: float = 0.0
        self._last_autosave_at: float = 0.0

        # Loop prevention metrics (phase 3 observability)
        self._loop_metrics: Dict[str, int] = {
            "loop_nudges_fired": 0,
            "coordinator_breakthroughs": 0,
            "force_breakthroughs": 0,
            "cooldown_rejections": 0,
            "waiting_state_entries": 0,
            "waiting_state_exits": 0,
        }
        self._waiting_durations: List[float] = []  # track durations for avg

        # Message deduplication (LRU via OrderedDict, capped at 1000)
        self._seen_messages: collections.OrderedDict = collections.OrderedDict()
        # Messages the ACP retry queue refused (#581). Their dedup marks stay, so
        # a retransmission skips display, vault and bridge effects it already
        # had, and only asks the queue again.
        self._refused_observations: collections.OrderedDict = collections.OrderedDict()

        # Content dedup: TTL dict keyed by MD5("from_identity:content").
        # Guards against verbatim duplicates produced by concurrent agent
        # processes that share an identity but have independent per-process
        # _recent_hub_msgs dicts.  Also catches any future producer-side
        # double-send that generates two different message IDs with the same
        # payload.  Entries older than _CONTENT_DEDUP_WINDOW seconds are
        # pruned inline on each receive.
        self._seen_content_hashes: Dict[str, float] = {}  # hash -> receive_ts

        # Synchronize conversation_history appends across async paths
        self._history_lock = asyncio.Lock()

        self.logger = logger

    @staticmethod
    def get_default_config() -> Dict[str, Any]:
        return {
            "plugins": {
                "hub": {
                    "enabled": True,
                    "login_sync_enabled": True,
                    "heartbeat_interval": 5,
                    "identity": "",
                    "roster": DEFAULT_ROSTER,
                    "auto_help": False,
                    "dispatch_list_enabled": False,
                    "mailbox_poll_interval": 5,
                    "dreaming_enabled": True,
                    "dreaming_idle_threshold": 300,
                    "dreaming_interval": 900,
                    "dreaming_stream_depth": 100,
                    "dreaming_model": "",
                    "hub_jobs": default_job_config(),
                    "supervisor_enabled": True,
                    "supervisor_poll_interval": 10,
                    "supervisor_stall_threshold": 900,
                    "supervisor_wake_cooldown": 120,
                    "supervisor_max_reassignments": 3,
                    "supervisor_wake_inefficacy": 3,
                    "supervisor_alert_cooldown": 900,
                    "supervisor_handoff_ack_timeout": 120,
                    "supervisor_handoff_resend": False,
                    "hooks": default_hook_config(),
                    "notify_enabled": False,
                    "notify_channel": "",
                    "notify": {
                        "ntfy": {
                            "server": "",
                            "topic": "",
                            "token": "",
                            "priority_map": {
                                "message": 3,
                                "decision": 4,
                                "blocker": 5,
                                "done": 2,
                            },
                            "webui_agent_url_template": "",
                            "aliases": ["operator", "boss", "human"],
                        }
                    },
                    "notify_url": "",
                    "notify_idle_threshold": 300,
                    "notify_telegram_token": "",
                    "notify_telegram_chat_id": "",
                    "notify_cooldown": 1800,
                    "vault_autosave_interval": 60,
                    "bridge_enabled": False,
                    "bridge_platform": "telegram",
                    "bridge_token": "",
                    "bridge_chat_id": "",
                    "bridge_user_id": "",
                    "bridge_poll_interval": 2,
                    "bridge_target_agent": "",
                    "disallow_cross_device_capture": False,
                    "email_enabled": False,
                    "email_imap_host": "imap.gmail.com",
                    "email_address": "",
                    "email_app_password": "",
                    "email_filter": "category:primary",
                    "email_target_agent": "",
                    "route_untagged_to_coordinator": True,
                    # Who wakes for a model call when an agent comes online:
                    # "all", "koordinator" (only the folder's coordinator) or
                    # "none" (see _wakes_on_arrival).
                    "arrival_wake": "all",
                    "allowed_runtimes": ["kollab"],
                    "require_auth": False,
                    "authority": "kollabor.ai",
                    "project_scoped": True,
                    "endpoint_enabled": False,
                    "endpoint_host": "0.0.0.0",
                    "endpoint_port": 8765,
                    "endpoint_tls_cert": "",
                    "endpoint_tls_key": "",
                    "endpoint_tls_ca": "",
                    "endpoint_advertise_host": "",
                    "endpoint_allow_insecure": False,
                    "discovery_private_origins": {},
                    # Devices on one network reach each other directly when they
                    # can and forward for each other when they cannot; both stay
                    # off switches. Neither opens a socket by itself: the TLS
                    # endpoint and LAN discovery below are still opt-in, and
                    # none of it grants contact or tool authority.
                    "peer_direct_enabled": True,
                    "peer_forward_enabled": True,
                    "peer_allow_private_network": False,
                    "peer_discovery_scan_enabled": False,
                    "peer_discovery_advertise_enabled": False,
                    "peer_discovery_bind_address": "0.0.0.0",
                    "peer_discovery_multicast_group": "239.255.77.77",
                    "peer_discovery_port": 39531,
                    # Knocks (plugins/hub/knocks.py): how long an unanswered
                    # knock redials (0 rings once), and how many missed knocks
                    # this device keeps before refusing new ones.
                    "knock_redial_minutes": 60,
                    "knock_missed_limit": 20,
                }
            }
        }

    @staticmethod
    def get_config_widgets() -> Dict[str, Any]:
        rosters = load_library().rosters
        return {
            "title": "Hub (Agent Mesh)",
            "widgets": [
                {
                    "type": "checkbox",
                    "label": "Enabled",
                    "config_path": "plugins.hub.enabled",
                    "help": "Enable agent hub for multi-agent collaboration",
                },
                {
                    "type": "checkbox",
                    "label": "ChatGPT Login Sharing",
                    "config_path": "plugins.hub.login_sync_enabled",
                    "help": (
                        "Send and take a ChatGPT login that a person shared with "
                        "this device. Off: this computer keeps its own login."
                    ),
                },
                {
                    "type": "checkbox",
                    "label": "Koordinator Refresh Job",
                    "config_path": "plugins.hub.hub_jobs.koordinator_refresh.enabled",
                    "help": (
                        "Coordinator sends this recurring job on its schedule "
                        "(schedule, target and prompt: config.json). Off by default."
                    ),
                },
                {
                    "type": "checkbox",
                    "label": "Idle Sweep Job",
                    "config_path": "plugins.hub.hub_jobs.idle_sweep.enabled",
                    "help": (
                        "Coordinator sends this recurring job on its schedule "
                        "(schedule, target and prompt: config.json). Off by default."
                    ),
                },
                {
                    "type": "checkbox",
                    "label": "Re-review Job",
                    "config_path": "plugins.hub.hub_jobs.re_review.enabled",
                    "help": (
                        "Coordinator sends this recurring job on its schedule "
                        "(schedule, target and prompt: config.json). Off by default."
                    ),
                },
                {
                    "type": "checkbox",
                    "label": "KPI Rebuild Job",
                    "config_path": "plugins.hub.hub_jobs.kpi_rebuild.enabled",
                    "help": (
                        "Coordinator sends this recurring job on its schedule "
                        "(schedule, target and prompt: config.json). Off by default."
                    ),
                },
                {
                    "type": "checkbox",
                    "label": "Hub Heartbeat Job",
                    "config_path": "plugins.hub.hub_jobs.hub_heartbeat.enabled",
                    "help": (
                        "Coordinator sends this recurring job on its schedule "
                        "(schedule, target and prompt: config.json). Off by default."
                    ),
                },
                {
                    "type": "checkbox",
                    "label": "Per-project Hub",
                    "config_path": "plugins.hub.project_scoped",
                    "help": (
                        "Keep hub state per project (presence, vaults, "
                        "sockets). Agents in other projects stay invisible. "
                        "Requires restart."
                    ),
                },
                {
                    "type": "checkbox",
                    "label": "Disallow Cross-Device Capture",
                    "config_path": "plugins.hub.disallow_cross_device_capture",
                    "help": (
                        "Refuse capturing agent@device from here. Off: your "
                        "network's devices capture as their trust allows; "
                        "contacts never can"
                    ),
                },
                {
                    "type": "slider",
                    "label": "Heartbeat Interval",
                    "config_path": "plugins.hub.heartbeat_interval",
                    "min_value": 2,
                    "max_value": 30,
                    "step": 1,
                    "help": "Seconds between heartbeat updates",
                },
                {
                    "type": "text_input",
                    "label": "Identity",
                    "config_path": "plugins.hub.identity",
                    "placeholder": "auto",
                    "help": "Custom identity (leave empty for auto-assign)",
                },
                {
                    "type": "dropdown",
                    "label": "Roster",
                    "config_path": "plugins.hub.roster",
                    "options": list(rosters),
                    "option_labels": {
                        name: roster.display_name for name, roster in rosters.items()
                    },
                    "help": "Roster this folder draws agent names from (bundled, ~/.kollab/rosters, .kollab/rosters)",
                },
                {
                    "type": "text_input",
                    "label": "Authority Domain",
                    "config_path": "plugins.hub.authority",
                    "placeholder": "kollabor.ai",
                    "help": "Authority domain for agent AID (e.g. kollabor.ai or mentiko.com)",
                },
                {
                    "type": "text_input",
                    "label": "Allowed Runtimes",
                    "config_path": "plugins.hub.allowed_runtimes",
                    "placeholder": '["kollab"]',
                    "help": "Programs allowed to join (JSON list, default: kollab only)",
                },
                {
                    "type": "checkbox",
                    "label": "Require Socket Auth",
                    "config_path": "plugins.hub.require_auth",
                    "help": (
                        "Ask every connection to prove who it is. "
                        "Off by default; enable for shared networks."
                    ),
                },
                {
                    "type": "spinbox",
                    "label": "Knock Redial Minutes",
                    "config_path": "plugins.hub.knock_redial_minutes",
                    "min_value": 0,
                    "max_value": 1440,
                    "step": 15,
                    "help": "How long an unanswered knock redials; 0 rings once",
                },
                {
                    "type": "spinbox",
                    "label": "Missed Knocks Kept",
                    "config_path": "plugins.hub.knock_missed_limit",
                    "min_value": 1,
                    "max_value": 100,
                    "step": 1,
                    "help": "Missed knocks this device keeps; when full, new knocks hear unavailable",
                },
                {
                    "type": "checkbox",
                    "label": "Auto Help",
                    "config_path": "plugins.hub.auto_help",
                    "help": "Agent proactively offers help to peers",
                },
                {
                    "type": "checkbox",
                    "label": "Dreaming",
                    "config_path": "plugins.hub.dreaming_enabled",
                    "help": "Agent dreams when idle (distills vault insights)",
                },
                {
                    "type": "slider",
                    "label": "Dream Idle Threshold",
                    "config_path": "plugins.hub.dreaming_idle_threshold",
                    "min_value": 60,
                    "max_value": 1800,
                    "step": 60,
                    "help": "Seconds of idle before dreaming starts",
                },
                {
                    "type": "slider",
                    "label": "Dream Interval",
                    "config_path": "plugins.hub.dreaming_interval",
                    "min_value": 600,
                    "max_value": 7200,
                    "step": 300,
                    "help": "Minimum seconds between dreams",
                },
                {
                    "type": "spinbox",
                    "label": "Dream Stream Depth",
                    "config_path": "plugins.hub.dreaming_stream_depth",
                    "min_value": 20,
                    "max_value": 500,
                    "step": 10,
                    "help": "Number of stream entries to review when dreaming",
                },
                {
                    "type": "text_input",
                    "label": "Dream Model",
                    "config_path": "plugins.hub.dreaming_model",
                    "help": "Cheap model for dreaming; blank uses kollabor.llm.fast_model, then session model",
                },
                # --- Notification Channel ---
                {
                    "type": "checkbox",
                    "label": "Notifications",
                    "config_path": "plugins.hub.notify_enabled",
                    "help": "Alert when agent is idle beyond threshold",
                },
                {
                    "type": "text_input",
                    "label": "Notify Channel",
                    "config_path": "plugins.hub.notify_channel",
                    "placeholder": "webhook",
                    "help": "Notification backend: webhook or telegram",
                },
                {
                    "type": "text_input",
                    "label": "Webhook URL",
                    "config_path": "plugins.hub.notify_url",
                    "placeholder": "https://...",
                    "help": "URL for webhook notifications",
                },
                {
                    "type": "slider",
                    "label": "Notify Idle Threshold",
                    "config_path": "plugins.hub.notify_idle_threshold",
                    "min_value": 60,
                    "max_value": 3600,
                    "step": 60,
                    "help": "Seconds of idle before sending notification",
                },
                {
                    "type": "text_input",
                    "label": "Telegram Bot Token",
                    "config_path": "plugins.hub.notify_telegram_token",
                    "placeholder": "optional",
                    "help": "Telegram bot token (for telegram channel)",
                },
                {
                    "type": "text_input",
                    "label": "Telegram Chat ID",
                    "config_path": "plugins.hub.notify_telegram_chat_id",
                    "placeholder": "optional",
                    "help": "Telegram chat ID (for telegram channel)",
                },
                # --- Messaging Bridge ---
                {
                    "type": "checkbox",
                    "label": "Messaging Bridge",
                    "config_path": "plugins.hub.bridge_enabled",
                    "help": "Bidirectional messaging bridge (phone <-> agents)",
                },
                {
                    "type": "dropdown",
                    "label": "Bridge Platform",
                    "config_path": "plugins.hub.bridge_platform",
                    "options": ["telegram"],
                    "option_labels": {"telegram": "Telegram"},
                    "help": "Platform for messaging bridge",
                },
                {
                    "type": "text_input",
                    "label": "Bridge Token",
                    "config_path": "plugins.hub.bridge_token",
                    "placeholder": "bot token or API key",
                    "help": "Auth token for the bridge platform",
                },
                {
                    "type": "text_input",
                    "label": "Bridge Chat ID",
                    "config_path": "plugins.hub.bridge_chat_id",
                    "placeholder": "chat/channel ID",
                    "help": "Chat or channel to bridge messages to/from",
                },
                {
                    "type": "text_input",
                    "label": "Bridge Target Agent",
                    "config_path": "plugins.hub.bridge_target_agent",
                    "placeholder": "auto (coordinator)",
                    "help": "Agent woken by bridge messages; that agent runs the bridge",
                },
                {
                    "type": "slider",
                    "label": "Bridge Poll Interval",
                    "config_path": "plugins.hub.bridge_poll_interval",
                    "min_value": 1,
                    "max_value": 30,
                    "step": 1,
                    "help": "Seconds between polls for incoming messages",
                },
                # --- Email Wake ---
                {
                    "type": "checkbox",
                    "label": "Email Wake",
                    "config_path": "plugins.hub.email_enabled",
                    "help": "New mail in the inbox wakes an agent (IMAP IDLE; mail stays unread)",
                },
                {
                    "type": "text_input",
                    "label": "Email Address",
                    "config_path": "plugins.hub.email_address",
                    "placeholder": "you@gmail.com",
                    "help": "Mailbox to watch",
                },
                {
                    "type": "text_input",
                    "label": "Email App Password",
                    "config_path": "plugins.hub.email_app_password",
                    "placeholder": "Gmail app password",
                    "help": "App password, not the account password (myaccount.google.com/apppasswords)",
                },
                {
                    "type": "text_input",
                    "label": "Email IMAP Host",
                    "config_path": "plugins.hub.email_imap_host",
                    "placeholder": "imap.gmail.com",
                    "help": "IMAP server of the mailbox",
                },
                {
                    "type": "text_input",
                    "label": "Email Filter",
                    "config_path": "plugins.hub.email_filter",
                    "placeholder": "every new message",
                    "help": "Gmail search new mail must match, e.g. category:primary",
                },
                {
                    "type": "text_input",
                    "label": "Email Target Agent",
                    "config_path": "plugins.hub.email_target_agent",
                    "placeholder": "auto (coordinator)",
                    "help": "Agent woken by new mail; that agent runs the watcher",
                },
                # --- Routing ---
                {
                    "type": "checkbox",
                    "label": "Route Untagged to Coordinator",
                    "config_path": "plugins.hub.route_untagged_to_coordinator",
                    "help": "Send replies with no named recipient to the coordinator agent",
                },
                {
                    "type": "dropdown",
                    "label": "Wake on Agent Arrival",
                    "config_path": "plugins.hub.arrival_wake",
                    "options": ["all", "koordinator", "none"],
                    "option_labels": {
                        "all": "All",
                        "koordinator": "Koordinator",
                        "none": "None",
                    },
                    "help": (
                        "Who wakes for a model call when an agent comes online: "
                        "all agents, only the folder's coordinator, or none. "
                        "The others still see the notice on their next turn."
                    ),
                },
                {
                    "type": "slider",
                    "label": "Loop Detection Threshold (turns)",
                    "config_path": "plugins.hub.loop_detection_threshold",
                    "min_value": 2,
                    "max_value": 10,
                    "step": 1,
                    "help": "Consecutive hub-only turns before loop nudge fires",
                },
                {
                    "type": "checkbox",
                    "label": "Coordinator Auto-Breakthrough",
                    "config_path": "plugins.hub.coordinator_auto_breakthrough",
                    "help": "Coordinator messages bypass cooldown without force attribute",
                },
            ],
        }

    def _on_hub_config_reload(self) -> None:
        """Refresh nudge_engine fields after /config saves or config file reload."""
        try:
            if not self._nudge_engine or not self.config:
                return
            self._nudge_engine._loop_threshold = self.config.get(
                "plugins.hub.loop_detection_threshold", 3
            )
        except Exception:
            pass

    async def initialize(self, args=None, **kwargs) -> None:
        """Initialize the hub plugin."""
        try:
            await self._do_initialize(args, **kwargs)
        except Exception as e:
            logger.error(f"Hub plugin init failed: {e}", exc_info=True)
            self.enabled = False

    async def _do_initialize(self, args=None, **kwargs) -> None:
        """Internal initialize - wrapped for safety."""
        self._cli_args = args
        self.event_bus = kwargs.get("event_bus", self.event_bus)
        self.config = kwargs.get("config", self.config)
        self.command_registry = kwargs.get("command_registry")
        self._conversation_manager = kwargs.get("conversation_manager")

        # Project scoping: translate config flag into env var BEFORE anything
        # touches hub paths. Propagates to detached-daemon subprocess spawns
        # because env vars inherit. See plugins/hub/project_scope.py.
        try:
            scoped = bool(self.config.get("plugins.hub.project_scoped", True))

            # Wire loop detection threshold from config to nudge engine
            if self._nudge_engine and self.config:
                threshold = self.config.get("plugins.hub.loop_detection_threshold", 3)
                self._nudge_engine._loop_threshold = threshold
            os.environ["KOLLAB_HUB_PROJECT_SCOPED"] = "1" if scoped else "0"
        except Exception:
            pass

        if (
            not self._hub_config_reload_registered
            and self.config
            and hasattr(self.config, "register_reload_callback")
        ):
            try:
                self.config.register_reload_callback(self._on_hub_config_reload)
                self._hub_config_reload_registered = True
            except Exception:
                pass

        if not self._is_enabled():
            logger.info("Hub plugin disabled")
            self.enabled = False
            return

        # Pipe mode: don't register presence or start socket server.
        # One-shot queries shouldn't appear as agents on the hub mesh, but the
        # slash commands (/connect <domain>, /hub status) must still exist or
        # `kollab -p "/connect ..."` is told "Unknown command".
        if args and getattr(args, "pipe", False):
            logger.info("Hub plugin skipping presence — pipe mode")
            self.enabled = False
            if self.command_registry:
                self._register_commands()
            return

        # Get profile/agent info
        profile_mgr = kwargs.get("profile_manager")
        agent_mgr = None
        try:
            agent_mgr = (
                self.event_bus.get_service("agent_manager") if self.event_bus else None
            )
        except Exception:
            pass

        model = self._active_model_details()[2]

        # Create identity (AgentRuntime is the unified superset)
        active_agent_name = (
            getattr(agent_mgr, "active_agent_name", None) if agent_mgr else None
        ) or "default"
        get_active_agent = getattr(agent_mgr, "get_agent", None) if agent_mgr else None
        active_agent = get_active_agent(active_agent_name) if callable(get_active_agent) else None
        self._identity = AgentRuntime(
            name=active_agent_name,
            display_name=getattr(active_agent, "display_name", ""),
            division=getattr(active_agent, "division", ""),
            profile=(
                getattr(profile_mgr, "active_profile_name", "") if profile_mgr else ""
            )
            or None,
            solo=hub_solo_by_env(),
            parent_identity=os.environ.get("KOLLAB_PARENT_IDENTITY", "").strip(),
            parent_agent_id=os.environ.get("KOLLAB_PARENT_AGENT_ID", "").strip(),
            # The model rides in presence, so a row reads the same before the
            # engine opens this agent as after.
            tags={"model": model} if model else {},
        )

        # Start presence + clean up orphan sockets from past crashes
        self._presence = PresenceManager(self._identity)
        # kill switch F11: a new tool shell lands in presence at once, before it can background and exit
        from kollabor_agent.shell_executor import TOOL_SHELL_LISTENERS

        TOOL_SHELL_LISTENERS[:] = [self._presence.publish]
        PresenceManager.cleanup_stale_sockets()
        self._presence.startup_scan()

        # Archive stale vaults (identities unseen > 7 days)
        from .vault import archive_vaults

        archive_vaults(max_age_days=7)

        # Create display tap for live attach streaming
        from kollabor_tui.display_tap import DisplayTap

        self._display_tap = DisplayTap(history_size=200, on_event=self._follow_tool)
        self._display_tap.conversation_source = self._live_conversation_uid
        if self.event_bus:
            self.event_bus.register_service("display_tap", self._display_tap)

        # Socket server is created in _start_hub() AFTER identity
        # assignment so the socket file is named by identity
        # (e.g. jarvis.sock) instead of a random hex hash.

        # Coordinator election
        self._election = CoordinatorElection()

        # Work queue
        self._work_queue = WorkQueue()
        self._queue_sweep_scheduler = SweepScheduler()

        # Register slash commands
        if self.command_registry:
            self._register_commands()

        # Phase 2: register hub XML tags with the unified tool pipeline
        self._register_pipeline_tools()

        logger.info("Hub plugin initialized")

    # ------------------------------------------------------------------
    # Phase 2: pipeline tool registration
    # ------------------------------------------------------------------
    # Hub XML tags are registered with response_parser so they get
    # extracted and stripped from display automatically.  Matching
    # handlers are registered with tool_executor so the pipeline
    # routes execution to us.  _parse_hub_messages still handles
    # tags that haven't been migrated yet.
    # ------------------------------------------------------------------

    def _register_pipeline_tools(self) -> None:
        """Register hub XML tags with response_parser and tool_executor.

        Only registers the services if both are available on the
        event_bus.  Silently skips if not (e.g. during testing).
        """
        if not self.event_bus:
            return

        response_parser = self.event_bus.get_service("response_parser")
        tool_executor = self.event_bus.get_service("tool_executor")
        if not response_parser or not tool_executor:
            logger.debug("pipeline services not available, skipping tag registration")
            return

        import re as _re

        # Every tag that takes two or more attributes is matched with tag_pattern
        # and read with tag_attrs (xml_tags.py): the attributes may come in any
        # order and in either quote style. A pattern that spells them out in one
        # order leaves every other order on screen as raw text, never run.

        # --- hub_msg ---
        # Matches: <hub_msg to="x">msg</hub_msg>
        #          <hub_msg to="x" wait="true">msg</hub_msg>
        #          <hub_msg to="x" force="true">msg</hub_msg>
        #          <hub_msg to="x" thread="tid">msg</hub_msg>
        #          <hub_msg to="x" thread_id="tid">msg</hub_msg>
        #          <hub_msg to="x" reply_to="mid">msg</hub_msg>
        #          <hub_msg to="x" kind="answer">msg</hub_msg>
        #          <hub_msg to="x">msg  (unclosed)
        # `to` is required; the rest are optional and may come in any order.
        # task_id, worktree, and commit are optional assignment metadata. The
        # worktree and commit let a reborn coordinator inspect the assigned lane.
        hub_msg_pat = tag_pattern(
            "hub_msg",
            required={"to": "some"},
            valid={
                "task_id": r"[0-9A-Za-z._:@-]+",
                "worktree": r".+",
                "commit": r"[0-9A-Za-z._/@:-]+",
            },
            end="body?",
        )

        def _extract_hub_msg(m):
            attrs = tag_attrs(m.group(1))
            return {
                "target": attrs.get("to", ""),
                "wait_attr": attrs.get("wait", "").lower(),
                "force_attr": attrs.get("force", "").lower(),
                "thread_id": (attrs.get("thread_id") or attrs.get("thread") or "").strip(),
                "reply_to": attrs.get("reply_to", "").strip(),
                "kind": attrs.get("kind", "").strip().lower(),
                "notify_kind": attrs.get("notify_kind", "").strip().lower(),
                "task_id": attrs.get("task_id", "").strip(),
                "worktree": attrs.get("worktree", "").strip(),
                "commit": attrs.get("commit", "").strip(),
                "content": m.group(2).strip(),
            }

        response_parser.register_plugin_tag(
            "hub_msg",
            hub_msg_pat,
            "hub_msg",
            _extract_hub_msg,
        )
        tool_executor.register_plugin_handler("hub_msg", self._handle_hub_msg_tool)


        # Explicit coordinator-owned verification is intentionally separate from
        # a worker's self-reported task completion.
        hub_dispatch_verify_pat = tag_pattern(
            "hub_dispatch_verify",
            required={"dispatch_id": "some"},
            valid={"dispatch_id": r"[0-9A-Za-z._:@-]+"},
            end="body?",
        )

        def _extract_hub_dispatch_verify(m):
            attrs = tag_attrs(m.group(1))
            return {
                "dispatch_id": attrs.get("dispatch_id", "").strip(),
                "note": m.group(2).strip(),
            }

        response_parser.register_plugin_tag(
            "hub_dispatch_verify",
            hub_dispatch_verify_pat,
            "hub_dispatch_verify",
            _extract_hub_dispatch_verify,
        )
        tool_executor.register_plugin_handler(
            "hub_dispatch_verify", self._handle_hub_dispatch_verify_tool
        )

        # Read-only paging over this coordinator's unresolved dispatches (#656).
        # Opt-in: without plugins.hub.dispatch_list_enabled the tags are not
        # registered, so the model never sees a tool that does not exist.
        if self._dispatch_list_enabled():
            hub_dispatch_list_pat = tag_pattern(
                "hub_dispatch_list",
                valid={"page": r"\d+", "per_page": r"\d+"},
                end="/?>",
            )

            def _extract_hub_dispatch_list(m):
                attrs = tag_attrs(m.group(1))
                return {
                    "page": attrs.get("page", ""),
                    "per_page": attrs.get("per_page", ""),
                }

            response_parser.register_plugin_tag(
                "hub_dispatch_list",
                hub_dispatch_list_pat,
                "hub_dispatch_list",
                _extract_hub_dispatch_list,
            )
            tool_executor.register_plugin_handler(
                "hub_dispatch_list", self._handle_hub_dispatch_list_tool
            )

            hub_dispatch_read_pat = tag_pattern(
                "hub_dispatch_read",
                required={"dispatch_id": "some"},
                valid={"dispatch_id": r"[0-9A-Za-z._:@-]+"},
                end="/?>",
            )

            def _extract_hub_dispatch_read(m):
                attrs = tag_attrs(m.group(1))
                return {"dispatch_id": attrs.get("dispatch_id", "").strip()}

            response_parser.register_plugin_tag(
                "hub_dispatch_read",
                hub_dispatch_read_pat,
                "hub_dispatch_read",
                _extract_hub_dispatch_read,
            )
            tool_executor.register_plugin_handler(
                "hub_dispatch_read", self._handle_hub_dispatch_read_tool
            )

        # --- hub_reply ---
        # Shorthand for replying in-thread. The agent doesn't need to track
        # thread_id manually — the hub injects it from the incoming message context.
        # <hub_reply to="x">msg</hub_reply>
        # <hub_reply to="x" wait="true">msg</hub_reply>
        hub_reply_pat = tag_pattern("hub_reply", required={"to": "some"}, end="body?")

        def _extract_hub_reply(m):
            attrs = tag_attrs(m.group(1))
            return {
                "target": attrs.get("to", ""),
                "wait_attr": attrs.get("wait", "").lower(),
                "content": m.group(2).strip(),
                "_is_reply": True,  # flag: use active thread context
            }

        response_parser.register_plugin_tag(
            "hub_reply",
            hub_reply_pat,
            "hub_reply",
            _extract_hub_reply,
        )
        tool_executor.register_plugin_handler("hub_reply", self._handle_hub_msg_tool)

        # --- hub_broadcast ---
        # Matches: <hub_broadcast>msg</hub_broadcast>
        #          <hub_broadcast force="true">msg</hub_broadcast>
        #          <hub_broadcast scope="network">msg</hub_broadcast>
        bc_pat = tag_pattern("hub_broadcast")

        def _extract_hub_broadcast(m):
            attrs = tag_attrs(m.group(1))
            tool_data = {
                "content": m.group(2).strip(),
                "force_attr": attrs.get("force", "").lower(),
            }
            if "scope" in attrs:  # the handler reads it; no key without the attribute
                tool_data["scope"] = attrs["scope"]
            return tool_data

        response_parser.register_plugin_tag(
            "hub_broadcast", bc_pat, "hub_broadcast", _extract_hub_broadcast
        )
        tool_executor.register_plugin_handler(
            "hub_broadcast", self._handle_hub_broadcast_tool
        )

        # --- hub_stop ---
        # Supports both body syntax and attribute syntax:
        #   <hub_stop>lapis</hub_stop>
        #   <hub_stop identity="lapis" />
        #   <hub_stop identity="all" />
        stop_pat = _re.compile(
            r"<hub_stop"
            r'(?:\s+identity=["\']([^"\']+)["\'])?'
            r"\s*(?:/>|>(.*?)</hub_stop>)",
            _re.DOTALL | _re.IGNORECASE,
        )

        def _extract_hub_stop(m):
            attr = m.group(1)  # identity="..." attr
            body = m.group(2)  # body text
            target = (attr or (body.strip() if body else "") or "").strip()
            return {"target": target}

        response_parser.register_plugin_tag(
            "hub_stop", stop_pat, "hub_stop", _extract_hub_stop
        )
        tool_executor.register_plugin_handler("hub_stop", self._handle_hub_stop_tool)

        # --- hub_status ---
        # Matches: <hub_status />, <hub_status/>, <hub_status></hub_status>
        status_pat = _re.compile(
            r"<hub_status\s*/?>|<hub_status>\s*</hub_status>",
            _re.IGNORECASE,
        )

        def _extract_hub_status(m):
            return {}

        response_parser.register_plugin_tag(
            "hub_status", status_pat, "hub_status", _extract_hub_status
        )
        tool_executor.register_plugin_handler(
            "hub_status", self._handle_hub_status_tool
        )

        # --- hub_restart (self-restart with same identity) ---
        # Matches: <hub_restart />, <hub_restart/>, <hub_restart></hub_restart>
        restart_pat = _re.compile(
            r"<hub_restart\s*/?>|<hub_restart>\s*</hub_restart>",
            _re.IGNORECASE,
        )

        def _extract_hub_restart(m):
            return {}

        response_parser.register_plugin_tag(
            "hub_restart", restart_pat, "hub_restart", _extract_hub_restart
        )
        tool_executor.register_plugin_handler(
            "hub_restart", self._handle_hub_restart_tool
        )

        # --- scratchpad (overwrite) ---
        sp_pat = _re.compile(
            r"<scratchpad>(.*?)</scratchpad>", _re.DOTALL | _re.IGNORECASE
        )

        def _extract_scratchpad(m):
            return {"content": m.group(1).strip()}

        response_parser.register_plugin_tag(
            "scratchpad", sp_pat, "scratchpad", _extract_scratchpad
        )
        tool_executor.register_plugin_handler(
            "scratchpad", self._handle_scratchpad_tool
        )

        # --- scratchpad_append ---
        spa_pat = _re.compile(
            r"<scratchpad_append>(.*?)</scratchpad_append>",
            _re.DOTALL | _re.IGNORECASE,
        )

        def _extract_scratchpad_append(m):
            return {"content": m.group(1).strip()}

        response_parser.register_plugin_tag(
            "scratchpad_append",
            spa_pat,
            "scratchpad_append",
            _extract_scratchpad_append,
        )
        tool_executor.register_plugin_handler(
            "scratchpad_append", self._handle_scratchpad_append_tool
        )

        # --- scratchpad_clear ---
        spc_pat = _re.compile(r"<scratchpad_clear\s*/>", _re.IGNORECASE)

        def _extract_scratchpad_clear(m):
            return {}

        response_parser.register_plugin_tag(
            "scratchpad_clear", spc_pat, "scratchpad_clear", _extract_scratchpad_clear
        )
        tool_executor.register_plugin_handler(
            "scratchpad_clear", self._handle_scratchpad_clear_tool
        )

        # --- scratchpad_get ---
        spg_pat = _re.compile(r"<scratchpad_get\s*/>", _re.IGNORECASE)

        def _extract_scratchpad_get(m):
            return {}

        response_parser.register_plugin_tag(
            "scratchpad_get", spg_pat, "scratchpad_get", _extract_scratchpad_get
        )
        tool_executor.register_plugin_handler(
            "scratchpad_get", self._handle_scratchpad_get_tool
        )

        # --- state_update ---
        su_pat = _re.compile(
            r"<state_update>(.*?)</state_update>", _re.DOTALL | _re.IGNORECASE
        )

        def _extract_state_update(m):
            return {"state": m.group(1).strip()}

        response_parser.register_plugin_tag(
            "state_update", su_pat, "state_update", _extract_state_update
        )
        tool_executor.register_plugin_handler(
            "state_update", self._handle_state_update_tool
        )

        # --- task_checkpoint ---
        tcp_pat = _re.compile(
            r'<task_checkpoint\s+id="([^"]+)">(.*?)</task_checkpoint>',
            _re.DOTALL | _re.IGNORECASE,
        )

        def _extract_task_checkpoint(m):
            return {"task_id": m.group(1).strip(), "note": m.group(2).strip()}

        response_parser.register_plugin_tag(
            "task_checkpoint", tcp_pat, "task_checkpoint", _extract_task_checkpoint
        )
        tool_executor.register_plugin_handler(
            "task_checkpoint", self._handle_task_checkpoint_tool
        )

        # --- task_snooze ---
        # Self-closing: <task_snooze id="abc" minutes="30"/>. Lets an agent
        # silence reminders for a while without lying about progress.
        tsnz_pat = tag_pattern(
            "task_snooze",
            required={"id": "some"},
            valid={"minutes": r"[0-9.]+"},
            end="/?>",
        )

        def _extract_task_snooze(m):
            attrs = tag_attrs(m.group(1))
            return {
                "task_id": attrs.get("id", "").strip(),
                "minutes": attrs.get("minutes") or "30",
            }

        response_parser.register_plugin_tag(
            "task_snooze", tsnz_pat, "task_snooze", _extract_task_snooze
        )
        tool_executor.register_plugin_handler(
            "task_snooze", self._handle_task_snooze_tool, bypass_scope=True
        )

        # --- task_complete ---
        # Mixed form: id attribute + body (matches system prompt format)
        tcomp_pat = _re.compile(
            r'<task_complete\s+id="([^"]+)">(.*?)</task_complete>',
            _re.DOTALL | _re.IGNORECASE,
        )

        def _extract_task_complete(m):
            return {"task_id": m.group(1).strip(), "result": m.group(2).strip()}

        response_parser.register_plugin_tag(
            "task_complete", tcomp_pat, "task_complete", _extract_task_complete
        )
        tool_executor.register_plugin_handler(
            "task_complete", self._handle_task_complete_tool
        )

        # --- task_approve ---
        # Mixed form: id attribute + body (matches system prompt format)
        ta_pat = _re.compile(
            r'<task_approve\s+id="([^"]+)">(.*?)</task_approve>',
            _re.DOTALL | _re.IGNORECASE,
        )

        def _extract_task_approve(m):
            return {"task_id": m.group(1).strip(), "notes": m.group(2).strip()}

        response_parser.register_plugin_tag(
            "task_approve", ta_pat, "task_approve", _extract_task_approve
        )
        tool_executor.register_plugin_handler(
            "task_approve", self._handle_task_approve_tool, bypass_scope=True
        )

        # --- task_reject ---
        # Mixed form: id attribute + body (matches system prompt format)
        tr_pat = _re.compile(
            r'<task_reject\s+id="([^"]+)">(.*?)</task_reject>',
            _re.DOTALL | _re.IGNORECASE,
        )

        def _extract_task_reject(m):
            return {"task_id": m.group(1).strip(), "reason": m.group(2).strip()}

        response_parser.register_plugin_tag(
            "task_reject", tr_pat, "task_reject", _extract_task_reject
        )
        tool_executor.register_plugin_handler(
            "task_reject", self._handle_task_reject_tool, bypass_scope=True
        )

        # --- Change feed tags ---

        # lane_claim (optional task attribute)
        def _extract_lane_claim(m):
            return {"task_desc": m.group(1) or "", "path": m.group(2).strip()}

        lc_pat = _re.compile(
            r'<lane_claim(?:\s+task="([^"]*)")?\s*>(.*?)</lane_claim>',
            _re.DOTALL | _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "lane_claim", lc_pat, "lane_claim", _extract_lane_claim
        )
        tool_executor.register_plugin_handler(
            "lane_claim", self._handle_lane_claim_tool, bypass_scope=True
        )

        # lane_release
        def _extract_lane_release(m):
            return {"path": m.group(1).strip()}

        lr_pat = _re.compile(
            r"<lane_release>(.*?)</lane_release>",
            _re.DOTALL | _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "lane_release", lr_pat, "lane_release", _extract_lane_release
        )
        tool_executor.register_plugin_handler(
            "lane_release", self._handle_lane_release_tool, bypass_scope=True
        )

        # file_changed
        def _extract_file_changed(m):
            return {"path": m.group(1).strip()}

        fc_pat = _re.compile(
            r"<file_changed>(.*?)</file_changed>",
            _re.DOTALL | _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "file_changed", fc_pat, "file_changed", _extract_file_changed
        )
        tool_executor.register_plugin_handler(
            "file_changed", self._handle_file_changed_tool
        )

        # file_watch
        def _extract_file_watch(m):
            return {"pattern": m.group(1).strip()}

        fw_pat = _re.compile(
            r"<file_watch>(.*?)</file_watch>",
            _re.DOTALL | _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "file_watch", fw_pat, "file_watch", _extract_file_watch
        )
        tool_executor.register_plugin_handler(
            "file_watch", self._handle_file_watch_tool, bypass_scope=True
        )

        # file_unwatch
        def _extract_file_unwatch(m):
            return {"pattern": m.group(1).strip()}

        fuw_pat = _re.compile(
            r"<file_unwatch>(.*?)</file_unwatch>",
            _re.DOTALL | _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "file_unwatch", fuw_pat, "file_unwatch", _extract_file_unwatch
        )
        tool_executor.register_plugin_handler(
            "file_unwatch", self._handle_file_unwatch_tool, bypass_scope=True
        )

        # feed_recent (self-closing with limit attribute)
        def _extract_feed_recent(m):
            return {"limit": int(m.group(1))}

        fr_pat = _re.compile(
            r'<feed_recent\s+limit="(\d+)"\s*/>',
            _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "feed_recent", fr_pat, "feed_recent", _extract_feed_recent
        )
        tool_executor.register_plugin_handler(
            "feed_recent", self._handle_feed_recent_tool
        )

        # feed_file (self-closing with path attribute)
        def _extract_feed_file(m):
            return {"path": m.group(1)}

        ff_pat = _re.compile(
            r'<feed_file\s+path="([^"]+)"\s*/>',
            _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "feed_file", ff_pat, "feed_file", _extract_feed_file
        )
        tool_executor.register_plugin_handler("feed_file", self._handle_feed_file_tool)

        # claims (self-closing, optional identity attribute)
        def _extract_claims(m):
            return {"target_identity": m.group(1) or ""}

        cl_pat = _re.compile(
            r'<claims(?:\s+identity="([^"]*)")?\s*/>',
            _re.IGNORECASE,
        )
        response_parser.register_plugin_tag("claims", cl_pat, "claims", _extract_claims)
        tool_executor.register_plugin_handler("claims", self._handle_claims_tool)

        # --- hub_agents (self-closing) ---
        def _extract_hub_agents(m):
            return {}

        agents_pat = _re.compile(
            r"<hub_agents\s*/?>|<hub_agents>\s*</hub_agents>",
            _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "hub_agents", agents_pat, "hub_agents", _extract_hub_agents
        )
        tool_executor.register_plugin_handler(
            "hub_agents", self._handle_hub_agents_tool
        )

        # --- Agent operations tags ---

        # hub_spawn
        # Supports three spawn modes:
        #   <hub_spawn name="lapis">task</hub_spawn>
        #     → by identity: uses pool's agent_type for lapis
        #   <hub_spawn name="coder">task</hub_spawn>
        #     → by agent_type: picks next available gem with agent_type=coder
        #   <hub_spawn name="lapis" type="research">task</hub_spawn>
        #     → explicit identity + type override
        #   <hub_spawn name="coder" identity="jasper" llm="codex-cli">task</hub_spawn>
        #     → explicit identity under an ACP harness
        def _extract_hub_spawn(m):
            attrs = tag_attrs(m.group(1))
            body = (m.group(2) or "").strip()
            return {
                "name": attrs.get("name", "").strip(),
                "identity": attrs.get("identity", "").strip(),
                "agent_type_override": attrs.get("type", "").strip(),
                "llm": attrs.get("llm", "").strip(),
                "task": body or attrs.get("task", "").strip(),
            }

        # Accept the body form (``<hub_spawn name="coder">task</hub_spawn>``)
        # and the self-closing attribute form (``<hub_spawn name="coder"
        # task="..."/>``) that OpenRouter models write. A pattern that only
        # matched the body form left the self-closing tag on screen as raw
        # text and never ran the spawn (#2931).
        spawn_pat = tag_pattern("hub_spawn", required={"name": "some"}, end="body/>")
        response_parser.register_plugin_tag(
            "hub_spawn", spawn_pat, "hub_spawn", _extract_hub_spawn
        )
        tool_executor.register_plugin_handler("hub_spawn", self._handle_hub_spawn_tool)

        # hub_queue: body-only remains valid; refs are explicit attributes.
        def _extract_hub_queue(m):
            attrs = tag_attrs(m.group(1))
            refs = attrs.get("upstream_refs", "")
            return {
                "task": m.group(2).strip(),
                "upstream_refs": [
                    ref.strip() for ref in refs.split(",") if ref.strip()
                ],
            }

        queue_pat = tag_pattern(
            "hub_queue",
            valid={"upstream_refs": r"#\d+(?:\s*,\s*#\d+)*"},
        )
        response_parser.register_plugin_tag(
            "hub_queue", queue_pat, "hub_queue", _extract_hub_queue
        )
        tool_executor.register_plugin_handler("hub_queue", self._handle_hub_queue_tool)

        # hub_claim (self-closing, optional id attribute)
        def _extract_hub_claim(m):
            return {"slot_id": m.group(1) or ""}

        claim_pat = _re.compile(
            r'<hub_claim(?:\s+id="([^"]*)")?\s*/>',
            _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "hub_claim", claim_pat, "hub_claim", _extract_hub_claim
        )
        tool_executor.register_plugin_handler("hub_claim", self._handle_hub_claim_tool)

        # hub_work (self-closing)
        def _extract_hub_work(m):
            return {}

        work_pat = _re.compile(
            r"<hub_work\s*/>",
            _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "hub_work", work_pat, "hub_work", _extract_hub_work
        )
        tool_executor.register_plugin_handler("hub_work", self._handle_hub_work_tool)

        # hub_vault (self-closing, optional name attribute)
        def _extract_hub_vault(m):
            return {"vault_name": m.group(1) or ""}

        vault_pat = _re.compile(
            r'<hub_vault(?:\s+name="([^"]*)")?\s*/>',
            _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "hub_vault", vault_pat, "hub_vault", _extract_hub_vault
        )
        tool_executor.register_plugin_handler("hub_vault", self._handle_hub_vault_tool)

        # hub_vaults (self-closing)
        def _extract_hub_vaults(m):
            return {}

        vaults_pat = _re.compile(
            r"<hub_vaults\s*/>",
            _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "hub_vaults", vaults_pat, "hub_vaults", _extract_hub_vaults
        )
        tool_executor.register_plugin_handler(
            "hub_vaults", self._handle_hub_vaults_tool
        )

        # hub_cron_add
        # Matches: <hub_cron_add interval="5m">msg</hub_cron_add>
        #          <hub_cron_add to="infra@home-server" interval="1h">msg</hub_cron_add>
        # `to` (`target` is the older spelling) names who gets the reminder;
        # without it the reminder comes back to the sender. The handler reports
        # a missing interval, so the tag is not left on screen for it.
        def _extract_hub_cron_add(m):
            attrs = tag_attrs(m.group(1))
            return {
                "interval": attrs.get("interval", "").strip(),
                "target": (attrs.get("to") or attrs.get("target") or "").strip(),
                "message": m.group(2).strip(),
            }

        cron_add_pat = tag_pattern("hub_cron_add")
        response_parser.register_plugin_tag(
            "hub_cron_add", cron_add_pat, "hub_cron_add", _extract_hub_cron_add
        )
        tool_executor.register_plugin_handler(
            "hub_cron_add", self._handle_hub_cron_add_tool
        )

        # hub_cron_list (self-closing)
        def _extract_hub_cron_list(m):
            return {}

        cron_list_pat = _re.compile(
            r"<hub_cron_list\s*/>",
            _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "hub_cron_list", cron_list_pat, "hub_cron_list", _extract_hub_cron_list
        )
        tool_executor.register_plugin_handler(
            "hub_cron_list", self._handle_hub_cron_list_tool
        )

        # hub_cron_delete
        def _extract_hub_cron_delete(m):
            return {"job_id": m.group(1).strip()}

        cron_del_pat = _re.compile(
            r"<hub_cron_delete>(.*?)</hub_cron_delete>",
            _re.DOTALL | _re.IGNORECASE,
        )
        response_parser.register_plugin_tag(
            "hub_cron_delete", cron_del_pat, "hub_cron_delete", _extract_hub_cron_delete
        )
        tool_executor.register_plugin_handler(
            "hub_cron_delete", self._handle_hub_cron_delete_tool
        )

        # hub_capture (self-closing, optional lines/format/raw attributes)
        def _extract_hub_capture(m):
            attrs = tag_attrs(m.group(1))
            return {
                "cap_name": attrs.get("name", "").strip(),
                "cap_lines": attrs.get("lines") or "50",
                "cap_format": (attrs.get("format") or "").strip().lower(),
                **({"raw": attrs["raw"].lower() == "true"} if "raw" in attrs else {}),
            }

        cap_pat = tag_pattern(
            "hub_capture",
            required={"name": "some"},
            valid={
                "lines": r"\d+",
                "format": r"(?:terminal|plain|json)",
                "raw": r"(?:true|false)",
            },
            end="/>",
        )
        response_parser.register_plugin_tag(
            "hub_capture", cap_pat, "hub_capture", _extract_hub_capture
        )
        tool_executor.register_plugin_handler(
            "hub_capture", self._handle_hub_capture_tool
        )

        # --- vault_write ---
        # Matches: <vault_write>insight</vault_write>
        #          <vault_write keywords="a,b,c">insight</vault_write>
        vw_pat = _re.compile(
            r'<vault_write(?:\s+keywords="([^"]*)")?\s*>' r"(.*?)</vault_write>",
            _re.DOTALL | _re.IGNORECASE,
        )

        def _extract_vault_write(m):
            keywords_str = m.group(1) or ""
            manual_kw = (
                [k.strip() for k in keywords_str.split(",") if k.strip()]
                if keywords_str
                else []
            )
            return {
                "content": m.group(2).strip(),
                "manual_keywords": manual_kw,
            }

        response_parser.register_plugin_tag(
            "vault_write", vw_pat, "vault_write", _extract_vault_write
        )
        tool_executor.register_plugin_handler(
            "vault_write", self._handle_vault_write_tool
        )

        # --- global_vault_write ---
        # Writes to the cross-project global crystal store.
        # Use sparingly: personality, general skills, identity-level insights.
        # Matches: <global_vault_write>insight</global_vault_write>
        #          <global_vault_write keywords="a,b">insight</global_vault_write>
        gvw_pat = _re.compile(
            r'<global_vault_write(?:\s+keywords="([^"]*)")?\s*>'
            r"(.*?)</global_vault_write>",
            _re.DOTALL | _re.IGNORECASE,
        )

        def _extract_global_vault_write(m):
            keywords_str = m.group(1) or ""
            manual_kw = (
                [k.strip() for k in keywords_str.split(",") if k.strip()]
                if keywords_str
                else []
            )
            return {
                "content": m.group(2).strip(),
                "manual_keywords": manual_kw,
            }

        response_parser.register_plugin_tag(
            "global_vault_write",
            gvw_pat,
            "global_vault_write",
            _extract_global_vault_write,
        )
        tool_executor.register_plugin_handler(
            "global_vault_write", self._handle_global_vault_write_tool
        )

        # --- crystal_search ---
        cs_pat = tag_pattern(
            "crystal_search",
            required={"query": "any"},
            valid={"limit": r"\d+"},
            end="/>",
        )

        def _extract_crystal_search(m):
            attrs = tag_attrs(m.group(1))
            return {
                "query": attrs.get("query", ""),
                "limit": int(attrs["limit"]) if attrs.get("limit") else 5,
            }

        response_parser.register_plugin_tag(
            "crystal_search", cs_pat, "crystal_search", _extract_crystal_search
        )
        tool_executor.register_plugin_handler(
            "crystal_search", self._handle_crystal_search_tool
        )

        # --- crystal_read ---
        cr_pat = _re.compile(r'<crystal_read\s+(?:entry_)?id="([^"]+)"\s*/>')

        def _extract_crystal_read(m):
            return {"entry_id": m.group(1)}

        response_parser.register_plugin_tag(
            "crystal_read", cr_pat, "crystal_read", _extract_crystal_read
        )
        tool_executor.register_plugin_handler(
            "crystal_read", self._handle_crystal_read_tool
        )

        # --- crystal_list ---
        cl_pat = tag_pattern(
            "crystal_list", valid={"limit": r"\d+", "offset": r"\d+"}, end="/>"
        )

        def _extract_crystal_list(m):
            attrs = tag_attrs(m.group(1))
            return {
                "limit": int(attrs["limit"]) if attrs.get("limit") else 20,
                "offset": int(attrs["offset"]) if attrs.get("offset") else 0,
            }

        response_parser.register_plugin_tag(
            "crystal_list", cl_pat, "crystal_list", _extract_crystal_list
        )
        tool_executor.register_plugin_handler(
            "crystal_list", self._handle_crystal_list_tool
        )

        # --- crystal_edit ---
        # No attribute is required here: a missing id reaches the handler, which
        # says so, instead of leaving the tag on screen.
        ce_pat = tag_pattern("crystal_edit")

        def _extract_crystal_edit(m):
            attrs = tag_attrs(m.group(1))
            keywords_raw = attrs.get("keywords")
            if keywords_raw is None:
                keywords = None
            elif keywords_raw == "":
                keywords = []
            else:
                keywords = [k.strip() for k in keywords_raw.split(",") if k.strip()]
            return {
                "entry_id": attrs.get("id") or attrs.get("entry_id") or "",
                "content": m.group(2).strip(),
                "summary": attrs.get("summary"),
                "keywords": keywords,
            }

        response_parser.register_plugin_tag(
            "crystal_edit", ce_pat, "crystal_edit", _extract_crystal_edit
        )
        tool_executor.register_plugin_handler(
            "crystal_edit", self._handle_crystal_edit_tool
        )

        # --- crystal_delete ---
        # As crystal_edit: no attribute is required, the handler reports a missing id.
        cd_pat = tag_pattern("crystal_delete", end="/>")

        def _extract_crystal_delete(m):
            attrs = tag_attrs(m.group(1))
            return {
                "entry_id": attrs.get("id") or attrs.get("entry_id") or "",
                "reason": attrs.get("reason", ""),
            }

        response_parser.register_plugin_tag(
            "crystal_delete", cd_pat, "crystal_delete", _extract_crystal_delete
        )
        tool_executor.register_plugin_handler(
            "crystal_delete", self._handle_crystal_delete_tool
        )

        # --- Context service: curate ---
        curate_pat = tag_pattern(
            "curate", required={"id": "some", "decision": "keep|summary"}
        )

        def _extract_curate(m):
            attrs = tag_attrs(m.group(1))
            return {
                "ctx_id": attrs.get("id", "").strip(),
                "decision": attrs.get("decision", ""),
                "body": m.group(2).strip(),
            }

        response_parser.register_plugin_tag(
            "curate", curate_pat, "curate", _extract_curate
        )
        tool_executor.register_plugin_handler("curate", self._handle_curate_tool)

        # --- Context service: context query ---
        # <context/> and <context filter="pending"/> are what the agent prompt
        # and the curator teach; <context_query>...</context_query> is the
        # tool-definition body form. The handler reads "filter".
        context_pat = _re.compile(
            r'<context(?:_query)?(?:\s+filter="([^"]*)")?\s*/>'
            r"|<context_query>(.*?)</context_query>",
            _re.DOTALL | _re.IGNORECASE,
        )

        def _extract_context(m):
            return {"filter": (m.group(1) or m.group(2) or "").strip()}

        response_parser.register_plugin_tag(
            "context_query", context_pat, "context_query", _extract_context
        )
        tool_executor.register_plugin_handler(
            "context_query", self._handle_context_query_tool
        )

        # --- Context service: evict ---
        evict_pat = _re.compile(
            r'<evict(?:\s+id="([^"]+)"\s*>|>)(.*?)</evict>',
            _re.DOTALL | _re.IGNORECASE,
        )

        def _extract_evict(m):
            # Form 1: <evict id="ctx_id">reason</evict>
            # Form 2: <evict>identifier</evict> (body-only, no attribute)
            attr_id = m.group(1)  # None for body-only form
            body = m.group(2).strip() if m.group(2) else ""
            if attr_id:
                return {"ctx_id": attr_id.strip(), "reason": body}
            return {"ctx_id": body, "reason": ""}

        response_parser.register_plugin_tag("evict", evict_pat, "evict", _extract_evict)
        tool_executor.register_plugin_handler("evict", self._handle_evict_tool)

        # --- hub_ask_ctx ---
        # <hub_ask_ctx peer="lapis" />
        # <hub_ask_ctx peer="lapis" filter="file:kollabor/" />
        ask_ctx_pat = tag_pattern("hub_ask_ctx", required={"peer": "some"}, end="/>")

        def _extract_hub_ask_ctx(m):
            attrs = tag_attrs(m.group(1))
            return {
                "peer": attrs.get("peer", ""),
                "filter": attrs.get("filter", "").strip(),
            }

        response_parser.register_plugin_tag(
            "hub_ask_ctx", ask_ctx_pat, "hub_ask_ctx", _extract_hub_ask_ctx
        )
        tool_executor.register_plugin_handler(
            "hub_ask_ctx", self._handle_hub_ask_ctx_tool
        )

        # NOTE: web-fetch, web-search, workspace-set, mcp-reload,
        # tool-search, and tool-load are NO LONGER registered here.
        # They are ToolRegistry tools and auto-enroll via
        # llm_coordinator._register_registry_tool_tags() which iterates
        # the registry and registers every tool's XML tag dynamically.
        # This is the single source of truth — drop a tool in the
        # registry and it's immediately available in the parser.

        logger.info(
            "Registered 43 hub pipeline tags "
            "(hub_msg, hub_broadcast, hub_stop, hub_status, "
            "scratchpad*, state_update, task_*, change feed, "
            "agent ops, vault_write, global_vault_write, crystal_*, "
            "curate, context_query, evict, hub_ask_ctx)"
        )

    async def _handle_curate_tool(self, tool_data: dict[str, Any]):
        """Handle <curate> tag — record agent's decision on a ledger entry."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        # XML tags extract ctx_id/body; native calls carry the schema's
        # id/summary arguments under "input".
        native = tool_data.get("input") or {}
        ctx_id = tool_data.get("ctx_id") or native.get("id", "")
        decision = tool_data.get("decision", "")
        body = tool_data.get("body") or tool_data.get("summary") or ""

        context_svc = self._get_context_service()
        if context_svc is None:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="curate",
                success=False,
                error="context service not available",
            )

        if context_svc.set_decision(ctx_id, decision, body):
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="curate",
                success=True,
                output=(
                    f"[curate] {ctx_id} -> {decision} " f"({len(body)} bytes recorded)"
                ),
            )
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="curate",
            success=False,
            error=f"{ctx_id} not found or invalid decision",
        )

    async def _handle_context_query_tool(self, tool_data: dict[str, Any]):
        """Handle <context/> tag — request ledger snapshot."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        filter_spec = tool_data.get("filter", "") or None

        context_svc = self._get_context_service()
        if context_svc is None:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="context_query",
                success=False,
                error="context service not available",
            )

        context_svc.request_context_snapshot(filter_spec=filter_spec)

        msg = "[context] snapshot requested"
        if filter_spec:
            msg += f" (filter: {filter_spec})"
        msg += " — will appear in next request"

        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="context_query",
            success=True,
            output=msg,
        )

    async def _handle_evict_tool(self, tool_data: dict[str, Any]):
        """Handle <evict> tag — evict a ledger entry from history."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        # Native calls name the entry with the schema's "identifier" argument.
        ctx_id = tool_data.get("ctx_id") or tool_data.get("identifier", "")
        reason = tool_data.get("reason", "")

        context_svc = self._get_context_service()
        if context_svc is None:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="evict",
                success=False,
                error="context service not available",
            )

        if context_svc.evict(ctx_id, reason):
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="evict",
                success=True,
                output=(
                    f"[evict] {ctx_id} evicted from history "
                    f"(cache broken from this message forward)"
                ),
            )
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="evict",
            success=False,
            error=f"{ctx_id} not found",
        )

    @_outside_room
    async def _handle_hub_ask_ctx_tool(self, tool_data: dict[str, Any]):
        """Handle <hub_ask_ctx/> tag — query a peer's context summary."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        peer = tool_data.get("peer", "").strip()
        filter_str = tool_data.get("filter", "").strip() or None

        if not peer:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_ask_ctx",
                success=False,
                error="missing peer attribute",
            )

        context_svc = self._get_context_service()
        bridge = (
            context_svc.get_hub_bridge()
            if context_svc and hasattr(context_svc, "get_hub_bridge")
            else None
        )
        if bridge is None:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_ask_ctx",
                success=False,
                error="hub bridge not enabled (plugins.context_service.hub_broadcast_enabled)",
            )

        summary = bridge.handle_hub_ask_ctx(peer, filter_str)
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_ask_ctx",
            success=True,
            output=summary,
        )

    async def _broadcast_context_ledger_update(self, payload: Dict[str, Any]) -> None:
        """Control-plane broadcaster for context ledger updates.

        Uses action="context_ledger_update" so peers dispatch it
        without rendering as user-visible chat or vault stream entries.
        """
        if not self._presence or not self._identity:
            return
        msg = HubMessage(
            action="context_ledger_update",
            from_agent=self._identity.agent_id,
            from_identity=self._identity.identity,
            to="*",
            content="",
            scope=MessageScope.BROADCAST.value,
            metadata=payload,
        )
        try:
            agents = await self._presence.discover_agents_async()
        except Exception as e:
            logger.debug("discover_agents failed for ctx broadcast: %s", e)
            return
        my_id = self._identity.agent_id
        for agent in agents:
            if agent.agent_id == my_id:
                continue
            try:
                await self._deliver_to_agent(agent, msg)
            except Exception as e:
                logger.debug(
                    "ctx broadcast deliver to %s failed: %s",
                    agent.identity,
                    e,
                )

    def _wire_context_hub_bridge(self) -> None:
        """Instantiate HubBridge and attach it to the context service.

        No-op when plugins.context_service.hub_broadcast_enabled is
        false or the context service isn't available.
        """
        if self.config is None:
            return
        enabled = bool(
            self.config.get("plugins.context_service.hub_broadcast_enabled", True)
        )
        if not enabled:
            return

        context_svc = self._get_context_service()
        if context_svc is None or not hasattr(context_svc, "set_hub_bridge"):
            return

        try:
            from kollabor_ai.context_service.hub_bridge import HubBridge
        except ImportError as e:
            logger.debug("HubBridge import failed: %s", e)
            return

        from .presence_states import PresenceState

        def _is_waiting() -> bool:
            return bool(
                self._identity
                and getattr(self._identity, "state", "") == PresenceState.WAITING.value
            )

        bridge = HubBridge(
            identity=(self._identity.identity if self._identity else "unknown"),
            context_service=context_svc,
            broadcaster=self._broadcast_context_ledger_update,
            is_waiting=_is_waiting,
        )
        context_svc.set_hub_bridge(bridge)
        logger.info("Context hub bridge wired")

    async def _enter_waiting_state(self, reason: Optional[str] = None) -> None:
        """Put this agent into waiting state.

        Sets state, waiting_since, cooldown_until, and waiting_reason on
        the presence record and writes it to disk so peers see the
        updated state.

        Args:
            reason: Optional explanation string from the agent.
        """
        if not self._identity:
            return

        from .presence_states import PresenceState

        # Coordinator should never enter cooldown — must always be reachable
        is_coordinator = self._identity.identity == "koordinator"
        if is_coordinator:
            logger.info(
                f"Agent {self._identity.identity} is coordinator — "
                "skipping wait cooldown, staying reachable"
            )

        now = time.time()
        if is_coordinator:
            cooldown_secs = 0
        elif self.config:
            cooldown_secs = int(
                self.config.get("plugins.hub.wait_cooldown_seconds", 60)
            )
        else:
            cooldown_secs = 60

        self._identity.state = PresenceState.WAITING.value
        self._identity.waiting_since = now
        self._identity.cooldown_until = now + cooldown_secs
        self._identity.waiting_reason = reason

        # Persist to presence file
        if self._presence:
            self._presence.publish()

        # Reset loop counter so the agent doesn't immediately trigger
        # a loop nudge on wake-up
        if self._nudge_engine and self._identity:
            self._nudge_engine.reset_loop_counter(self._identity.identity)

        # Metrics
        self._loop_metrics["waiting_state_entries"] += 1

        logger.info(
            f"Agent {self._identity.identity} entered waiting state"
            + (f" (reason: {reason})" if reason else "")
            + (
                f", cooldown until {now + cooldown_secs:.0f}"
                if cooldown_secs > 0
                else " (no cooldown — coordinator)"
            )
        )

        # Hub notification: alert when agent enters waiting
        if self._notifier and self._notifier._backend:
            try:
                msg = (
                    f"Agent '{self._identity.identity}' entered waiting state"
                    + (f" (reason: {reason})" if reason else "")
                    + f". Cooldown: {cooldown_secs}s."
                )
                await self._notifier._backend.send(
                    msg,
                    {
                        "identity": self._identity.identity,
                        "event": "waiting_state_entered",
                        "reason": reason or "",
                        "cooldown_seconds": cooldown_secs,
                        "timestamp": now,
                    },
                )
            except Exception as e:
                logger.debug(f"waiting-state notification failed: {e}")

    async def _exit_waiting_state(self) -> None:
        """Transition agent from waiting back to active."""
        if not self._identity:
            return

        from .presence_states import PresenceState

        waiting_since = self._identity.waiting_since
        self._identity.state = PresenceState.ACTIVE.value
        self._identity.waiting_since = None
        self._identity.cooldown_until = None
        self._identity.waiting_reason = None

        if self._presence:
            self._presence.publish()

        # Reset loop counter on wake
        if self._nudge_engine and self._identity:
            self._nudge_engine.reset_loop_counter(self._identity.identity)

        # Metrics: record waiting duration
        self._loop_metrics["waiting_state_exits"] += 1
        if waiting_since:
            duration = time.time() - waiting_since
            self._waiting_durations.append(duration)
            # Keep only last 100 durations
            if len(self._waiting_durations) > 100:
                self._waiting_durations = self._waiting_durations[-100:]

        logger.info(f"Agent {self._identity.identity} woke from waiting state")

        # Render a [wake: ...] catch-up header from the env queue
        # so agents see what they missed while parked.
        try:
            await self._emit_wake_env_header(waiting_since)
        except Exception as e:
            logger.debug("wake env header failed: %s", e)

    async def _emit_wake_env_header(self, waiting_since: Optional[float]) -> None:
        """Drain the env queue and inject a [wake: Ns idle, K events] header."""
        if self.event_bus is None:
            return
        queue = self.event_bus.get_service("env_queue")
        if queue is None:
            return

        if waiting_since:
            duration = int(time.time() - waiting_since)
        else:
            duration = 0
        m, s = divmod(duration, 60)

        events = queue.drain()
        if not events:
            header = f"[wake: {m}m{s}s idle, no events]"
        else:
            plural = "s" if len(events) != 1 else ""
            lines = [f"[wake: {m}m{s}s idle, {len(events)} event{plural}]"]
            for e in events:
                suffix = f" x{e.count}" if e.count > 1 else ""
                lines.append(f"  {e.symbol} {e.message}{suffix}")
            header = "\n".join(lines)

        llm = self.event_bus.get_service("llm_service")
        if llm and hasattr(llm, "inject_system_message"):
            try:
                await llm.inject_system_message(header, subtype="wake_header")
            except Exception as e:
                logger.debug("inject_system_message for wake failed: %s", e)

    def _get_context_service(self):
        """Get the context service from the event bus."""
        if self.event_bus is None:
            return None
        return self.event_bus.get_service("context_service")

    @_outside_room
    async def _handle_vault_write_tool(self, tool_data: dict[str, Any]):
        """Execute a vault_write tool -- save insight to crystal store."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        content = tool_data.get("content", "").strip()
        manual_keywords = tool_data.get("manual_keywords", [])

        if not content:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="vault_write",
                success=True,
                output="empty content, nothing saved",
            )

        body_error = _crystal_body_limit_error("vault_write", content)
        if body_error:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="vault_write",
                success=False,
                error=body_error,
            )

        if not self._crystal_store:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="vault_write",
                success=True,
                output="vault not initialized",
            )

        try:
            entry = self._crystal_store.add_entry(
                content, manual_keywords=manual_keywords
            )
            # Also log to stream
            if self._vault and self._identity:
                self._vault.append_stream(
                    "vault_write",
                    f"saved crystal entry {entry.id}: {entry.summary[:80]}",
                    from_agent=self._identity.identity,
                )
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="vault_write",
                success=True,
                output=f"saved as {entry.id}: {entry.summary[:80]}",
            )
        except Exception as e:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="vault_write",
                success=False,
                error=f"vault_write error: {e}",
            )

    @_outside_room
    async def _handle_global_vault_write_tool(self, tool_data: dict[str, Any]):
        """Execute a global_vault_write tool -- save shared insight."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        content = tool_data.get("content", "").strip()
        manual_keywords = tool_data.get("manual_keywords", [])

        if not content:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="global_vault_write",
                success=True,
                output="empty content, nothing saved",
            )

        body_error = _crystal_body_limit_error("global_vault_write", content)
        if body_error:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="global_vault_write",
                success=False,
                error=body_error,
            )

        if not self._global_crystal_store:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="global_vault_write",
                success=True,
                output="vault not initialized",
            )

        try:
            entry = self._global_crystal_store.add_entry(
                content, manual_keywords=manual_keywords
            )
            if self._vault and self._identity:
                self._vault.append_stream(
                    "global_vault_write",
                    f"saved shared crystal {entry.id}: {entry.summary[:80]}",
                    from_agent=self._identity.identity,
                )
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="global_vault_write",
                success=True,
                output=f"saved to shared vault as {entry.id}: {entry.summary[:80]}",
            )
        except Exception as e:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="global_vault_write",
                success=False,
                error=f"global_vault_write error: {e}",
            )

    @_outside_room
    async def _handle_crystal_search_tool(self, tool_data: dict[str, Any]):
        """Execute a crystal_search tool -- keyword search crystal entries."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._crystal_store:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_search",
                success=True,
                output="vault not initialized",
            )

        try:
            query = tool_data.get("query", "").strip()
            if not query:
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="crystal_search",
                    success=True,
                    output="empty query",
                )

            limit = min(tool_data.get("limit", 5), 10)
            results = self._crystal_store.find_by_keywords(query.split(), top_k=limit)

            if not results:
                output = f"no matches for '{query}'"
            else:
                lines = [f"search results for '{query}' ({len(results)} matches):"]
                for entry in results:
                    lines.append(f"  {entry.summary_line()}")
                lines.append("use crystal_read to see full entry body.")
                output = "\n".join(lines)

            # Context limit: 2000 chars
            if len(output) > 2000:
                lines = output.split("\n")
                total_matches = len(results)
                truncated = []
                char_count = 0
                for line in lines:
                    if char_count + len(line) + 1 > 1950:
                        break
                    truncated.append(line)
                    char_count += len(line) + 1
                shown = len(truncated) - 2  # subtract header + footer
                remaining = total_matches - max(shown, 0)
                if remaining > 0:
                    truncated.append(f"{remaining} more matches, narrow your query.")
                else:
                    truncated.append("use crystal_read to see full entry body.")
                output = "\n".join(truncated)

            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_search",
                success=True,
                output=output,
            )
        except Exception as e:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_search",
                success=False,
                output=f"crystal_search error: {e}",
            )

    @_outside_room
    async def _handle_crystal_read_tool(self, tool_data: dict[str, Any]):
        """Execute a crystal_read tool -- read full entry by ID."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._crystal_store:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_read",
                success=True,
                output="vault not initialized",
            )

        try:
            entry_id = normalize_crystal_id(
                _safe_semantic_id(tool_data, ["entry_id", "target_id", "crystal_id"])
            )
            entry = self._crystal_store.get_by_id(entry_id)
            tier = "project"
            # Fall back to global store so agents can read cross-project entries
            if not entry and self._global_crystal_store:
                entry = self._global_crystal_store.get_by_id(entry_id)
                tier = "global"

            if not entry:
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="crystal_read",
                    success=True,
                    output=f"no crystal entry '{entry_id}' (searched project + global)",
                )

            lines = [
                f"[{entry.id}] {entry.summary}  [{tier}]",
                f"date: {entry.date}",
                f"keywords: {', '.join(entry.keywords)}",
                "---",
                entry.body,
            ]
            output = "\n".join(lines)

            # Keep the tool response within the context budget while ensuring
            # unbounded metadata cannot consume the space reserved for the body.
            output_limit = 3000
            header_limit = 600
            if len(output) > output_limit:
                body = entry.body
                keywords = ", ".join(entry.keywords)

                def _bounded_metadata(value: str, limit: int) -> Tuple[str, bool]:
                    if len(value) <= limit:
                        return value, False
                    return value[: max(0, limit - 1)] + "…", True

                summary_line, summary_truncated = _bounded_metadata(
                    f"[{entry.id}] {entry.summary}  [{tier}]", 240
                )
                date_line, date_truncated = _bounded_metadata(
                    f"date: {entry.date}", 80
                )
                fixed_header = f"{summary_line}\n{date_line}\nkeywords: "
                separator = "\n---\n"
                metadata_note = "\n[metadata truncated]"
                keyword_limit = max(
                    0,
                    header_limit
                    - len(fixed_header)
                    - len(separator)
                    - len(metadata_note),
                )
                keyword_text, keywords_truncated = _bounded_metadata(
                    keywords, keyword_limit
                )
                header = fixed_header + keyword_text
                if summary_truncated or date_truncated or keywords_truncated:
                    header += metadata_note
                header += separator

                available = output_limit - len(header)
                if len(body) > available:
                    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
                    body_note = (
                        f"[body truncated, {len(body)} chars total; sha256={digest}]"
                    )
                    available = max(0, output_limit - len(header) - len(body_note) - 1)
                    output = header + body[:available] + "\n" + body_note
                else:
                    output = header + body

            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_read",
                success=True,
                output=output,
            )
        except Exception as e:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_read",
                success=False,
                output=f"crystal_read error: {e}",
            )

    @_outside_room
    async def _handle_crystal_list_tool(self, tool_data: dict[str, Any]):
        """Execute a crystal_list tool -- list all crystal entries."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._crystal_store:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_list",
                success=True,
                output="vault not initialized",
            )

        try:
            limit = min(tool_data.get("limit", 20), 50)
            offset = tool_data.get("offset", 0)

            # Combine project + global entries with tier label.
            # Project entries first (most relevant to current work).
            project_entries = self._crystal_store.get_all()
            global_entries = (
                self._global_crystal_store.get_all()
                if self._global_crystal_store
                else []
            )
            tagged = [(e, "project") for e in project_entries] + [
                (e, "global") for e in global_entries
            ]

            if not tagged:
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="crystal_list",
                    success=True,
                    output="no crystal entries",
                )

            total = len(tagged)
            page = tagged[offset : offset + limit]
            start = offset + 1
            end = offset + len(page)

            lines = [
                f"crystal entries ({len(project_entries)} project, "
                f"{len(global_entries)} global, showing {start}-{end}):"
            ]
            for entry, tier in page:
                lines.append(f"  [{tier}] {entry.summary_line()}")

            next_offset = offset + limit
            if next_offset < total:
                lines.append(
                    f'use crystal_list with offset="{next_offset}" for next page.'
                )

            output = "\n".join(lines)

            # Context limit: 3000 chars
            if len(output) > 3000:
                lines = output.split("\n")
                truncated = [lines[0]]
                char_count = len(lines[0]) + 1
                for line in lines[1:]:
                    if char_count + len(line) + 1 > 2950:
                        break
                    truncated.append(line)
                    char_count += len(line) + 1
                output = "\n".join(truncated)

            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_list",
                success=True,
                output=output,
            )
        except Exception as e:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_list",
                success=False,
                output=f"crystal_list error: {e}",
            )

    @_outside_room
    async def _handle_crystal_edit_tool(self, tool_data: dict[str, Any]):
        """Execute a crystal_edit tool -- update an existing entry."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._crystal_store:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_edit",
                success=True,
                output="vault not initialized",
            )

        try:
            entry_id = normalize_crystal_id(
                _safe_semantic_id(tool_data, ["entry_id", "target_id", "crystal_id"])
            )
            body = tool_data.get("content", tool_data.get("body", "")).strip()
            if not body:
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="crystal_edit",
                    success=True,
                    output="empty body",
                )

            body_error = _crystal_body_limit_error("crystal_edit", body)
            if body_error:
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="crystal_edit",
                    success=False,
                    error=body_error,
                )

            summary = tool_data.get("summary")
            keywords = tool_data.get("keywords")
            entry = self._crystal_store.update_entry(
                entry_id, body, summary=summary, keywords=keywords
            )

            if not entry:
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="crystal_edit",
                    success=True,
                    output=f"no crystal entry '{entry_id}'",
                )

            output = (
                f"updated {entry.id}: {entry.summary}\n"
                f"keywords: {', '.join(entry.keywords)} ({len(entry.keywords)})\n"
                f"body: {len(entry.body)} chars"
            )

            # Context limit: 500 chars
            if len(output) > 500:
                output = output[:497] + "..."

            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_edit",
                success=True,
                output=output,
            )
        except Exception as e:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_edit",
                success=False,
                error=f"crystal_edit error: {e}",
            )

    @_outside_room
    async def _handle_crystal_delete_tool(self, tool_data: dict[str, Any]):
        """Execute a crystal_delete tool -- remove a crystal entry."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._crystal_store:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_delete",
                success=True,
                output="vault not initialized",
            )

        try:
            entry_id = normalize_crystal_id(
                _safe_semantic_id(tool_data, ["entry_id", "target_id", "crystal_id"])
            )
            removed = self._crystal_store.delete_entry(entry_id)

            if not removed:
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="crystal_delete",
                    success=True,
                    output=f"no crystal entry '{entry_id}'",
                )

            # Log deletion to vault stream for audit trail
            if self._vault and self._identity:
                self._vault.append_stream(
                    "crystal_delete",
                    f"deleted {removed.id}: {removed.summary[:80]}",
                    from_agent=self._identity.identity,
                )

            output = f"deleted {removed.id}: {removed.summary}"

            # Context limit: 500 chars
            if len(output) > 500:
                output = output[:497] + "..."

            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_delete",
                success=True,
                output=output,
            )
        except Exception as e:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="crystal_delete",
                success=False,
                output=f"crystal_delete error: {e}",
            )

    def _open_network_turn(self, message: HubMessage, mode: str) -> None:
        """Bind a delivered remote request to the turn that will handle it.

        Every hub_msg from that turn to the requester goes on this request's
        thread (the model never sees thread ids), and the request stays open
        until the turn ends: `settle_network_turn` then sends the requester the
        end-of-turn frame. ``mode`` is the wake decision: a request that starts
        no turn (an acknowledgement, a duplicate) ends at once, and one that
        found the model busy waits for that chain to finish first. The relay
        delivers one request at a time (`network_turn_open`), so a second
        request never finds one open.
        """
        self._net_turn = _NetworkTurn(
            handle=message.from_identity,
            thread_id=message.thread_id,
            message_id=message.id,
            opened_at=time.monotonic(),
            deferred=mode == "buffer",
            skipped=mode not in ("wake", "buffer"),
            bound_ask=bool((message.metadata or {}).get("acp_ask")),
        )
    def _network_answering(self, handle: str) -> Optional["_NetworkTurn"]:
        """The open request from ``handle`` this turn is handling, if any."""
        # getattr: some tests build HubPlugin via __new__ without __init__.
        turn = getattr(self, "_net_turn", None)
        return turn if turn is not None and turn.handle == handle else None

    async def _asker_handle(self, target: str) -> str:
        """``target``, or the asker's handle when it misnames the asker.

        While a turn answers a remote request, models retype a long device name
        wrong (koordinator@host-kollab-m1-dev29 for ...-m1-mac-0-14-1-dev29) and
        got "unknown agent@device". A handle with the asker's agent name and a
        device this network does not know means the asker. A known device keeps
        its own answer: relaying to an agent of that name there is a real ask.
        """
        turn = getattr(self, "_net_turn", None)
        typed, asker = parse_handle(target or ""), parse_handle(turn.handle if turn else "")
        if not typed or not asker or typed[0] != asker[0] or format_handle(*typed) == turn.handle:
            return target
        known = getattr(getattr(self, "_relay_agent", None), "device_known", None)
        if known is None or await known(typed[1]):
            return target
        logger.info("hub_msg to %s answers %s's request", target, turn.handle)
        return turn.handle

    def network_turn_open(self) -> bool:
        """True while a delivered remote request's turn has not ended."""
        return getattr(self, "_net_turn", None) is not None

    def _note_network_answer(self, data: dict, text: Optional[str]) -> None:
        """Keep the model's plain-text answer while it handles a remote request.

        Called on every model response. Only the response that ends the chain
        counts (`_end_network_turn` sends it when the turn sent no reply); one
        with tool calls, or one a plugin continues past, is an interim.
        """
        turn = getattr(self, "_net_turn", None)
        if turn is None or turn.skipped or turn.deferred or not turn.started:
            return
        ends_chain = (
            not (data.get("all_tools") or data.get("has_native_tools"))
            and data.get("turn_completed") is not False
        )
        turn.answer = (text or "") if ends_chain else ""

    def network_chain_ended(self, failed: bool = False) -> None:
        """The queue processor finished a whole chain: nothing pending, nothing queued.

        That is the end of the open request's turn, provided the model was
        called for it. A chain that was already running when the request arrived
        is not its turn. The end frame goes out on the relay's next tick, after
        every hub_msg reply and the forwarded plain-text answer.
        """
        turn = getattr(self, "_net_turn", None)
        if turn is not None and turn.bound_ask and self._identity and self._identity.state == "waiting":
            return
        if turn is not None and turn.started and not turn.deferred and not turn.skipped:
            turn.ended = True
            turn.failed = turn.failed or failed
        self._publish_idle_if_settled()

    async def report_detached_chain_break(self, *, reason: str) -> bool:
        """Tell the agent that started this detached process that work stopped."""
        identity = getattr(self, "_identity", None)
        parent = str(getattr(identity, "parent_identity", "") or "").strip()
        if not identity or not parent or parent == getattr(identity, "identity", ""):
            return False

        task = redact_secrets(str(getattr(identity, "current_task", "") or "").strip())
        task = task[:200] or "unknown task"
        child = str(getattr(identity, "identity", "") or "detached agent")
        message = HubMessage(
            action="message",
            from_agent=identity.agent_id,
            from_identity=child,
            to=parent,
            content=(
                f"Detached agent '{child}' stopped before completing its task "
                f"after {reason}. Current task: {task}. "
                "Please send a recovery instruction."
            ),
            scope=MessageScope.DIRECT.value,
            force=True,
            metadata={"task_report": True, "chain_break": True},
        )
        try:
            rejections = await self._route_message(message)
        except Exception:
            logger.debug("detached chain-break report failed", exc_info=True)
            return False
        if rejections:
            logger.debug("detached chain-break report rejected: %s", rejections)
        return not rejections

    async def settle_network_turn(self, llm, now: Optional[float] = None) -> None:
        """Relay tick: send the end-of-turn frame of a request whose turn is over.

        The frame says how many replies went on the request's thread and whether
        the turn failed. The runtime sends it, never the model. The turn is over
        when the queue processor says so (`network_chain_ended`), never because
        the model looks idle: it reads idle for a moment between a tool result
        and the next model call. An acknowledgement or no-model request has no
        turn and ends at once; a request that found the model busy waits for
        that chain to finish first.
        """
        turn = getattr(self, "_net_turn", None)
        if turn is None:
            return
        if turn.deferred:
            # A chain already running when the request arrived is not the
            # request's turn; the next one is.
            turn.deferred = bool(getattr(llm, "is_processing", False))
            return
        if not (turn.skipped or turn.ended):
            now = time.monotonic() if now is None else now
            if not turn.started and now - turn.opened_at > _NET_TURN_MAX_SECONDS:
                # No turn ever came for it and the shell has stopped waiting:
                # the relay must not stay closed to requests, and the requester
                # is told it failed instead of hearing nothing.
                await self._end_network_turn(turn, failed=True)
            return
        await self._end_network_turn(turn, failed=turn.failed)

    @staticmethod
    def _acp_outcome_text(outcome: str, failed: bool) -> str:
        if not failed and outcome == "end_turn":
            return "The receiving agent finished this request without an answer."
        return {
            "cancelled": "The receiving agent stopped this request.",
            "refusal": "The receiving agent refused this request.",
            "max_tokens": "The receiving agent cut off this request.",
            "max_turn_requests": "The receiving agent cut off this request.",
            "busy": "The receiving agent is busy.",
            "skipped": "The receiving agent skipped this request.",
            "timeout": "The receiving agent timed out.",
            "spend_limit": "The receiving agent paused at its spend limit.",
            "error": "The receiving agent could not complete this request.",
        }.get(outcome, "The receiving agent could not complete this request.")

    @classmethod
    def _normalize_acp_completion(
        cls, outcome: str, answer: str, error: str = ""
    ) -> tuple[str, str]:
        """Return the visible reply and the hidden terminal outcome text."""
        if outcome == "cancelled":
            return "The receiving agent stopped this request.", cls._acp_outcome_text(outcome, True)
        if outcome in {"max_tokens", "max_turn_requests"}:
            line = cls._acp_outcome_text(outcome, True)
            return (f"{answer}\n\n{line}" if answer else line), line
        if outcome == "refusal":
            line = answer or cls._acp_outcome_text(outcome, True)
            return line, cls._acp_outcome_text(outcome, True)
        if outcome == "error":
            line = (
                f"The receiving agent's harness failed: {error}"
                if error
                else cls._acp_outcome_text(outcome, True)
            )
            return line, line
        if answer:
            return answer, "The receiving agent finished this request."
        line = cls._acp_outcome_text(outcome, False)
        return line, line

    async def _end_network_turn(
        self, turn: "_NetworkTurn", *, failed: bool, acp: bool = False,
        outcome: str | None = None, outcome_text: str | None = None,
    ) -> None:
        """Close ``turn`` and tell its requester, on the request's thread."""
        from .relay_conversations import MAX_CONTENT, MAX_TURN_REPLIES

        current = self._net_turn
        if current is turn or (
            current is not None
            and current.message_id == turn.message_id
            and current.thread_id == turn.thread_id
        ):
            self._net_turn = None
        # ACP always emits an outcome/final message before its hidden end frame.
        answer = _network_answer_text(turn.answer, MAX_CONTENT)
        acp = acp or turn.bound_ask
        outcome = outcome or ("error" if failed else "end_turn")
        if acp:
            content = answer or self._acp_outcome_text(outcome, failed)
            if await self._send_on_thread(turn, content, "reply"):
                turn.replies += 1
        elif answer and not failed and not turn.replies:
            if await self._send_on_thread(turn, answer, "reply"):
                turn.replies += 1
        turn_end = {
            "replies": min(turn.replies, MAX_TURN_REPLIES),
            "failed": failed,
            "outcome": outcome,
        }
        if acp:
            end_content = outcome_text or self._acp_outcome_text(
                outcome, failed
            )
        else:
            end_content = _NET_TURN_DONE if (not failed or acp) else _NET_TURN_FAILED
        await self._send_on_thread(
            turn,
            end_content,
            "turn end",
            turn_end=turn_end,
        )

    async def _send_on_thread(
        self, turn: "_NetworkTurn", content: str, what: str, **metadata
    ) -> bool:
        """Send ``content`` to the requester on the request's thread; True once taken."""
        message = HubMessage(
            action="message",
            from_agent=(self._identity.agent_id if self._identity else ""),
            from_identity=(self._identity.identity if self._identity else ""),
            to=turn.handle,
            content=content,
            scope=MessageScope.DIRECT.value,
            thread_id=turn.thread_id,
            reply_to=turn.message_id,
            metadata=metadata,
        )
        try:
            rejections = await self._route_message(message)
        except Exception as exc:
            logger.debug("network %s for %s was not sent: %s", what, turn.handle, exc)
            return False
        if rejections:
            logger.debug("network %s for %s refused: %s", what, turn.handle, rejections)
        return not rejections

    async def on_acp_completion(
        self,
        *,
        request_id: str,
        turn_id: int,
        thread_id: str | None,
        source: str,
        text: str,
        end_frame: dict[str, Any],
        failed: bool = False,
    ) -> None:
        """Forward a correlated ACP result to the authenticated Hub requester."""
        turn = getattr(self, "_acp_network_turns", {}).get(request_id)
        if turn is None:
            turn = getattr(self, "_net_turn", None)
        if turn is None or turn.message_id != request_id:
            return
        if thread_id and turn.thread_id != thread_id:
            return
        if getattr(turn, "ended", False):
            return
        outcome = str(end_frame.get("stopReason") or ("error" if failed else "end_turn"))
        reply_text, outcome_text = self._normalize_acp_completion(
            outcome,
            text,
            str(end_frame.get("error") or ""),
        )
        turn.answer = reply_text
        turn.failed = failed
        turn.ended = True
        getattr(self, "_acp_network_turns", {}).pop(request_id, None)
        await self._end_network_turn(
            turn, failed=failed, acp=True, outcome=outcome,
            outcome_text=outcome_text,
        )

    def on_network_turn_end(self, thread_id: str, end: dict, text: str) -> None:
        """The far agent's turn on our request ended: settle whoever waits on it.

        Only a shell (`kollab --hub msg`) waits; an agent that asked simply
        gets no end frame on its screen or in its model.
        """
        waiter = (getattr(self, "_cli_waiters", None) or {}).get(thread_id)
        if waiter is None:
            return
        acp_outcome = bool(end.get("outcome"))
        if acp_outcome:
            getattr(self, "_cli_waiter_acp_outcomes", {})[thread_id] = True
        waiter.put_nowait(("end", end["replies"], end["failed"], text))

    def _is_operator_target(self, target: str) -> bool:
        """Return whether target names the human operator, not an agent."""
        aliases = set(_DEFAULT_OPERATOR_ALIASES)
        config = self.config
        user_name = os.environ.get("USER", "")
        if config is not None:
            try:
                configured_user_name = config.get("plugins.hub.user_name", "")
            except (AttributeError, TypeError):
                configured_user_name = ""
            if not configured_user_name:
                try:
                    hub_cfg = config.get("plugins", {}).get("hub", {})
                    configured_user_name = hub_cfg.get("user_name", "")
                except (AttributeError, TypeError):
                    configured_user_name = ""
            user_name = configured_user_name or user_name

            try:
                configured_aliases = config.get(
                    "plugins.hub.notify.ntfy.aliases", None
                )
            except (AttributeError, TypeError):
                configured_aliases = None
            if configured_aliases is None:
                try:
                    configured_aliases = (
                        config.get("plugins", {})
                        .get("hub", {})
                        .get("notify", {})
                        .get("ntfy", {})
                        .get("aliases", [])
                    )
                except (AttributeError, TypeError):
                    configured_aliases = []
            if isinstance(configured_aliases, str):
                configured_aliases = configured_aliases.split(",")
            if isinstance(configured_aliases, (list, tuple, set, frozenset)):
                aliases.update(
                    str(alias).strip().casefold()
                    for alias in configured_aliases
                    if str(alias).strip()
                )

        if user_name:
            aliases.add(str(user_name).strip().casefold())
        return str(target or "").strip().casefold() in aliases


    @_outside_room
    async def _handle_hub_dispatch_verify_tool(self, tool_data: dict):
        """Mark an assignment verified only from its original assigner."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        dispatch_id = str(tool_data.get("dispatch_id", "") or "").strip()
        note = str(tool_data.get("note", tool_data.get("content", "")) or "").strip()
        verified_by = str(
            getattr(self._identity, "identity", "") if self._identity else ""
        ).strip()
        if not self._task_ledger or not verified_by:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_dispatch_verify",
                success=False,
                output="",
                error="Dispatch verification is unavailable without an active identity and TaskLedger.",
            )
        if not dispatch_id or not note:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_dispatch_verify",
                success=False,
                output="",
                error="Provide a dispatch_id and a concise verification note.",
            )

        try:
            verified = await asyncio.to_thread(
                self._task_ledger.mark_dispatch_verified,
                dispatch_id,
                verified_by=verified_by,
                note=note,
            )
        except Exception as e:
            logger.exception("failed to verify hub dispatch %s", dispatch_id)
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_dispatch_verify",
                success=False,
                output="",
                error=f"Could not save dispatch verification: {e}",
            )
        if not verified:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_dispatch_verify",
                success=False,
                output="",
                error=(
                    "Dispatch was not marked verified. Only its original assigner can "
                    "verify it, and only after a worker report is recorded."
                ),
            )
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_dispatch_verify",
            success=True,
            output=f"Dispatch {dispatch_id} marked verified by {verified_by}.",
        )


    def _dispatch_list_enabled(self) -> bool:
        """Whether the opt-in dispatch list/read tags are on (default off)."""
        try:
            return bool(
                self.config and self.config.get("plugins.hub.dispatch_list_enabled", False)
            )
        except Exception:
            return False

    @staticmethod
    def _dispatch_int_arg(value, default: int, maximum: int) -> int:
        try:
            number = int(str(value).strip())
        except (TypeError, ValueError):
            return default
        return min(max(number, 1), maximum)

    @_outside_room
    async def _handle_hub_dispatch_list_tool(self, tool_data: dict):
        """List one page of this coordinator's unresolved dispatches (read-only)."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        tool_id = tool_data.get("id", "unknown")
        verified_by = str(
            getattr(self._identity, "identity", "") if self._identity else ""
        ).strip()
        if not self._task_ledger or not verified_by:
            return ToolExecutionResult(
                tool_id=tool_id, tool_type="hub_dispatch_list", success=False,
                output="", error="Dispatch listing is unavailable without an active identity and TaskLedger.",
            )
        page = self._dispatch_int_arg(tool_data.get("page", 1), 1, 10_000)
        per_page = self._dispatch_int_arg(tool_data.get("per_page", 10), 10, 50)
        try:
            items, total = await asyncio.to_thread(
                self._task_ledger.get_dispatches_page,
                verified_by,
                page=page,
                per_page=per_page,
            )
        except Exception as e:
            logger.exception("failed to list hub dispatches")
            return ToolExecutionResult(
                tool_id=tool_id, tool_type="hub_dispatch_list", success=False,
                output="", error=f"Could not read dispatches: {e}",
            )
        if total == 0:
            output = "no unresolved dispatches"
        elif not items:
            pages = -(-total // per_page)
            output = (
                f"no dispatches on page {page} ({total} unresolved; "
                f"pages 1-{pages})"
            )
        else:
            pages = -(-total // per_page)
            lines = [
                f"unresolved dispatches ({total} unresolved; page {page} of {pages}, "
                "newest first):"
            ]
            for item in items:
                lines.append(
                    f"  [{item.get('status', 'unknown')}] dispatch "
                    f"{item.get('dispatch_id', item.get('message_id', ''))} -> "
                    f"{item.get('assignee', '')} (task {item.get('task_id', '')})"
                )
            output = "\n".join(lines)
        return ToolExecutionResult(
            tool_id=tool_id, tool_type="hub_dispatch_list", success=True, output=output,
        )

    @_outside_room
    async def _handle_hub_dispatch_read_tool(self, tool_data: dict):
        """Return one full dispatch record this coordinator assigned (read-only)."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        tool_id = tool_data.get("id", "unknown")
        dispatch_id = str(tool_data.get("dispatch_id", "") or "").strip()
        verified_by = str(
            getattr(self._identity, "identity", "") if self._identity else ""
        ).strip()
        if not self._task_ledger or not verified_by or not dispatch_id:
            return ToolExecutionResult(
                tool_id=tool_id, tool_type="hub_dispatch_read", success=False,
                output="", error="Provide a dispatch_id; reading needs an active identity and TaskLedger.",
            )
        try:
            record = await asyncio.to_thread(self._task_ledger.get_dispatch, dispatch_id)
        except Exception as e:
            logger.exception("failed to read hub dispatch %s", dispatch_id)
            return ToolExecutionResult(
                tool_id=tool_id, tool_type="hub_dispatch_read", success=False,
                output="", error=f"Could not read dispatch: {e}",
            )
        if not record or record.get("assigned_by") != verified_by:
            return ToolExecutionResult(
                tool_id=tool_id, tool_type="hub_dispatch_read", success=False,
                output="", error="No dispatch with that ID is assigned by you.",
            )
        fields = (
            "dispatch_id", "status", "task_id", "assignee", "assigned_by",
            "directive", "thread_id", "worktree", "commit", "reported_worktree",
            "reported_commit", "report", "delivery_error", "verified_by",
            "verification_note", "created_at", "updated_at",
        )
        lines = []
        for name in fields:
            value = record.get(name)
            if value not in (None, ""):
                lines.append(f"{name}: {value}")
        return ToolExecutionResult(
            tool_id=tool_id, tool_type="hub_dispatch_read", success=True,
            output="\n".join(lines),
        )

    @_outside_room
    async def _handle_hub_msg_tool(self, tool_data: dict):
        """Execute a hub_msg tool extracted by the pipeline."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if self._solo:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_msg",
                success=False,
                output="",
                error="This agent is off the hub, so it cannot message other agents.",
            )

        target = tool_data.get("to", tool_data.get("target", ""))
        wait_attr = tool_data.get("wait", tool_data.get("wait_attr", ""))
        force_attr = tool_data.get("force", tool_data.get("force_attr", ""))
        relay_kind = str(tool_data.get("kind", "") or "").strip().lower()
        notify_kind = str(tool_data.get("notify_kind", "") or "").strip().lower()
        thread_id = str(tool_data.get("thread_id", "") or "").strip()
        reply_to = str(tool_data.get("reply_to", "") or "").strip()
        content = tool_data.get("message", tool_data.get("content", ""))

        # Some native-tool calls incorrectly put the XML attribute text in the
        # target value (for example ``to=\"sapphire\" wait=\"true\"``).
        # Normalize that shape before routing so it cannot create literal
        # identities such as ``to=\"sapphire\"`` or silently lose ``wait``.
        target = str(target or "").strip()
        content = str(content or "").strip()
        attrs, embedded_content = embedded_attrs("hub_msg", target) or ({}, "")
        # Recover the attributes supported by the native hub_msg schema; relay
        # control attributes still must be passed in their dedicated fields.
        if "to" in attrs and set(attrs) <= {
            "to",
            "wait",
            "force",
            "task_id",
            "worktree",
            "commit",
        }:
            target = attrs["to"].strip()
            wait_attr = str(wait_attr or attrs.get("wait", "")).lower()
            force_attr = str(force_attr or attrs.get("force", "")).lower()
            for key in ("task_id", "worktree", "commit"):
                if key in attrs and not tool_data.get(key):
                    tool_data[key] = attrs[key]
            if not content and embedded_content:
                content = embedded_content.strip()

        # Salvage: LLMs sometimes emit hub_msg as a native tool call with
        # the entire message body jammed inside the `to` param after an
        # escaped quote (e.g. to='lapis">actual message here'). When this
        # happens, content is empty and target contains everything.
        # Try to split the malformed target into real_target + message.
        if not content and target:
            # Look for patterns like: identity">message  or  identity" >message
            import re as _re

            _salvage = _re.match(
                r'^([a-zA-Z0-9_-]+)["\']\s*>\s*(.+)',
                target.strip(),
                _re.DOTALL,
            )
            if _salvage:
                target = _salvage.group(1)
                content = _salvage.group(2).strip()
                logger.warning(
                    "hub_msg: salvaged malformed native tool call — "
                    "target=%r, content=%d chars",
                    target,
                    len(content),
                )

        if not content:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_msg",
                success=False,
                output="",
                error=(
                    f"hub_msg to {target!r} has empty message. "
                    f'Use: <hub_msg to="{target}">your message here</hub_msg>'
                ),
            )

        if relay_kind not in {"", "message", "question", "answer"}:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_msg",
                success=False,
                error="hub_msg kind must be message, question, or answer",
            )

        # A receiving agent's final reply returns to its sender automatically.
        # Only a question is its to send; refuse anything else before routing,
        # with an error that says how to reply instead of a generic failure.
        # It runs before the answer checks, or a receiver's kind="answer" gets
        # only their error, retries it and trips the stuck-loop breaker.
        relay = getattr(self, "_relay_agent", None)
        relay_turn_active = relay is not None and relay._turn.get() is not None
        if relay_turn_active and relay_kind != "question":
            active = relay.active
            sender = active.record["payload"]["from"] if active else "the sender"
            error = (
                "Do not send your answer with hub_msg: your final reply in this turn "
                f"is returned to {sender} automatically. Write the answer as your "
                "normal reply. hub_msg is only for one kind='question' to the sender."
            )
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_msg",
                success=False,
                output=error,
                error=error,
            )

        if notify_kind and notify_kind not in _OPERATOR_NOTIFY_KINDS:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_msg",
                success=False,
                error=(
                    "hub_msg notify_kind must be decision, blocker, or done; "
                    "use kind only for message, question, or answer relay semantics"
                ),
            )

        # Operator names are not agent identities. Direct delivery deliberately
        # stays outside the relay-turn path: an active manual-trust question
        # must still be addressed to its authenticated sender by _asker_handle.
        if self._is_operator_target(target) and not relay_turn_active:
            if relay_kind == "answer":
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="hub_msg",
                    success=False,
                    error=(
                        'hub_msg kind="answer" is reserved for relay replies; '
                        'use kind="message" to notify the operator'
                    ),
                )

            operator_wait = str(wait_attr).strip().lower() in ("true", "yes", "1")
            if not operator_wait:
                content_lower = content.lower().strip().rstrip(".")
                idle_phrases = (
                    "standing by",
                    "waiting for",
                    "going quiet",
                    "staying quiet",
                )
                operator_wait = len(content_lower.split()) <= self._ACK_MAX_WORDS and any(
                    phrase in content_lower for phrase in idle_phrases
                )

            sent = await self._deliver_operator_notification(
                content, notify_kind or "message"
            )
            if not sent:
                error = (
                    "operator notification could not be delivered via ntfy; "
                    "check ntfy configuration and application logs"
                )
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="hub_msg",
                    success=False,
                    output=error,
                    error=error,
                )
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_msg",
                success=True,
                output="sent to operator via ntfy",
                metadata={"end_turn": True} if operator_wait else None,
            )


        # A turn handling an agent's request replies to it on that request's
        # thread (below), whatever device name the model typed for the asker.
        # Models sent that reply as kind="answer", which is only a human's
        # answer to a remote question, and got the exact-target error.
        target = await self._asker_handle(target)
        if relay_kind == "answer" and not target.startswith("relay:"):
            asked = parse_handle(target)
            if asked and self._network_answering(format_handle(*asked)):
                relay_kind = "message"

        if relay_kind == "answer":
            from .relay_state import ID

            if (
                not target.startswith("relay:")
                or (thread_id and not ID.fullmatch(thread_id))
                or not ID.fullmatch(reply_to)
            ):
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="hub_msg",
                    success=False,
                    error=(
                        "relay answer requires its exact target, thread_id, "
                        "and question reply_to"
                    ),
                )

        # wait="true" means "send, then stop": once the send succeeds, this turn
        # ends (the result's end_turn flag below, honoured by the queue
        # processor). A native call may pass a JSON true instead of "true".
        any_wait = str(wait_attr).strip().lower() in ("true", "yes", "1")
        if not any_wait:
            # Auto-detect idle chatter
            content_lower = content.lower().strip().rstrip(".")
            idle_phrases = (
                "standing by",
                "waiting for",
                "going quiet",
                "staying quiet",
            )
            # Only a short idle line parks the sender: "waiting for CI, then
            # I'll merge" inside a working message must not end the turn.
            if len(content_lower.split()) <= self._ACK_MAX_WORDS and any(
                phrase in content_lower for phrase in idle_phrases
            ):
                any_wait = True
                logger.info(
                    f"Auto-wait: idle chatter in hub_msg to {target}: "
                    f"{content[:60]!r}"
                )

        # Self-message guard
        my_ident = self._identity.identity if self._identity else ""
        if target == my_ident:
            coord = self._get_coordinator_identity()
            target = coord if coord else "coordinator"

        # Reject unrendered template syntax
        if "{" in target:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_msg",
                success=False,
                error=f"invalid target '{target}'. use a real agent identity name.",
            )

        # A remote target is addressed agent@device (docs/specs/
        # agent-network-simple-flow.md section 4). Normalize case so dedup
        # and routing see one canonical form regardless of how the model
        # capitalized it.
        handle = parse_handle(target)
        if handle:
            target = format_handle(*handle)

        # A message to the agent whose request this turn is handling is a reply
        # on that request's thread, whatever else that agent asked meanwhile.
        # The wake header shows the model a short `[thread:xxxxxxxx]` tag and it
        # echoes that back as thread_id. A prefix is not the thread, so for the
        # agent whose request this turn handles the runtime's ids always win.
        answering = self._network_answering(target)
        if answering is not None and not handle and not answering.bound_ask:
            answering = None

        # Dedup. The same words on another request's thread are another reply.
        dedup_window = 120
        msg_hash = hashlib.md5(
            f"{target}:{content}"
            f"{':' + answering.thread_id if answering else ''}".encode()
        ).hexdigest()
        now = time.time()
        self._recent_hub_msgs = {
            k: v for k, v in self._recent_hub_msgs.items() if now - v < dedup_window
        }
        # Network admission owns durable deduplication. Caching content here
        # before authorization would turn a failed send into silent success on
        # retry, including after the human grants the requested contact. An
        # agent@device send is cached only once the network accepted it.
        if not tool_data.get("_acp_hub") and not target.startswith("relay:") and msg_hash in self._recent_hub_msgs:
            logger.debug(f"hub_msg dedup: skipping duplicate to {target}")
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_msg",
                success=True,
                # A remote send says why nothing went out; a local one stays
                # silent to prevent continuation loops.
                output=(
                    f"not sent again: this exact message to {target} was already sent"
                    if handle
                    else ""
                ),
                metadata={"end_turn": True} if any_wait else None,
            )

        # Resolve thread context
        is_reply = tool_data.get("_is_reply", False)
        if handle or (answering is not None and answering.bound_ask):
            # A remote agent answers on the thread of the request its turn is
            # handling, so the asker (a CLI waiter, another agent) can tell
            # whose answer this is. The model never sees thread ids, so the
            # runtime supplies them.
            if answering is not None and not (
                tool_data.get("_acp_question_answer") or tool_data.get("_acp_ask")
            ):
                thread_id, reply_to = answering.thread_id, answering.message_id
        elif is_reply and self._active_thread_id:
            # <hub_reply> — inherit active thread from last received message
            thread_id = thread_id or self._active_thread_id
            reply_to = reply_to or self._active_thread_msg_id

        sender_has_task = bool(
            self._identity and getattr(self._identity, "current_task", "")
        )
        if not sender_has_task and self._identity and self._task_ledger:
            try:
                sender_has_task = bool(
                    self._task_ledger.get_active_for(self._identity.identity)
                )
            except Exception:
                sender_has_task = False

        metadata = {"wait": any_wait}
        if tool_data.get("_acp_ask"):
            metadata["acp_ask"] = True
        if tool_data.get("_acp_hub"):
            metadata["acp_harness"] = True
        if relay_kind:
            metadata["relay_kind"] = relay_kind
        explicit_relay_grant = str(tool_data.get("thread_id", "") or "").strip()
        if target.startswith("relay:") and explicit_relay_grant:
            metadata["relay_grant_id"] = explicit_relay_grant
        task_id = str(tool_data.get("task_id", "") or "").strip()
        if task_id:
            metadata["task_id"] = task_id
        worktree = str(tool_data.get("worktree", "") or "").strip()
        commit = str(tool_data.get("commit", "") or "").strip()
        if worktree:
            metadata["worktree"] = worktree
        if commit:
            metadata["commit"] = commit
        if relay_kind != "answer":
            if self._is_ack_only_content(
                content, sender_has_active_task=sender_has_task
            ):
                metadata["ack"] = True
            elif self._has_report_evidence(
                content,
                sender_has_active_task=sender_has_task,
                # A task id identifies the thread, but does not by itself prove
                # that this outbound message is a report.  Otherwise every
                # coordinator assignment carrying a task id is misclassified as
                # a report and never records the expected reply.
                metadata={"wait": any_wait},
            ):
                metadata["task_report"] = True
            elif self._is_explicit_task_assignment(
                content,
                task_id=task_id,
            ):
                metadata["task_assignment"] = True

        # Route the message
        msg = HubMessage(
            action="message",
            id=tool_data.get("_message_id") or __import__("uuid").uuid4().hex,
            from_agent=(self._identity.agent_id if self._identity else ""),
            from_identity=(self._identity.identity if self._identity else ""),
            to=target,
            content=content,
            scope=self._resolve_scope(target),
            force=force_attr in ("true", "yes", "1"),
            thread_id=thread_id,  # empty string = HubMessage.__post_init__ creates new thread
            reply_to=reply_to,
            metadata=metadata,
        )

        if metadata.get("task_assignment") and not metadata.get("task_id"):
            # Use the stable outbound message ID as the task ID when callers do
            # not provide one, so the receiver and dispatch ledger can correlate.
            metadata["task_id"] = msg.id
        task_id = str(metadata.get("task_id") or "").strip()

        is_trackable_assignment = bool(
            metadata.get("task_assignment")
            and not handle
            and not target.startswith("relay:")
            and target not in ("all", "*", "everyone", "team", "project")
        )
        dispatch_id = ""
        if is_trackable_assignment:
            assigned_by = str(
                getattr(self._identity, "identity", "") if self._identity else ""
            ).strip()
            if not self._task_ledger or not assigned_by:
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="hub_msg",
                    success=False,
                    output="",
                    error=(
                        "Task assignment was not sent: the durable dispatch ledger "
                        "or coordinator identity is unavailable."
                    ),
                )
            try:
                dispatch_record = await asyncio.to_thread(
                    self._task_ledger.record_dispatch,
                    task_id=str(metadata.get("task_id") or msg.id),
                    assigned_by=assigned_by,
                    assignee=target,
                    directive=content,
                    message_id=msg.id,
                    thread_id=msg.thread_id,
                    worktree=worktree,
                    commit=commit,
                )
            except Exception as e:
                logger.exception("failed to persist hub dispatch to %s", target)
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="hub_msg",
                    success=False,
                    output="",
                    error=(
                        "Task assignment was not sent because its durable dispatch "
                        f"record could not be saved: {e or type(e).__name__}"
                    ),
                )
            dispatch_id = msg.id
            dispatch_status = str(dispatch_record.get("status") or "dispatching")
            if dispatch_status not in {"dispatching", "delivery_failed"}:
                logger.info(
                    "not rerouting dispatch %s already in status %s",
                    dispatch_id,
                    dispatch_status,
                )
                return ToolExecutionResult(
                    tool_id=tool_data.get("id", "unknown"),
                    tool_type="hub_msg",
                    success=True,
                    output=(
                        f"Dispatch {dispatch_id} is already {dispatch_status}; "
                        "not sent again."
                    ),
                    metadata={"end_turn": True} if any_wait else None,
                )
            metadata["dispatch_id"] = dispatch_id
        # Apply the existing TaskLedger handoff hint only after the durable
        # write-ahead record has been saved and before routing begins.
        if (
            metadata.get("task_assignment")
            and task_id
            and not handle
            and not target.startswith("relay:")
            and self._task_ledger
            and self._identity
            and target not in ("all", "*", "everyone", "team", "project")
        ):
            try:
                await asyncio.to_thread(
                    begin_handoff,
                    self._task_ledger,
                    task_id,
                    self._identity.identity,
                    target,
                    content,
                )
            except Exception as e:
                logger.debug("failed to track handoff %s: %s", task_id, e)

        if (
            metadata.get("task_assignment")
            and self._task_ledger
            and target not in ("all", "*", "everyone", "team", "project")
        ):
            try:
                await asyncio.to_thread(
                    self._task_ledger.expect_reply,
                    task_id=str(metadata.get("task_id") or msg.id),
                    assignee=target,
                    requested_by=(
                        self._identity.identity if self._identity else "unknown"
                    ),
                    message_id=msg.id,
                    deadline_seconds=int(metadata.get("deadline_seconds", 120)),
                )
            except Exception as e:
                logger.debug("failed to record expected hub reply: %s", e)
        try:
            rejections = await self._route_message(msg)
        except Exception as e:
            if not dispatch_id:
                raise
            try:
                updated = await asyncio.to_thread(
                    self._task_ledger.update_dispatch,
                    dispatch_id,
                    status="delivery_failed",
                    delivery_error=f"routing failed: {e or type(e).__name__}",
                )
                if not updated:
                    logger.warning(
                        "dispatch %s could not record route failure", dispatch_id
                    )
            except Exception:
                logger.exception(
                    "failed to persist route failure for dispatch %s", dispatch_id
                )
            logger.exception("failed to route task dispatch %s to %s", dispatch_id, target)
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_msg",
                success=False,
                output="",
                error=(
                    "Task assignment could not be routed: "
                    f"{e or type(e).__name__}"
                ),
            )
        if dispatch_id:
            dispatch_status = "delivery_failed" if rejections else "in_flight"
            dispatch_error = "; ".join(
                f"{recipient}: {reason}" for recipient, reason in (rejections or [])
            )
            try:
                updated = await asyncio.to_thread(
                    self._task_ledger.update_dispatch,
                    dispatch_id,
                    status=dispatch_status,
                    delivery_error=dispatch_error,
                )
                if not updated:
                    logger.warning("dispatch %s could not transition to %s", dispatch_id, dispatch_status)
            except Exception:
                logger.exception("failed to update delivery state for %s", dispatch_id)
        if notify_kind and not relay_turn_active and not rejections:
            self._queue_operator_notification(content, notify_kind)
        self._display_outgoing_message(target, content)

        # Bridge forward
        my_name = self._identity.identity if self._identity else "?"
        await self._bridge_forward(
            f"[{my_name} -> {self._outgoing_label(target)}] {content}"
        )

        # The relay address the router recorded is routing state. The tool
        # result is published to attached clients, so it must not carry it.
        metadata = {k: v for k, v in metadata.items() if k != "network"}

        # Build output — check rejections first
        queued_for = list((msg.metadata or {}).get("_queued_for", []))
        warned = False  # the send went nowhere; the model has to read that
        if rejections:
            parts = []
            for ident, reason in rejections:
                parts.append(f"{ident}: {reason or 'refused with no reason given'}")
                self._record_dispatch_failure(ident, reason)
            output = f"[hub_msg] rejected: {'; '.join(parts)}." + (
                # The reason already says what to do; force means nothing here.
                ""
                if handle
                else (
                    " Network grants and receiver permissions must authorize delivery."
                    if target.startswith("relay:")
                    or (self._relay_agent and self._relay_agent._turn.get())
                    else ' send with force="true" to break through.'
                )
            )
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_msg",
                success=False,
                output=output,
                error=output,
                metadata=metadata,
            )
        elif msg.metadata.get("relay_receipt"):
            receipt = msg.metadata["relay_receipt"]
            output = (
                f"remote {self._remote_request_label(msg, receipt)}: "
                f"{receipt['state']}; acceptance is not completion"
            )
        elif handle:
            # The network accepted it (a rejection returned above). Local
            # presence knows nothing of agent@device, so it cannot say the peer
            # is offline; the roster answers that.
            self._recent_hub_msgs[msg_hash] = now
            if answering is not None:
                answering.replies += 1
            output = f"sent to {target}"
            if not (thread_id or reply_to):
                # A new request, not an answer on a received thread. The model
                # reads this result to pick its next move, and left alone it
                # polls hub_status, tries hub_capture, then asks again, which
                # runs the task twice on the far side. Say where the reply
                # comes from here rather than in the prompt alone.
                output += (
                    "; its reply arrives by itself as a hub message. end your "
                    "turn unless you have other local work, and do not check "
                    "status, capture, or send again."
                )
        elif queued_for:
            output = f"queued for {', '.join(queued_for)} (offline)"
            self._record_dispatch_failure(
                ", ".join(queued_for), "offline, queued in its mailbox", queued=True
            )
        elif (msg.metadata or {}).get("_socket_failed"):
            down = ", ".join(msg.metadata["_socket_failed"])
            output = (
                f"queued for {down} (socket send failed; it will read the"
                " message from its mailbox)"
            )
            self._record_dispatch_failure(
                down, "socket send failed, queued", queued=True
            )
        elif self._presence:
            known = self._presence.scan_all_presence()
            known_ids = {a.identity for a in known}
            if target not in known_ids and target not in ("all", "*", "everyone"):
                warned = True
                self._record_dispatch_failure(target, "not online, no match")
                output = (
                    f"warning: '{target}' is not online. "
                    f"message broadcast but no matching agent. "
                    f"online: {', '.join(sorted(known_ids)) or 'none'}"
                )
            else:
                output = f"delivered to {target}"
        else:
            output = f"delivered to {target}"

        metadata["delivery"] = self._delivery_evidence(msg, target)
        if any_wait and not warned:
            metadata["end_turn"] = True
        if not target.startswith("relay:") and not handle:
            self._recent_hub_msgs[msg_hash] = time.time()
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_msg",
            success=True,
            output=output,
            metadata=metadata,
        )

    @staticmethod
    def _delivery_evidence(msg: HubMessage, target: str) -> dict:
        """How far a hub_msg got, for the sender to read.

        ``confirmed``: a recipient's hub socket acked this message's id.
        ``accepted``: a network peer accepted it (acceptance is not reading).
        ``queued``: it sits in a mailbox; the recipient has not taken it.
        ``unconfirmed``: nothing acked it and nothing queued it.
        """
        meta = msg.metadata or {}
        acked = list(meta.get("_acked_by", []))
        if meta.get("relay_receipt") or meta.get("network"):
            state = "accepted"
        elif meta.get("_queued_for") or meta.get("_socket_failed"):
            state = "queued"
        elif acked and (
            target in acked or msg.scope != MessageScope.DIRECT.value
        ):
            state = "confirmed"
        else:
            state = "unconfirmed"
        # Ids stay out: a tool result reaches attached clients and the model.
        return {"state": state, "recipients": acked}

    @_outside_room
    async def _handle_hub_broadcast_tool(self, tool_data: dict):
        """Execute a hub_broadcast tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if self._solo:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_broadcast",
                success=False,
                output="",
                error="This agent is off the hub, so it cannot message other agents.",
            )

        content = tool_data.get("message", tool_data.get("content", ""))
        if not content:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_broadcast",
                success=False,
                output="",
                error=(
                    "hub_broadcast has empty message. "
                    "Use: <hub_broadcast>your message here</hub_broadcast>"
                ),
            )

        force_attr = tool_data.get("force", tool_data.get("force_attr", ""))
        scope = str(tool_data.get("scope", "") or "").strip().lower()
        result_text = await self._handle_broadcast_command(
            content, force=force_attr in ("true", "yes", "1"), scope=scope
        )
        rejected = "rejected:" in result_text.lower()
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_broadcast",
            success=not rejected,
            output=result_text,
            error=result_text if rejected else None,
        )

    @_outside_room
    async def _handle_hub_stop_tool(self, tool_data: dict):
        """Execute a hub_stop tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        target = tool_data.get("target", "")
        if not target:
            target = tool_data.get("to", "")
        if not target:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_stop",
                success=False,
                error="empty target",
            )

        result_text = await self._handle_stop_command(target)
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_stop",
            success=True,
            output=result_text,
        )

    @_outside_room
    async def _handle_hub_restart_tool(self, tool_data: dict):
        """Execute a hub_restart tool: self-restart with same identity.

        Schedules a clean shutdown + os.execvp to replace the current
        process image with a fresh kollab invocation. Same identity
        survives because vault persistence + rebirth reload context
        from disk. Same process group / terminal, so any attached TUI
        reconnects automatically once the new process registers on the
        hub socket.

        Detached agents use restart_in_place() so the daemon remains detached
        and resumes its current conversation after the turn ends. Interactive
        windows keep the original direct restart path.
        """
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._identity:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_restart",
                success=False,
                error="hub not initialized",
            )

        identity = self._identity
        logger.info(f"{identity.identity} requested self-restart via hub_restart")

        import sys

        from kollabor.daemon import DETACHED_CHILD_ENV

        if {"--detached", "-d"} & set(sys.argv) or os.environ.get(DETACHED_CHILD_ENV) == "1":
            await self.restart_in_place()
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_restart",
                success=True,
                output=f"{self._identity.identity} restarting...",
            )

        # Build the re-exec command. sys.argv[0] is main.py or the kollab
        # entry point; anything after is user-supplied flags.

        from kollabor.binary import own_launcher

        # A binary restarts as its file (it may hold an upgrade since) and
        # Kollab.app through its launcher; anything else reruns this
        # interpreter on sys.argv[0].
        argv = [a for a in sys.argv[1:] if a != "--detached"]
        launcher = own_launcher()
        exec_argv = [str(launcher), *argv] if launcher else [sys.executable, sys.argv[0], *argv]

        self._self_restart_requested = True
        self._self_restart_cmd = exec_argv

        # Schedule the restart. We reuse the shutdown path so vault +
        # presence cleanup happens cleanly, then os.execvp replaces the
        # process image instead of os._exit.
        self._self_stop_requested = True  # triggers existing shutdown path
        asyncio.ensure_future(self._perform_self_restart())

        self._self_restart_watchdog_task = asyncio.create_task(
            self._self_restart_watchdog(exec_argv, identity.identity)
        )

        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_restart",
            success=True,
            output=f"{self._identity.identity} restarting...",
        )

    async def restart_in_place(self) -> dict:
        """Restart this detached agent on the installed code, same conversation (#968).

        Replies at once. A task lets the turn in progress end (a running tool is
        never cut), saves the conversation, runs the graceful shutdown and replaces
        the process image: same pid, same flags, still detached, started through
        ``kollab_argv()``. The hub socket is named by identity, so the engine's open
        chat reattaches to the same path with no page reload.
        """
        import sys

        from kollabor.daemon import DETACHED_CHILD_ENV

        if not self._identity:
            raise ValueError("hub not initialized")
        if not {"--detached", "-d"} & set(sys.argv) and os.environ.get(DETACHED_CHILD_ENV) != "1":
            raise ValueError("this window runs without a daemon: quit and start Kollab again to update it")
        if getattr(self, "_self_restart_requested", False):
            return {"restarting": True, "waiting_for_turn": False}
        llm = self.event_bus.get_service("llm_service") if self.event_bus else None
        busy = bool(getattr(llm, "is_processing", False))
        self._self_restart_requested = True
        self._restart_task = asyncio.create_task(self._restart_when_idle(llm))
        return {"restarting": True, "waiting_for_turn": busy}

    async def _restart_when_idle(self, llm: Any) -> None:
        import sys

        from kollabor.daemon import restart_command, restart_env, wait_until_idle

        def busy() -> bool:
            return bool(getattr(llm, "is_processing", False)) or self.network_turn_open()

        if not await wait_until_idle(busy):
            logger.warning("restart in place: the turn never ended, so the agent keeps running")
            self._self_restart_requested = False
            return
        conv = getattr(llm, "conversation_manager", None)
        session_id = str(getattr(conv, "current_session_id", "") or "")
        profile = None
        state_service = self.event_bus.get_service("state_service") if self.event_bus else None
        if state_service is not None:
            try:
                profile = await state_service.get_active_profile()
            except Exception as e:
                logger.warning("restart in place: could not read the active profile: %s", e)
        if profile is None or not getattr(profile, "name", ""):
            logger.warning("restart in place: active profile is unavailable; restarting with the launch flags")
            profile = None
        try:
            if conv is not None and getattr(conv, "messages", None):
                conv.save_conversation()
        except Exception as e:
            logger.warning(f"restart in place: could not save the conversation: {e}")
            self._self_restart_requested = False
            from kollabor_tui.display_tap import publish_semantic

            publish_semantic(
                self.event_bus,
                "agent_restart_failed",
                identity=self._identity.identity,
            )
            return
        # Past this point the process image is replaced or the process ends: tell every
        # attached window now, so a terminal waits and attaches again instead of
        # reporting an exit, and give the attach streams time to write it out first.
        from kollabor_tui.display_tap import publish_semantic

        publish_semantic(self.event_bus, "daemon_restarting", identity=self._identity.identity)
        await asyncio.sleep(0.25)
        exec_argv = restart_command(sys.argv, profile)
        os.environ.update(restart_env(session_id))  # execvp hands the environment on
        self._self_restart_cmd = exec_argv
        self._self_stop_requested = True
        self._self_restart_watchdog_task = asyncio.create_task(
            self._self_restart_watchdog(exec_argv, self._identity.identity)
        )
        await self._perform_self_restart()

    async def resume_after_startup(self) -> bool:
        """Restore a named conversation after the application starts its provider harness."""
        from kollabor.daemon import (
            RESUME_SESSION_ENV,
            publish_restart_resume_failure,
            resume_after_restart,
        )

        requested_session = os.environ.get(RESUME_SESSION_ENV, "")
        state_service = self.event_bus.get_service("state_service") if self.event_bus else None
        resumed = await resume_after_restart(state_service)
        if resumed:
            llm_service = self.event_bus.get_service("llm_service")
            conversation_logger = getattr(llm_service, "conversation_logger", None)
            session_file = getattr(conversation_logger, "session_file", None)
            if session_file:
                self._identity.session_log = str(session_file)
                self._presence.publish()
        if requested_session and not resumed:
            publish_restart_resume_failure(
                self.event_bus, self._identity.identity, requested_session
            )
        return resumed

    async def _self_restart_watchdog(self, exec_argv, identity: str) -> None:
        try:
            await asyncio.sleep(8.0)
        except asyncio.CancelledError:
            return
        logger.warning(
            f"{identity}: self-restart watchdog fired, "
            f"forcing execvp after graceful shutdown timeout"
        )
        if not getattr(self, "_shutdown_complete", False):
            logger.error(
                "%s: refusing self-restart because queue/provider cleanup "
                "was not confirmed",
                identity,
            )
            os._exit(1)
            return
        if not self._claim_self_restart_exec():
            return
        try:
            os.execvp(exec_argv[0], exec_argv)
        except Exception as e:
            logger.error(f"execvp failed: {e}, falling back to exit")
            os._exit(0)

    def _claim_self_restart_exec(self) -> bool:
        """Claim the one-shot self-restart replacement path."""
        if getattr(self, "_self_restart_exec_started", False):
            return False
        self._self_restart_exec_started = True
        return True

    def _cancel_self_restart_watchdog(self) -> None:
        """Cancel a pending forced restart after graceful shutdown wins."""
        watchdog = getattr(self, "_self_restart_watchdog_task", None)
        if watchdog is not None and not watchdog.done():
            watchdog.cancel()

    async def _perform_self_restart(self) -> None:
        """Run graceful shutdown, then os.execvp to replace this process."""
        try:
            # The normal self-stop path exits from shutdown after cleanup.
            # Restart must preserve that cleanup but return so execvp can
            # replace the process image instead of terminating it.
            if not await self.shutdown(exit_process=False):
                logger.error(
                    "Self-restart deferred because queue/provider cleanup "
                    "was not confirmed"
                )
                return
        except Exception as e:
            logger.error(f"Self-restart: shutdown error; preserving process: {e}")
            return

        self._cancel_self_restart_watchdog()
        if not self._claim_self_restart_exec():
            return

        exec_argv = getattr(self, "_self_restart_cmd", None)
        if not exec_argv:
            logger.error("Self-restart: no exec_argv set, falling back to exit")
            os._exit(1)

        logger.info(f"Self-restart: execvp {exec_argv}")
        try:
            os.execvp(exec_argv[0], exec_argv)
        except Exception as e:
            logger.error(f"Self-restart execvp failed: {e}")
            os._exit(1)

    @_outside_room
    async def _handle_hub_status_tool(self, tool_data: dict):
        """Execute a hub_status tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._identity or not self._presence:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_status",
                success=False,
                error="hub not initialized",
            )

        await self._refresh_remote_agent_rows()
        status = self._format_status()
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_status",
            success=True,
            output=status,
        )

    @_outside_room
    async def _handle_hub_agents_tool(self, tool_data: dict):
        """Execute a hub_agents tool — list online agents."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._identity or not self._presence:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_agents",
                success=False,
                error="hub not initialized",
            )

        # Reuse the same status formatter as hub_status
        await self._refresh_remote_agent_rows()
        status = self._format_status()
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_agents",
            success=True,
            output=status,
        )

    @_outside_room
    async def _handle_scratchpad_tool(self, tool_data: dict):
        """Execute a scratchpad (overwrite) tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._scratchpad:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="scratchpad",
                success=False,
                error="scratchpad not initialized",
            )

        content = tool_data.get("content", "")
        try:
            self._scratchpad.write(content)
        except (OSError, UnicodeError):
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="scratchpad",
                success=False,
                error="scratchpad write failed",
            )
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="scratchpad",
            success=True,
            output="scratchpad written",
        )

    @_outside_room
    async def _handle_scratchpad_append_tool(self, tool_data: dict):
        """Execute a scratchpad_append tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._scratchpad:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="scratchpad_append",
                success=False,
                error="scratchpad not initialized",
            )

        content = tool_data.get("content", "")
        try:
            self._scratchpad.append(content)
        except (OSError, UnicodeError):
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="scratchpad_append",
                success=False,
                error="scratchpad append failed",
            )
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="scratchpad_append",
            success=True,
            output=f"scratchpad appended: {content[:60]}",
        )

    @_outside_room
    async def _handle_scratchpad_clear_tool(self, tool_data: dict):
        """Execute a scratchpad_clear tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._scratchpad:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="scratchpad_clear",
                success=False,
                error="scratchpad not initialized",
            )

        try:
            self._scratchpad.clear()
        except OSError:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="scratchpad_clear",
                success=False,
                error="scratchpad clear failed",
            )
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="scratchpad_clear",
            success=True,
            output="scratchpad cleared",
        )

    @_outside_room
    async def _handle_scratchpad_get_tool(self, tool_data: dict):
        """Execute a scratchpad_get tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._scratchpad:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="scratchpad_get",
                success=False,
                error="scratchpad not initialized",
            )

        # Scratchpad files survive longer than their intended session scope.
        # Treat old reminder/task prose as archived evidence on read so a
        # fresh agent cannot revive it through the tool path.
        try:
            content = sanitize_rebirth_text(self._scratchpad.get())
        except (OSError, UnicodeError):
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="scratchpad_get",
                success=False,
                error="scratchpad read failed",
            )
        preview = content[:200] if content else "(empty)"
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="scratchpad_get",
            success=True,
            output=preview,
        )

    @_outside_room
    async def _handle_state_update_tool(self, tool_data: dict):
        """Execute a state_update tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._vault:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="state_update",
                success=False,
                error="vault not initialized",
            )

        state = tool_data.get("state", None)
        json_str = tool_data.get("json_str", "")
        try:
            if state is not None:
                updates = {"investigation_notes": state}
            else:
                updates = json.loads(json_str)
            self._session_state_mgr.update_state(self._vault._vault_dir, updates)
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="state_update",
                success=True,
                output=f"saved: {list(updates.keys())}",
            )
        except SessionStateError as e:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="state_update",
                success=False,
                error=str(e)[:240],
            )
        except json.JSONDecodeError:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="state_update",
                success=False,
                error="invalid json input",
            )

    @_outside_room
    async def _handle_task_checkpoint_tool(self, tool_data: dict):
        """Execute a task_checkpoint tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._task_ledger or not self._identity:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="task_checkpoint",
                success=False,
                error="task ledger not initialized",
            )

        task_id = _safe_semantic_id(tool_data, ["task_id"])
        note = tool_data.get("progress", tool_data.get("note", ""))
        if not self._task_ledger.checkpoint(task_id, note):
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="task_checkpoint",
                success=False,
                error=f"task {task_id} not found or terminal",
            )
        logger.info(f"Task {task_id} checkpoint: {note[:60]}")
        # Fresh worker activity resets that card's stall timer (issue #211).
        # getattr: test doubles and partially-initialized plugins may not
        # have run the supervisor init path.
        supervisor_state = getattr(self, "_supervisor_state", None)
        if supervisor_state is not None:
            supervisor_state.nudges.pop(task_id, None)
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="task_checkpoint",
            success=True,
            output=f"task {task_id} checkpoint saved",
        )

    @_outside_room
    async def _handle_task_snooze_tool(self, tool_data: dict):
        """Execute a task_snooze tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._task_ledger or not self._identity:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="task_snooze",
                success=False,
                error="task ledger not initialized",
            )

        task_id = _safe_semantic_id(tool_data, ["task_id"])
        try:
            minutes = float(tool_data.get("minutes", 30) or 30)
        except (TypeError, ValueError):
            minutes = 30.0

        card = self._task_ledger.snooze(task_id, minutes)
        if not card:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="task_snooze",
                success=False,
                error=f"task {task_id} not found or terminal",
            )
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="task_snooze",
            success=True,
            output=(
                f"task {task_id} quiet for {card.snooze_remaining_str()}"
                " (still active, still in your prompt)"
            ),
        )

    @_outside_room
    async def _handle_task_complete_tool(self, tool_data: dict):
        """Execute a task_complete tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._task_ledger or not self._identity:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="task_complete",
                success=False,
                error="task ledger not initialized",
            )

        task_id = _safe_semantic_id(tool_data, ["task_id"])
        result = tool_data.get("summary", tool_data.get("result", ""))
        card = self._task_ledger.request_qa(task_id, result)
        if card:
            remote = bool(parse_handle(card.report_to) or card.report_to.startswith("relay:"))
            try:
                agents = await self._presence.discover_agents_async() if self._presence and not remote else []
            except Exception:
                agents = []
            reviewers = [a for a in agents if a.identity == card.report_to]
            device = self._relay_device_name() if remote else ""
            worker = format_handle(self._identity.identity, device) if device else self._identity.identity
            send_back = send_back_call(card.id, worker, remote or any(map(runs_on_acp, reviewers)))
            qa_msg = HubMessage(
                action="message",
                from_agent=(self._identity.agent_id if self._identity else ""),
                from_identity=self._identity.identity,
                to=card.report_to,
                # The reviewer's hub approves it on receipt (_on_message_received), so ask only for a rejection.
                content=(
                    f"[task {card.id} complete - QA needed]\n"
                    f"directive: {card.directive}\n"
                    f"result: {result}\n\n"
                    + ("a good result needs no answer.\n" if remote else
                       "this counts as approved, so a good result needs no answer.\n")
                    + f"to send it back for rework: {send_back}"
                ),
                scope=MessageScope.DIRECT.value,
                metadata={
                    "task_complete": True,
                    "task_report": True,
                    "task_id": card.id,
                    "task_outcome": True,
                },
            )
            try:
                rejections = await self._route_message(qa_msg)
            except Exception as exc:
                rejections = [(card.report_to, f"routing failed ({type(exc).__name__})")]
            if rejections:
                output = f"task {task_id} marked complete (reviewer not notified: {rejections[0][1]})"
            else:
                output = f"task {task_id} marked complete, routed to {card.report_to} for QA"
        else:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="task_complete",
                success=False,
                error=f"no open task {task_id} on your ledger; task_complete takes an id from your work queue",
            )

        # Event-driven supervisor pass: a finished card means the ledger
        # may hold open work the coordinator can now hand out (issue #211).
        await self._supervisor_kick()

        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="task_complete",
            success=True,
            output=output,
        )

    @_outside_room
    async def _handle_task_approve_tool(self, tool_data: dict):
        """Execute a task_approve tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._task_ledger or not self._identity:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="task_approve",
                success=False,
                error="task ledger not initialized",
            )

        task_id = _safe_semantic_id(tool_data, ["task_id"])
        notes = tool_data.get("notes", "")
        card = self._task_ledger.qa_approve(task_id, self._identity.identity, notes)
        if card:
            approve_msg = HubMessage(
                action="message",
                from_agent=(self._identity.agent_id if self._identity else ""),
                from_identity=self._identity.identity,
                to=card.assignee,
                content=(
                    f"[task {card.id} QA PASSED]\n"
                    f"reviewer: {self._identity.identity}\n"
                    f"notes: {notes}"
                ),
                scope=MessageScope.DIRECT.value,
                metadata={"task_outcome": True},
            )
            try:
                rejections = await self._route_message(approve_msg)
            except Exception as exc:
                rejections = [(card.assignee, f"routing failed ({type(exc).__name__})")]
            if rejections:
                output = f"task {task_id} approved (assignee not notified: {rejections[0][1]})"
            else:
                output = f"task {task_id} approved, notified {card.assignee}"
        else:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="task_approve",
                success=False,
                error=nothing_to_decide(task_id),
            )

        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="task_approve",
            success=True,
            output=output,
        )

    @_outside_room
    async def _handle_task_reject_tool(self, tool_data: dict):
        """Execute a task_reject tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._task_ledger or not self._identity:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="task_reject",
                success=False,
                error="task ledger not initialized",
            )

        task_id = _safe_semantic_id(tool_data, ["task_id"])
        reason = tool_data.get("reason", "")
        card = self._task_ledger.qa_reject(task_id, self._identity.identity, reason)
        if card:
            reject_msg = HubMessage(
                action="message",
                from_agent=(self._identity.agent_id if self._identity else ""),
                from_identity=self._identity.identity,
                to=card.assignee,
                content=(
                    f"[task {card.id} QA REJECTED - rework needed]\n"
                    f"reviewer: {self._identity.identity}\n"
                    f"reason: {reason}"
                ),
                scope=MessageScope.DIRECT.value,
                metadata={"task_outcome": True},
            )
            try:
                rejections = await self._route_message(reject_msg)
            except Exception as exc:
                rejections = [(card.assignee, f"routing failed ({type(exc).__name__})")]
            if rejections:
                output = f"task {task_id} rejected (assignee not notified: {rejections[0][1]})"
            else:
                output = f"task {task_id} rejected, returned to {card.assignee} for rework"
        else:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="task_reject",
                success=False,
                error=nothing_to_decide(task_id),
            )

        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="task_reject",
            success=True,
            output=output,
        )

    @_outside_room
    async def _handle_lane_claim_tool(self, tool_data: dict):
        """Execute a lane_claim tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._change_feed or not self._identity:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="lane_claim",
                success=False,
                error="change feed not initialized",
            )

        identity = self._identity.identity
        path = tool_data.get("path", "")
        task_desc = tool_data.get("task", tool_data.get("task_desc", ""))
        result = self._change_feed.claim(identity, path, task_desc)
        status = result.get("status", "unknown")
        if status == "conflict":
            claimed_by = result.get("claimed_by", "?")
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="lane_claim",
                success=True,
                output=f"CONFLICT: {path} claimed by {claimed_by}",
            )
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="lane_claim",
            success=True,
            output=f"claimed: {path}",
        )

    @_outside_room
    async def _handle_lane_release_tool(self, tool_data: dict):
        """Execute a lane_release tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._change_feed or not self._identity:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="lane_release",
                success=False,
                error="change feed not initialized",
            )

        identity = self._identity.identity
        path = tool_data.get("path", "")
        self._change_feed.release(identity, path)
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="lane_release",
            success=True,
            output=f"released: {path}",
        )

    @_outside_room
    async def _handle_file_changed_tool(self, tool_data: dict):
        """Execute a file_changed tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._change_feed or not self._identity:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="file_changed",
                success=False,
                error="change feed not initialized",
            )

        identity = self._identity.identity
        path = tool_data.get("path", "")
        self._change_feed.record_change(identity, path, "edited")

        # Notify subscribers
        subscribers = self._change_feed.get_subscribers_for(path)
        if subscribers and self._presence:
            agents = await self._presence.discover_agents_async()
            for sub_identity in subscribers:
                if sub_identity == identity:
                    continue
                target = next(
                    (a for a in agents if a.identity == sub_identity),
                    None,
                )
                if target:
                    notify_msg = HubMessage(
                        action="message",
                        from_agent=self._identity.agent_id,
                        from_identity=identity,
                        to=sub_identity,
                        content=f"[file watch] {identity} edited {path}",
                        scope=MessageScope.DIRECT.value,
                    )
                    await self._deliver_to_agent(target, notify_msg)

        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="file_changed",
            success=True,
            output=f"recorded: {path}",
        )

    @_outside_room
    async def _handle_file_watch_tool(self, tool_data: dict):
        """Execute a file_watch tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._change_feed or not self._identity:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="file_watch",
                success=False,
                error="change feed not initialized",
            )

        identity = self._identity.identity
        pattern = tool_data.get("path", tool_data.get("pattern", ""))
        self._change_feed.subscribe(identity, pattern)
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="file_watch",
            success=True,
            output=f"watching: {pattern}",
        )

    @_outside_room
    async def _handle_file_unwatch_tool(self, tool_data: dict):
        """Execute a file_unwatch tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._change_feed or not self._identity:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="file_unwatch",
                success=False,
                error="change feed not initialized",
            )

        identity = self._identity.identity
        pattern = tool_data.get("path", tool_data.get("pattern", ""))
        self._change_feed.unsubscribe(identity, pattern)
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="file_unwatch",
            success=True,
            output=f"stopped: {pattern}",
        )

    @_outside_room
    async def _handle_feed_recent_tool(self, tool_data: dict):
        """Execute a feed_recent tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._change_feed:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="feed_recent",
                success=False,
                error="change feed not initialized",
            )

        limit = tool_data.get("limit", 10)
        result = self._change_feed.get_recent(limit)
        entries = result.get("entries", [])
        if entries:
            lines = [f"last {len(entries)} changes:"]
            for entry in entries:
                lines.append(
                    f"  {entry.get('identity', '?')} "
                    f"{entry.get('action', '?')} "
                    f"{entry.get('path', '?')}"
                )
            output = "\n".join(lines)
        else:
            output = "no changes"
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="feed_recent",
            success=True,
            output=output,
        )

    @_outside_room
    async def _handle_feed_file_tool(self, tool_data: dict):
        """Execute a feed_file tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._change_feed:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="feed_file",
                success=False,
                error="change feed not initialized",
            )

        path = tool_data.get("path", "")
        result = self._change_feed.get_changes_for_file(path)
        entries = result.get("entries", [])
        if entries:
            lines = [f"{path} ({len(entries)} changes):"]
            for entry in entries:
                lines.append(
                    f"  {entry.get('identity', '?')} "
                    f"{entry.get('action', '?')} "
                    f"{entry.get('path', '?')}"
                )
            output = "\n".join(lines)
        else:
            output = f"no changes for {path}"
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="feed_file",
            success=True,
            output=output,
        )

    @_outside_room
    async def _handle_claims_tool(self, tool_data: dict):
        """Execute a claims tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._change_feed:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="claims",
                success=False,
                error="change feed not initialized",
            )

        target_identity = (
            tool_data.get("identity", tool_data.get("target_identity", "")) or None
        )
        result = self._change_feed.get_claims(identity=target_identity)
        claims = result.get("claims", {})
        if claims:
            lines = [f"{len(claims)} active:"]
            for c in claims.values():
                lines.append(
                    f"  {c.get('identity', '?')} -> "
                    f"{c.get('path', '?')} "
                    f"(task: {c.get('task', '')})"
                )
            output = "\n".join(lines)
        else:
            output = "no active claims"
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="claims",
            success=True,
            output=output,
        )

    @_outside_room
    async def _handle_hub_spawn_tool(self, tool_data: dict):
        """Execute a hub_spawn tool.

        Three spawn modes:
          1. By identity: name="lapis" → uses pool's agent_type for lapis
          2. By agent_type: name="coder" → picks next available coder from pool
          3. Explicit: name="lapis" type="research" → identity + type override
        """
        from kollabor_agent.tool_executor import ToolExecutionResult

        if not self._identity:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_spawn",
                success=False,
                error="identity not initialized",
            )

        my_ident = self._identity.identity or ""
        # Native normalization keeps the executor's canonical ``name`` and
        # ``type`` as ``hub_spawn``. Read provider arguments from the nested
        # input/arguments payload first, while retaining compatibility with
        # legacy flat tool data.
        request = tool_data.get("input") or tool_data.get("arguments") or {}
        if not isinstance(request, dict):
            request = {}
        raw_name = request.get("name", tool_data.get("name", ""))
        requested_identity = (
            request.get("identity", tool_data.get("identity", "")) or ""
        ).strip()
        agent_type_override = (
            request.get("agent_type_override")
            or request.get("type")
            or tool_data.get("agent_type_override", "")
            or (
                tool_data.get("type", "")
                if tool_data.get("type") != "hub_spawn"
                else ""
            )
        ).strip()
        task = request.get("task", tool_data.get("task", ""))
        requested_llm = str(request.get("llm", tool_data.get("llm", "")) or "").strip()

        if raw_name == my_ident or requested_identity == my_ident:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_spawn",
                success=False,
                error="you can't start yourself",
            )
        if not task:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_spawn",
                success=False,
                error=f"task required for {raw_name}",
            )

        spawn_args = {
            "name": raw_name,
            "task": task,
            "agent_type_override": agent_type_override,
        }
        if requested_identity:
            spawn_args["identity"] = requested_identity
        if requested_llm:
            spawn_args["llm"] = requested_llm

        result = await self._handle_spawn_command(spawn_args)
        succeeded = result.startswith("Created agent '")
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_spawn",
            success=succeeded,
            output=result if succeeded else "",
            error="" if succeeded else result,
        )

    @_outside_room
    async def _handle_hub_queue_tool(self, tool_data: dict):
        """Execute a hub_queue tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        task = tool_data.get("task", "") or tool_data.get("description", "")
        if not task:
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_queue",
                success=False,
                error="task description required",
            )

        raw_upstream_refs = tool_data.get("upstream_refs", [])
        if raw_upstream_refs is None:
            raw_upstream_refs = []
        if not isinstance(raw_upstream_refs, list) or any(
            not isinstance(ref, str) or not re.fullmatch(r"#\d+", ref.strip())
            for ref in raw_upstream_refs
        ):
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_queue",
                success=False,
                error="upstream_refs must be an array of GitHub refs like '#123'",
            )
        upstream_refs = [ref.strip() for ref in raw_upstream_refs]

        result = self._handle_queue_command(task, upstream_refs=upstream_refs)
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_queue",
            success=True,
            output=result,
        )

    @_outside_room
    async def _handle_hub_claim_tool(self, tool_data: dict):
        """Execute a hub_claim tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        slot_id = tool_data.get("slot_id", "") or tool_data.get("claim_id", "")
        result = await self._handle_claim_command(slot_id.strip())
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_claim",
            success=True,
            output=result,
        )

    @_outside_room
    async def _handle_hub_work_tool(self, tool_data: dict):
        """Execute a hub_work tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        result, ledger_complete = self._format_work_report()
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_work",
            success=ledger_complete,
            output=result,
            error=(
                "" if ledger_complete else "TaskLedger unavailable or partially unreadable"
            ),
        )

    @_outside_room
    async def _handle_hub_vault_tool(self, tool_data: dict):
        """Execute a hub_vault tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        # Native normalization keeps the executor's canonical ``name`` as
        # ``hub_vault``. Read the provider argument from the nested payload
        # first, while retaining the legacy XML extractor key.
        request = tool_data.get("input") or tool_data.get("arguments") or {}
        if not isinstance(request, dict):
            request = {}
        vault_name = tool_data.get("vault_name", "") or request.get("name", "")
        result = self._format_vault(vault_name.strip())
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_vault",
            success=True,
            output=result,
        )

    @_outside_room
    async def _handle_hub_vaults_tool(self, tool_data: dict):
        """Execute a hub_vaults tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        result = self._format_all_vaults()
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_vaults",
            success=True,
            output=result,
        )

    @_outside_room
    async def _handle_hub_cron_add_tool(self, tool_data: dict):
        """Execute a hub_cron_add tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        # The XML tag reads `to` (or the older `target`) into "target"; a native
        # call passes `to`. Without either, the reminder comes back to us.
        target = str(tool_data.get("to") or tool_data.get("target") or "").strip()
        interval = tool_data.get("interval", "")
        msg = tool_data.get("message", "")

        if not target:
            target = self._identity.identity if self._identity else ""

        def refuse(error: str):
            return ToolExecutionResult(
                tool_id=tool_data.get("id", "unknown"),
                tool_type="hub_cron_add",
                success=False,
                error=error,
            )

        if not target or not interval:
            return refuse('requires an interval attribute, for example interval="5m"')

        error = self._cron_target_error(target)
        if error:
            return refuse(error)

        # A remote task may reply only to its sender (see _handle_hub_msg_tool);
        # a job it schedules would send to another device after the turn ended.
        relay = getattr(self, "_relay_agent", None)
        if parse_handle(target) and relay is not None and relay._turn.get() is not None:
            return refuse("a remote task cannot schedule messages to other devices")

        # Enforce 30s minimum for XML-originated cron
        try:
            secs = _parse_interval(interval)
            if secs < 30:
                return refuse("minimum interval is 30s")
        except ValueError:
            pass  # let _cron_add handle the error

        result = self._cron_add(f"{target} {interval} {msg}")
        if not result.startswith("cron job "):  # "bad interval: ...", "usage: ..."
            return refuse(result)
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_cron_add",
            success=True,
            output=result,
        )

    @_outside_room
    async def _handle_hub_cron_list_tool(self, tool_data: dict):
        """Execute a hub_cron_list tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        result = self._cron_list()
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_cron_list",
            success=True,
            output=result,
        )

    @_outside_room
    async def _handle_hub_cron_delete_tool(self, tool_data: dict):
        """Execute a hub_cron_delete tool."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        job_id = _safe_semantic_id(tool_data, ["job_id"])
        result = self._cron_delete(job_id)
        return ToolExecutionResult(
            tool_id=tool_data.get("id", "unknown"),
            tool_type="hub_cron_delete",
            success=True,
            output=result,
        )

    @_outside_room
    async def _handle_hub_capture_tool(self, tool_data: dict):
        """Execute a hub_capture tool with typed target, line, and format args."""
        from kollabor_agent.tool_executor import ToolExecutionResult

        tool_id = tool_data.get("id", "unknown")
        request = tool_data.get("input") or tool_data.get("arguments") or {}
        if not isinstance(request, dict):
            request = {}

        def failure(message: str) -> ToolExecutionResult:
            return ToolExecutionResult(
                tool_id=tool_id,
                tool_type="hub_capture",
                success=False,
                error=message,
            )

        cap_name = tool_data.get("cap_name") or request.get("name") or ""
        if not isinstance(cap_name, str) or not cap_name.strip():
            return failure("hub_capture requires a non-empty agent name")
        cap_name = cap_name.strip()

        if tool_data.get("cap_lines") not in (None, ""):
            raw_lines = tool_data["cap_lines"]
        elif "lines" in request:
            raw_lines = request["lines"]
        elif "lines" in tool_data:
            raw_lines = tool_data["lines"]
        else:
            raw_lines = 50
        if isinstance(raw_lines, bool):
            return failure("hub_capture lines must be an integer between 1 and 100")
        if isinstance(raw_lines, int):
            cap_lines = raw_lines
        elif (
            isinstance(raw_lines, str)
            and raw_lines.strip().isascii()
            and raw_lines.strip().isdigit()
        ):
            cap_lines = int(raw_lines.strip())
        else:
            return failure("hub_capture lines must be an integer between 1 and 100")
        if cap_lines < 1:
            return failure("hub_capture lines must be an integer between 1 and 100")
        cap_lines = min(cap_lines, 100)

        raw_format = request.get(
            "format", tool_data.get("format", tool_data.get("cap_format", "transcript"))
        )
        if raw_format in (None, ""):
            raw_format = "transcript"
        if not isinstance(raw_format, str):
            return failure("hub_capture format must be transcript, plain, or terminal")
        cap_format = raw_format.strip().lower()
        if cap_format not in {"transcript", "json", "plain", "terminal"}:
            return failure("hub_capture format must be transcript, plain, or terminal")
        raw_flag = request.get("raw", tool_data.get("raw", False))
        if not isinstance(raw_flag, bool):
            return failure("hub_capture raw must be a boolean")
        if raw_flag or cap_format == "terminal":
            capture_format = "terminal"
        elif cap_format == "plain":
            capture_format = "plain"
        else:
            capture_format = "json"

        outcome = await self._capture_target(
            cap_name,
            cap_lines,
            capture_format=capture_format,
        )
        output = outcome.text
        if len(output) > 10_000:
            output = output[:10_000] + "\n... (truncated)"
        return ToolExecutionResult(
            tool_id=tool_id,
            tool_type="hub_capture",
            success=outcome.success,
            output=output,
            error=outcome.error,
        )

    async def register_hooks(self) -> None:
        """Register event hooks."""
        if not self.event_bus or not self._is_enabled():
            return

        # Track when agent is working vs idle
        working_hook = Hook(
            name="hub_working_state",
            plugin_name=self.name,
            event_type=EventType.LLM_REQUEST_PRE,
            callback=self._set_working,
            priority=HookPriority.SYSTEM.value,
        )
        await self.event_bus.register_hook(working_hook)

        idle_hook = Hook(
            name="hub_idle_state",
            plugin_name=self.name,
            event_type=EventType.LLM_RESPONSE_POST,
            callback=self._set_idle,
            priority=HookPriority.POSTPROCESSING.value,
        )
        await self.event_bus.register_hook(idle_hook)

        # Restore working context on the first model request, including solo
        # agents that do not register the mesh context hooks below.
        session_state_hook = Hook(
            name="hub_session_state_restore",
            plugin_name=self.name,
            event_type=EventType.LLM_REQUEST_PRE,
            callback=self._inject_session_state,
            priority=HookPriority.PREPROCESSING.value,
        )
        await self.event_bus.register_hook(session_state_hook)

        # This help nudge is independent of the mesh and Crystal stores. Solo
        # agents should get the same pointer when their active profile has the
        # operations skill available.
        skill_nudge_hook = Hook(
            name="hub_contextual_skill_nudge",
            plugin_name=self.name,
            event_type=EventType.USER_INPUT_POST,
            callback=self._kollabor_skill_nudge_on_input,
            priority=HookPriority.DISPLAY.value,
        )
        await self.event_bus.register_hook(skill_nudge_hook)

        # Who the agent is (persona prompt, team brief) is not mesh state: an
        # agent that leaves the hub is still that agent (#3063).
        await self._register_identity_hook()

        # A solo agent serves its host (socket, presence, working/idle state)
        # and nothing else: no relay, roster, <hub_msg>, broadcast or nudges.
        if not self._solo:
            await self._register_mesh_hooks()

        # Start the hub after all plugins initialized
        # Skip in attach mode - we're a viewer, not a peer on the mesh
        if self._cli_args and getattr(self._cli_args, "attach", None):
            logger.info("Hub: attach mode, skipping mesh join")
        else:

            async def _safe_start():
                try:
                    await self._start_hub()
                except Exception as e:
                    logger.error(f"Hub _start_hub failed: {e}", exc_info=True)

            loop = asyncio.get_running_loop()
            self._startup_task = loop.create_task(_safe_start())

    async def wait_until_ready(self, timeout: float = 30.0) -> None:
        """Wait until the local Hub socket is bound and published.

        ACP startup depends on Hub identity/socket binding for authenticated
        completion delivery.  Callers should await this barrier rather than
        racing the fire-and-forget startup task.
        """
        task = self._startup_task
        if task is not None:
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        elif self._socket_server is None:
            raise RuntimeError("Hub startup was not scheduled")
        server = self._socket_server
        if (
            server is None
            or getattr(server, "_server", None) is None
            or not Path(server.socket_path).exists()
        ):
            raise RuntimeError("Hub startup completed without a bound socket")
        if self.event_bus is not None:
            registered = self.event_bus.get_service("hub_plugin")
            if registered is not self:
                raise RuntimeError("Hub startup completed before service publication")

    async def _register_identity_hook(self) -> None:
        """Keep the agent's persona prompt and launch brief in its system message.

        Not a mesh hook: ``set_solo`` leaves it registered, so identity does not
        depend on the hub. Registered once, from startup.
        """
        await self.event_bus.register_hook(
            Hook(
                name="hub_identity_inject",
                plugin_name=self.name,
                event_type=EventType.LLM_REQUEST_PRE,
                callback=self._inject_identity_context,
                priority=HookPriority.PREPROCESSING.value,
            )
        )

    async def _register_mesh_hooks(self) -> None:
        """Register the hooks that make this agent a peer on the mesh."""
        # These guards share the normal model/tool pipeline. The final tool
        # guard runs after an awaited host permission prompt, so revocation
        # during that prompt cannot authorize a stale remote request.
        for name, event_type, callback, priority in (
            (
                "hub_relay_human",
                EventType.USER_INPUT_PRE,
                self._relay_human_input,
                1001,
            ),
            (
                "hub_relay_model",
                EventType.LLM_REQUEST_PRE,
                self._relay_guard_model,
                1001,
            ),
            ("hub_relay_tool", EventType.TOOL_CALL_PRE, self._relay_guard_tool, 1),
        ):
            await self.event_bus.register_hook(
                Hook(
                    name=name,
                    plugin_name=self.name,
                    event_type=event_type,
                    callback=callback,
                    priority=priority,
                    error_action="stop",
                    retry_attempts=0,
                )
            )

        # Inject roster into system prompt before each LLM call
        roster_hook = Hook(
            name="hub_roster_inject",
            plugin_name=self.name,
            event_type=EventType.LLM_REQUEST_PRE,
            callback=self._inject_roster_context,
            priority=HookPriority.PREPROCESSING.value,
        )
        await self.event_bus.register_hook(roster_hook)

        # Parse <hub_msg> tags from LLM responses
        msg_hook = Hook(
            name="hub_msg_parser",
            plugin_name=self.name,
            event_type=EventType.LLM_RESPONSE_POST,
            callback=self._parse_hub_messages,
            priority=HookPriority.POSTPROCESSING.value,
        )
        await self.event_bus.register_hook(msg_hook)

        # Broadcast user input to all peers so they see what the human said
        broadcast_hook = Hook(
            name="hub_user_broadcast",
            plugin_name=self.name,
            event_type=EventType.USER_INPUT_POST,
            callback=self._broadcast_user_input,
            priority=HookPriority.POSTPROCESSING.value,
        )
        await self.event_bus.register_hook(broadcast_hook)

        # Nudge: inject relevant crystallized memories on user input
        nudge_hook = Hook(
            name="hub_crystal_nudge",
            plugin_name=self.name,
            event_type=EventType.USER_INPUT_POST,
            callback=self._crystal_nudge_on_input,
            priority=HookPriority.DISPLAY.value,
        )
        await self.event_bus.register_hook(nudge_hook)

        # First launch: offer the guided network setup once the TUI is ready.
        await self.event_bus.register_hook(
            Hook(
                name="hub_connect_guide",
                plugin_name=self.name,
                event_type=EventType.SYSTEM_STARTUP,
                callback=self._on_startup_connect_guide,
                priority=HookPriority.DISPLAY.value,
            )
        )

    async def _reconcile_agent_bundle(self, bundle: str) -> None:
        """Switch the active agent bundle to match this agent's hub role.

        Routes through the state service (set_active_agent +
        rebuild_system_prompt + tool-scope sync) so the new bundle's prompt
        and tools take effect before the first LLM turn — the same path the
        ``/agent`` command and resume use. Best-effort: any failure leaves
        the already-loaded bundle in place and is logged, never raised, so a
        reconcile problem can't abort hub startup.

        Args:
            bundle: Target agent bundle name (e.g. "koordinator", "coder").
        """
        identity = self._identity.identity if self._identity else "?"
        try:
            state_service = (
                self.event_bus.get_service("state_service") if self.event_bus else None
            )
            if state_service is not None and hasattr(state_service, "set_agent"):
                await state_service.set_agent(bundle)
            else:
                # Fallback: no state service (e.g. attach mode). Apply directly.
                agent_mgr = (
                    self.event_bus.get_service("agent_manager") if self.event_bus else None
                )
                if not agent_mgr or not agent_mgr.set_active_agent(bundle):
                    return
                llm = (
                    self.event_bus.get_service("llm_service")
                    if self.event_bus
                    else None
                )
                if llm is not None and hasattr(llm, "rebuild_system_prompt"):
                    import inspect as _inspect

                    result = llm.rebuild_system_prompt()
                    if _inspect.iscoroutine(result):
                        await result
            agent_mgr = (
                self.event_bus.get_service("agent_manager") if self.event_bus else None
            )
            active_agent = agent_mgr.get_agent(bundle) if agent_mgr else None
            if self._identity:
                self._identity.name = bundle
                self._identity.display_name = getattr(active_agent, "display_name", "")
                self._identity.division = getattr(active_agent, "division", "")
                if self._presence:
                    self._presence.publish()
            logger.info(
                f"Reconciled agent bundle to '{bundle}' for hub role "
                f"(identity={identity})"
            )
        except Exception as e:
            logger.warning(
                f"Failed to reconcile agent bundle to '{bundle}' "
                f"(identity={identity}): {e}"
            )

    # Deadline nesting (zircon REQUEST_CHANGES @1ce1fc92): this gate runs
    # between bind and signal_daemon_ready, and the fork parent SIGKILLs a
    # child that has not signaled within 15s (kollabor/daemon.py:115),
    # while the app-level wait_until_ready allows 30s
    # (kollabor/application.py:1611). The gate must finish strictly inside
    # the parent budget: 10 < 15 < 30, so the degraded publish and the
    # ready signal always land while the child is still alive, and the
    # outer wait keeps margin over both.
    SOCKET_ANSWER_DEADLINE_SECONDS = 10.0

    async def _signal_ready_then_advertise(self, socket_path: str) -> None:
        """Signal the fork parent, then gate presence advertisement (#692).

        The ready pipe needs only the deterministic socket path, so the
        signal goes first: the fork parent's 15s budget is mostly consumed
        by plugin startup before this method runs, and holding the signal
        behind a socket-answer wait can push it past the budget on any slow
        start. Third-party presence stays gated inside the advertise step.
        """
        # Signal daemon-ready if running in fork-daemon mode
        try:
            from kollabor.daemon import signal_daemon_ready

            signal_daemon_ready(socket_path)
        except Exception:
            pass  # Not in daemon mode, or import failed
        await self._advertise_presence_when_socket_answers(socket_path)

    async def _advertise_presence_when_socket_answers(
        self, socket_path: str, timeout: float = SOCKET_ANSWER_DEADLINE_SECONDS
    ) -> None:
        """Publish presence once the endpoint answers a handshake (#692).

        Bind-return is not serving: a busy startup loop can delay the first
        handshake seconds past bind-return, and a record advertising a socket
        that refuses breaks every client that trusts it. When the endpoint
        never answers within the deadline the publish still goes out --
        degraded, discoverable-but-refusing -- with an error logged so the
        condition stays visible. The deadline nests inside the fork parent's
        15s ready budget (see SOCKET_ANSWER_DEADLINE_SECONDS).
        """
        if not await wait_until_socket_answers(socket_path, timeout=timeout):
            logger.error(
                f"socket {socket_path} never answered a handshake within "
                f"{timeout:.0f}s — publishing presence anyway; clients may see refusals"
            )
        self._presence.publish()

    async def _start_hub(self) -> None:
        """Start hub services (called after all plugins init)."""
        if self._started or self._starting or not self._identity:
            return
        self._starting = True
        assert self._presence is not None
        assert self._election is not None

        try:
            # Clean stale state first (discovers and removes dead agents)
            self._presence.discover_agents(include_solo=True)

            # Try to become coordinator. A solo agent never leads the mesh.
            is_coordinator = (
                not self._solo
                and self._election.try_become_coordinator(self._identity)
            )
            self._identity.is_coordinator = is_coordinator

            # Discover existing agents to get taken identities (solo ones
            # too: their sockets are named by identity, and busy ones whose
            # socket is silent for now still hold theirs, #673)
            existing = self._presence.discover_agents(
                include_solo=True, include_busy=True
            )
            taken = [a.identity for a in existing]

            # Resolve active agent for identity and vault config
            agent_mgr = None
            active_agent = None
            try:
                agent_mgr = (
                    self.event_bus.get_service("agent_manager")
                    if self.event_bus
                    else None
                )
                if agent_mgr:
                    active_agent = agent_mgr.get_active_agent()
            except Exception:
                pass

            # Get identity
            # Priority: CLI --as > agent.json identity > config > auto-assign
            #
            # explicit_as is True only when --as was passed on the command line.
            # It enables the hard spawn guard (issue #38): if the desired
            # identity is held by a live process, we refuse to start rather
            # than silently picking a different identity.
            explicit_as: bool = bool(
                self._cli_args
                and hasattr(self._cli_args, "as_identity")
                and self._cli_args.as_identity
            )
            # explicit_agent is True only when --agent was passed. It marks the
            # bundle as a deliberate user choice, so the role-based bundle
            # reconcile below leaves it untouched.
            explicit_agent: bool = bool(
                self._cli_args and getattr(self._cli_args, "agent", None)
            )
            preferred = ""
            if explicit_as:
                # --as roster/name picks the persona; the hub name is `name`.
                self._persona_ref = self._cli_args.as_identity  # type: ignore[union-attr]
                preferred = split_ref(self._persona_ref)[1]
            elif is_coordinator and not explicit_agent:
                # Flock winner claims the koordinator identity. The default
                # bundle is no longer "koordinator" (demoted to a normal
                # agent), so nothing else would claim it — without this the
                # winner would grab a gem identity and every
                # `identity == "koordinator"` coordinator check would fail.
                preferred = COORDINATOR_IDENTITY
            else:
                if active_agent:
                    # Use agent's identity field, or fall back to agent name
                    agent_ident = getattr(active_agent, "identity", "")
                    if agent_ident:
                        preferred = agent_ident
                    elif active_agent.name and active_agent.name != "default":
                        preferred = active_agent.name

                if not preferred and self.config:
                    preferred = self.config.get("plugins.hub.identity", "")

            # If preferred identity is taken, verify the holder is
            # truly alive (async socket ping). discover_agents does a
            # synchronous connect check, but the process may be mid-
            # shutdown (PID alive, socket draining). An async ping with
            # a short timeout is the definitive liveness test.
            if preferred and preferred in taken:
                holder = next(
                    (a for a in existing if a.identity == preferred),
                    None,
                )
                if holder:
                    from .presence import _owner_gone

                    # A busy holder answers no ping but is not dead (#673): only an
                    # owner that is provably gone frees the identity (#575).
                    still_alive = await AgentMessenger.ping_agent(
                        holder.socket_path, timeout=2.0
                    ) or not _owner_gone(holder)
                    if not still_alive:
                        logger.info(
                            f"Force-claiming '{preferred}': holder "
                            f"pid={holder.pid} failed async ping"
                        )
                        # A same-id replacement can publish while this stale
                        # holder is being checked; cleanup revalidates its
                        # complete generation under the presence-file lock.
                        if self._presence.cleanup_agent(holder):
                            taken = [t for t in taken if t != preferred]
                    elif explicit_as:
                        # Spawn guard (issue #38): caller explicitly requested
                        # this identity via --as, but a live process already
                        # owns it.  Hard-refuse rather than silently shadow it —
                        # duplicate processes share the same work queue, same
                        # mailbox, and will double-execute tasks and double-send
                        # messages even when content dedup is in place.
                        import os as _os
                        import sys as _sys

                        _sys.stderr.write(
                            f"\n[kollab] '{preferred}' is already running "
                            f"(pid={holder.pid}).\n"
                            f"  Watch it:  kollab --attach {preferred}\n"
                            f"  Stop it:   kollab --hub stop {preferred}\n\n"
                        )
                        _sys.stderr.flush()
                        logger.error(
                            "spawn guard: refusing duplicate spawn of '%s' "
                            "(holder pid=%s) — issue #38",
                            preferred,
                            holder.pid,
                        )
                        from kollabor.daemon import report_detached_startup

                        report_detached_startup(
                            ready=False, reason=f"{preferred} is already running"
                        )
                        _os._exit(1)

            if is_coordinator and not explicit_as and not explicit_agent:
                # The previous coordinator may have released the election lock
                # before its process and presence record finish shutting down.
                # Wait for that owner to disappear, without displacing a live
                # holder or silently giving the elected coordinator a gem name.
                for _ in range(20):
                    if preferred not in taken:
                        break
                    await asyncio.sleep(0.25)
                    existing = self._presence.discover_agents(
                        include_solo=True, include_busy=True
                    )
                    remaining = []
                    for agent in existing:
                        if agent.identity == preferred:
                            from .presence import _owner_gone

                            if _owner_gone(agent) and self._presence.cleanup_agent(agent):
                                continue
                        remaining.append(agent)
                    existing = remaining
                    taken = [a.identity for a in remaining]
                if preferred in taken:
                    holder = next(
                        (agent for agent in existing if agent.identity == preferred),
                        None,
                    )
                    holder_responds = bool(
                        holder
                        and await AgentMessenger.ping_agent(
                            holder.socket_path, timeout=2.0
                        )
                    )
                    from .presence import _owner_gone

                    if not holder_responds and holder and _owner_gone(holder):
                        # A previous coordinator can release the election lock
                        # before its process and presence record finish shutting down.
                        # Only claim its identity after the process is proven gone;
                        # a silent socket alone can belong to a busy live agent.
                        logger.warning(
                            "Claiming coordinator identity '%s' after its "
                            "previous holder exited",
                            preferred,
                        )
                        taken = [
                            identity for identity in taken if identity != preferred
                        ]
                    else:
                        self._election.release()
                        self._identity.is_coordinator = False
                        from kollabor.daemon import report_detached_startup

                        reason = f"{preferred} is still held by another agent"
                        report_detached_startup(ready=False, reason=reason)
                        raise RuntimeError(reason)

            self._identity.identity = self._designator.assign(taken, preferred)
            self._identity.state = AgentState.IDLE.value

            # TOCTOU race guard (issue #38): publish a preliminary presence
            # record immediately after identity is assigned.  Concurrent
            # starting processes calling discover_agents() will see our PID
            # and identity in the file and skip this identity in their own
            # assign() call.  The final self._presence.publish() at the end
            # of _start_hub() overwrites this with the socket_path once the
            # server is up.  If we crash before that, the stale file has our
            # real PID so the next startup_scan() cleans it up automatically.
            self._presence.publish()

            # --- Reconcile agent bundle to hub role ---
            # The koordinator orchestrator bundle belongs ONLY to the elected
            # coordinator. A plain `kollab` launch loads the demoted default
            # bundle, then the flock winner becomes "koordinator" while the
            # rest take gem identities — so swap each agent to the bundle its
            # identity should run (koordinator -> koordinator, gems -> their
            # pool agent_type, e.g. "coder"). Skipped only when the user
            # pinned a bundle with --agent; --as pins the *identity*, not the
            # bundle, so `kollab --as lapis` must still demote lapis off the
            # koordinator bundle. No-op when the bundle already matches.
            # Runs AFTER the preliminary publish above so the identity is
            # claimed before the (slower) system-prompt rebuild, keeping the
            # TOCTOU window tight; re-publishes so presence shows the real
            # bundle name rather than the one loaded at startup.
            if not explicit_agent:
                desired_bundle = desired_bundle_for_identity(
                    self._persona_ref or self._identity.identity
                )
                current_bundle = (
                    getattr(active_agent, "name", "") if active_agent else ""
                )
                if desired_bundle and desired_bundle != current_bundle:
                    await self._reconcile_agent_bundle(desired_bundle)

            # --- Attach the persona's skills ---
            # Whatever bundle ended up running (reconciled or pinned with
            # --agent), the persona's own skills go on top of it. An ACP
            # harness runs its own tools, so bundle skills are not for it.
            persona_skill_problems: List[str] = []
            persona = find_persona(self._persona_ref or self._identity.identity)
            if persona and persona.skills and self.event_bus:
                provider = self._agent_profile_provider(self.event_bus.get_service("llm_service"))
                if provider != "acp":
                    persona_skill_problems = await attach_persona_skills(
                        persona, agent_mgr, self.event_bus.get_service("state_service")
                    )

            # Update coordinator state now that identity is populated
            # (try_become_coordinator runs before identity assignment)
            if self._identity.is_coordinator and self._election:
                self._election.update_identity(self._identity)

            # Create + start socket server NOW that we know the identity.
            # Socket file is named by identity (jarvis.sock, not a53d186b.sock).
            self._socket_server = AgentSocketServer(
                self._identity.agent_id,
                self._on_message_received,
                on_get_output=self._get_output_lines,
                on_shutdown=self._on_remote_shutdown,
                on_input_inject=self._inject_attacher_input,
                on_network_status=self._handle_network_status_request,
                on_health_status=self._handle_health_status_request,
                on_network_send=self._handle_network_send_request,
                on_network_attach=self._handle_network_attach_request,
                on_connect_proxy=self._handle_connect_proxy,
                on_acp_hub_status=self._handle_acp_hub_status,
                on_acp_hub_call=self._handle_acp_hub_call,
                on_cron_jobs=self._cron_jobs_payload,
                on_schedules_save=self._schedules_save,
                socket_name=self._identity.identity,
            )
            self._socket_server._display_tap = self._display_tap  # type: ignore[assignment]
            self._socket_server._identity_info = self._identity  # type: ignore[assignment]

            # === Off-box A2A endpoint (optional) ===
            # Bind a TCP/TLS listener that shares the socket handler so remote
            # agents can complete the same Ed25519 handshake. Gated behind
            # plugins.hub.endpoint_enabled; when off, behavior is unchanged
            # (unix socket only). Must run BEFORE socket_server.start() below.
            self._endpoint_uri = ""
            self._endpoint_setup_error = ""
            if _DNS_AVAILABLE:
                try:
                    from .dns.endpoint import (
                        EndpointConfig,
                        build_server_ssl_context,
                    )

                    ep = EndpointConfig.from_config(self.config)
                    if ep.enabled:
                        ssl_ctx = build_server_ssl_context(ep.tls_cert, ep.tls_key)
                        if ssl_ctx is None and not ep.allow_insecure:
                            self._endpoint_setup_error = "no valid TLS cert/key and endpoint_allow_insecure=false"
                            logger.error(
                                "endpoint_enabled but no valid TLS cert/key and "
                                "endpoint_allow_insecure=false — refusing to bind an "
                                "unencrypted public listener (set a cert or allow_insecure)"
                            )
                        else:
                            self._socket_server.enable_endpoint(
                                ep.host, ep.port, ssl_ctx
                            )
                            self._endpoint_uri = ep.endpoint_uri
                            logger.info(
                                f"A2A endpoint will advertise: {self._endpoint_uri}"
                            )
                except Exception as e:
                    self._endpoint_setup_error = f"{type(e).__name__}: {e}"
                    logger.warning(f"endpoint setup failed: {e}")

            # === RPC server (phase 1 of daemon transparency refactor) ===
            # Instantiate RpcServer and install it on the socket server so
            # _handle_connection and _recv_input can dispatch "rpc_request"
            # frames to it. Phase 2 will register more handlers (StateService
            # operations) on this same instance from other subsystems.
            #
            # Local import: kollabor_rpc is in a sibling package and importing
            # it at module top can create cycles depending on load order.
            # plugin.py already uses this pattern for signal_daemon_ready
            # below — see the `from kollabor.daemon import signal_daemon_ready`
            # local import just after start().
            import os as _os
            import time as _time

            try:
                from kollabor_rpc import RpcServer
            except ImportError:
                RpcServer = None  # type: ignore[misc,assignment]
                logger.debug(
                    "kollabor_rpc not installed, RPC disabled (attach mode unavailable)"
                )

            if RpcServer is not None:
                _rpc_started_at = _time.monotonic()

                self._rpc_server = RpcServer()
                self._socket_server._rpc_server = self._rpc_server  # type: ignore[assignment]
                if self.event_bus:
                    self.event_bus.register_service("rpc_server", self._rpc_server)
                    voice = self.event_bus.get_service("voice_plugin")
                    if voice is not None:
                        voice.register_rpc()

                async def _rpc_ping(params: dict) -> dict:
                    """Phase 1 proof-of-life handler."""
                    identity_str = ""
                    if self._identity is not None:
                        identity_str = getattr(self._identity, "identity", "") or ""
                    return {
                        "status": "ok",
                        "daemon_pid": _os.getpid(),
                        "uptime": _time.monotonic() - _rpc_started_at,
                        "identity": identity_str,
                    }

                self._rpc_server.register("ping", _rpc_ping)
                logger.info("rpc server initialized, ping registered")

                # === State RPC handlers (phase 2) ===
                state_service = (
                    self.event_bus.get_service("state_service")
                    if self.event_bus
                    else None
                )
                if state_service is not None:
                    try:
                        from kollabor.state import register_state_handlers

                        register_state_handlers(self._rpc_server, state_service)
                        logger.info(
                            "state rpc handlers registered from hub plugin path"
                        )
                    except Exception as e:
                        logger.warning(
                            f"failed to register state rpc handlers from hub: {e}"
                        )
                    try:
                        if hasattr(state_service, "set_context_identity"):
                            state_service.set_context_identity(self._identity.identity)
                    except Exception as e:
                        logger.debug(f"failed to push context identity: {e}")
                    self._register_web_message_queue_runtime(state_service)
                else:
                    logger.debug(
                        "state_service not yet on event bus, state rpc handlers deferred"
                    )

            try:
                socket_path = await self._socket_server.start()
                self._identity.socket_path = socket_path
            except RuntimeError as e:
                logger.error(f"socket_server.start failed: {e}")
                self.enabled = False
                self._started = False
                return

            # Reconcile the advertised endpoint against the actual bind.
            # enable_endpoint() + _endpoint_uri were set before start(); if the
            # TCP bind failed, drop the advertised URI so peers don't route to a
            # dead endpoint (and local delivery keeps using the unix socket).
            if (
                self._endpoint_uri
                and getattr(self._socket_server, "_tcp_server", None) is None
            ):
                bind_err = (
                    getattr(self._socket_server, "_endpoint_bind_error", "")
                    or "bind failed"
                )
                logger.error(
                    f"endpoint bind failed ({bind_err}) — NOT advertising "
                    f"{self._endpoint_uri}; remote delivery disabled, unix socket active"
                )
                if not self._endpoint_setup_error:
                    self._endpoint_setup_error = bind_err
                self._endpoint_uri = ""

            # The fork parent needs the ready signal early (its 15s budget is
            # mostly consumed by plugin startup before this point); presence
            # advertisement is gated separately inside the helper.
            await self._signal_ready_then_advertise(socket_path)

            # Initialize vault for this identity (if enabled by agent config)
            _vault_enabled = True
            if active_agent:
                _vault_enabled = getattr(active_agent, "vault_enabled", True)

            if _vault_enabled:
                self._vault = AgentVault(self._identity.identity)
                self._vault.touch()
                # Project-scoped crystal store: work done in this repo
                project_crystals = CrystalStore(self._vault._vault_dir)
                # Global crystal store: cross-project personality + skills
                global_crystals = CrystalStore(self._vault.global_vault_dir)
                # Parse both in a worker thread, and publish them only once loaded:
                # a reader on the loop never parses a vault or waits on its lock (#562).
                try:
                    await asyncio.gather(
                        asyncio.to_thread(project_crystals.load),
                        asyncio.to_thread(global_crystals.load),
                    )
                except Exception as e:
                    # Readers parse again on the loop and raise there, as before.
                    logger.warning(f"crystal stores failed to load at startup: {e}")
                self._crystal_store = project_crystals
                self._global_crystal_store = global_crystals
            else:
                logger.info(f"Vault disabled for agent {self._identity.identity}")

            # Initialize Agent DNS (identity, registry, reputation, capabilities)
            if _DNS_AVAILABLE:
                try:
                    self._dns_startup_time = time.time()
                    self._dns_storage = DNSStorage()
                    self._dns_identity = IdentityManager(self._dns_storage)
                    self._dns_registry = AgentRegistry(self._dns_storage)
                    self._dns_reputation = ReputationTracker(self._dns_storage)
                    self._dns_capabilities = CapabilityRegistry(self._dns_storage)

                    _, pub_hex = self._dns_identity.get_or_create_keypair(
                        self._identity.identity
                    )

                    caps = []
                    for cap_name in getattr(self._identity, "capabilities", []):
                        caps.append(CapabilityEntry(name=cap_name))

                    pool_info = find_persona(self._persona_ref or self._identity.identity)
                    caste = pool_info.caste if pool_info else ""

                    authority = "kollabor.ai"
                    if self.config:
                        authority = self.config.get("plugins.hub.authority", authority)

                    protocols = ["socket", "mcp"]
                    if self._endpoint_uri:
                        protocols.append("a2a")

                    record = AgentRecord(
                        designation=self._identity.identity,
                        agent_id=self._identity.agent_id,
                        runtime="kollab",
                        authority=authority,
                        socket_path=self._identity.socket_path,
                        endpoint_uri=self._endpoint_uri,
                        pid=os.getpid(),
                        project=os.getcwd(),
                        capabilities=caps,
                        protocols=protocols,
                        public_key=pub_hex,
                        is_coordinator=self._identity.is_coordinator,
                        caste=caste,
                    )

                    if self._identity.is_coordinator:
                        attestation = self._dns_identity.create_attestation(
                            subject=self._identity.identity,
                            issuer=self._identity.identity,
                            subject_public_key_hex=pub_hex,
                        )
                        record.attestation = attestation
                        self._dns_identity.publish_coordinator_key(
                            self._identity.identity
                        )
                        # Public domain publication has its own stable service
                        # signer; workspace elections must not rotate that key.

                    self._dns_registry.register(record)

                    # Auto-approve if runtime is in whitelist
                    if self._dns_registry:
                        allowed = ["kollab"]
                        if self.config:
                            allowed = self.config.get(
                                "plugins.hub.allowed_runtimes", ["kollab"]
                            )
                        self._dns_registry.auto_approve_runtime(
                            self._identity.identity, allowed
                        )

                    if caps:
                        self._dns_capabilities.declare_many(
                            self._identity.identity, caps
                        )

                    logger.info(
                        f"Agent DNS initialized for {self._identity.identity} "
                        f"(pub={pub_hex[:16]}..., caste={caste})"
                    )

                    # Wire Ed25519 challenge-response auth into socket server
                    if self._socket_server:
                        require_auth = False  # off by default; enable via config
                        if self.config:
                            require_auth = self.config.get(
                                "plugins.hub.require_auth", False
                            )
                        self._socket_server.set_dns_auth(
                            registry=self._dns_registry,
                            identity_manager=self._dns_identity,
                            require_auth=require_auth,
                            local_designation=self._identity.identity,
                        )
                except Exception as e:
                    logger.warning(f"Agent DNS initialization failed: {e}")
            else:
                logger.info("Agent DNS skipped (PyNaCl not available)")

            # Initialize change feed (file tracking + lane claims)
            feed_max_age = DEFAULT_FEED_MAX_AGE
            if self.config:
                feed_max_age = self.config.get(
                    "plugins.hub.feed_max_age", DEFAULT_FEED_MAX_AGE
                )
            self._change_feed = ChangeFeed(feed_max_age=feed_max_age)
            purge_result = self._change_feed.startup_purge()
            if purge_result["purged"] > 0:
                logger.info(
                    f"change_feed startup purge: removed "
                    f"{purge_result['purged']} entries, "
                    f"{purge_result['remaining']} remaining"
                )

            # Initialize scratchpad (live notes, survives compaction)
            if self._vault:
                self._scratchpad = Scratchpad(self._vault._vault_dir)
                # Advance the session counter exactly once per boot, before
                # rebirth renders. get_rebirth_context() is now a pure read,
                # so this is the only place the counter moves -- the count
                # means sessions, and the per-turn vault block stays
                # byte-stable.
                self._vault.advance_session()

            # Build rebirth context from the vault audit/memory layers. Do not
            # append scratchpad or session-state text here: both are mutable
            # operational notes and can carry stale ownership or task prose.
            # They remain available through explicit tools; the TaskLedger is
            # the only automatic source of actionable work after a restart.
            if self._vault and self._vault.exists():
                rebirth_context = self._vault.get_rebirth_context(
                    crystal_store=self._crystal_store,
                    global_crystal_store=self._global_crystal_store,
                    task_ledger=self._task_ledger,
                    dispatch_paging=self._dispatch_list_enabled(),
                )

                # Release stale lane claims from previous session
                if self._change_feed and self._identity:
                    self._change_feed.release_all(self._identity.identity)
                # Inject rebirth context into conversation history
                llm_service = (
                    self.event_bus.get_service("llm_service")
                    if self.event_bus
                    else None
                )
                if llm_service and hasattr(llm_service, "inject_system_message"):
                    try:
                        async with self._history_lock:
                            await llm_service.inject_system_message(
                                (
                                    "<sys_msg>\n"
                                    f"{rebirth_context}\n"
                                    "use this context to inform your behavior. "
                                    "do not acknowledge or summarize what you "
                                    "just read. do not mention vault rehydration "
                                    "or rebirth. just pick up where you left off "
                                    "naturally.\n"
                                    "</sys_msg>"
                                ),
                                subtype="hub_rebirth",
                            )
                    except Exception:
                        pass

            # Log session start to vault
            if self._vault:
                self._vault.append_stream(
                    "session_start",
                    f"agent {self._identity.identity} started "
                    f"({'coordinator' if is_coordinator else 'peer'})",
                    from_agent=self._identity.identity,
                )

            # Set session log path so other agents can find our conversation file
            llm_svc = (
                self.event_bus.get_service("llm_service") if self.event_bus else None
            )
            if (
                llm_svc
                and hasattr(llm_svc, "conversation_logger")
                and llm_svc.conversation_logger
            ):
                self._identity.session_log = str(
                    llm_svc.conversation_logger.session_file
                )

            # Final presence publish: overwrites the preliminary record written
            # just after identity assignment (issue #38 TOCTOU guard) with the
            # full record that now includes socket_path and session_log.
            self._presence.publish()

            # Register as service so status widgets can find us
            if self.event_bus:
                self.event_bus.register_service("hub_plugin", self)

            # Update roster
            roster_all = self._presence.get_roster_summary()
            self._roster = [
                a for a in roster_all if a.get("agent_id") != self._identity.agent_id
            ]
            self._roster_changed_event.set()

            # Start background tasks
            hb_interval = 5
            if self.config:
                hb_interval = self.config.get("plugins.hub.heartbeat_interval", 5)

            self._heartbeat_task = asyncio.create_task(
                self._heartbeat_loop(hb_interval)
            )
            self._mailbox_stop_event = asyncio.Event()
            self._accepting_messages = True
            self._mailbox_task = asyncio.create_task(self._mailbox_loop())

            # Start dreaming loop if enabled and vault is active
            dreaming_enabled = True
            if self.config:
                dreaming_enabled = self.config.get("plugins.hub.dreaming_enabled", True)
            if dreaming_enabled and self._vault:
                self._dreaming_task = asyncio.create_task(self._dreaming_loop())

            # Start notification loop if enabled
            notify_enabled = False
            if self.config:
                notify_enabled = self.config.get("plugins.hub.notify_enabled", False)
            if notify_enabled:
                self._notifier = HubNotifier(
                    config=self.config or {},
                    get_identity=lambda: (
                        self._identity.identity if self._identity else ""
                    ),
                    get_last_activity=lambda: self._last_activity_at,
                    get_state=lambda: (
                        self._identity.state if self._identity else "unknown"
                    ),
                )
                self._notify_task = asyncio.create_task(self._notifier.run())

            # Each inbox runs on the agent it wakes, so its messages are a
            # local delivery and its replies go out through its own bridge.
            if self._runs_inbox("bridge"):
                self._bridge_task = asyncio.create_task(self._messaging_bridge_loop())
            if self._runs_email_watch():
                self._email_task = asyncio.create_task(self._email_inbox_loop())

            # Start cron loop (always -- jobs are added at runtime)
            self._cron_task = asyncio.create_task(self._cron_loop())

            # Start vault autosave loop (always -- crash protection)
            if self._vault:
                self._autosave_task = asyncio.create_task(self._vault_autosave_loop())

            # Start presence sweep (coordinator only — cleans dead agent
            # presence files across ALL project dirs every 5 minutes)
            if is_coordinator:
                self._start_schedule_timer()
                self._presence_sweep_task = asyncio.create_task(
                    self._presence_sweep_loop()
                )
                # Start idle supervisor (coordinator only — issue #211).
                # Open or stalled ledger work re-invokes the coordinator
                # so the hub never sits idle while work is queued.
                if self.config and self.config.get(
                    "plugins.hub.supervisor_enabled", True
                ):
                    poll = self.config.get(
                        "plugins.hub.supervisor_poll_interval",
                        DEFAULT_POLL_INTERVAL,
                    )
                    self._supervisor_task = asyncio.create_task(
                        self._supervisor_loop(poll)
                    )

            if self._conversation_manager:
                logger.info("Hub messaging ready (direct injection)")
            else:
                logger.warning("No conversation manager - hub messaging disabled")

            role = "coordinator" if is_coordinator else "agent"
            logger.info(
                f"Hub started: {self._identity.identity} ({role}), "
                f"{len(existing)} peers online"
            )

            # Wire context-service bridge now that identity is resolved
            # and all plugins are initialized. Deferred from initialize() to avoid
            # the race where context_service_plugin hadn't registered yet.
            self._wire_context_hub_bridge()

            # NOTE: hub trender tags (hub_identity, hub_roster, hub_work_queue)
            # render empty on first boot because the hub isn't ready yet.
            # rebuild_system_prompt() would fix this BUT it also re-runs
            # shell command trender tags (git log etc) which can produce
            # megabytes of output and blow the context window. Deferring
            # this fix until the context service handles prompt size caps.
            # The hub vault trender works via get_rebirth_context() which
            # has its own budget. Identity/roster/work_queue stay empty
            # on first boot but populate on attach or session resume.

            # Display identity in UI using theme system
            renderer = (
                self.event_bus.get_service("renderer") if self.event_bus else None
            )

            # Wire display tap to message coordinator for live attach
            if (
                renderer
                and hasattr(renderer, "message_coordinator")
                and self._display_tap
            ):
                renderer.message_coordinator._display_tap = self._display_tap

            self._display_startup_status(renderer, role, existing)
            if persona_skill_problems and renderer and hasattr(renderer, "message_coordinator"):
                renderer.message_coordinator.display_message_sequence(
                    [
                        (
                            "system",
                            f"skills not attached for {persona.name}: " + "; ".join(persona_skill_problems),
                            {"display_type": "warning"},
                        )
                    ]
                )

            # Forward own arrival to bridge
            await self._bridge_forward(f"[hub] {self._identity.identity} came online")

            # If coordinator and there's pending work + new agents, assign
            if is_coordinator:
                await self._try_assign_work()

            # Announce ourselves to all existing agents (triggers their LLM).
            # An ACP harness opens its session after hub startup (application
            # starts the runner once the hub socket answers), so its notice
            # waits for the harness options in a background task; waiting
            # inline would deadlock the runner behind this startup task.
            # A native profile announces inline exactly as before.
            if existing:
                if self._active_profile_is_acp():
                    self._arrival_announce_task = asyncio.create_task(
                        self._announce_arrival_when_ready(existing)
                    )
                else:
                    await self._announce_to_peers(existing)

            # Launch org if --org CLI flag was passed
            if self._cli_args and hasattr(self._cli_args, "org") and self._cli_args.org:
                org_name = self._cli_args.org
                logger.info(f"Launching org from CLI flag: {org_name}")
                try:
                    result = await self._handle_org_command(org_name)
                    renderer = (
                        self.event_bus.get_service("renderer")
                        if self.event_bus
                        else None
                    )
                    if renderer and hasattr(renderer, "message_coordinator"):
                        renderer.message_coordinator.display_message_sequence(
                            [("system", result, {"display_type": "info"})]
                        )
                except Exception as e:
                    logger.error(f"--org launch failed: {e}", exc_info=True)

            self._started = True
            # Elect one transport owner for this workspace; every local agent
            # keeps its own model, permissions and durable receiving queue.
            if not self._solo:
                self._relay_startup_task = asyncio.create_task(self._resume_relay())
        except Exception as e:
            logger.error(f"Hub startup failed: {e}", exc_info=True)
        finally:
            self._starting = False

    def _register_web_message_queue_runtime(self, state_service: Any) -> bool:
        """Register the daemon-owned WebUI queue supervisor and public RPCs."""
        self._web_message_queue_runtime = None
        if self._rpc_server is None or state_service is None:
            return False
        try:
            from kollabor.state.web_message_queue_runtime import (
                register_web_message_queue_runtime,
            )

            self._web_message_queue_runtime = register_web_message_queue_runtime(
                self._rpc_server,
                state_service,
            )
            if self.event_bus is not None:
                register_service = getattr(self.event_bus, "register_service", None)
                if callable(register_service):
                    register_service(
                        "web_message_queue_runtime",
                        self._web_message_queue_runtime,
                    )
        except Exception as exc:
            logger.warning("WebUI queue RPC registration failed closed: %s", exc)
            return False
        logger.info("WebUI queue runtime registered")
        return True

    def show_network_notice(self, text: str) -> None:
        """One system line in the main pane; attached windows get it from the renderer."""
        renderer = self.event_bus.get_service("renderer") if self.event_bus else None
        coordinator = getattr(renderer, "message_coordinator", None)
        if coordinator is None:
            return
        try:
            coordinator.display_message_sequence(
                [("system", text, {"display_type": "info"})]
            )
        except Exception:
            logger.warning("network notice display failed")

    def _display_startup_status(
        self, renderer: Any, role: str, peers: List[AgentRuntime]
    ) -> None:
        """Show local Hub status and the operator stop-all command."""
        if not renderer or not hasattr(renderer, "message_coordinator"):
            return

        peer_names = [agent.identity for agent in peers]
        peer_list = ", ".join(peer_names) if peer_names else "none"
        new_features = "\n".join(f"  - {feature}" for feature in HUB_NEW_FEATURES)
        # Advertise stop all only to callers that actually started agents
        # of their own (issue #669); agents with nothing of their own to
        # stop get no mesh-wide stop hint.
        started = self._locally_started_agent_count() > 0
        help_lines = []
        if started:
            help_lines.append("To stop every agent in this folder, submit: /hub stop all")
        help_lines.append(f"Tip: {choose_startup_tip(include_stop_all=started)}")
        help_lines.append(f"New features:\n{new_features}")
        operator_help = "\n".join(help_lines)
        try:
            renderer.message_coordinator.display_message_sequence(
                [
                    (
                        "system",
                        f"{self._identity.identity} ({role}) | peers: {peer_list}",
                        {"display_type": "success"},
                    ),
                    (
                        "system",
                        operator_help,
                        {"display_type": "info"},
                    ),
                ]
            )
        except Exception:
            pass

    def _claim_vacant_coordinator(self) -> None:
        """Take the coordinator role a folder's coordinator left (#2240).

        Only hub start and leaving solo ran the election, so when the
        coordinator exited the folder had none, and join codes were refused.
        The lock decides: while another agent holds it, this changes nothing.
        """
        identity = self._identity
        if self._solo or self._election is None or not identity or identity.is_coordinator:
            return
        if self._election.try_become_coordinator(identity):
            identity.is_coordinator = True
            self._election.update_identity(identity)
            logger.info("hub: %s took the coordinator role", identity.identity)

    async def _heartbeat_loop(self, interval: float) -> None:
        """Periodically update presence and check for dead agents."""
        while True:
            try:
                await asyncio.sleep(interval)
                if self._identity:
                    assert self._presence is not None
                    # The open chat's file: New Chat, /resume and /branch change it (#3592),
                    # and it may not have been ready at the first publish.
                    llm_svc = (
                        self.event_bus.get_service("llm_service")
                        if self.event_bus
                        else None
                    )
                    if (
                        llm_svc
                        and hasattr(llm_svc, "conversation_logger")
                        and llm_svc.conversation_logger
                    ):
                        self._identity.session_log = str(
                            llm_svc.conversation_logger.session_file
                        )
                    self._refresh_presence_model()
                    self._presence.heartbeat()

                    # Self-socket health check: detect if our socket
                    # vanished (OS cleanup, race with other agents'
                    # discover_agents, etc.) and attempt reconnection.
                    if self._socket_server and self._identity:
                        sock_path = str(self._socket_server.socket_path)
                        if sock_path and not self._socket_server.socket_path_matches_bound_socket():
                            logger.warning(
                                f"Socket path changed: {sock_path}. "
                                "Attempting reconnection..."
                            )
                            try:
                                if await self._socket_server.reconnect_if_socket_path_changed():
                                    self._identity.socket_path = str(
                                        self._socket_server.socket_path
                                    )
                                    logger.info(
                                        "Socket reconnected: %s",
                                        self._identity.socket_path,
                                    )
                            except Exception as e:
                                logger.error(f"Socket reconnection failed: {e}")

                    # Refresh roster using async discovery (non-blocking
                    # socket checks). This also updates the presence
                    # manager's internal cache for sync callers.
                    await self._presence.discover_agents_async()
                    self._roster = self._presence.get_roster_summary()
                    self._roster_changed_event.set()

                    self._claim_vacant_coordinator()

                    # If coordinator, check for dead agents and clean up
                    if self._identity.is_coordinator:
                        await self._coordinator_cleanup()

                    # Refresh DNS liveness + sync trust scores
                    if self._dns_registry and self._presence:
                        try:
                            live_agents = self._presence.get_cached_agents()
                            preserve = (
                                [self._identity.identity] if self._identity else []
                            )
                            self._dns_registry.refresh_liveness(
                                live_agents,
                                preserve_designations=preserve,
                            )
                            if self._dns_reputation:
                                for record in self._dns_registry.get_all():
                                    trust = self._dns_reputation.get_trust(
                                        record.designation
                                    )
                                    record.trust_score = trust
                                self._dns_registry.save()
                        except Exception as e:
                            logger.debug(f"DNS liveness refresh error: {e}")

                    # Coordinator: drain and process pending reputation events
                    if (
                        self._identity.is_coordinator
                        and self._dns_reputation
                        and self._dns_storage
                    ):
                        try:
                            events = self._dns_storage.drain_reputation_events()
                            for ev in events:
                                self._dns_reputation.record_event(
                                    ev.get("designation", ""),
                                    ev.get("event_type", ""),
                                    ev.get("metadata", {}),
                                )
                        except Exception as e:
                            logger.debug(f"DNS reputation drain error: {e}")

                    # Cleanup expired lane claims
                    if self._change_feed:
                        self._change_feed.cleanup_expired()

                    # Publish state snapshot for attach clients
                    self._publish_state_snapshot()

                    # Vault autosave handled by _vault_autosave_loop (line 836)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Heartbeat error: {e}")

    def _publish_state_snapshot(self) -> None:
        """Publish daemon state to DisplayTap for attach client widgets."""
        if not self._display_tap:
            return

        state = {}
        try:
            # LLM service state
            llm = self.event_bus.get_service("llm_service") if self.event_bus else None
            if llm:
                state["is_processing"] = getattr(llm, "is_processing", False)
                stats = getattr(llm, "session_stats", {})
                state["messages"] = stats.get("messages", 0)
                state["input_tokens"] = stats.get("input_tokens", 0)
                state["output_tokens"] = stats.get("output_tokens", 0)

                # Session name
                cm = getattr(llm, "conversation_manager", None)
                if cm:
                    state["session"] = getattr(cm, "current_session_id", "")

                # MCP
                mcp = getattr(llm, "mcp_integration", None)
                if mcp:
                    conns = getattr(mcp, "server_connections", {})
                    connected = len(
                        [c for c in conns.values() if getattr(c, "initialized", False)]
                    )
                    tools = len(getattr(mcp, "tool_registry", {}))
                    state["mcp"] = {"connected": connected, "tools": tools}

            # Agent name
            agent_mgr = None
            try:
                agent_mgr = (
                    self.event_bus.get_service("agent_manager")
                    if self.event_bus
                    else None
                )
            except Exception:
                pass
            if agent_mgr:
                agent = agent_mgr.get_active_agent()
                if agent:
                    state["agent"] = agent.name
                    hidden = {"system_prompt"}
                    all_skills = [
                        s.name for s in agent.list_skills() if s.name not in hidden
                    ]
                    active = set(agent.active_skills) - hidden
                    active_names = [s for s in all_skills if s in active]
                    if active_names:
                        state["skills"] = ", ".join(active_names)
                    elif all_skills:
                        state["skills"] = "no-skill"

            # Hub identity
            if self._identity:
                state["hub_identity"] = self._identity.identity
                state["hub_is_coordinator"] = self._identity.is_coordinator
                state["hub_peers"] = len(self._roster)

        except Exception as e:
            logger.debug(f"State snapshot error: {e}")

        if state:
            payload = dict(state)
            payload.pop("type", None)
            self._display_tap.publish({"type": "state_snapshot", **payload})

    async def _mailbox_loop(self) -> None:
        """Check filesystem mailbox for messages.

        Passes max_replay to read_mailboxes so a reconnecting agent that
        accumulated many offline messages receives a bounded replay (newest N)
        with a summary header prepended — never the full uncontrolled flood.

        When a bounded replay batch is detected (inbox_summary present as
        the first message), ordinary messages are coalesced into one system
        injection. Task-cron controls keep the normal receive path.
        """
        poll_interval = 5
        if self.config:
            poll_interval = self.config.get("plugins.hub.mailbox_poll_interval", 5)
        from .messenger import INBOX_MAX_REPLAY

        stop_event = self._mailbox_stop_event
        while not stop_event.is_set():
            try:
                try:
                    await asyncio.wait_for(
                        stop_event.wait(), timeout=poll_interval
                    )
                    break
                except asyncio.TimeoutError:
                    pass
                if stop_event.is_set():
                    break
                if self._identity:
                    messages = AgentMessenger.read_mailboxes(
                        [self._identity.agent_id, self._identity.identity],
                        max_replay=self._mailbox_replay_cap(INBOX_MAX_REPLAY),
                        consume=False,
                    )
                    if messages:
                        acknowledged = await self._deliver_inbox_batch(messages)
                        AgentMessenger.acknowledge_mailboxes(
                            [self._identity.agent_id, self._identity.identity],
                            acknowledged,
                            persist_receipt=True,
                        )
            except asyncio.CancelledError as exc:
                acknowledged = getattr(exc, "acknowledged_message_ids", set())
                if acknowledged and self._identity:
                    AgentMessenger.acknowledge_mailboxes(
                        [self._identity.agent_id, self._identity.identity],
                        acknowledged,
                        persist_receipt=True,
                    )
                break
            except Exception as e:
                logger.debug(f"Mailbox check error: {e}")

    async def stop_message_intake(self) -> None:
        """Stop new Hub deliveries and finish the current mailbox batch."""
        self._accepting_messages = False
        stop_event = getattr(self, "_mailbox_stop_event", None)
        if stop_event is not None:
            stop_event.set()

        # Stop accepting socket connections first. A message racing shutdown
        # is persisted by _on_message_received, and failed peer connections
        # use the same on-disk mailbox path.
        socket_server = getattr(self, "_socket_server", None)
        if socket_server is not None:
            await socket_server.stop()

        mailbox_task = getattr(self, "_mailbox_task", None)
        current_task = asyncio.current_task()
        if (
            isinstance(mailbox_task, asyncio.Task)
            and mailbox_task is not current_task
            and not mailbox_task.done()
        ):
            await mailbox_task

    def _mailbox_replay_cap(self, cap: int) -> int:
        """Return the per-poll cap on ordinary mailbox replay (0 = no cap).

        An ACP agent's queue can refuse a message (#581), and a refused message
        is only owned again once it is delivered one by one so it can be put
        back. A capped replay deletes the overflow and coalesces the rest into
        one block that never reaches the queue, so ACP polls without the cap.
        The mailbox's own size prune (INBOX_MAX_SIZE) still bounds it.
        """
        llm = None
        try:
            llm = self.event_bus.get_service("llm_service") if self.event_bus else None
            if self._agent_dispatch_mode(llm) == "acp":
                return 0
        except Exception as exc:
            logger.debug("mailbox replay cap check failed: %s", exc)
        return cap

    async def _deliver_inbox_batch(self, messages: List[HubMessage]) -> set[str]:
        """Deliver a batch of offline inbox messages.

        When the batch starts with an inbox_summary (bounded replay), ordinary
        messages are coalesced into a single system-message injection. Control
        messages keep the normal receive path and are excluded from that block.

        Single messages and small batches without a summary go through the
        normal per-message _on_message_received path so existing live-delivery
        behaviour is preserved.
        """
        acknowledged: set[str] = set()
        try:
            if messages and messages[0].action == "inbox_summary":
                return await self._inject_inbox_replay(messages, acknowledged)
            for msg in messages:
                if await self._deliver_inbox_message(msg):
                    acknowledged.add(msg.id)
                    self._acknowledge_inbox_delivery({msg.id})
            return acknowledged
        except asyncio.CancelledError as exc:
            acknowledged.update(
                getattr(exc, "acknowledged_message_ids", set())
            )
            exc.acknowledged_message_ids = acknowledged.copy()
            raise

    def _acknowledge_inbox_delivery(
        self, message_ids: set[str], fallback_agent_keys: Optional[List[str]] = None
    ) -> None:
        """Persist each accepted mailbox delivery before yielding control."""
        identity = getattr(self, "_identity", None)
        if not message_ids:
            return
        agent_keys = (
            [identity.agent_id, identity.identity]
            if identity is not None
            else (fallback_agent_keys or [])
        )
        AgentMessenger.acknowledge_mailboxes(
            agent_keys, message_ids, persist_receipt=True
        )

    async def _deliver_inbox_message(self, msg: HubMessage) -> bool:
        """Deliver one mailbox message; refusal leaves its file unacknowledged."""
        if (msg.metadata or {}).get("_mailbox_delivery_uncertain") is True:
            logger.error(
                "Mailbox delivery %s has an uncertain outcome; preserving it "
                "without automatic replay",
                msg.id,
            )
            return False
        identity = getattr(self, "_identity", None)
        agent_keys = (
            [identity.agent_id, identity.identity]
            if identity is not None
            else [msg.to]
        )
        if not AgentMessenger.mark_mailbox_delivery_uncertain(agent_keys, {msg.id}):
            logger.error(
                "Could not persist mailbox delivery claim for %s; leaving it queued",
                msg.id,
            )
            return False
        delivery = asyncio.create_task(self._on_message_received(msg))
        try:
            accepted = await asyncio.shield(delivery) is not False
            if not accepted:
                AgentMessenger.clear_mailbox_delivery_uncertain(
                    agent_keys, {msg.id}
                )
            return accepted
        except asyncio.CancelledError as exc:
            task = asyncio.current_task()
            accepted = False
            refused = False
            if task is not None and task.cancelling() > 0:
                # Cancellation of the poll must not interrupt a receiver after
                # it has begun applying the message. Let that delivery settle,
                # then persist its acknowledgment before propagating cancel.
                while not delivery.done():
                    try:
                        await asyncio.shield(delivery)
                    except asyncio.CancelledError:
                        if delivery.done():
                            break
                    except Exception:
                        break
                if delivery.done() and not delivery.cancelled():
                    try:
                        result = delivery.result()
                        accepted = result is not False
                        refused = result is False
                    except Exception as delivery_error:
                        logger.warning(
                            "Mailbox delivery failed for %s (%s); leaving it queued for retry",
                            msg.id,
                            type(delivery_error).__name__,
                        )
            if accepted:
                # Persist its receipt before propagating cancellation so a
                # restart does not replay the effect.
                self._acknowledge_inbox_delivery({msg.id}, [msg.to])
                exc.acknowledged_message_ids = {msg.id}
            elif refused:
                # The poll was cancelled, but the shielded receiver settled
                # with an explicit refusal. Its claim is safe to release just
                # as it is on the ordinary completion path.
                AgentMessenger.clear_mailbox_delivery_uncertain(
                    agent_keys, {msg.id}
                )
            raise
        except Exception as exc:
            logger.warning(
                "Mailbox delivery failed for %s (%s); preserving it without "
                "automatic replay",
                msg.id,
                type(exc).__name__,
            )
            return False

    async def _inject_inbox_replay(
        self, messages: List[HubMessage], acknowledged: Optional[set[str]] = None
    ) -> set[str]:
        """Coalesce a bounded inbox replay into a single injected block.

        messages[0] must be the inbox_summary; messages[1:] are the replayed
        messages (newest INBOX_MAX_REPLAY at most). Task-cron controls use the
        normal receive path before ordinary replay messages are coalesced.

        Falls back to per-message _on_message_received delivery for ordinary
        messages if inject_system_message is unavailable (e.g. during tests or
        when the LLM service hasn't initialised yet).
        """
        summary = messages[0]
        replay_msgs = messages[1:]

        # Durable task controls are not replay prose. Route them through the
        # normal receive path first so task assignments are classified and
        # task-cron reminders are explicitly acknowledged when stale. Do not
        # duplicate controls in the coalesced HUD block or fallback delivery.
        control_msgs = [
            msg
            for msg in replay_msgs
            if _is_durable_control(msg.to_dict())
            and (msg.metadata or {}).get("_mailbox_delivery_uncertain") is not True
        ]
        ordinary_msgs = [
            msg
            for msg in replay_msgs
            if msg not in control_msgs
            and (msg.metadata or {}).get("_mailbox_delivery_uncertain") is not True
        ]
        acknowledged = acknowledged if acknowledged is not None else set()
        for msg in control_msgs:
            if await self._deliver_inbox_message(msg):
                acknowledged.add(msg.id)
                self._acknowledge_inbox_delivery({msg.id})

        if not ordinary_msgs:
            return acknowledged

        llm = None
        if self.event_bus is not None:
            try:
                llm = self.event_bus.get_service("llm_service")
            except Exception:
                pass

        # An ACP agent's queue owns each message it admits and can refuse one
        # (#581); a coalesced block would hide that from it. Deliver one by one.
        if self._agent_dispatch_mode(llm) == "acp":
            for msg in ordinary_msgs:
                if await self._deliver_inbox_message(msg):
                    acknowledged.add(msg.id)
                    self._acknowledge_inbox_delivery({msg.id})
            return acknowledged

        lines: List[str] = [summary.content, ""]
        for msg in ordinary_msgs:
            sender = msg.from_identity or msg.from_agent or "?"
            if msg.timestamp:
                ts = time.strftime("%H:%M", time.localtime(msg.timestamp))
            else:
                ts = "?"
            content_preview = (msg.content or "")[:300]
            lines.append(f"[{ts}] {sender}: {content_preview}")

        block = "\n".join(lines)

        if llm is not None and hasattr(llm, "inject_system_message"):
            identity = getattr(self, "_identity", None)
            agent_keys = (
                [identity.agent_id, identity.identity]
                if identity is not None
                else []
            )
            ordinary_ids = {msg.id for msg in ordinary_msgs}
            if not AgentMessenger.mark_mailbox_delivery_uncertain(
                agent_keys, ordinary_ids
            ):
                logger.error(
                    "Could not persist mailbox replay claim for %d message(s)",
                    len(ordinary_ids),
                )
                return acknowledged
            try:
                await llm.inject_system_message(block, subtype="inbox_replay")
                acknowledged.update(ordinary_ids)
                self._acknowledge_inbox_delivery(
                    ordinary_ids
                )
                logger.info(
                    "Injected inbox replay block: %d message(s) shown "
                    "(%s total queued)",
                    len(ordinary_msgs),
                    summary.metadata.get("total", "?"),
                )
                return acknowledged
            except asyncio.CancelledError as exc:
                # Cancellation says nothing about whether injection applied
                # its effect. Keep the pre-effect claim and payload for
                # inspection, exactly as for individual receiver failures.
                exc.acknowledged_message_ids = acknowledged.copy()
                raise
            except Exception as exc:
                logger.warning(
                    "Inbox replay injection failed after its delivery claim; "
                    "preserving messages for inspection (%s)",
                    type(exc).__name__,
                )
                return acknowledged

        # Fallback: individual delivery (no inject_system_message)
        for msg in ordinary_msgs:
            if await self._deliver_inbox_message(msg):
                acknowledged.add(msg.id)
                self._acknowledge_inbox_delivery({msg.id})
        return acknowledged

    async def _dreaming_loop(self) -> None:
        """Periodically dream when agent is idle -- distill stream into insights.

        Checks every 60 seconds. If agent has been idle longer than the
        configured threshold and enough time has passed since the last dream,
        reads recent vault stream entries, sends them to the LLM for
        distillation, and appends insights to crystallized.md.
        """
        check_interval = 60
        while True:
            try:
                await asyncio.sleep(check_interval)
                if not self._identity or not self._vault:
                    continue

                # Read config thresholds
                idle_threshold = 300
                dream_interval = 3600
                stream_depth = 100
                if self.config:
                    idle_threshold = self.config.get(
                        "plugins.hub.dreaming_idle_threshold", 300
                    )
                    dream_interval = self.config.get(
                        "plugins.hub.dreaming_interval", 900
                    )
                    stream_depth = self.config.get(
                        "plugins.hub.dreaming_stream_depth", 100
                    )

                now = time.time()
                idle_duration = now - self._last_activity_at
                since_last_dream = now - self._last_dream_at

                # Not idle long enough
                if idle_duration < idle_threshold:
                    continue

                # Too soon since last dream
                if since_last_dream < dream_interval:
                    continue

                # Don't dream if agent is actively working
                if self._identity.state not in (AgentState.IDLE.value, "ready"):
                    continue

                # Check there's actually stream data to review
                stream_entries = self._vault.get_recent_stream(stream_depth)
                if len(stream_entries) < 5:
                    continue

                await self._dream(stream_entries)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Dreaming loop error: {e}")

    async def _dream(self, stream_entries: List[Dict]) -> None:
        """Execute a single dreaming cycle.

        Reads stream, builds prompt, calls LLM, writes crystallized insights.
        Uses the existing provider directly for a background API call that
        does NOT interfere with the user's active conversation.
        """
        assert self._identity is not None
        assert self._vault is not None

        identity = self._identity.identity
        prev_state = self._identity.state
        self._identity.state = AgentLifecycle.DREAMING.value

        logger.info(
            f"dreaming: extracting insights from "
            f"{len(stream_entries)} stream entries"
        )

        # Log to vault
        self._vault.append_stream(
            "dreaming_start",
            f"dreaming cycle started ({len(stream_entries)} entries)",
            from_agent=identity,
        )

        try:
            # Build the dreaming prompt
            prompt = self._build_dreaming_prompt(stream_entries)

            # Try to make the LLM call
            insights = await self._dreaming_llm_call(prompt)

            if insights:
                # Write insights via crystal_store (structured + dedup)
                if self._crystal_store:
                    # Split multi-paragraph insights into individual entries
                    # Filter out LLM preamble and meta-commentary
                    _PREAMBLE_PATTERNS = (
                        "based on the recent activity",
                        "here are 3-5",
                        "here are 3 - 5",
                        "here are some insights",
                        "here are the insights",
                        "i'll extract",
                        "i will extract",
                        "let me extract",
                        "the following insights",
                        "these insights are",
                        "after reviewing",
                        "from the recent activity",
                    )
                    paragraphs = []
                    for p in insights.split("\n\n"):
                        p_stripped = p.strip()
                        if not p_stripped or len(p_stripped) <= 50:
                            continue
                        # Skip LLM preamble/meta-commentary
                        p_lower = p_stripped.lower()
                        if any(p_lower.startswith(pat) for pat in _PREAMBLE_PATTERNS):
                            logger.debug("dreaming: filtered preamble paragraph")
                            continue
                        paragraphs.append(p_stripped)
                    # One worker-thread call for the batch, in order: each add saves
                    # the whole vault, which stalled the loop (#562). A cancelled
                    # dream leaves this write running, so shutdown waits for it.
                    store = self._crystal_store
                    self._crystal_write = asyncio.create_task(
                        asyncio.to_thread(
                            lambda: [store.add_entry(p) for p in paragraphs]
                        )
                    )
                    await asyncio.shield(self._crystal_write)
                    added = len(paragraphs)
                else:
                    # Fallback to raw append if crystal_store unavailable
                    self._vault.append_crystallized(insights)
                    added = 1

                # Update working memory from recent stream
                peers = (
                    [a.identity for a in self._presence.get_cached_agents()]
                    if self._presence
                    else []
                )
                self._vault.update_working_memory(
                    stream_entries,
                    self._identity.current_task,
                    peers,
                )

                self._vault.append_stream(
                    "dreaming_complete",
                    f"dreaming cycle complete, {added} insights written",
                    from_agent=identity,
                )
                logger.info(
                    "dreaming: %d insights written to crystallized.md",
                    added,
                )

                # Deduplicate vault entries after writing new insights.
                # Merges entries with >55% keyword overlap, keeping the
                # longer body and union of keywords. A pass over thousands of
                # entries takes seconds: it gives the loop back as it goes (#546).
                if self._crystal_store:
                    merged = await self._crystal_store.deduplicate_in_slices()
                    if merged:
                        logger.info(
                            "dreaming: deduplicated %d vault entries",
                            merged,
                        )
                        self._vault.append_stream(
                            "vault_dedup",
                            f"deduplicated {merged} vault entries",
                            from_agent=identity,
                        )
            else:
                self._vault.append_stream(
                    "dreaming_skipped",
                    "dreaming cycle produced no insights (LLM unavailable)",
                    from_agent=identity,
                )
                logger.info("dreaming: no insights produced (LLM unavailable)")

        except Exception as e:
            logger.warning(f"dreaming: error during cycle: {e}")
            self._vault.append_stream(
                "dreaming_error",
                f"dreaming cycle error: {e}",
                from_agent=identity,
            )
        finally:
            self._last_dream_at = time.time()
            # Restore previous state (unless something else changed it)
            if self._identity.state == AgentLifecycle.DREAMING.value:
                self._identity.state = prev_state

    async def _settle_crystal_write(self) -> None:
        """Wait for an insight write that a cancelled dream left running in its thread.

        The thread outlives the task that awaited it. A save landing after shutdown
        would write over a newer one (#562), so shutdown calls this after it
        cancels the dream.
        """
        write = getattr(self, "_crystal_write", None)
        if write is None or write.done():
            return
        try:
            await write
        except Exception as e:
            logger.warning(f"dreaming: insight write failed at shutdown: {e}")

    async def _vault_autosave_loop(self) -> None:
        """Periodically save working memory so crash != total loss.

        Runs every N seconds (default 300 = 5 min). Rebuilds working
        memory from recent stream entries, mirroring the same logic used
        in _dream() and shutdown(). No-op if vault is missing.
        """
        while True:
            try:
                # Read interval from config (allows runtime tuning)
                interval = 300
                if self.config:
                    interval = self.config.get(
                        "plugins.hub.vault_autosave_interval", 60
                    )
                await asyncio.sleep(interval)

                if not self._vault or not self._identity:
                    continue

                recent = self._vault.get_recent_stream(50)
                peers = (
                    [a.identity for a in self._presence.get_cached_agents()]
                    if self._presence
                    else []
                )
                self._vault.update_working_memory(
                    recent,
                    self._identity.current_task,
                    peers,
                )
                self._last_autosave_at = time.time()
                logger.debug(
                    f"vault autosave: working_memory updated "
                    f"({len(recent)} stream entries)"
                )

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Vault autosave error: {e}")

    async def _presence_sweep_loop(self) -> None:
        """Coordinator-only: periodic background cleanup.

        Runs every 5 minutes on the coordinator only. Three jobs:
        1. Remove dead presence files (PID no longer running).
        2. Trigger pending_replies() auto-expiry (entries >24h old).
        3. Remove empty offline inbox directories. Populated mailboxes are
           owned by the reader/writer TTL and size policies, not this sweep.

        Scans ALL project hub directories, not just the current project.
        """
        from kollabor_config.config_utils import get_config_directory

        while True:
            try:
                await asyncio.sleep(300)  # every 5 minutes

                config_root = get_config_directory()
                projects_root = config_root / "projects"
                removed = 0

                # POSIX presence lives beside sockets in the HOME-independent
                # root. Keep scanning per-HOME locations for older live agents.
                from .presence import _shared_socket_dirs

                presence_dirs = _shared_socket_dirs()
                if projects_root.exists():
                    presence_dirs.extend(
                        sorted(projects_root.glob("*/hub/presence"), key=lambda p: str(p))
                    )
                presence_dirs.append(config_root / "hub" / "presence")

                seen_files: set[Path] = set()
                for presence_dir in presence_dirs:
                    try:
                        files = presence_dir.glob("*.json")
                        for pf in files:
                            if pf in seen_files:
                                continue
                            seen_files.add(pf)
                            try:
                                with open(pf) as f:
                                    data = json.load(f)
                                pid = data.get("pid", 0)
                                if not pid:
                                    continue

                                if not pid_alive(pid):
                                    identity = data.get("identity", "?")
                                    pf.unlink(missing_ok=True)
                                    removed += 1
                                    logger.info(
                                        f"presence sweep: removed dead agent "
                                        f"{identity} (pid {pid}) from {presence_dir.name}"
                                    )
                            except Exception as e:
                                logger.debug(f"presence sweep: bad file {pf}: {e}")
                    except OSError as e:
                        logger.debug(f"presence sweep: cannot scan {presence_dir}: {e}")

                if removed:
                    logger.info(
                        f"presence sweep: removed {removed} dead presence files"
                    )

                # --- Step 2: Expire stale pending replies (>24h) ---
                # pending_replies() auto-expires entries older than
                # PENDING_REPLY_TTL on read, so calling it here triggers
                # cleanup even when no agent is actively reading.
                if self._task_ledger:
                    try:
                        self._task_ledger.pending_replies()
                    except Exception as e:
                        logger.debug(f"pending_replies sweep error: {e}")

                # --- Step 3: Remove empty offline inbox dirs ---
                # A directory scan cannot authorize recursive deletion: a
                # queued control or a new arrival may still need delivery.
                # rmdir is the filesystem's atomic empty-directory check.
                from .file_lock import locked_file

                inboxes_removed = 0

                if projects_root.exists():
                    for messages_root in projects_root.glob("*/hub/messages"):
                        if not messages_root.is_dir():
                            continue
                        with locked_file(messages_root / ".delivery.lock", private=True):
                            for inbox_dir in messages_root.iterdir():
                                if not inbox_dir.is_dir():
                                    continue
                                try:
                                    inbox_dir.rmdir()
                                    inboxes_removed += 1
                                except OSError:
                                    pass  # populated or inaccessible: preserve it

                if inboxes_removed:
                    logger.info(
                        f"presence sweep: removed {inboxes_removed} "
                        f"empty offline inbox dirs"
                    )

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"presence sweep error: {e}")

    async def _supervisor_loop(self, poll_interval: float) -> None:
        """Coordinator-only idle supervisor (issue #211).

        Every ``poll_interval`` seconds, evaluate the shared ledger against
        the roster. Open or stalled cards produce decisions delivered here:
        nudges and coordinator wakes go out as messages, requeues were
        already applied to the ledger by the supervisor itself. A task
        completion also kicks this once immediately via
        ``_supervisor_kick`` so the next card is picked up without waiting
        for the next poll.
        """
        stall = self.config.get(
            "plugins.hub.supervisor_stall_threshold",
            DEFAULT_STALL_THRESHOLD,
        )
        cooldown = self.config.get(
            "plugins.hub.supervisor_wake_cooldown",
            DEFAULT_WAKE_COOLDOWN,
        )
        max_reassign = self.config.get(
            "plugins.hub.supervisor_max_reassignments",
            3,
        )
        # Boot counts as fresh activity: wake-efficacy alerts need real
        # stall time after start, not a zero baseline (issue #283).
        self._supervisor_state.last_turn_end = time.time()
        while True:
            try:
                await asyncio.sleep(max(1.0, float(poll_interval)))
                await self._supervisor_tick(stall, cooldown, max_reassign)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"supervisor loop error: {e}")

    async def _supervisor_tick(
        self, stall: float, cooldown: float, max_reassign: int
    ) -> List[str]:
        """One supervisor pass. Returns human-readable outcome lines."""
        if not self._task_ledger or not self._identity:
            return []
        roster = list(self._roster or [])
        if self._presence:
            try:
                roster = await self._presence.discover_agents_async()
            except Exception:
                pass  # fall back to the cached roster
        # The supervisor's logic is dict-based; presence discovery returns
        # AgentRuntime objects while cached rosters are dicts. Normalize.
        norm_roster = []
        for a in roster:
            if isinstance(a, dict):
                norm_roster.append(a)
            else:
                norm_roster.append(
                    {
                        "identity": getattr(a, "identity", "")
                        or getattr(a, "name", ""),
                        "state": getattr(a, "state", ""),
                        "is_coordinator": bool(
                            getattr(a, "is_coordinator", False)
                        ),
                        "tags": getattr(a, "tags", None) or {},
                    }
                )
        decisions, self._supervisor_state = evaluate_supervisor(
            self._task_ledger,
            norm_roster,
            time.time(),
            stall_threshold=stall,
            wake_cooldown=cooldown,
            max_reassignments=max_reassign,
            wake_inefficacy=self.config.get(
                "plugins.hub.supervisor_wake_inefficacy",
                DEFAULT_WAKE_INEFFICACY,
            )
            if self.config
            else DEFAULT_WAKE_INEFFICACY,
            alert_cooldown=self.config.get(
                "plugins.hub.supervisor_alert_cooldown",
                DEFAULT_ALERT_COOLDOWN,
            )
            if self.config
            else DEFAULT_ALERT_COOLDOWN,
            handoff_ack_timeout=self.config.get(
                "plugins.hub.supervisor_handoff_ack_timeout",
                DEFAULT_HANDOFF_ACK_TIMEOUT,
            )
            if self.config
            else DEFAULT_HANDOFF_ACK_TIMEOUT,
            handoff_resend=bool(
                self.config.get("plugins.hub.supervisor_handoff_resend", False)
            )
            if self.config
            else False,
            state=self._supervisor_state,
        )
        if not decisions:
            return []

        outcomes: List[str] = []
        my_id = self._identity.agent_id
        for decision in decisions:
            if decision.kind == "wake_coordinator":
                wake_msg = HubMessage(
                    action="message",
                    from_agent=my_id,
                    from_identity="idle-supervisor",
                    to=self._identity.identity,
                    content=decision.text,
                    scope=MessageScope.DIRECT.value,
                )
                # Deliver directly through the inbound pipeline the same
                # way self-targeted cron does: it re-invokes the
                # coordinator's turn with the open-work report.
                await self._on_message_received(wake_msg)
                outcomes.append(
                    f"wake_coordinator -> {decision.worker}"
                )
            elif decision.kind == "nudge_worker":
                nudge_msg = HubMessage(
                    action="message",
                    from_agent=my_id,
                    from_identity="idle-supervisor",
                    to=decision.worker,
                    content=decision.text,
                    scope=MessageScope.DIRECT.value,
                    metadata={"task_id": decision.card_id},
                )
                sent = False
                if self._presence:
                    try:
                        agents = await self._presence.discover_agents_async()
                        for a in agents:
                            if a.identity == decision.worker:
                                await self._deliver_to_agent(a, nudge_msg)
                                sent = True
                                break
                    except Exception as e:
                        logger.debug(
                            "supervisor nudge delivery failed for %s: %s",
                            decision.worker,
                            e,
                        )
                if sent:
                    outcomes.append(f"nudge_worker -> {decision.worker}")
                else:
                    logger.warning(
                        "supervisor: worker %s went offline before"
                        " nudge for task %s",
                        decision.worker,
                        decision.card_id,
                    )
                    # A nudge nobody received must not vanish (issue #283):
                    # surface it; the next pass requeues the card.
                    self._record_supervisor_alert(
                        f"nudge for task {decision.card_id} was not"
                        f" delivered to {decision.worker} (offline or"
                        " unreachable); the card will be requeued"
                    )
            elif decision.kind == "retry_handoff":
                card = self._task_ledger.get(decision.card_id)
                retry = HubMessage(
                    action="message",
                    from_agent=my_id,
                    from_identity=(card.assigner if card else "")
                    or "idle-supervisor",
                    to=decision.worker,
                    content=decision.text,
                    scope=MessageScope.DIRECT.value,
                    metadata={
                        "task_id": decision.card_id,
                        "task_assignment": True,
                    },
                )
                rejections = await self._route_message(retry)
                if rejections:
                    for ident, reason in rejections:
                        self._record_dispatch_failure(ident, reason)
                outcomes.append(f"retry_handoff -> {decision.worker}")
            elif decision.kind == "alert_handoff_unacked":
                logger.error("idle supervisor: %s", decision.text)
                self._record_supervisor_alert(decision.text)
                await self._notify_supervisor_alert(decision.text)
                outcomes.append(f"alert: handoff {decision.card_id} unacked")
            elif decision.kind == "alert_handoff_unreadable":
                logger.error("idle supervisor: %s", decision.text)
                self._record_supervisor_alert(decision.text)
                await self._notify_supervisor_alert(decision.text)
                outcomes.append("alert: handoff status unknown")
            elif decision.kind == "alert_coordinator_stalled":
                # Wake efficacy failed: the coordinator got the wakes and
                # still produced no turn. Say it loudly — this is the
                # 2026-10-16/#283 stall that used to sit in silence.
                logger.error("idle supervisor: %s", decision.text)
                self._record_supervisor_alert(decision.text)
                await self._notify_supervisor_alert(decision.text)
                outcomes.append("alert: coordinator stalled")
            else:  # requeue_stalled — already applied on the ledger
                outcomes.append(
                    f"requeue_stalled: task {decision.card_id}"
                    f" (was {decision.worker or 'unassigned'})"
                )
        if outcomes:
            logger.info("idle supervisor: %s", "; ".join(outcomes))
        return outcomes

    async def _supervisor_kick(self) -> None:
        """Event-driven supervisor pass (task completion, card claim).

        Runs the same evaluation as the poll loop so a finished card
        re-wakes the coordinator for the next item within one pass instead
        of waiting out the poll interval.
        """
        if (
            self._supervisor_task is None
            or self._supervisor_task.done()
            or not self._identity
            or not self._identity.is_coordinator
        ):
            return
        try:
            stall = self.config.get(
                "plugins.hub.supervisor_stall_threshold",
                DEFAULT_STALL_THRESHOLD,
            )
            cooldown = self.config.get(
                "plugins.hub.supervisor_wake_cooldown",
                DEFAULT_WAKE_COOLDOWN,
            )
            await self._supervisor_tick(
                stall, cooldown, self.config.get(
                    "plugins.hub.supervisor_max_reassignments", 3
                )
            )
        except Exception as e:
            logger.debug(f"supervisor kick error: {e}")

    async def _messaging_bridge_loop(self) -> None:
        """Background loop: connect to messaging bridge, poll for incoming.

        Incoming messages from the platform (e.g. Telegram) are routed
        as hub messages to the target agent (or self). Outgoing messages
        are handled separately -- the bridge.send() is called from
        _on_message_received when a message targets the bridge, or from
        the notifier when idle alerts fire.
        """
        if not self.config:
            return

        platform = self.config.get("plugins.hub.bridge_platform", "telegram")
        token = (
            self.config.get("plugins.hub.bridge_token", "")
            or os.environ.get("KOLLAB_HUB_BRIDGE_TOKEN", "")
            or self.config.get("plugins.hub.notify_telegram_token", "")
        )
        chat_id = (
            self.config.get("plugins.hub.bridge_chat_id", "")
            or os.environ.get("KOLLAB_HUB_BRIDGE_CHAT_ID", "")
            or self.config.get("plugins.hub.notify_telegram_chat_id", "")
        )
        user_id = self.config.get("plugins.hub.bridge_user_id", "")
        poll_interval = self.config.get("plugins.hub.bridge_poll_interval", 2)

        if not token or not chat_id:
            logger.warning("bridge_enabled=True but token/chat_id not configured")
            return

        # Build bridge via factory
        kwargs: Dict[str, Any] = {"token": token, "chat_id": chat_id}
        if user_id:
            kwargs["user_id"] = user_id
        bridge = BridgeManager.create(platform, **kwargs)
        if not bridge:
            return

        # Connect (validates token via getMe, inits client). getMe and
        # sendMessage carry no singleton constraint, so every session connects
        # and can send immediately -- only the inbox poll must be a singleton.
        connected = await bridge.connect()
        if not connected:
            logger.error(f"messaging bridge ({platform}) failed to connect")
            return

        self._bridge = bridge
        try:
            await self._run_bridge_inbox(
                bridge,
                lock_key=f"{platform}:{token}",
                poll_interval=poll_interval,
                target=self.config.get("plugins.hub.bridge_target_agent", ""),
                set_polling=self._set_bridge_polling,
            )
        finally:
            self._bridge = None

    async def _email_inbox_loop(self) -> None:
        """Watch the configured inbox; each new email wakes this agent.

        Runs only on the agent named by ``email_target_agent`` (or the
        coordinator when it is empty), so the wake is a local delivery. The
        machine-global poll lock keeps one watcher per mailbox.
        """
        if not self.config or not self._identity:
            return
        from .email_bridge import EmailBridge

        address = self.config.get("plugins.hub.email_address", "")
        password = self.config.get(
            "plugins.hub.email_app_password", ""
        ) or os.environ.get("KOLLAB_HUB_EMAIL_APP_PASSWORD", "")
        if not address or not password:
            logger.warning("email_enabled=True but email_address/email_app_password not set")
            return
        bridge = EmailBridge(
            address,
            password,
            host=self.config.get("plugins.hub.email_imap_host", "imap.gmail.com"),
            search=self.config.get("plugins.hub.email_filter", ""),
        )
        if not await bridge.connect():
            return
        await self._run_bridge_inbox(
            bridge,
            lock_key=f"email:{address.lower()}",
            poll_interval=1,
            target=self._identity.identity,
        )

    def _runs_email_watch(self) -> bool:
        return self._runs_inbox("email")

    def _runs_inbox(self, kind: str) -> bool:
        """True when this agent runs the ``bridge`` or ``email`` inbox.

        That is the agent named by ``<kind>_target_agent``, or the coordinator
        when it is empty.
        """
        if not self.config or not self._identity:
            return False
        if not self.config.get(f"plugins.hub.{kind}_enabled", False):
            return False
        target = self.config.get(f"plugins.hub.{kind}_target_agent", "")
        if target:
            return target == self._identity.identity
        return self._identity.is_coordinator

    def _set_bridge_polling(self, polling: bool) -> None:
        self._bridge_polling = polling

    async def _run_bridge_inbox(
        self,
        bridge: MessagingBridge,
        lock_key: str,
        poll_interval: float,
        target: str,
        set_polling: Callable[[bool], None] = lambda _polling: None,
    ) -> None:
        """Own one bridge's inbox: poll it and route what arrives to ``target``.

        Shared by the messaging bridge and the email watcher. Disconnects the
        bridge when cancelled.
        """
        # Machine-global poll lock keyed on the token (see BridgePollLock).
        # The hub elects a coordinator per project, so multiple kollab sessions
        # in different repos each elect their own coordinator and would each
        # poll the same bot token -> HTTP 409. This lock ensures exactly one
        # process across the machine owns the inbox; the rest stand by (ready
        # to take over on holder death) while still able to send.
        from kollabor_config.config_utils import get_config_directory

        platform = bridge.name
        poll_lock = BridgePollLock(lock_key, get_config_directory())
        standby_interval = max(int(poll_interval), 15)
        conflict_logged = False
        was_standby = False

        logger.info(
            f"messaging bridge connected ({platform}); "
            f"contending for inbound poll lock"
        )

        try:
            while True:
                try:
                    if not poll_lock.acquire():
                        # Another session owns the inbox. We can still send;
                        # retry so we take over if that session exits.
                        if not was_standby:
                            logger.info(
                                f"messaging bridge ({platform}) on standby "
                                f"(another session owns the inbox); "
                                f"retry every {standby_interval}s"
                            )
                            was_standby = True
                        set_polling(False)
                        await asyncio.sleep(standby_interval)
                        continue

                    if was_standby:
                        logger.info(
                            f"messaging bridge ({platform}) acquired inbox; "
                            f"polling every {poll_interval}s"
                        )
                        was_standby = False
                    set_polling(True)

                    messages = await bridge.poll()
                    conflict_logged = False
                    for msg in messages:
                        await self._handle_bridge_incoming(msg, target)
                    # poll() already blocks via long-polling (30s for telegram).
                    # Only add extra sleep if no messages came back (backoff)
                    # or if the platform doesn't do long-polling.
                    if not messages:
                        await asyncio.sleep(poll_interval)
                except asyncio.CancelledError:
                    raise
                except BridgeConflictError:
                    # We hold the lock but the platform still reports another
                    # consumer on this token (e.g. an external tool, or a stale
                    # session mid-handoff). Keep the lock so no other kollab
                    # session piles on, but back off hard and log once.
                    if not conflict_logged:
                        logger.warning(
                            f"messaging bridge ({platform}) inbound conflict "
                            f"(HTTP 409): another consumer is polling this "
                            f"token; backing off {BRIDGE_CONFLICT_BACKOFF}s"
                        )
                        conflict_logged = True
                    await asyncio.sleep(BRIDGE_CONFLICT_BACKOFF)
                except Exception as e:
                    logger.debug(f"bridge poll error: {e}")
                    await asyncio.sleep(poll_interval)

        except asyncio.CancelledError:
            pass
        finally:
            set_polling(False)
            poll_lock.release()
            await bridge.disconnect()

    async def _handle_bridge_incoming(self, msg: IncomingMessage, target: str = "") -> None:
        """Route an incoming bridge message as a hub message.

        The message arrives from an external platform (e.g. Telegram)
        and gets injected into the hub as if a human sent it.
        """
        if not self._identity:
            return

        if not target:
            target = self._identity.identity

        # Build a hub message from the external platform message
        hub_msg = HubMessage(
            action="message",
            from_agent=f"bridge:{msg.platform}",
            from_identity=msg.sender_name or msg.platform,
            to=target,
            content=msg.text,
            scope=MessageScope.DIRECT.value,
            metadata={
                "bridge_platform": msg.platform,
                "bridge_sender_id": msg.sender_id,
                "bridge_sender_name": msg.sender_name,
            },
        )

        # Email bodies and subjects stay out of the log; the uid identifies it.
        preview = f"uid {msg.sender_id}" if msg.platform == "email" else msg.text[:80]
        logger.info(f"bridge incoming ({msg.platform}): {msg.sender_name} -> {target}: {preview}")

        if target == self._identity.identity:
            await self._on_message_received(hub_msg)
            return
        # Another agent's inbox (a bridge turned on here with /hub bridge on):
        # receiving it here would only show it as observed, so send it on.
        for recipient, reason in await self._route_message(hub_msg):
            logger.warning(f"bridge incoming ({msg.platform}) not delivered to {recipient}: {reason}")

    async def bridge_send(self, text: str) -> bool:
        """Send a message through the active bridge (if connected).

        Convenience method for other hub components (notifier, commands)
        to push outgoing messages to the external platform.

        Returns True if sent successfully, False otherwise.
        """
        if not self._bridge:
            return False
        try:
            return await self._bridge.send(text)
        except Exception as e:
            logger.warning(f"bridge_send failed: {e}")
            return False

    def _answers_bridge_message(self) -> bool:
        """True when the newest user message came in through the bridge."""
        llm = self.event_bus.get_service("llm_service") if self.event_bus else None
        for msg in reversed(getattr(llm, "conversation_history", None) or []):
            if msg.role == "user":
                return bool((getattr(msg, "metadata", None) or {}).get("bridge_platform"))
        return False

    async def _bridge_forward(self, text: str) -> None:
        """Forward a message to the bridge if connected. Truncates to 500 chars.

        Silently no-ops if bridge is not active. Never raises.
        """
        if not self._bridge:
            return
        try:
            truncated = text[:500] if len(text) > 500 else text
            await self._bridge.send(truncated)
        except Exception as e:
            logger.debug(f"bridge forward failed: {e}")

    async def _deliver_task_cron_reminder(
        self, task: Any, reminder_msg: HubMessage
    ) -> bool:
        """Deliver a task reminder only when the assignee is discoverable."""
        if self._presence is None:
            return False

        agents = await self._presence.discover_agents_async()
        for agent in agents:
            if agent.identity == task.assignee:
                if runs_on_acp(agent):
                    reminder_msg.content = _task_reminder_text(task, acp=True)
                return await self._deliver_to_agent(agent, reminder_msg)
        return False

    async def _cron_device_gone(self, device: str) -> bool:
        """True when the network is reachable and never told us about `device`.

        An offline device stays known through its recorded name, so only a
        typo, a revoked device or this device's own name (its agents are never
        on the remote roster) reads as gone. With no way to tell (no bridge,
        relay unreachable) the answer is no.
        """
        unknown = getattr(getattr(self, "_relay_agent", None), "device_unknown", None)
        try:
            return callable(unknown) and bool(await unknown(device))
        except Exception:
            return False

    async def _fire_cron_job(self, job: HubCronJob) -> bool:
        """Send one due cron job. True when the job must be dropped.

        An agent@device target goes out through _route_message, the path
        hub_msg uses: handle resolution, trust and relay. The router reports a
        refusal instead of raising, so it is read here, logged with its reason
        and kept for hub_cron_list; a job whose device is not on the network is
        dropped rather than failing on every interval. A plain local target's
        refusal is recorded the same way, so a recurring job does not count it
        as delivered (#870).
        """
        target = job.target
        scope = self._resolve_scope(target)
        if target in ("all", "*"):
            to = "*"
            scope = MessageScope.BROADCAST.value
        else:
            to = target

        msg = HubMessage(
            action="message",
            from_agent=self._identity.agent_id,
            from_identity="hub-cron",
            to=to,
            content=f"[cron {job.id}] {job.message}",
            scope=scope,
        )
        handle = parse_handle(target)
        try:
            rejections = await self._route_message(msg)
        except Exception as exc:
            if not handle:
                raise
            # The router turns a refusal into a reason; what escapes it is
            # unexpected, so only its class is kept.
            rejections = [(target, f"send failed ({type(exc).__name__})")]

        if rejections and to != "*":
            reason = rejections[0][1]
            job.last_error = reason
            if handle and await self._cron_device_gone(handle[1]):
                logger.warning(
                    "hub cron %s dropped: device %s is not on this network (%s)",
                    job.id,
                    handle[1],
                    reason,
                )
                return True
            logger.warning(
                "hub cron %s not delivered to %s: %s", job.id, target, reason
            )
            return False

        # Self-targeted cron: _route_message skips self
        # (open channel model), so deliver directly.
        my_identity = self._identity.identity if self._identity else ""
        if my_identity and target == my_identity:
            await self._on_message_received(msg)

        if handle:
            # One dim line per fire: a 30 s job must not draw a message box every 30 s.
            self.show_network_notice(f"cron {job.id} -> {target}")
        job.last_error = ""
        logger.info(f"hub cron fired: {job.id}" f" -> {job.target}")
        return False

    def _start_schedule_timer(self) -> None:
        """Run the persistent schedules grid timer (coordinator only, #612).

        Schedules live in ``~/.kollab/schedules.json`` and their fires are
        recorded in ``~/.kollab/schedules-runs.jsonl``; the timer sleeps until
        the next grid point (see schedules.py). Delivery (stage 2) starts a
        stopped agent, queues behind a busy one or runs a second instance:
        see schedule_delivery.py.
        """
        from kollabor_config.config_utils import get_config_directory

        from .presence import get_hub_dir, live_agents_on_machine
        from .schedule_delivery import (
            ONLINE_TIMEOUT_SECONDS,
            DeliveryProbes,
            deliver,
        )

        def _local_record(name: str):
            """The newest live agent ``name`` in THIS hub, or None.

            live_agents_on_machine spans every project on the machine; a
            same-named agent in another folder must not receive this
            project's fire (or mask a start).
            """
            hub = get_hub_dir()
            best = None
            for hub_dir, record in live_agents_on_machine():
                if hub_dir != hub or record.get("identity") != name:
                    continue
                started = record.get("started_at") or 0
                if best is None or started > best.get("started_at", 0):
                    best = record
            return best

        def find_socket(name: str):
            record = _local_record(name)
            socket = (record or {}).get("socket_path") or ""
            return socket or None

        def state_of(name: str) -> str:
            return str((_local_record(name) or {}).get("state") or "idle")

        def launch(spec) -> bool:
            import subprocess

            env = {**os.environ, **spec.env}
            proc = subprocess.Popen(
                [*spec.argv, spec.initial_message],
                cwd=spec.cwd or None,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            logger.info(
                "schedules: launched %s (pid %s, exit_after_turn=%s)",
                spec.identity,
                proc.pid,
                spec.exit_after_turn,
            )
            deadline = time.monotonic() + ONLINE_TIMEOUT_SECONDS
            while time.monotonic() < deadline:
                record = _local_record(spec.identity)
                if record and record.get("pid") == proc.pid:
                    return True
                time.sleep(0.5)
            return False

        async def send(name: str, socket, content: str, metadata: dict) -> bool:
            msg = HubMessage(
                action="message",
                from_agent=self._identity.agent_id if self._identity else "",
                from_identity="schedule",
                to=name,
                content=content,
                scope=MessageScope.DIRECT.value,
                metadata=metadata,
            )
            try:
                rejections = await self._route_message(msg)
            except Exception as exc:
                logger.warning(
                    "schedules: send to %s failed (%s)", name, type(exc).__name__
                )
                return False
            if rejections:
                logger.warning(
                    "schedules: send to %s refused: %s", name, rejections[0][1]
                )
                return False
            return True

        probes = DeliveryProbes(
            find_socket=find_socket, state_of=state_of, launch=launch, send=send
        )

        async def fire(row, agent: str, due: float, now: float):
            # A start can wait for the agent to come online, so the fire is
            # bounded by the online timeout, not the plain send timeout. A
            # delivery that never returns must not wedge the timer.
            try:
                return await asyncio.wait_for(
                    deliver(row, agent, due, now, probes),
                    ONLINE_TIMEOUT_SECONDS + 2 * SCHEDULE_SEND_TIMEOUT_SECONDS,
                )
            except asyncio.TimeoutError:
                logger.warning("schedules: %s delivery timed out", row.id)
                return False, "delivery timed out"

        root = get_config_directory()
        self._schedule_timer = ScheduleTimer(
            ScheduleStore(root / "schedules.json"),
            RunLog(root / "schedules-runs.jsonl"),
            fire,
            device_name=lambda: self._relay_device_name() or "",
        )
        self._schedule_timer_task = asyncio.create_task(
            self._schedule_timer.run()
        )
        logger.info("schedule timer started (coordinator)")

    async def _run_hub_jobs(self, now: Optional[float] = None) -> None:
        """Send the configured recurring hub jobs that are due (coordinator only).

        The jobs are opt-in (``plugins.hub.hub_jobs.<name>.enabled``); see
        recurring_jobs.py for their guardrails.
        """
        if not self._identity or not self._identity.is_coordinator or not self.config:
            return
        if self._recurring_jobs is None:
            from .presence import get_hub_dir

            async def send(name: str, target: str, content: str) -> bool:
                job = HubCronJob(
                    id=name,
                    target=target,
                    message=content,
                    interval_seconds=0,
                    next_fire=0,
                )
                await self._fire_cron_job(job)
                return not job.last_error

            self._recurring_jobs = RecurringJobs(
                self.config.get, send, get_hub_dir() / "hub_jobs_state.json"
            )
        await self._recurring_jobs.tick(time.time() if now is None else now)

    async def _cron_loop(self) -> None:
        """Check and fire hub cron jobs + task reminders every 10 seconds."""
        while True:
            try:
                await asyncio.sleep(10)
                if not self._identity:
                    continue

                await self._run_hub_jobs()

                has_cron_jobs = bool(self._hub_cron_jobs)
                has_task_ledger = bool(self._task_ledger)

                if not has_cron_jobs and not has_task_ledger:
                    continue

                now = time.time()

                # --- Hub cron jobs ---
                if has_cron_jobs:
                    remove_ids: List[str] = []

                    for job in list(self._hub_cron_jobs):
                        if now >= job.next_fire:
                            gone = await self._fire_cron_job(job)

                            if gone or not job.recurring:
                                remove_ids.append(job.id)
                            else:
                                job.next_fire = now + job.interval_seconds

                    if remove_ids:
                        self._hub_cron_jobs = [
                            j for j in self._hub_cron_jobs if j.id not in remove_ids
                        ]

                # --- Task auto-cron: remind agents of due tasks ---
                if has_task_ledger and self._task_ledger is not None:
                    due_tasks = self._task_ledger.get_cron_due()
                    for task in due_tasks:
                        if task.assignee == self._identity.identity:
                            # Self-reminder: task is already in system
                            # prompt via roster injection, just touch
                            # updated_at to reset the cron timer
                            task.updated_at = time.time()
                            if self._task_ledger is not None:
                                self._task_ledger._save(task)
                        elif self._presence:
                            # Remote: send reminder to assignee
                            reminder_msg = HubMessage(
                                action="message",
                                from_agent=self._identity.agent_id,
                                from_identity="task-cron",
                                to=task.assignee,
                                content=_task_reminder_text(task, acp=False),
                                scope=MessageScope.DIRECT.value,
                                metadata={
                                    "task_cron": True,
                                    "task_id": task.id,
                                    "source_identity": self._identity.identity,
                                },
                            )
                            delivered = await self._deliver_task_cron_reminder(
                                task, reminder_msg
                            )
                            if delivered:
                                task.updated_at = time.time()
                                if self._task_ledger is not None:
                                    self._task_ledger._save(task)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Cron loop error: {e}")

    def _build_dreaming_prompt(self, stream_entries: List[Dict]) -> str:
        """Build the prompt for the dreaming LLM call."""
        assert self._vault is not None

        # Format stream entries as readable text
        entry_lines = []
        for entry in stream_entries:
            ts = entry.get("ts", 0)
            ts_str = time.strftime("%H:%M:%S", time.localtime(ts)) if ts else "?"
            etype = entry.get("type", "?")
            content = entry.get("content", "")[:300]
            frm = entry.get("from", "")
            to = entry.get("to", "")
            prefix = ""
            if frm:
                prefix = f"[{frm}"
                if to:
                    prefix += f" -> {to}"
                prefix += "] "
            entry_lines.append(f"  {ts_str} {etype}: {prefix}{content}")

        stream_text = "\n".join(entry_lines)

        # Get existing crystallized knowledge — summaries only, capped.
        # Injecting the full crystallized.md (which can be 400KB+) drowns
        # the LLM and causes it to regenerate duplicates because it can't
        # effectively read all existing entries. Summary lines give enough
        # context to avoid repetition without blowing the prompt budget.
        MAX_CRYSTAL_SUMMARIES = 15
        if self._crystal_store:
            recent = self._crystal_store.get_recent(MAX_CRYSTAL_SUMMARIES)
            if recent:
                crystal_lines = [f"  [{e.id}] {e.summary}" for e in recent]
                crystal_section = (
                    f"{len(recent)} most recent insights (do NOT repeat these):\n"
                    + "\n".join(crystal_lines)
                )
            else:
                crystal_section = "(none yet)"
        else:
            # Fallback: first 2000 chars of raw crystallized text
            crystallized = self._vault.get_crystallized()
            if crystallized and len(crystallized) > 2000:
                crystal_section = crystallized[:2000] + "\n..."
            else:
                crystal_section = crystallized or "(none yet)"

        return (
            "You are reviewing your recent activity to extract durable insights.\n"
            "\n"
            "Recent activity (from vault stream):\n"
            f"{stream_text}\n"
            "\n"
            "Existing crystallized knowledge:\n"
            f"{crystal_section}\n"
            "\n"
            "Extract 3-5 concise insights from your recent activity that would be "
            "valuable to remember across sessions. Focus on:\n"
            "- Patterns you noticed in the codebase\n"
            "- Debugging techniques that worked\n"
            "- User preferences or communication style\n"
            "- Architectural decisions and their rationale\n"
            "- Mistakes to avoid\n"
            "\n"
            "Format each insight as a single paragraph. Do not repeat insights "
            "already in your crystallized knowledge above."
        )

    async def _provider_call_with_retry(self, provider, messages):
        """provider.call() with the chat path's retry policy.

        _dreaming_llm_call talks to the provider directly so it cannot touch
        APICommunicationService's cancel/token state, which also skips that
        service's retry loop. Retry the same transient classes here (rate
        limits, 5xx, connection/timeout errors), honoring retry_after and the
        shared backoff constants; anything else raises on the first try.
        """
        from kollabor_ai.api_communication_service import (
            RETRY_BASE_DELAY_SECONDS,
            RETRY_MAX_DELAY_SECONDS,
        )
        from kollabor_ai.providers.errors import (
            APIConnectionError,
            APITimeoutError,
            RateLimitError,
            ServerError,
            TransientHTTPError,
        )

        transient_types = (
            APIConnectionError,
            APITimeoutError,
            RateLimitError,
            ServerError,
            TransientHTTPError,
        )
        max_retries = 3
        for attempt in range(max_retries + 1):
            try:
                return await provider.call(messages=messages)
            except Exception as e:
                status = getattr(e, "status_code", None)
                transient = isinstance(e, transient_types) or (
                    isinstance(status, int) and (status == 429 or 500 <= status < 600)
                )
                if not transient or attempt >= max_retries:
                    raise
                retry_after = getattr(e, "retry_after", None)
                if isinstance(retry_after, (int, float)) and retry_after >= 0:
                    if retry_after > RETRY_MAX_DELAY_SECONDS:
                        raise
                    delay = float(retry_after)
                else:
                    delay = min(
                        RETRY_BASE_DELAY_SECONDS * 2**attempt, RETRY_MAX_DELAY_SECONDS
                    )
                logger.debug(
                    f"dreaming: transient provider error, retry "
                    f"{attempt + 1}/{max_retries} in {delay:.0f}s: {e}"
                )
                await asyncio.sleep(delay)

    async def _dreaming_llm_call(self, prompt: str) -> Optional[str]:
        """Make a background LLM call for dreaming.

        Uses the existing provider instance directly (stateless call)
        so it does NOT interfere with the user's active conversation.
        Returns the LLM response text, or None if unavailable.
        """
        try:
            llm_service = (
                self.event_bus.get_service("llm_service") if self.event_bus else None
            )
            if not llm_service:
                return None

            api_service = getattr(llm_service, "api_service", None)
            if not api_service:
                return None

            provider = getattr(api_service, "_provider", None)
            if not provider:
                return None

            # plugins.hub.dreaming_model (else kollabor.llm.fast_model) runs
            # this on a cheaper model; unset keeps the session model.
            from kollabor_ai.fast_model import resolve_fast_model, with_model

            provider = with_model(
                provider,
                resolve_fast_model(
                    getattr(self, "config", None), "plugins.hub.dreaming_model"
                ),
            )

            # Make a simple one-shot call using the provider directly.
            # This bypasses APICommunicationService state (cancel flags,
            # token tracking, etc.) so it's safe to run concurrently. That also
            # skips its retry loop, hence _provider_call_with_retry.
            messages = [
                {"role": "user", "content": prompt},
            ]

            response = await self._provider_call_with_retry(provider, messages)
            content = response.get_text_content()
            return content.strip() if content else None

        except Exception as e:
            logger.debug(f"dreaming: LLM call failed: {e}")
            return None

    async def _coordinator_cleanup(self) -> None:
        """Coordinator duty: clean up dead agents, reassign work."""
        assert self._presence is not None
        agents = await self._presence.discover_agents_async(include_self=True)
        # discover_agents_async already cleans dead presence files
        # Work held by a dead agent goes back to pending (and is saved).
        if self._work_queue:
            live = {a.identity for a in agents}
            for slot_id, dead_agent in self._work_queue.requeue_orphans(live):
                logger.info(
                    f"Reassigning work {slot_id}: agent {dead_agent} is dead"
                )
            # Retire dead work whose upstream already landed (gh
            # subprocess calls run off the event loop). Throttled by
            # SweepScheduler: boot + at most once per interval, never
            # every heartbeat tick, and never fatal to the heartbeat.
            if self._queue_sweep_scheduler.due(time.monotonic()):
                try:
                    await asyncio.to_thread(self._sweep_stale_work_queue)
                except Exception as e:
                    logger.warning(f"Work-queue sweep failed: {e}")

    def _sweep_stale_work_queue(self) -> List[WorkSlot]:
        """Retire stale slots and terminalize their paired ledger cards.

        Active linked cards are preserved with their slot's status unchanged;
        a claim that races the sweep is also preserved by the atomic ledger
        terminalize guard and recorded on the slot for the next reader.
        Retired linked slots are retried after transient ledger write failures.
        """
        if not self._work_queue:
            return []

        task_card_status_checker = None
        if self._task_ledger:

            def task_card_status_checker(task_card_id: str) -> Optional[str]:
                try:
                    card = self._task_ledger.get(task_card_id)
                except Exception as e:
                    logger.warning(
                        "TaskLedger status read failed for card %s: %s",
                        task_card_id,
                        e,
                    )
                    return None
                return card.status if card else None

        retired = self._work_queue.sweep_stale(
            task_card_status_checker=task_card_status_checker
        )
        if not self._task_ledger:
            return retired

        for slot in retired:
            if not slot.task_card_id:
                continue
            reason = slot.retired_reason or "stale work queue slot retired"
            try:
                card = self._task_ledger.terminalize(
                    slot.task_card_id,
                    status="cancelled",
                    reason=f"work queue slot [{slot.id}] retired: {reason}",
                    actor="work-queue-sweep",
                    preserve_active=True,
                )
            except Exception as e:
                logger.warning(
                    "Could not cancel task card %s for retired work slot %s: %s",
                    slot.task_card_id,
                    slot.id,
                    e,
                )
                continue
            self._work_queue.mark_task_card_terminalized(slot.id)
            if card is None:
                logger.warning(
                    "Task card %s for retired work slot %s is missing",
                    slot.task_card_id,
                    slot.id,
                )
            elif card.status == "active":
                logger.warning(
                    "Leaving active task card %s for retired work slot %s "
                    "unchanged; assigned to %s",
                    slot.task_card_id,
                    slot.id,
                    card.assignee or "unknown",
                )
                if reason != "terminal slot (completed)":
                    try:
                        self._work_queue.record_stale_upstream_note(
                            slot.id,
                            f"terminal upstream: {reason}",
                            restore_pending_reason=reason,
                        )
                    except Exception as e:
                        logger.warning(
                            "Could not preserve active task card %s work slot %s: %s",
                            slot.task_card_id,
                            slot.id,
                            e,
                        )
        return retired

    async def _try_assign_work(self) -> None:
        """Try to assign pending work to idle agents using capability matching."""
        if not self._work_queue:
            return
        pending = self._work_queue.get_pending()
        if not pending:
            return

        assert self._presence is not None
        agents = await self._presence.discover_agents_async()

        for slot in sorted(pending, key=lambda s: -s.priority):
            best = self._work_queue.find_best_agent(agents, slot)
            if not best:
                continue
            # Find the agent identity for socket path
            target = next(
                (a for a in agents if getattr(a, "identity", "") == best),
                None,
            )
            if not target:
                continue
            claimed = self._work_queue.claim_by_id(slot.id, best)
            if not claimed:
                continue
            # Send work assignment via socket
            msg = HubMessage(
                action="message",
                from_identity="hub",
                to=best,
                content=(
                    f"[work assignment from hub]\n"
                    f"task: {slot.task}\n"
                    f"priority: {slot.priority}\n"
                    f"context: {slot.context}"
                ),
                scope=MessageScope.DIRECT.value,
                metadata={"task_assignment": True, "work_slot_id": slot.id},
            )
            dial_target, dial_auth = self._resolve_dial_target(
                target.identity, target.socket_path
            )
            await AgentMessenger.send_to_agent(dial_target, msg, auth=dial_auth)

    async def _announce_arrival_when_ready(self, peers: List[AgentRuntime]) -> None:
        """Fire-and-forget arrival announce for an ACP-profile agent.

        The hub startup task must not await this: application startup waits for
        the hub to be ready before it starts the ACP runner whose options the
        announce waits for. Errors land in the log, as the inline path's did.
        """
        try:
            await self._announce_to_peers(peers)
        except Exception:
            logger.error("Deferred arrival announce failed", exc_info=True)
        finally:
            self._arrival_announce_task = None

    async def _announce_to_peers(self, peers: List[AgentRuntime]) -> None:
        """Announce this agent to all existing peers, triggering their LLM.

        This is what makes agents social - when a new agent joins,
        every existing agent gets a message injected into their
        conversation telling them who joined and what they're working on.
        The LLM naturally responds, often offering help.
        """
        if not self._identity:
            return

        if self._active_profile_is_acp():
            # Startup runs the hub mesh before the ACP runner opens its
            # session, so the harness's model and effort are unreadable at the
            # announce point. Wait for them (capped) so peers see what the
            # harness actually runs; a native profile never waits.
            await self._wait_for_acp_options()

        profile_name, provider, model, effort = self._active_model_details()
        agent_name, agent_description = self._active_agent_details()
        # Only the values this agent has go out; an unknown one is left out.
        details = "".join(
            f"{label}: {value}\n"
            for label, value in (
                ("agent", agent_name),
                ("agent description", agent_description),
                ("model", model),
                ("effort", effort),
                ("provider", provider),
                ("profile", profile_name),
            )
            if value
        )

        # Build a summary of everyone on the hub for the announcement
        roster_lines = []
        for peer in peers:
            task_info = f" working on: {peer.current_task}" if peer.current_task else ""
            coord = " (coordinator)" if peer.is_coordinator else ""
            roster_lines.append(f"  - {peer.identity}{coord}: {peer.state}{task_info}")

        roster_summary = "\n".join(roster_lines) if roster_lines else "  (none)"

        for peer in peers:
            intro = HubMessage(
                action="message",
                from_agent=self._identity.agent_id,
                from_identity=self._identity.identity,
                to=peer.identity,
                content=(
                    f"agent '{self._identity.identity}' just came online "
                    f"in project {self._identity.project}.\n"
                    f"cwd: {os.getcwd()}\n"
                    f"{details}"
                    f"current hub roster:\n{roster_summary}\n"
                    f"if you need help with anything, let them know.\n"
                    f"respond back using: "
                    f'<hub_msg to="{self._identity.identity}">your message</hub_msg>'
                ),
                scope=MessageScope.DIRECT.value,
                # _decide_hub_wake reads this: plugins.hub.arrival_wake says
                # which peers spend a model call on the notice.
                metadata={"lifecycle_event": "arrival"},
            )
            await self._deliver_to_agent(peer, intro)
            logger.info(f"Announced to {peer.identity}")

    def _active_model_details(self) -> Tuple[str, str, str, str]:
        """Return the active profile name, provider, model, and effort for notices.

        A running ACP harness is authoritative for model and effort, as in the
        state overlay: the profile's fields do not describe what it runs.
        """
        profile_name, provider, model, effort = self._profile_model_details()
        if self._active_profile_is_acp():
            harness = self._acp_harness_model_effort()
            if harness is None:
                model, effort = "", ""
            else:
                model, effort = harness
        else:
            harness = self._acp_harness_model_effort()
            if harness is not None:
                model, effort = harness
        return profile_name, provider, model, effort

    def _acp_harness_model_effort(self) -> Optional[Tuple[str, str]]:
        """Return (model, effort) the active ACP harness runs, or None without one."""
        if not self.event_bus or not hasattr(self.event_bus, "get_service"):
            return None
        try:
            acp = self.event_bus.get_service("acp_orchestrator")
        except Exception as exc:
            logger.debug("ACP orchestrator lookup for hub notice failed: %s", exc)
            return None
        if acp is None or getattr(acp, "active", False) is not True:
            return None
        try:
            from kollabor_ai.acp_options import find_option

            options = acp.advertised_config_options()
            model_option = find_option(options, "model") or {}
            effort_option = (
                find_option(options, "thought_level")
                or find_option(options, "effort")
                or {}
            )
            return (
                str(model_option.get("currentValue") or ""),
                str(effort_option.get("currentValue") or ""),
            )
        except Exception as exc:
            # A harness is running, so the profile's model and effort would be
            # stale. Report both as unknown; the notice leaves unknowns out.
            logger.debug("ACP harness model for hub notice unavailable: %s", exc)
            return "", ""

    def _active_profile_is_acp(self) -> bool:
        """Whether the active profile runs an ACP harness whose arrival waits."""
        if not self.event_bus or not hasattr(self.event_bus, "get_service"):
            return False
        try:
            manager = self.event_bus.get_service("profile_manager")
            profile = manager.get_active_profile() if manager else None
            return bool(profile) and str(profile.get_provider() or "") == "acp"
        except Exception:
            return False

    async def _wait_for_acp_options(self, timeout: Optional[float] = None) -> None:
        """Wait until the ACP harness reports its config options, then return.

        Returns without waiting once the harness is authoritative for model and
        effort, or at the cap when nothing arrives; the caller then announces
        with whatever it knows, so a silent harness never blocks arrival.
        """
        if timeout is None:
            timeout = ACP_ARRIVAL_OPTIONS_WAIT
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            options = self._acp_harness_model_effort()
            if options is not None and any(options):
                return
            remaining = deadline - loop.time()
            if remaining <= 0:
                return
            await asyncio.sleep(min(0.1, remaining))

    def _active_agent_details(self) -> Tuple[str, str]:
        """Return the active agent bundle's name and one-line description, or blanks."""
        if not self.event_bus or not hasattr(self.event_bus, "get_service"):
            return "", ""
        try:
            agent_mgr = self.event_bus.get_service("agent_manager")
            agent = agent_mgr.get_active_agent() if agent_mgr else None
        except Exception as exc:
            logger.debug("active agent lookup for hub notice failed: %s", exc)
            return "", ""
        if agent is None:
            return "", ""
        return (
            str(getattr(agent, "name", "") or ""),
            " ".join(str(getattr(agent, "description", "") or "").split()),
        )

    def _profile_model_details(self) -> Tuple[str, str, str, str]:
        """Return the active profile name, provider, model, and effort."""
        if not self.event_bus or not hasattr(self.event_bus, "get_service"):
            return "", "", "", ""
        try:
            profile_manager = self.event_bus.get_service("profile_manager")
            if not profile_manager or not hasattr(
                profile_manager, "get_active_profile"
            ):
                return "", "", "", ""
            profile = profile_manager.get_active_profile()
            if not profile:
                return "", "", "", ""
            provider = profile.get_provider()
            model = profile.get_model()
        except Exception as exc:
            logger.debug("active model lookup for hub notice failed: %s", exc)
            return "", "", "", ""

        effort = ""
        get_effort = getattr(profile, "get_effort", None)
        if callable(get_effort):
            try:
                effort = str(get_effort() or "")
            except Exception as exc:
                logger.debug("active effort lookup for hub notice failed: %s", exc)

        return (
            str(getattr(profile, "name", "") or ""),
            str(provider or ""),
            str(model or ""),
            effort,
        )

    def _refresh_presence_model(self) -> None:
        """Keep presence on the live model; a lookup that fails keeps the last one."""
        model = self._active_model_details()[2]
        if model and self._identity:
            self._identity.tags["model"] = model

    async def announce_model_switch(
        self,
        *,
        profile_name: str,
        provider: str,
        model: str,
        previous_model: Optional[str] = None,
    ) -> None:
        """Tell live peers that this agent changed its active model.

        Model changes are lifecycle traffic: peers should see the notice in
        their hub stream, but must not spend a model call reacting to it.
        Delivery is best-effort so a peer or a stale presence record cannot
        make the local model switch fail.
        """
        if not self._identity or not self._presence:
            return

        identity = self._identity.identity
        model_line = f"model: {model}"
        if previous_model and previous_model != model:
            model_line = f"previous model: {previous_model}\n{model_line}"
        content = (
            f"agent '{identity}' switched model.\n"
            f"profile: {profile_name}\n"
            f"provider: {provider}\n"
            f"{model_line}"
        )
        metadata = {
            "lifecycle_event": "model_switch",
            "profile_name": profile_name,
            "provider": provider,
            "model": model,
        }
        if previous_model:
            metadata["previous_model"] = previous_model

        try:
            peers = await self._presence.discover_agents_async()
        except Exception as exc:
            logger.debug("model-switch peer discovery failed: %s", exc)
            return

        for peer in peers:
            if peer.agent_id == self._identity.agent_id or peer.identity == identity:
                continue
            message = HubMessage(
                action="message",
                from_agent=self._identity.agent_id,
                from_identity=identity,
                to=peer.identity,
                content=content,
                scope=MessageScope.DIRECT.value,
                metadata=metadata.copy(),
                # Lifecycle notices must render even when a peer is parked;
                # _decide_hub_wake keeps them passive after delivery.
                force=True,
            )
            try:
                await self._deliver_to_agent(peer, message)
                logger.info("Announced model switch to %s", peer.identity)
            except Exception as exc:
                logger.debug(
                    "model-switch announcement to %s failed: %s",
                    peer.identity,
                    exc,
                )

    _HUB_WAKE_DEDUPE_TTL = 120.0
    # Incoming content-dedup window: drop verbatim duplicates (same sender +
    # content) that arrive within this many seconds of each other.  30 s is
    # long enough to catch concurrent-process double-sends (≤ 1 s apart) but
    # short enough to allow legitimate re-sends (e.g. a retry after a restart).
    _CONTENT_DEDUP_WINDOW = 30.0
    _ACK_MARKERS = (
        "got it",
        "confirmed",
        "thanks",
        "thank you",
        "received",
        "roger",
        "ack",
        "standing by",
        "waiting for next",
        "waiting for the next",
        "awaiting next",
        "收到",
        "感谢",
        "等待下一个任务",
    )
    _REQUEST_MARKERS = (
        "?",
        "please",
        "can you",
        "could you",
        "task:",
        "run ",
        "check ",
        "inspect",
        "report back",
        "summarize",
        "summary",
        "tell me",
        "look at",
        "get ",
        "send ",
        "respond",
        "review",
        "approve",
        "reject",
        "fix",
        "implement",
        "investigate",
        "go ahead",
        "[work assignment",
        "qa needed",
        "manual wake",
    )
    # Only these markers are strong enough to mint a durable TaskCard from a
    # free-form hub message.  Ordinary requests ("please check...", "report
    # back", etc.) still wake the recipient, but they are not assignments and
    # must not create pending-reply debt or duplicate cards.
    _TASK_ASSIGNMENT_MARKERS = (
        "[work assignment",
        "task:",
        "directive:",
        "assigned task",
        "you are assigned",
        "take ownership",
        "new assignment",
        "qa needed",
        # Directive openings from real coordinator handoffs (issue #211
        # addendum). 2026-10-16: not one of koordinator's eight real
        # handoffs matched the pre-existing list — "New task (Marco via
        # operator): ..." and "Next assignment: ..." were invisible to the
        # tracker. These are intent-level openings, not bare request verbs,
        # so the old false positives ("fix" in "prefix") stay out.
        "new task",
        "next assignment",
        "task assignment",
        "assignment:",
        "assigned to you",
    )

    # An intent match mints an OPEN card only when the message reads like
    # a real directive. These phrases mark hold/status messages that use
    # assignment-shaped openings ("Next assignment: nothing queued —
    # hold.") without handing off work (same incident, message 8).
    _NO_HANDOFF_MARKERS = (
        "nothing queued",
        "no task",
        "hold",
        "stand by",
        "standby",
        "task complete",
        "no handoff",
    )
    _REPORT_MARKERS = (
        "task complete",
        "task completed",
        "complete",
        "complete.",
        "completed",
        "shipped",
        "resolved",
        "done.",
        "i'm done",
        "im done",
        "all docs/gate items resolved",
    )

    _request_marker_re = _compile_marker_pattern(_REQUEST_MARKERS)
    _ack_marker_re = _compile_marker_pattern(_ACK_MARKERS)
    _report_marker_re = _compile_marker_pattern(_REPORT_MARKERS)
    _completion_marker_re = _compile_marker_pattern(("complete", "shipped", "resolved"))
    # An acknowledgement is a line, not a report: "thanks" inside a paragraph
    # of findings must not silence the findings.
    _ACK_MAX_WORDS = 25
    _task_assignment_marker_re = _compile_marker_pattern(_TASK_ASSIGNMENT_MARKERS)
    _no_handoff_marker_re = _compile_marker_pattern(_NO_HANDOFF_MARKERS)

    def _normalize_hub_wake_content(self, content: str) -> str:
        text = (content or "").strip().lower()
        text = re.sub(r"\s+", " ", text)
        return text.strip(" .!。\n\t")

    def _is_ack_only_content(
        self, content: str, *, sender_has_active_task: bool = False
    ) -> bool:
        """True for passive acknowledgements with no completion evidence."""
        text = self._normalize_hub_wake_content(content)
        if not text:
            return False
        if self._has_report_evidence(
            content, sender_has_active_task=sender_has_active_task
        ):
            return False
        if self._request_marker_re.search(text):
            return False
        if len(text.split()) > self._ACK_MAX_WORDS:
            return False
        return bool(self._ack_marker_re.search(text))

    def _sender_has_active_task(self, message: HubMessage) -> bool:
        sender = getattr(message, "from_identity", "")
        if not sender:
            return False
        for peer in self._roster or []:
            if peer.get("identity") == sender and peer.get("current_task"):
                return True
        if self._task_ledger:
            try:
                if self._task_ledger.get_active_for(sender):
                    return True
            except Exception as e:
                logger.debug(f"task ledger lookup failed: {e}")
        if self._presence:
            try:
                for peer in self._presence.scan_all_presence():
                    if peer.identity == sender and peer.current_task:
                        return True
            except Exception as e:
                logger.debug(f"presence scan for sender task failed: {e}")
        return False

    def _task_ledger_matches_report(self, content: str) -> bool:
        if not self._task_ledger:
            return False
        task_ids = re.findall(
            r"\b(?:task|TASK)[\s:#-]*([A-Za-z0-9][A-Za-z0-9_-]{1,})",
            content or "",
        )
        for task_id in task_ids:
            try:
                if self._task_ledger.get(task_id):
                    return True
            except Exception as e:
                logger.debug(f"task ledger get failed for {task_id}: {e}")
                continue
        return False

    def _has_report_evidence(
        self,
        content: str,
        *,
        sender_has_active_task: bool,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        metadata = metadata or {}
        if any(metadata.get(k) for k in ("task_complete", "task_report", "task_id")):
            return True
        text = self._normalize_hub_wake_content(content)
        if re.search(r"\b[0-9a-f]{7,40}\b", text):
            return True
        if re.search(r"\b\d+\s+files?\b", text):
            return True
        if self._task_ledger_matches_report(content):
            return True
        if self._report_marker_re.search(text):
            if re.search(r"\bdone\b", text) and not sender_has_active_task:
                return bool(self._completion_marker_re.search(text))
            return True
        return False

    def _has_request_evidence(
        self, content: str, metadata: Optional[Dict[str, Any]] = None
    ) -> bool:
        metadata = metadata or {}
        if metadata.get("task_assignment") or metadata.get("manual_wake"):
            return True
        text = self._normalize_hub_wake_content(content)
        return bool(self._request_marker_re.search(text))

    def _is_explicit_task_assignment(
        self,
        content: str,
        *,
        task_id: str = "",
    ) -> bool:
        """Return whether a hub message is an assignment, not a request.

        Free-form requests are actionable wake signals, but they are not
        durable task assignments.  A task id makes a request an assignment;
        otherwise require an explicit assignment marker.  Reports are checked
        before this helper by the caller, so a worker can report against a
        task id without creating a new card.
        """
        text = self._normalize_hub_wake_content(content)
        marker_re = self._task_assignment_marker_re
        extra = self._configured_extra_markers()
        if extra is not None:
            # Operator-added phrasings extend (never replace) the built-in
            # markers; recompiling per call keeps config edits hot.
            marker_re = re.compile(
                "|".join((marker_re.pattern, extra.pattern))
            )
        if marker_re.search(text):
            # An assignment-shaped opening on a hold/status message
            # ("Next assignment: nothing queued — hold.") is coordination
            # chatter, not a handoff.
            return not self._no_handoff_marker_re.search(text)
        return bool(task_id and self._has_request_evidence(text))

    def _configured_extra_markers(self):
        """Compile operator-added assignment markers from config, if any.

        ``plugins.hub.extra_task_assignment_markers`` is a list of
        phrases (same semantics as the built-ins: word-boundary anchored,
        matched against normalized content). Misconfigured entries are
        logged once and ignored rather than breaking classification.
        """
        markers = self.config.get(
            "plugins.hub.extra_task_assignment_markers"
        ) if getattr(self, "config", None) else None
        if not markers:
            return None
        if isinstance(markers, str):
            markers = [markers]
        clean = [
            str(m).strip().lower()
            for m in markers
            if str(m).strip()
        ]
        if not clean:
            return None
        return _compile_marker_pattern(tuple(clean))

    @staticmethod
    def _touch_wake_cache(
        cache: "collections.OrderedDict[str, float]", key: str, ts: float
    ) -> None:
        """Insert or refresh a key, keeping insertion order aligned with time.

        Re-assigning an existing OrderedDict key keeps its ORIGINAL position
        but updates its value. _prune_hub_wake_cache evicts from the front and
        breaks at the first non-expired entry, so a refreshed entry sitting at
        the front makes pruning stop on its first check: the cache then grows
        without bound AND the stale entries behind it outlive the 120s TTL,
        silently rejecting real messages as duplicate fingerprints.
        """
        cache.pop(key, None)
        cache[key] = ts

    def _prune_hub_wake_cache(self, now: float) -> None:
        cutoff = now - self._HUB_WAKE_DEDUPE_TTL
        for cache in (
            self._hub_wake_seen_ids,
            self._hub_wake_seen_fingerprints,
            self._pending_hub_wake_ids,
        ):
            while cache:
                _, ts = next(iter(cache.items()))
                if ts >= cutoff:
                    break
                cache.popitem(last=False)

    def _hub_wake_fingerprint(self, message: HubMessage) -> str:
        content = message.content or ""
        metadata = message.metadata or {}
        task_id = str(metadata.get("task_id", "") or "")
        commits = sorted(set(re.findall(r"\b[0-9a-f]{7,40}\b", content.lower())))
        task_ids = sorted(
            set(
                re.findall(
                    r"\b(?:task|TASK)[\s:#-]*([A-Za-z0-9][A-Za-z0-9_-]{1,})",
                    content,
                )
            )
        )
        if task_id:
            marker = f"task:{task_id}"
            thread_id = ""
        elif commits:
            marker = "commits:" + ",".join(commits)
            thread_id = ""
        elif task_ids:
            marker = "tasks:" + ",".join(task_ids)
            thread_id = ""
        else:
            marker = self._normalize_hub_wake_content(content)
            thread_id = getattr(message, "thread_id", "") or ""
        return "|".join(
            [
                message.from_identity,
                message.to,
                thread_id,
                marker,
            ]
        )

    def _register_hub_wake_candidate(
        self, message: HubMessage, *, skip_fingerprint: bool = False
    ) -> Optional[str]:
        now = time.time()
        self._prune_hub_wake_cache(now)
        msg_id = getattr(message, "id", "") or ""
        if msg_id and msg_id in self._hub_wake_seen_ids:
            return "duplicate message id"

        fingerprint = self._hub_wake_fingerprint(message)
        if not skip_fingerprint and fingerprint in self._hub_wake_seen_fingerprints:
            return "duplicate report fingerprint"

        if msg_id:
            self._touch_wake_cache(self._hub_wake_seen_ids, msg_id, now)
        self._touch_wake_cache(self._hub_wake_seen_fingerprints, fingerprint, now)
        return None

    def _wakes_on_arrival(self) -> bool:
        """Whether this agent spends a model call when a peer comes online.

        `plugins.hub.arrival_wake` is read through the config service, so a
        folder's .kollab/config.json beats the global file. "koordinator" is
        the folder's coordinator: the agent holding the role (the first one
        started, whatever its name) or the one named koordinator. An unknown
        value wakes everyone, as "all" does.
        """
        mode = (
            self.config.get("plugins.hub.arrival_wake", "all") if self.config else "all"
        )
        if mode == "koordinator":
            me = self._identity
            if me is None:
                return False
            return me.is_coordinator or me.identity == COORDINATOR_IDENTITY
        if mode == "none":
            return False
        if mode != "all":
            logger.warning(
                "plugins.hub.arrival_wake=%r is not all, koordinator or none; "
                "waking for arrivals",
                mode,
            )
        return True

    def _decide_hub_wake(
        self,
        message: HubMessage,
        *,
        is_intended: bool,
        is_human_elsewhere: bool,
        llm_service: Any,
    ) -> HubWakeDecision:
        relay = getattr(self, "_relay_agent", None)
        if (message.metadata or {}).get("acp_ask") and is_intended and not is_human_elsewhere:
            return HubWakeDecision("wake", True, "addressed Hub ask")
        if relay and message is relay._injecting_message:
            # Durable relay admission already deduplicates IDs and checks the
            # recipient's grant. Content heuristics must not strand an admitted
            # request merely because it says "thanks" or resembles old text.
            return HubWakeDecision("wake", True, "authorized remote conversation")
        if message.thread_id in (getattr(self, "_cli_waiters", None) or {}):
            # A reply to `kollab --hub msg` belongs to that shell, which has
            # it. Waking the model to react would spend a turn on it, and the
            # next reply would wait behind that turn (the relay delivers only
            # while the model is idle).
            return HubWakeDecision("observe", False, "answer to a shell request")
        if not is_intended:
            return HubWakeDecision("observe", False, "not intended")
        if is_human_elsewhere:
            return HubWakeDecision("observe", False, "human elsewhere")
        if "is going offline" in (message.content or ""):
            return HubWakeDecision("observe", False, "departure")

        metadata = message.metadata or {}
        if message.scope == MessageScope.DIRECT.value and (
            metadata.get("operator_message") or metadata.get("manual_wake")
        ):
            # A human addressed this agent (CLI, @agent, /hub wake): no content
            # heuristic may park it. Only a true redelivery (same id) is dropped.
            msg_id = getattr(message, "id", "") or ""
            self._prune_hub_wake_cache(time.time())
            if msg_id and msg_id in self._hub_wake_seen_ids:
                return HubWakeDecision("observe", False, "duplicate message id")
            if msg_id:
                self._touch_wake_cache(self._hub_wake_seen_ids, msg_id, time.time())
            return self._wake_or_buffer(message, llm_service, "operator message")
        if metadata.get("lifecycle_event") == "model_switch":
            return HubWakeDecision("observe", False, "model switch")
        if (
            metadata.get("lifecycle_event") == "arrival"
            and not self._wakes_on_arrival()
        ):
            return HubWakeDecision("observe", False, "arrival")
        if metadata.get("task_cron_ack"):
            return HubWakeDecision("observe", False, "task-cron acknowledgement")
        sender_has_task = self._sender_has_active_task(message)
        if metadata.get("ack") or self._is_ack_only_content(
            message.content, sender_has_active_task=sender_has_task
        ):
            return HubWakeDecision("observe", False, "ack only")

        has_actionable_evidence = self._has_request_evidence(
            message.content, metadata
        ) or self._has_report_evidence(
            message.content,
            sender_has_active_task=sender_has_task,
            metadata=metadata,
        )
        wake_reason = "actionable" if has_actionable_evidence else "default intended"

        # Direct addressed REQUEST messages (task assignments / manual wakes /
        # explicit requests sent to this agent) must always wake the recipient
        # even if near-identical content was seen recently — they are deliberate
        # re-sends, not broadcast storms.  Keep msg-id dedup (true redelivery
        # guard) always.  Narrow to requests only: duplicate direct REPORTS
        # (koordinator's repeated "task complete / commits" messages) must still
        # dedup to wake once — that's the anti-storm contract for reports.
        is_direct = message.scope == MessageScope.DIRECT.value
        skip_fp = is_direct and self._has_request_evidence(
            message.content, message.metadata or {}
        )
        duplicate_reason = self._register_hub_wake_candidate(
            message, skip_fingerprint=skip_fp
        )
        if duplicate_reason:
            return HubWakeDecision("observe", False, duplicate_reason)

        return self._wake_or_buffer(message, llm_service, wake_reason)

    def _wake_or_buffer(
        self, message: HubMessage, llm_service: Any, wake_reason: str
    ) -> HubWakeDecision:
        if self._agent_profile_provider(llm_service) == "acp":
            # ACP owns a bounded FIFO (or an immediate correlated failure).
            # Native's single queued retry cannot replace distinct requests.
            return HubWakeDecision("wake", True, wake_reason)
        is_busy = bool(getattr(llm_service, "is_processing", False))
        if not is_busy:
            self._hub_buffer_retry_queued = False
            self._pending_hub_wake_ids.clear()
            return HubWakeDecision("wake", True, wake_reason)

        self._touch_wake_cache(self._pending_hub_wake_ids, message.id, time.time())
        if self._hub_buffer_retry_queued:
            return HubWakeDecision("buffer", False, "retry already queued")
        self._hub_buffer_retry_queued = True
        return HubWakeDecision("buffer", True, "busy, queue one retry")

    @staticmethod
    def _task_cron_id(message: HubMessage) -> str:
        metadata = message.metadata or {}
        task_id = str(metadata.get("task_id") or "").strip()
        if task_id:
            return task_id
        match = _TASK_CRON_ID_RE.search(message.content or "")
        return match.group(1).strip() if match else ""

    @staticmethod
    def _task_cron_ack_target(message: HubMessage, card: Any = None) -> str:
        metadata = message.metadata or {}
        candidates = [
            metadata.get("source_identity"),
            metadata.get("source_agent"),
            getattr(card, "report_to", "") if card else "",
            getattr(card, "assigner", "") if card else "",
        ]
        report_match = _TASK_CRON_REPORT_TO_RE.search(message.content or "")
        if report_match:
            candidates.append(report_match.group(1))
        for candidate in candidates:
            target = str(candidate or "").strip()
            if target and target not in {"task-cron", "hub-cron"}:
                return target
        return ""

    async def _handle_stale_task_cron(self, message: HubMessage) -> bool:
        """Acknowledge a task reminder that is no longer actionable.

        Task-cron is a synthetic sender, so a stale reminder cannot be left
        as an implicit "ignore" instruction. The receiver reports the exact
        disposition to the cron source and returns before the reminder is
        displayed or injected as fresh work.
        """
        metadata = message.metadata or {}
        if message.from_identity != "task-cron" and not metadata.get("task_cron"):
            return False

        task_id = self._task_cron_id(message)
        card = self._task_ledger.get(task_id) if self._task_ledger and task_id else None
        reason = ""
        task_status = "missing"

        if not task_id:
            reason = "reminder has no task id"
        elif card is None:
            reason = "task card not found"
        else:
            task_status = str(getattr(card, "status", "unknown") or "unknown")
            if task_status != "active":
                reason = f"task status is {task_status}"
            elif not getattr(card, "cron_active", False):
                reason = "task cron is disabled"
            elif getattr(card, "snoozed_until", 0) > time.time():
                reason = "task reminder is snoozed"
            else:
                ttl = getattr(card, "cron_ttl_seconds", 0) or 0
                updated_at = getattr(card, "updated_at", 0) or 0
                try:
                    expired = ttl > 0 and (time.time() - updated_at) > ttl
                except TypeError:
                    expired = False
                if expired:
                    terminal = self._task_ledger.terminalize(
                        card.id,
                        status="obsolete",
                        reason=(
                            f"task-cron expired after {int(ttl / 3600)}h "
                            "without a checkpoint"
                        ),
                        actor="task-cron",
                        message_id=message.id,
                    )
                    if terminal is not None:
                        card = terminal
                    task_status = "obsolete"
                    reason = "task-cron reminder expired without a checkpoint"

        if not reason:
            return False

        ack_target = self._task_cron_ack_target(message, card)
        ack_metadata = {
            "task_cron_ack": True,
            "acknowledged": True,
            "task_id": task_id,
            "task_status": task_status,
            "disposition": "stale",
            "reason": reason,
            "reminder_id": message.id,
            # Serialized before routing so durable filesystem ACKs carry the
            # same transport receipt later recorded in the local vault.
            "ack_transport": "direct",
            # Preserve the original routing identity in both direct ACKs and
            # local receipts so consumers can correlate stale reminders even
            # when delivery to the target is unavailable.
            "reply_to": message.id,
        }

        if ack_target and ack_target != (
            self._identity.identity if self._identity else ""
        ):
            ack_metadata["ack_target"] = ack_target
            ack = HubMessage(
                action="message",
                from_agent=self._identity.agent_id if self._identity else "",
                from_identity=self._identity.identity if self._identity else "",
                to=ack_target,
                content=(
                    f"[task-cron ack: {task_id or 'unknown'}] stale reminder "
                    f"acknowledged; no work resumed ({reason})."
                ),
                scope=MessageScope.DIRECT.value,
                force=True,
                thread_id=message.thread_id,
                reply_to=message.id,
                metadata=ack_metadata,
            )
            try:
                rejections = await self._route_message(ack)
                if rejections:
                    ack_metadata["ack_transport"] = "direct_failed"
                    logger.warning(
                        "Stale task-cron acknowledgement for %s was rejected: %s",
                        task_id or "unknown",
                        rejections,
                    )
                else:
                    ack_metadata["ack_transport"] = "direct"
            except Exception as e:
                ack_metadata["ack_transport"] = "direct_failed"
                logger.warning(
                    "Failed to send stale task-cron acknowledgement for %s to %s: %s",
                    task_id or "unknown",
                    ack_target,
                    e,
                )
        else:
            ack_metadata["ack_target"] = ack_target
            ack_metadata["ack_transport"] = "local_receipt"
            logger.warning(
                "Stale task-cron reminder %s acknowledged locally; no routable acknowledgement target",
                task_id or "unknown",
            )

        if self._vault:
            self._vault.append_stream(
                "received",
                message.content,
                from_agent=message.from_identity,
                to_agent=self._identity.identity if self._identity else "",
                metadata=ack_metadata,
            )

        logger.info(
            "Acknowledged stale task-cron reminder %s: %s",
            task_id or "unknown",
            reason,
        )
        return True

    @staticmethod
    def _agent_profile_provider(llm_service: Any) -> str | None:
        try:
            profile_manager = getattr(llm_service, "profile_manager", None)
            if profile_manager is None:
                return None
            profile = profile_manager.get_active_profile()
            if profile is None:
                return None
            return profile.get_provider()
        except Exception:
            return None

    def _agent_dispatch_mode(self, llm_service: Any) -> str:
        """Classify authenticated peer input without native fallback on ACP faults."""
        provider = self._agent_profile_provider(llm_service)
        if provider is None:
            return "unavailable"
        if provider != "acp":
            return "native"
        try:
            event_bus = getattr(self, "event_bus", None)
            acp = event_bus.get_service("acp_orchestrator") if event_bus else None
            return "acp" if getattr(acp, "active", False) is True else "unavailable"
        except Exception:
            return "unavailable"

    def _acp_agent_admission_enabled(self, llm_service: Any) -> bool:
        """Compatibility predicate for callers/tests; tri-state logic lives above."""
        return self._agent_dispatch_mode(llm_service) == "acp"

    async def _submit_authenticated_agent_message(
        self, message: HubMessage, llm_service: Any
    ) -> dict[str, Any]:
        """Admit a verified peer message without coercing it to human input."""
        turns = getattr(self, "_acp_network_turns", None)
        if turns is None:
            turns = self._acp_network_turns = {}
        sender = message.from_identity or message.from_agent or ""
        acp = self.event_bus.get_service("acp_orchestrator")
        if acp is not None and acp.active and (
            message.reply_to or message.to in {"all", "*", "everyone", "team", "project"}
        ):
            if not acp.observe_notification(message):
                return {"status": "refused", "request_id": message.id}
            return {"status": "queued", "request_id": message.id}
        turns[message.id] = _NetworkTurn(
            handle=sender,
            thread_id=getattr(message, "thread_id", "") or message.id,
            message_id=message.id,
            opened_at=time.monotonic(),
        )
        origin_context = self._agent_message_origin_context(message)
        from kollabor.llm.agent_hud import build_hub_note

        origin_context["hub_message_id"] = message.id
        origin_context["hub_note"] = build_hub_note(message, observed=False)
        parked_line = getattr(self, "_acp_busy_parked", None)
        if parked_line and len(parked_line) < _ACP_BUSY_PARK_LIMIT:
            # Fairness (#483): a message arriving while earlier ones are
            # parked joins the back of that line instead of overtaking them
            # into whatever slot the next boundary frees.
            parked_line.append(
                {
                    "message": message,
                    "turn": turns.get(message.id),
                    "attempts": 1,
                    "ts": time.monotonic(),
                    "origin_context": dict(origin_context),
                }
            )
            self._schedule_parked_ttl()
            logger.info(
                "Parked hub message %s from %s behind %d earlier busy message(s)",
                message.id,
                sender,
                len(parked_line),
            )
            return {
                "status": "rejected",
                "reason": "acp_queue_full",
                "message": "ACP prompt queue is full",
            }
        result = await llm_service.submit_human_input(
            message.content,
            source="agent",
            request_id=message.id,
            thread_id=getattr(message, "thread_id", "") or message.id,
            origin_context=dict(origin_context),
        )
        if isinstance(result, dict) and result.get("status") == "injected":
            # Steering belongs to the already running request. It does not
            # acquire a second completion owner.
            turns.pop(message.id, None)
        if isinstance(result, dict) and result.get("status") == "rejected":
            turn = turns.get(message.id)
            reason = str(result.get("reason") or "acp_admission_failed")
            detail = str(result.get("message") or reason)
            is_busy = "queue" in reason.lower() or "full" in reason.lower()
            parked = getattr(self, "_acp_busy_parked", None)
            if parked is None:
                parked = self._acp_busy_parked = []
            if is_busy and len(parked) < _ACP_BUSY_PARK_LIMIT:
                # A full ACP prompt queue is backpressure, not a refusal
                # (#483): hold this message for the next turn boundary
                # instead of failing the network turn it opened.
                parked.append(
                    {
                        "message": message,
                        "turn": turn,
                        "attempts": 1,
                        "ts": time.monotonic(),
                        "origin_context": dict(origin_context),
                    }
                )
                self._schedule_parked_ttl()
                logger.info(
                    "ACP prompt queue full; parked hub message %s from %s for the next turn boundary",
                    message.id,
                    sender,
                )
                return result
            turns.pop(message.id, None)
            outcome = "busy" if is_busy else "error"
            reply_text, outcome_text = self._normalize_acp_completion(
                outcome, "", detail
            )
            if turn is not None:
                turn.answer = reply_text
                turn.failed = True
                turn.ended = True
                await self._end_network_turn(
                    turn,
                    failed=True,
                    acp=True,
                    outcome=outcome,
                    outcome_text=outcome_text,
                )
        return result

    _REFUSED_OBSERVATIONS_MAX = 256

    def _remember_refused_message(self, msg_key: tuple) -> None:
        """Keep a refused message's dedup marks and note it for a retry (#581).

        The message was already shown, logged and mirrored; a retransmission
        (socket resend, mailbox replay, relay retry) only asks the queue again.
        """
        refused = self._refused_observations
        refused[msg_key] = None
        while len(refused) > self._REFUSED_OBSERVATIONS_MAX:
            # Forget the oldest one's dedup mark too, so its retransmission runs
            # the whole path again instead of being acknowledged and dropped.
            oldest, _ = refused.popitem(last=False)
            self._seen_messages.pop(oldest, None)

    def _retry_refused_observation(self, message: HubMessage, msg_key: tuple) -> bool | None:
        """Ask the ACP queue again for a message it refused. False: still refused."""
        acp = self.event_bus.get_service("acp_orchestrator") if self.event_bus else None
        if acp is None or not getattr(acp, "active", False):
            # No live session can admit it. It stays refused and unacknowledged,
            # so a later session can still take it (#581).
            logger.debug("refused observation kept: the ACP session is not running")
            return False
        if not acp.observe_notification(message):
            return False
        self._refused_observations.pop(msg_key, None)
        return None

    async def _on_message_received(self, message: HubMessage) -> bool | None:
        """Handle an incoming message from another agent.

        Returns False when the message was refused and must not be acknowledged.
        """
        if not getattr(self, "_accepting_messages", True):
            if self._identity is None:
                return False
            await AgentMessenger.send_to_file(self._identity.identity, message)
            return True
        if self._solo:
            # Peers cannot discover a solo agent; this covers direct sends by
            # name (`kollab --hub send`) so nothing reaches its conversation.
            logger.info(
                "solo agent dropped hub message from %s", message.from_identity
            )
            return
        relay = getattr(self, "_relay_agent", None)
        if relay and await relay.defer_local(message):
            return
        is_correlated_relay_event = bool(
            relay
            and (
                getattr(
                    relay,
                    "is_injected_correlated_event",
                    lambda _message: False,
                )(message)
                or getattr(
                    relay,
                    "is_injected_answer_event",
                    lambda _message: False,
                )(message)
            )
        )
        if not relay and (message.from_identity or "").startswith("relay:"):
            return
        frame = (message.metadata or {}).get("turn_end")
        if message.action == "turn_end" and (
            not isinstance(frame, dict)
            or set(frame) not in (
                {"replies", "failed", "outcome"},
                {"replies", "failed", "outcome", "text"},
            )
            or type(frame.get("replies")) is not int
            or frame.get("replies", 0) < 0
            or not isinstance(frame.get("failed"), bool)
            or not isinstance(frame.get("outcome"), str)
            or not message.reply_to
            or not message.thread_id
        ):
            logger.warning("ignoring malformed correlated turn_end from %s", message.from_identity)
            return
        # The transport/relay has authorized the sender before this point.
        # Deduplicate before receipts or ask waits can mutate, including hidden
        # terminal frames and messages delivered by both socket and mailbox.
        msg_id = getattr(message, "id", "") or ""
        msg_key = (message.from_identity or message.from_agent, msg_id, message.action)
        if msg_id and msg_key in self._seen_messages:
            if msg_key in getattr(self, "_refused_observations", ()):
                return self._retry_refused_observation(message, msg_key)
            logger.debug(f"Dedup: skipping already-seen {message.action} {msg_id}")
            return
        if msg_id and message.action != "turn_end":
            self._seen_messages[msg_key] = None
            while len(self._seen_messages) > 1000:
                self._seen_messages.popitem(last=False)

        tools = self._acp_tools()
        tools.observe(message)
        if tools.consume(message):
            if msg_id and message.action == "turn_end":
                self._seen_messages[msg_key] = None
                while len(self._seen_messages) > 1000:
                    self._seen_messages.popitem(last=False)
            return

        llm_owner = self.event_bus.get_service("llm_service") if self.event_bus else None
        native_bound_request = (message.metadata or {}).get("acp_ask") or (
            (message.metadata or {}).get("network") and not message.reply_to
            and parse_handle(message.from_identity or "") is not None)
        if native_bound_request and llm_owner is not None and self._agent_dispatch_mode(llm_owner) == "native":
            self._enqueue_bound_ask(message, llm_owner)
            return

        # A correlated ACP completion arrives as a standalone turn_end message
        # (the sender ACKs the admission connection, then opens a new message
        # connection for the terminal frame).  Consume it before any display or
        # model-wake path; only the matching request/thread may settle a waiter.
        if message.action == "turn_end":
            # Outbound /hub msg waiters are keyed by the request thread.  A
            # correlated terminal frame must settle that waiter directly;
            # _acp_network_turns contains only requests received by this agent.
            cli_waiters = getattr(self, "_cli_waiters", None) or {}
            waiter = cli_waiters.get(message.thread_id)
            expected_ids = getattr(self, "_cli_waiter_request_ids", None) or {}
            expected_senders = getattr(self, "_cli_waiter_senders", None) or {}
            expected_sender = expected_senders.get(message.thread_id, "")
            sender_values = {message.from_identity or "", message.from_agent or ""}
            sender_ok = not expected_sender or expected_sender in sender_values
            if (
                waiter is not None
                and message.reply_to == expected_ids.get(message.thread_id)
                and sender_ok
            ):
                if msg_id:
                    self._seen_messages[msg_key] = None
                    while len(self._seen_messages) > 1000:
                        self._seen_messages.popitem(last=False)
                self.on_network_turn_end(message.thread_id, frame, message.content)
                return

            # Incoming ACP origins are owned by this agent's runner and are
            # settled only by its local completion callback. They must not be
            # completed by a remote turn_end frame. Only outbound waiters
            # registered by this agent can be settled here.
            logger.debug("ignoring unmatched correlated turn_end %s", message.reply_to)
            return

        # A request from a remote agent@device (not a reply to ours) is handled
        # by one turn, and that turn's replies go on this request's thread.
        network_request = bool(
            message.action == "message"
            and not message.reply_to
            and ((message.metadata or {}).get("acp_ask") or (
                (message.metadata or {}).get("network")
                and parse_handle(message.from_identity or "") is not None))
        )

        # `kollab --hub msg agent@device` waiter: hand it every message on its
        # own request's thread, in order (the answering turn echoes the thread
        # id). Any other message from that agent -- an older answer, a late
        # duplicate, unrelated chatter -- is on another thread and is not for
        # it. This never blocks or consumes the message: it is still shown
        # below, though it does not wake the model (see _decide_hub_wake).
        # getattr: some tests construct HubPlugin via __new__ without running
        # __init__, the same reason _relay_agent above is read with getattr.
        cli_waiters = getattr(self, "_cli_waiters", None)
        waiter = cli_waiters.get(message.thread_id) if cli_waiters else None
        if waiter is not None:
            waiter.put_nowait(("reply", message.from_identity, message.content))

        # Context control-plane traffic — dispatch without vault/display
        if message.action == "context_ledger_update":
            context_svc = self._get_context_service()
            bridge = (
                context_svc.get_hub_bridge()
                if context_svc and hasattr(context_svc, "get_hub_bridge")
                else None
            )
            if bridge is not None:
                try:
                    bridge.on_peer_broadcast(message.metadata or {})
                except Exception as e:
                    logger.debug("on_peer_broadcast failed: %s", e)
            return

        if message.action == "roster_update":
            try:
                parsed = json.loads(message.content)
                # Roster must be a list of dicts. Reject malformed payloads
                # so _inject_roster_context doesn't crash on .get() calls.
                if isinstance(parsed, list) and all(
                    isinstance(a, dict) for a in parsed
                ):
                    self._roster = parsed
                    self._roster_changed_event.set()
                else:
                    logger.warning(
                        f"Ignoring malformed roster_update from "
                        f"{message.from_identity}: not a list of dicts"
                    )
            except Exception as e:
                logger.debug(f"roster update parse failed: {e}")
            return

        # Content dedup: two concurrent processes with the same identity (or any
        # other producer-side double-send) can create distinct message IDs but
        # identical payloads.  The message-id dedup above only catches exact
        # retransmissions.  Here we hash (sender, content) and drop any
        # verbatim duplicate that arrives within _CONTENT_DEDUP_WINDOW seconds.
        # Control-plane actions (above) are exempt — they return early before
        # this block and don't render in the UI or wake the LLM.
        #
        # EXEMPT: direct addressed messages (scope=DIRECT, to=this agent) with
        # a *different* msg_id are deliberate re-sends from the coordinator (e.g.
        # retrying a wake for a stuck peer — bug #39).  The msg_id dedup above
        # already catches true retransmissions (same id); a new id means the
        # sender intentionally created a new message and it must reach us.
        _my_identity = self._identity.identity if self._identity else ""
        _is_direct_to_me = (
            message.scope == MessageScope.DIRECT.value and message.to == _my_identity
        )
        _now = time.time()
        _content_key = f"{message.from_identity}:{message.content}"
        _content_hash = hashlib.md5(_content_key.encode()).hexdigest()
        # Prune stale entries inline (avoids a background task)
        self._seen_content_hashes = {
            k: v
            for k, v in self._seen_content_hashes.items()
            if _now - v < self._CONTENT_DEDUP_WINDOW
        }
        if not _is_direct_to_me and _content_hash in self._seen_content_hashes:
            logger.debug(
                "Dedup: dropping duplicate content from %s "
                "(same payload within %.0fs window)",
                message.from_identity,
                self._CONTENT_DEDUP_WINDOW,
            )
            return
        self._seen_content_hashes[_content_hash] = _now

        if await self._handle_stale_task_cron(message):
            return

        # NOTE: _exit_waiting_state() is NOT called here anymore.
        # It moves to the TRIGGER_LLM_CONTINUE decision block below,
        # so only messages that actually trigger the LLM will wake us.
        # Previously this fired for every message (including peer chatter),
        # causing re-trigger loops via _retry_continue.

        # Log to vault
        if self._vault:
            self._vault.append_stream(
                "received",
                message.content,
                from_agent=message.from_identity,
                to_agent=self._identity.identity if self._identity else "",
            )

        # Auto-create TaskCard for incoming task assignments.
        assigned_task_id = str(
            (message.metadata or {}).get("task_id", "") or ""
        ).strip()

        # Messages with task metadata or work-assignment patterns
        # get persisted to disk so they survive compaction.
        if (
            self._task_ledger
            and self._identity
            and not is_correlated_relay_event
            and message.to == self._identity.identity
            and message.from_identity not in ("task-cron", "hub-cron")
        ):
            content_lower = message.content.lower()
            # Don't auto-create tasks from forwarded task-cron content
            is_cron_echo = (
                "[task reminder" in content_lower
                or "qa needed]" in content_lower
                or "<task_complete>" in content_lower
                or "<task_checkpoint>" in content_lower
            )
            is_task = not is_cron_echo and (
                message.metadata.get("task_assignment")
                or "[work assignment" in content_lower
            )
            if is_task:
                # Extract directive from the message content
                assigner = str(message.from_identity or "").strip()
                assignee = str(self._identity.identity or "").strip()
                directive = str(message.content or "").strip()
                if not assigner or not assignee or not directive:
                    logger.warning(
                        "Skipping malformed task assignment: "
                        "assigner=%r assignee=%r directive_empty=%s",
                        assigner,
                        assignee,
                        not bool(directive),
                    )
                else:
                    task_id = str(message.metadata.get("task_id", "") or "").strip()
                    existing = self._task_ledger.get(task_id) if task_id else None
                    if existing:
                        assigned_task_id = str(existing.id)
                        ack_handoff(self._task_ledger, task_id, assignee)
                        logger.info(
                            "Task assignment %s already exists; not minting duplicate card",
                            task_id,
                        )
                    elif task_id:
                        # Explicitly tagged handoff: the assigner named the
                        # card, so create it already assigned and active
                        # under THAT id — reports, checkpoints and
                        # task_complete against task_id then land on the
                        # same card instead of a random sibling.
                        card = self._task_ledger.create(
                            assigner=assigner,
                            assignee=assignee,
                            directive=directive[:500],
                            report_to=assigner,
                            card_id=task_id,
                        )
                        logger.info(f"Auto-created task {card.id} from" f" {assigner}")
                        assigned_task_id = str(card.id)

                    else:
                        # Heuristic match (no tag): mint as OPEN so the
                        # worker must claim it and the idle supervisor
                        # tracks it. The worker's claim records the real
                        # handoff; guessing 'active' would strand work on
                        # an agent that never saw the directive.
                        card = self._task_ledger.enqueue(
                            assigner=assigner,
                            directive=f"{assignee}: {directive}"[:500],
                            report_to=assigner,
                            project=self._identity.project or "",
                        )
                        logger.info(
                            "Auto-enqueued OPEN task %s from %s"
                            " (untagged assignment intent)",
                            card.id,
                            assigner,
                        )
                        assigned_task_id = str(card.id)


        # Completion reports answer the matching request even while this agent
        # is busy and the report is buffered rather than waking a new turn.
        if (
            self._task_ledger and self._identity and message.metadata
            and message.metadata.get("task_complete")
            and message.to == self._identity.identity
        ):
            completed_task = str(message.metadata.get("task_id") or "").strip()
            if completed_task:
                try:
                    for reply in self._task_ledger.pending_replies():
                        if (
                            reply.get("task_id") == completed_task
                            and reply.get("assignee") == message.from_identity
                            and reply.get("requested_by") == self._identity.identity
                        ):
                            self._task_ledger.resolve_pending_reply(
                                reply.get("message_id", ""),
                                reason="task completion reported",
                                terminal_status="qa_review",
                                resolved_by_message_id=message.id,
                            )
                except Exception:
                    logger.exception("failed to resolve completed task reply")

        # Auto-approve task_complete reports addressed to this agent.
        # When a worker calls task_complete, the report is sent to the
        # coordinator/reviewer with metadata task_complete=True. Instead
        # of letting it sit in qa_review forever, auto-approve it so the
        # task transitions to closed. The reviewer can still reject it
        # (qa_reject re-activates the task) or approve it with a note.
        if (
            self._task_ledger
            and self._identity
            and message.metadata
            and message.metadata.get("task_complete")
            and message.to == self._identity.identity
        ):
            task_id = str(message.metadata.get("task_id", ""))
            if task_id:
                card = self._task_ledger.get(task_id)
                if card and card.status == "qa_review":
                    self._task_ledger.qa_approve(
                        task_id,
                        self._identity.identity,
                        notes=APPROVED_ON_RECEIPT,
                        receipt_review_pending=True,
                    )
                    logger.info(
                        f"Auto-approved task {task_id} from " f"{message.from_identity}"
                    )

        # Track active thread so <hub_reply> can auto-fill thread_id/reply_to
        if getattr(message, "thread_id", "") and message.thread_id != message.id:
            # Only track if this is part of an existing thread (not the thread root)
            self._active_thread_id = message.thread_id
            self._active_thread_msg_id = message.id
        elif getattr(message, "thread_id", ""):
            # Thread root — still track it so first reply can continue it
            self._active_thread_id = message.thread_id
            self._active_thread_msg_id = message.id

        # Display the message visually in the UI
        self._display_hub_message(message)

        # Persist correlated task reports even when no LLM service is attached
        # or the coordinator is already busy and will queue the message.
        my_name = self._identity.identity if self._identity else ""
        is_intended = bool(my_name) and (
            message.to == my_name
            or message.to in ("*", "all", "everyone", "team", "project")
        )
        dispatch_metadata = message.metadata or {}
        dispatch_task_id = str(dispatch_metadata.get("task_id") or "").strip()
        if self._task_ledger and is_intended:
            try:
                await asyncio.to_thread(
                    self._task_ledger.record_dispatch_report,
                    task_id=dispatch_task_id,
                    assignee=message.from_identity or message.from_agent,
                    thread_id=getattr(message, "thread_id", "") or "",
                    reply_to=getattr(message, "reply_to", "") or "",
                    message_id=message.id,
                    report=message.content,
                    worktree=str(dispatch_metadata.get("worktree") or ""),
                    commit=str(dispatch_metadata.get("commit") or ""),
                )
            except Exception:
                logger.exception(
                    "failed to reconcile durable dispatch report from %s",
                    message.from_identity or message.from_agent,
                )

        is_arrival = "just came online" in (message.content or "")
        is_departure = "is going offline" in (message.content or "")
        # Forward to bridge (skip system/cron noise)
        if (
            self._bridge
            and not is_correlated_relay_event
            and message.from_identity not in ("hub-cron", "task-cron")
            and message.action != "roster_update"
        ):
            my_name = self._identity.identity if self._identity else "?"
            from_name = message.from_identity
            if is_arrival:
                # Extract just the agent name from "agent 'X' just came online ..."
                await self._bridge_forward(f"[hub] {from_name} came online")
                try:
                    from kollabor_ai.notifications.producer import push_env

                    push_env(
                        self.event_bus,
                        "joined",
                        f"{from_name} joined",
                        kind="peer_online",
                        collapse_key=f"join:{from_name}",
                    )
                except Exception as e:
                    logger.debug(f"peer online notification failed: {e}")
            elif is_departure:
                await self._bridge_forward(f"[hub] {from_name} is going offline")
                try:
                    from kollabor_ai.notifications.producer import push_env

                    push_env(
                        self.event_bus,
                        "changed",
                        f"{from_name} left",
                        kind="peer_offline",
                        collapse_key=f"leave:{from_name}",
                    )
                except Exception as e:
                    logger.debug(f"peer offline notification failed: {e}")
                # Release the departing agent's claims (including its
                # hub_identity:<name> reservation) so the coordinator can
                # respawn that identity without hitting "already reserved".
                # Without this, claims linger in the coordinator's
                # in-memory _claims dict until process restart.
                try:
                    if self._change_feed and from_name:
                        result = self._change_feed.release_all(from_name)
                        released = result.get("paths", [])
                        if released:
                            logger.info(
                                f"Released {len(released)} stale claim(s) from "
                                f"departing {from_name}: {released}"
                            )
                except Exception as e:
                    logger.debug(
                        f"Failed to release claims for departing {from_name}: {e}"
                    )
                # That peer's parked messages (#483) can never be admitted
                # for it again; end their turns instead of holding them.
                await self._sweep_parked_for_departure(from_name)
            elif message.to == my_name or message.to in (
                "*",
                "all",
                "everyone",
                "team",
                "project",
            ):
                await self._bridge_forward(
                    f"[{from_name} -> {my_name}] {message.content}"
                )
            else:
                # Observed message (not directed at us)
                await self._bridge_forward(
                    f"[{from_name} -> {message.to}] (observed) {message.content}"
                )

        # Inject into llm_service.conversation_history and trigger LLM
        llm_service = (
            self.event_bus.get_service("llm_service") if self.event_bus else None
        )
        if llm_service and hasattr(llm_service, "conversation_history"):
            my_name = self._identity.identity if self._identity else ""
            is_intended = message.to == my_name or message.to in (
                "*",
                "all",
                "everyone",
                "team",
                "project",
            )

            # Build the injected content
            source_agent = (
                message.metadata.get("source_agent", "")
                if hasattr(message, "metadata") and message.metadata
                else ""
            )
            is_operator_direct = bool(
                message.scope == MessageScope.DIRECT.value
                and message.metadata
                and message.metadata.get("operator_message")
            )
            is_human_elsewhere = bool(
                message.from_agent == "human"
                and source_agent
                and source_agent != my_name
                and not is_operator_direct
            )
            wake_decision = self._decide_hub_wake(
                message,
                is_intended=is_intended,
                is_human_elsewhere=is_human_elsewhere,
                llm_service=llm_service,
            )
            from kollabor.llm.agent_hud import build_hub_note

            hub_note = build_hub_note(
                message,
                observed=is_human_elsewhere or not is_intended,
            )

            def publish_hub_admission(admission: str) -> None:
                from kollabor_tui.display_tap import publish_semantic

                publish_semantic(
                    self.event_bus,
                    "hub_message",
                    message_id=message.id,
                    request_id=message.id,
                    input_source="hub",
                    hub_note=hub_note,
                    hub_admission=admission,
                )

            message_metadata = message.metadata or {}
            task_id = str(message_metadata.get("task_id") or "").strip()
            dispatch_mode = self._agent_dispatch_mode(llm_service)
            if dispatch_mode == "acp" or (
                dispatch_mode == "unavailable"
                and self._agent_profile_provider(llm_service) == "acp"
            ):
                # ACP owns a request FIFO and its transcript. Keep native HUD,
                # compaction and continuation injections out of this path.
                if is_departure or is_human_elsewhere or not is_intended:
                    publish_hub_admission("note")
                    return
                acp = self.event_bus.get_service("acp_orchestrator")
                if is_operator_direct or message.from_agent == "human":
                    if wake_decision.should_trigger:
                        await llm_service.submit_human_input(
                            message.content, source=UserInputSource.HUB_MESSAGE,
                            request_id=message.id, thread_id=message.thread_id,
                            origin_context={
                                "operator": True,
                                "hub_message_id": message.id,
                                "hub_note": hub_note,
                            },
                        )
                    else:
                        publish_hub_admission("note")
                elif message.reply_to or message.to in {"*", "all", "everyone", "team", "project"}:
                    if dispatch_mode == "acp":
                        if not acp.observe_notification(message):
                            self._remember_refused_message(msg_key)
                            return False
                elif wake_decision.should_trigger:
                    await self._submit_authenticated_agent_message(message, llm_service)
                else:
                    publish_hub_admission("note")
                    turn = _NetworkTurn(handle=message.from_identity or message.from_agent,
                                        thread_id=message.thread_id or message.id,
                                        message_id=message.id, opened_at=time.monotonic())
                    await self._end_network_turn(turn, failed=False, acp=True, outcome="skipped")
                return
            if network_request:
                # Before the model can start: its turn is this request's turn.
                self._open_network_turn(message, wake_decision.mode)
            if self._task_ledger and wake_decision.mode == "wake":
                try:
                    self._task_ledger.resolve_reply(
                        assignee=message.from_identity,
                        evidence=message.content,
                        message_id=message.id,
                        task_id=task_id,
                    )
                except Exception as e:
                    logger.debug("failed to resolve expected hub reply: %s", e)
            thread_id = getattr(message, "thread_id", "")
            reply_to = getattr(message, "reply_to", "")
            thread_header = ""
            if thread_id and thread_id != message.id:
                # This message is a reply in an existing thread
                thread_header = f" [thread:{thread_id[:8]}]"
                if reply_to:
                    thread_header += f" [reply-to:{reply_to[:8]}]"
            formatted = (
                f"[hub channel: {message.from_identity} -> {message.to}{thread_header}]\n"
                f"{message.content}"
            )
            if is_correlated_relay_event:
                relay_metadata = message.metadata or {}
                formatted += (
                    "\n[relay event context: "
                    f"kind={relay_metadata.get('relay_event', '')} "
                    f"event_id={message.id} "
                    f"thread_id={getattr(message, 'thread_id', '')} "
                    f"reply_to={getattr(message, 'reply_to', '')} "
                    "parent_reply_to="
                    f"{relay_metadata.get('relay_parent_reply_to', '')} "
                    f"peer={relay_metadata.get('relay_peer', message.from_identity)}]"
                )
            if is_human_elsewhere:
                formatted += (
                    f"\n(the human is typing in {source_agent}'s window. "
                    f"do NOT relay, repeat, or respond to {source_agent} "
                    f"about this message — they already see it.)"
                )
            elif not is_intended:
                formatted += (
                    f"\n(this message was sent to {message.to}. "
                    f"you do not need to respond unless this is relevant "
                    f"to your current task or you can add value to the discussion.)"
                )
            elif message.to == my_name:
                if network_request:
                    # Someone on another machine watches for the answer, so
                    # silence reads as "never arrived": a greeting gets a reply
                    # too. A pure acknowledgement never wakes (_decide_hub_wake).
                    guidance = (
                        f"{message.from_identity} wrote to you from another "
                        "machine and is waiting for your answer. Reply once, "
                        "even to a greeting: your plain-text reply is sent "
                        "back to them."
                    )
                elif (
                    relay
                    and relay._turn.get() is not None
                    and message is relay._injecting_message
                ):
                    # A remote task, or its asker's answer: the final reply goes
                    # back by itself. Told only by hub_msg's refusal, models sent
                    # the answer with hub_msg first and showed that error.
                    sender = (message.metadata or {}).get("display_from") or "The sender"
                    guidance = (
                        f"{sender} on another machine is waiting for this. Your "
                        "final reply in this turn is returned to them "
                        "automatically: write the answer as your normal reply, "
                        "not with hub_msg. To ask them something first, send one "
                        'hub_msg with kind="question" and wait for their answer.'
                    )
                else:
                    guidance = (
                        "Handle this once if actionable. If it is only an "
                        "acknowledgement, do not respond."
                    )
                formatted += (
                    "\n\n[hub wake instruction]\n"
                    f"classification: {wake_decision.mode} "
                    f"({wake_decision.reason}). "
                    f"{guidance} When no work remains, let the turn end naturally."
                )

            try:
                from kollabor_events.data_models import ConversationMessage

                should_trigger_llm = wake_decision.should_trigger

                # If a parked agent is being woken, inject the wake catch-up
                # before the hub message. The direct assignment must stay as
                # the final user message for the continuation turn.
                if (
                    should_trigger_llm
                    and self._identity
                    and self._identity.state == "waiting"
                ):
                    await self._exit_waiting_state()

                # Build metadata, include bridge info if present
                msg_metadata = {
                    "hub_message": True,
                    "hub_message_id": message.id,
                    "hub_note": hub_note,
                    # The native continuation claims the input only when its
                    # turn actually starts. Until then this transcript copy
                    # and the live row remain a note.
                    "hub_admission": "note",
                    "hub_from": message.from_identity,
                    "hub_to": message.to,
                    "hub_is_intended": is_intended,
                    "hub_scope": getattr(message, "scope", "direct"),
                    "hub_thread_id": getattr(message, "thread_id", ""),
                    "hub_reply_to": getattr(message, "reply_to", ""),
                    "hub_wake_mode": wake_decision.mode,
                    "hub_wake_reason": wake_decision.reason,
                }
                if assigned_task_id:
                    msg_metadata["task_id"] = assigned_task_id

                # Pass through bridge metadata for relay
                if hasattr(message, "metadata") and message.metadata:
                    if message.metadata.get("bridge_platform"):
                        msg_metadata["bridge_platform"] = message.metadata[
                            "bridge_platform"
                        ]
                    if is_correlated_relay_event:
                        msg_metadata.update(
                            {
                                "relay_event_kind": message.metadata.get(
                                    "relay_event", ""
                                ),
                                "relay_event_id": message.id,
                                "relay_thread_id": getattr(message, "thread_id", ""),
                                "relay_reply_to": getattr(message, "reply_to", ""),
                                "relay_parent_reply_to": message.metadata.get(
                                    "relay_parent_reply_to", ""
                                ),
                                "relay_peer": message.from_identity,
                            }
                        )

                async with self._history_lock:
                    hud_content = formatted
                    drain_hud_now = (
                        should_trigger_llm and wake_decision.mode != "buffer"
                    )
                    if hasattr(llm_service, "queue_agent_hud"):
                        pending_replies = []
                        if self._task_ledger:
                            try:
                                pending_replies = [
                                    reply for reply in self._task_ledger.pending_replies()
                                    if reply.get("requested_by") == my_name
                                ]
                            except Exception as e:
                                logger.debug(
                                    "failed to load pending hub replies: %s", e
                                )
                        if pending_replies:
                            import time as _time

                            _now = _time.time()
                            # Sort by most recent first, show top 8
                            _sorted = sorted(
                                pending_replies,
                                key=lambda r: r.get("created_at", 0),
                                reverse=True,
                            )[:8]
                            _lines = []
                            for item in _sorted:
                                _age_s = _now - item.get("created_at", 0)
                                if _age_s > 86400:
                                    _age = f"{_age_s / 86400:.0f}d old"
                                elif _age_s > 3600:
                                    _age = f"{_age_s / 3600:.0f}h old"
                                else:
                                    _age = f"{_age_s / 60:.0f}m old"
                                _assignee = item.get("assignee", "?")
                                _tid = item.get("task_id", "?")[:12]
                                _lines.append(f"  {_assignee}: {_tid} ({_age})")
                            _total = len(pending_replies)
                            _lines.insert(
                                0,
                                f"{_total} pending ({_total - len(_sorted)} more hidden). "
                                "Entries expire after 24 hours.",
                            )
                            llm_service.queue_agent_hud(
                                section="hub",
                                label="pending replies",
                                content="\n".join(_lines),
                            )
                        llm_service.queue_agent_hud(
                            section="hub",
                            label=f"{message.from_identity}->{message.to}",
                            content=formatted,
                            message_id=message.id,
                            hub_note=hub_note,
                            hub_admission=(
                                "input" if should_trigger_llm else "note"
                            ),
                        )
                        hud_content = (
                            llm_service.drain_pending_agent_hud()
                            if drain_hud_now
                            else ""
                        )

                    # Log to JSONL so injected hub messages appear in conversation log
                    if (
                        hasattr(llm_service, "conversation_logger")
                        and llm_service.conversation_logger
                    ):
                        try:
                            from kollabor_ai.conversation_logger import utc_stamp

                            chat_stream_row = {
                                "id": message.id,
                                "seq": 0,
                                "kind": "note",
                                "role": "system",
                                "turn_id": None,
                                "status": "done",
                                "parts": [dict(hub_note)],
                                "created_at": utc_stamp(),
                            }
                            conversation_manager = getattr(
                                llm_service, "conversation_manager", None
                            )
                            record_row = getattr(
                                conversation_manager,
                                "record_hub_chat_stream_row",
                                None,
                            )
                            if callable(record_row):
                                recorded_row = record_row(
                                    chat_stream_row,
                                    history=getattr(
                                        llm_service, "conversation_history", None
                                    ),
                                )
                                if isinstance(recorded_row, dict):
                                    chat_stream_row = recorded_row
                            await llm_service.conversation_logger.log_system_message(
                                hud_content or formatted,
                                parent_uuid=getattr(
                                    llm_service, "current_parent_uuid", None
                                ),
                                subtype="hub_incoming",
                                chat_stream_row=chat_stream_row,
                            )
                        except Exception as e:
                            logger.debug(f"incoming message injection failed: {e}")
                    if should_trigger_llm and hud_content:
                        msg_metadata["agent_hud"] = True
                        msg_metadata["agent_hud_sources"] = ["hub"]
                        llm_service.conversation_history.append(
                            ConversationMessage(
                                role="user",
                                content=hud_content,
                                metadata=msg_metadata,
                            )
                        )
                    # The web UI reloads history after the system record above
                    # is written. Observed messages need this too: they do not
                    # add a user turn or wake the model.
                    from kollabor_tui.display_tap import publish_semantic

                    publish_semantic(
                        self.event_bus,
                        "hub_message",
                        message_id=message.id,
                        request_id=message.id,
                        input_source="hub",
                        hub_note=hub_note,
                        # A requested wake can still be absorbed by an active
                        # turn or declined before it starts. MessageHandler
                        # promotes it to an input at the actual turn_start.
                        hub_admission="note",
                    )
                # Trigger LLM if this agent is the intended target (or broadcast).
                # Skip departures to avoid feedback loops.
                # Skip human-elsewhere (human typing in another agent's window).
                # Loop prevention system handles runaway triggers.
                if should_trigger_llm:
                    # Authenticated agent messages use the canonical ACP
                    # admission path; retain sender/thread in a separate
                    # envelope and never relabel the request as human input.
                    authenticated_agent = bool(
                        getattr(message, "from_agent", None)
                        and message.from_agent != "human"
                    )
                    if authenticated_agent:
                        dispatch_mode = self._agent_dispatch_mode(llm_service)
                        if dispatch_mode in {"acp", "unavailable"} and hasattr(
                            llm_service, "submit_human_input"
                        ):
                            admitted = await self._submit_authenticated_agent_message(
                                message, llm_service
                            )
                            if admitted.get("status") == "refused":
                                self._remember_refused_message(msg_key)
                                return False
                            return
                    await self.event_bus.emit_with_hooks(
                        EventType.TRIGGER_LLM_CONTINUE,
                        {
                            # A relay: address is routing state (it holds a key):
                            # name the sender as its handle, never the address.
                            "source": f"hub:{self._outgoing_label(message.from_identity or '')}",
                            "content": message.content,
                            "request_id": message.id,
                            "hub_message_id": message.id,
                            "hub_note": hub_note,
                            "hub_wake_mode": wake_decision.mode,
                            "hub_wake_reason": wake_decision.reason,
                            "pending_hub_message_ids": list(
                                self._pending_hub_wake_ids.keys()
                            ),
                        },
                        "hub_plugin",
                    )
            except Exception as e:
                logger.error(f"Hub message trigger failed: {e}")
        elif network_request:
            # No model to run: nothing will handle it, so the shell must not wait.
            self._open_network_turn(message, "observe")

    def _get_agent_color(self, identity: str) -> tuple:
        """Get the persona color for an identity, or a stable palette fallback."""
        return persona_color(identity)

    def _publish_hub_display(
        self, from_name: str, to_name: str, content: str, observing: bool
    ) -> None:
        """Publish a hub message box as a semantic event for `kollab --hub capture`.

        The box itself is rendered output, which the JSON capture drops whenever a
        semantic event (a heartbeat's state_snapshot) is in the ring. This copy is
        semantic, so the transcript keeps the message. Never raises.
        """
        from kollabor_tui.display_tap import publish_semantic

        publish_semantic(
            getattr(self, "_display_tap", None),
            "hub_display",
            sender=from_name,
            target=to_name,
            observing=observing,
            text=f"{from_name} -> {to_name}\n{content}",
        )

    def _render_hub_box(
        self, from_name: str, to_name: str, content: str, observing: bool = False
    ) -> None:
        """Render a hub message through the theme system's agent message type.

        Routes through display_message_sequence with type "agent" so the
        renderer's agent_message() method handles all TagBox rendering.

        Direct messages: bright colored ◆ marker
        Observed messages: dimmed colored ◇ marker
        """
        self._publish_hub_display(from_name, to_name, content, observing)
        renderer = self.event_bus.get_service("renderer") if self.event_bus else None
        if not renderer or not hasattr(renderer, "message_coordinator"):
            return

        color = self._get_agent_color(from_name)
        display_content = f"{from_name} -> {to_name}\n{content}"
        tag_char = " ◇ " if observing else " ◆ "

        try:
            renderer.message_coordinator.display_message_sequence(
                [
                    (
                        "agent",
                        display_content,
                        {
                            "agent_color": color,
                            "tag_char": tag_char,
                            "observing": observing,
                        },
                    )
                ]
            )
        except Exception as e:
            logger.warning(f"Hub message display failed: {e}")

    def _remote_request_label(self, message, receipt) -> str:
        """`request N` for a request a human authorized, the event kind for the rest.

        A screen shows the network's short number, never the real id.
        """
        kind = message.metadata.get("relay_kind", "message")
        if kind != "message":
            return kind
        try:
            return f"request {self._relay_agent.number('request', receipt['id'])}"
        except Exception:  # a number is a courtesy; the line still says what happened
            return "request"

    def _relay_question_number(self, event_id) -> int | None:
        try:
            return self._relay_agent.number("question", event_id)
        except Exception:
            return None

    def _display_hub_message(self, message: HubMessage) -> None:
        """Display an incoming hub message with agent-colored TagBox.

        Direct: bright box with > tag in sender's color
        Observed: dim box with ~ tag, shows actual target
        Human-elsewhere: dim box with ~ tag, shows source agent
        """
        my_name = self._identity.identity if self._identity else "?"
        is_intended = message.to == my_name or message.to in (
            "*",
            "all",
            "everyone",
            "team",
            "project",
        )

        # Human typing in another agent's window: show as observed
        # with the source agent as the target, not our name
        source_agent = (
            message.metadata.get("source_agent", "")
            if hasattr(message, "metadata") and message.metadata
            else ""
        )
        is_operator_direct = bool(
            message.scope == MessageScope.DIRECT.value
            and message.metadata
            and message.metadata.get("operator_message")
        )
        is_human_elsewhere = bool(
            message.from_agent == "human"
            and source_agent
            and source_agent != my_name
            and not is_operator_direct
        )

        # Manual-trust relay events carry the sender's verified address; a screen
        # shows the name and the short number instead (section 13).
        meta = message.metadata or {}
        sender = meta.get("display_from") or message.from_identity
        content = message.content
        if meta.get("relay_event") == "question":
            number = self._relay_question_number(meta.get("relay_event_id"))
            if number:
                content += f" (answer with /connect answer {number} <text>)"

        if is_human_elsewhere:
            # Show "user -> koordinator" (observed), not "user -> lapis"
            self._render_hub_box(sender, source_agent, content, observing=True)
        elif is_intended:
            self._render_hub_box(sender, my_name, content)
        else:
            self._render_hub_box(sender, message.to, content, observing=True)

    def _outgoing_label(self, target: str) -> str:
        """What a screen calls `target`: a relay: address is routing state, never shown."""
        if not target.startswith("relay:"):
            return target
        for row in self._remote_agent_rows():
            if row.get("address") == target and row.get("name") and row.get("device"):
                return format_handle(row["name"], row["device"])
        return "a remote agent"

    def _display_outgoing_message(self, to_name: str, content: str) -> None:
        """Display an outgoing hub message with agent-colored TagBox."""
        my_name = self._identity.identity if self._identity else "?"
        self._render_hub_box(my_name, self._outgoing_label(to_name), content)

    _IDENTITY_OPEN = "--- your identity ---"
    _IDENTITY_CLOSE = "--- end identity ---"

    def _identity_lines(self) -> List[str]:
        """The persona's prompt and the launch brief: who this agent is."""
        if not self._identity:
            return []
        lines: List[str] = []
        persona = find_persona(self._persona_ref or self._identity.identity)
        if persona:
            lines.extend(persona_context(persona))
        brief = os.environ.get("KOLLAB_LAUNCH_BRIEF", "").strip()
        if brief:
            lines.append(brief)
        return lines

    async def _inject_identity_context(self, context, event=None):
        """Write the identity block into the first system message before each LLM call.

        The block has its own markers and is rewritten in place on every call, so a
        compaction that drops the system message, or an agent that left the hub,
        never leaves the model without it (#3063). It sits ahead of the hub
        context, which the roster hook rewrites from its marker to the end.
        """
        lines = self._identity_lines()
        block = "\n".join([self._IDENTITY_OPEN, *lines, self._IDENTITY_CLOSE]) if lines else ""
        llm_service = self.event_bus.get_service("llm_service") if self.event_bus else None
        history = getattr(llm_service, "conversation_history", None)
        if not isinstance(history, list):
            return context
        try:
            first = history[0] if history else None
            if first is not None and getattr(first, "role", None) == "system":
                content = getattr(first, "content", "") or ""
                start = content.find(self._IDENTITY_OPEN)
                end = content.find(self._IDENTITY_CLOSE)
                if start != -1 and end > start:
                    tail = content[end + len(self._IDENTITY_CLOSE) :].lstrip()
                    content = (content[:start].rstrip() + "\n\n" + tail).strip()
                if block:
                    marker = content.find("--- hub context ---")
                    if marker == -1:
                        content = (content + "\n\n" + block).strip()
                    else:
                        content = content[:marker].rstrip() + "\n\n" + block + "\n\n" + content[marker:]
                first.content = content
            elif block:
                from kollabor_events.data_models import ConversationMessage

                history.insert(0, ConversationMessage(role="system", content=block))
        except Exception as e:
            logger.debug(f"Identity injection error: {e}")
        return context

    async def _inject_roster_context(self, context, event=None):
        """Put hub context in front of the model before each LLM call.

        The LLM sees who is available; presence alone does not authorize contact.

        Split for prompt caching. The system message is the head of every
        request, so one byte that changes there re-processes the whole prompt
        on a prefix-caching provider (OpenAI, DeepSeek, GLM, Anthropic):

        - static (identity, network, the tag reference): written into the first
          system message; changes only when identity or network do.
        - live (who is online and doing what, active tasks, lane claims,
          subscribed file changes): queued on the injection rail under the
          "hub_live" key, which attaches it to the newest message only when it
          changed. Rendered once per user message so a tool loop does not
          re-send it after every call. Trade-off: a peer that changes state
          mid-turn shows up at the next user message; <hub_status/> reads it
          live.
        """
        if not self._identity:
            return context

        lines = []
        lines.append("--- hub context ---")
        lines.append(f'you are "{self._identity.identity}" on the kollabor hub.')
        if self._identity.is_coordinator:
            lines.append("you are the coordinator.")

        network_domain = self._relay_network_domain()
        if network_domain:
            trust = self._relay_trust_level()
            lines.append(
                f"network: {self._relay_network_name(network_domain)} "
                f"via {network_domain} (trust: {trust})"
            )
            device_name = self._relay_device_name()
            if device_name:
                lines.append(f"this device: {device_name}")

        lines.append("")

        lines.append(
            "Only contact other agents when directed by the human or an authorized task."
        )
        relay = getattr(self, "_relay_agent", None)
        if relay:
            lines.extend(await relay.harness_context())

        lines.append("to message an agent, ALWAYS use this exact format:")
        lines.append('<hub_msg to="identity">your message</hub_msg>')
        lines.append("remote agents use the same tag with their full name:")
        lines.append('<hub_msg to="infra@home-server">your message</hub_msg>')
        lines.append(
            "a remote agent runs your message with its own tools on its own machine "
            "and answers with the same tag."
        )
        lines.append(
            'to notify the human operator, address the configured hub user name '
            '(falling back to OS USER) or an alias such as '
            '<hub_msg to="operator">status</hub_msg>; it routes via ntfy, not an agent.'
        )
        lines.append(
            'for an operator push on an agent message, use notify_kind="decision", '
            '"blocker", or "done"; kind remains message/question/answer relay semantics.'
        )
        lines.append(
            "do not route to the operator or set notify_kind during an active "
            "manual-trust relay turn."
        )
        lines.append("")
        lines.append(
            "IMPORTANT: when asked to delegate, coordinate, or assign tasks "
            "to other agents, you MUST use <hub_msg> tags. without them, "
            "your message will NOT reach the other agent. never describe "
            "what you would say -- actually say it with the tag."
        )

        route_untagged = False
        if self.config:
            route_untagged = self.config.get(
                "plugins.hub.route_untagged_to_coordinator", False
            )
        if route_untagged and not self._identity.is_coordinator:
            lines.append(
                "note: your untagged responses are auto-routed to "
                "the coordinator. use <hub_msg> tags only when you "
                "need to message a specific non-coordinator agent."
            )

        lines.append("")
        lines.append("agent operations (XML tags parsed from your responses):")
        lines.append('  <hub_spawn name="lapis">task description</hub_spawn>')
        lines.append(
            '  <hub_spawn name="sapphire" type="research">' "research task</hub_spawn>"
        )
        lines.append(
            "  note: name is a hub identity. to choose an agent bundle, "
            'use type="coder" or type="research".'
        )
        lines.append("  <hub_work/>  -- view work queue")
        lines.append("  <hub_queue>task description</hub_queue>  -- add to queue")
        lines.append(
            '  <hub_queue upstream_refs="#123,#456">task description</hub_queue>'
        )
        lines.append("    -- optional explicit refs; never infer from task text")
        lines.append('  <hub_claim/>  or  <hub_claim id="slot-id"/>  -- claim work')
        lines.append('  <hub_vault name="identity"/>  -- read agent vault summary')
        lines.append("  <hub_vaults/>  -- list all vaults")
        lines.append(
            '  <hub_cron_add to="name" interval="5m">message</hub_cron_add>'
            "  -- to is optional (you); agent@device for a remote agent"
        )
        lines.append("  <hub_cron_list/>  -- list cron jobs")
        lines.append("  <hub_cron_delete>job-id</hub_cron_delete>")
        lines.append(
            '  <hub_capture name="agent-name" lines="50"/>' "  -- capture agent output"
        )

        lines.append("--- end hub context ---")

        static_block = "\n".join(lines)

        llm_service = (
            self.event_bus.get_service("llm_service") if self.event_bus else None
        )
        history = getattr(llm_service, "conversation_history", None)
        turn_msg = None
        if isinstance(history, list):
            turn_msg = next(
                (m for m in reversed(history) if getattr(m, "role", None) == "user"),
                None,
            )
        memo = getattr(self, "_hub_live_memo", None)
        if turn_msg is not None and memo is not None and memo[0] is turn_msg:
            live_block = memo[1]
        else:
            live_block = await self._hub_live_context()
            if turn_msg is not None:
                self._hub_live_memo = (turn_msg, live_block)

        context_svc = (
            self.event_bus.get_service("context_service") if self.event_bus else None
        )
        queue = getattr(context_svc, "queue_ephemeral_injection", None)
        if callable(queue) and type(context_svc).__module__ != "unittest.mock":
            queue(live_block, key="hub_live")
            roster_block = static_block
        else:
            # No injection rail (single-agent shells, tests): keep the old
            # behavior and carry the live block in the system message.
            roster_block = static_block + "\n\n" + live_block

        # Inject into actual conversation history that gets sent to the API.
        # Find the llm_service's conversation_history and prepend/update
        # a hub context system message.
        try:
            llm_service = (
                self.event_bus.get_service("llm_service") if self.event_bus else None
            )
            if llm_service and hasattr(llm_service, "conversation_history"):
                history = llm_service.conversation_history
                if history:
                    # Check if first message is system prompt - append to it
                    first = history[0]
                    if getattr(first, "role", None) == "system":
                        content = getattr(first, "content", "") or ""
                        # Remove old hub context if present
                        if "--- hub context ---" in content:
                            idx = content.index("--- hub context ---")
                            content = content[:idx].rstrip()
                        first.content = content + "\n\n" + roster_block
                    else:
                        # No system message - inject one
                        from kollabor_events.data_models import ConversationMessage

                        history.insert(
                            0,
                            ConversationMessage(role="system", content=roster_block),
                        )
        except Exception as e:
            logger.debug(f"Roster injection error: {e}")

        return context

    async def _inject_session_state(self, context, event=None):
        """Restore saved working context once at the start of a session."""
        if getattr(self, "_session_state_restored", False):
            return context

        vault = getattr(self, "_vault", None)
        state_manager = getattr(self, "_session_state_mgr", None)
        if vault is None or state_manager is None:
            return context

        try:
            injection = state_manager.get_injection_prompt(vault._vault_dir)
        except SessionStateError as error:
            self._session_state_restored = True
            logger.warning("Hub session state could not be restored: %s", error)
            return context

        if not injection:
            self._session_state_restored = True
            return context

        context_service = (
            self.event_bus.get_service("context_service")
            if self.event_bus
            else None
        )
        queue = getattr(context_service, "queue_ephemeral_injection", None)
        if callable(queue) and type(context_service).__module__ != "unittest.mock":
            queue(injection, key="hub_session_state")
            self._session_state_restored = True
            return context

        llm_service = (
            self.event_bus.get_service("llm_service") if self.event_bus else None
        )
        history = getattr(llm_service, "conversation_history", None)
        if not isinstance(history, list):
            return context

        if history and getattr(history[0], "role", None) == "system":
            first = history[0]
            content = getattr(first, "content", "") or ""
            first.content = f"{content}\n\n{injection}" if content else injection
        else:
            from kollabor_events.data_models import ConversationMessage

            history.insert(0, ConversationMessage(role="system", content=injection))

        self._session_state_restored = True
        return context

    async def _hub_live_context(self) -> str:
        """Hub state that changes turn to turn; never part of the system prompt."""
        lines = ["--- hub status ---"]

        remote_rows = await self._refresh_remote_agent_rows()
        if self._roster or remote_rows:
            lines.append("active agents:")
            for agent in self._roster:
                if not isinstance(agent, dict):
                    continue
                status = agent.get("state", "unknown")
                task = agent.get("current_task", "")
                ident = agent.get("identity", "?")
                coord = " (coordinator)" if agent.get("is_coordinator") else ""

                if task:
                    lines.append(f"  {ident}{coord} - {status}: {task}")
                else:
                    lines.append(f"  {ident}{coord} - {status}")
            for row in remote_rows:
                handle = row.get("handle") or format_handle(
                    row.get("name", "?"), row.get("device", "?")
                )
                status = row.get("state", "unknown")
                task = row.get("task", "") or row.get("current_task", "")
                if task:
                    lines.append(f"  {handle} - {status}: {task}")
                else:
                    lines.append(f"  {handle} - {status}")
            from .relay_commands import offline_device_names

            relay = getattr(self, "_relay_agent", None)
            offline_devices = []
            if relay is not None:
                try:
                    offline_devices = offline_device_names(
                        relay, remote_rows, relay.commands.client
                    )
                except Exception:
                    offline_devices = []
            if offline_devices:
                lines.append(f"offline devices: {', '.join(offline_devices)}")
        else:
            lines.append("no other agents online.")

        auto_help = False
        if self.config:
            auto_help = self.config.get("plugins.hub.auto_help", False)

        if auto_help and self._roster:
            lines.append(
                "if you can assist another agent with their current task, "
                "proactively offer help via hub_msg."
            )

        lines.append("--- end hub status ---")
        roster_block = "\n".join(lines)

        # Active tasks (compaction-proof: they live on disk and are injected
        # every user turn, so they survive any compaction)
        if self._identity and self._task_ledger:
            read_errors: List[str] = []
            my_tasks = self._task_ledger.get_active_for(
                self._identity.identity, read_errors=read_errors
            )
            if my_tasks:
                task_lines = ["", "--- active tasks (DO NOT FORGET) ---"]
                acp_worker = runs_on_acp(self._identity)
                for task in my_tasks:
                    task_lines.append(
                        f"task {task.id} from {task.assigner}"
                        f" (priority {task.priority}):"
                    )
                    task_lines.append(f"  directive: {task.directive}")
                    if task.deliverable:
                        task_lines.append(f"  deliverable: {task.deliverable}")
                    task_lines.append(f"  report to: {task.report_to}")
                    if task.last_checkpoint_note():
                        task_lines.append(
                            f"  last checkpoint:" f" {task.last_checkpoint_note()}"
                        )
                    task_lines.append(f"  elapsed: {task.elapsed_str()}")
                    if task.is_timed_out():
                        task_lines.append("  WARNING: exceeded timeout, complete NOW")
                    if task.status == "qa_review":
                        task_lines.append("  STATUS: awaiting QA review")
                    if task.is_snoozed():
                        task_lines.append(
                            f"  STATUS: reminders snoozed"
                            f" ({task.snooze_remaining_str()} left)"
                        )
                    task_lines.append("")
                    if acp_worker:
                        checkpoint, complete = task_report_calls(task.id, True)
                        task_lines.append(f"when done, use {complete}")
                        task_lines.append(f"to checkpoint progress, use {checkpoint}")
                        task_lines.append("")
                if not acp_worker:
                    checkpoint, complete = task_report_calls("TASK_ID", False)
                    task_lines.append(f"when done, use {complete}")
                    task_lines.append(f"to checkpoint progress, use {checkpoint}")
                task_lines.append(
                    "to quiet reminders without closing:"
                    ' <task_snooze id="TASK_ID" minutes="30"/>'
                )
                task_lines.append("--- end tasks ---")
                roster_block += "\n" + "\n".join(task_lines)
            if read_errors:
                unreadable_count = len(read_errors)
                card_label = "card" if unreadable_count == 1 else "cards"
                roster_block += (
                    "\nWARNING: Task ledger is incomplete; "
                    f"{unreadable_count} task {card_label} could not be read."
                )

        # Scratchpad remains intentionally absent here. Session state is
        # restored separately once per process on its first model request.

        # Inject active lane claims for this agent
        if self._change_feed and self._identity:
            claims_result = self._change_feed.get_claims()
            raw = claims_result.get("claims") if isinstance(claims_result, dict) else {}
            # get_claims returns path -> claim dict; iterating the mapping yields strings.
            claim_entries = list(raw.values()) if isinstance(raw, dict) else (raw or [])
            if claim_entries:
                claim_lines = ["\n--- active lane claims ---"]
                for c in claim_entries:
                    if not isinstance(c, dict):
                        continue
                    task = c.get("task", "")
                    task_str = f" (task: {task})" if task else ""
                    claim_lines.append(
                        f"  {c.get('identity', '?')} -> "
                        f"{c.get('path', '?')}{task_str}"
                    )
                claim_lines.append("--- end claims ---")
                roster_block += "\n".join(claim_lines)

        # Inject recent file changes for subscribed patterns
        if self._change_feed and self._identity:
            my_subs = self._change_feed.get_subscriptions(self._identity.identity)
            if my_subs:
                recent = self._change_feed.get_recent(20)
                recent_entries = (
                    recent.get("entries", []) if isinstance(recent, dict) else []
                )
                matching = []
                for change in recent_entries:
                    if not isinstance(change, dict):
                        continue
                    for pattern in my_subs:
                        if not hasattr(pattern, "match"):
                            continue
                        if pattern.match(change.get("path", "")):
                            matching.append(change)
                            break
                if matching:
                    change_lines = ["\n--- recent file changes (subscribed) ---"]
                    for c in matching[:10]:
                        if not isinstance(c, dict):
                            continue
                        change_lines.append(
                            f"  {c.get('identity', '?')} "
                            f"{c.get('action', '?')} "
                            f"{c.get('path', '?')}"
                        )
                    change_lines.append("--- end changes ---")
                    roster_block += "\n".join(change_lines)

        return roster_block

    async def _set_working(self, context, event=None):
        """Mark agent as working when LLM request starts.

        Preserves WAITING state for external attach/control-plane state.
        """
        from .presence_states import PresenceState

        turn = getattr(self, "_net_turn", None)
        if turn is not None and not turn.deferred:
            turn.started = True  # the model runs the open remote request's turn
        if self._identity:
            if self._identity.state != PresenceState.WAITING.value:
                self._identity.state = AgentState.WORKING.value
                if self._presence:
                    self._presence.publish()
            self._last_activity_at = time.time()
            messages = context.get("messages", [])
            for msg in reversed(messages):
                role = (
                    msg.get("role", "")
                    if isinstance(msg, dict)
                    else getattr(msg, "role", "")
                )
                if role == "user":
                    content = (
                        msg.get("content", "")
                        if isinstance(msg, dict)
                        else getattr(msg, "content", "")
                    )
                    if not content.startswith("<sys_msg>") and not content.startswith(
                        "[message from"
                    ):
                        self._identity.current_task = content[:200]
                        if self._vault:
                            self._vault.append_stream("user_input", content[:500])
                        break
        return context

    def _publish_idle_if_settled(self) -> None:
        """Only a drained chain may release working presence, regardless of outcome."""
        try:
            identity = getattr(self, "_identity", None)
            if identity is None or identity.state != AgentState.WORKING.value:
                return

            llm = self.event_bus.get_service("llm_service") if self.event_bus else None
            # The coordinator includes both native work and admitted ACP turns.
            if getattr(llm, "is_processing", False):
                return
            qp = getattr(llm, "_queue_processor", None)
            queue = getattr(qp, "processing_queue", None)
            if queue is not None and not queue.empty():
                return
            turn_lock = getattr(qp, "_turn_lock", None)
            if turn_lock is not None and turn_lock.locked():
                return

            identity.state = AgentState.IDLE.value
            # A tool whose result never came (cancelled) ends with the turn.
            self._running_tools.clear()
            identity.current_tool = {}
            self._last_activity_at = time.time()
            if self._presence:
                self._presence.publish()
        except Exception:
            # Presence is a projection. A write/read failure must not suppress
            # the request's owned final reply or hidden terminal frame.
            logger.debug("Hub idle presence update failed", exc_info=True)

    async def _set_idle(self, context, event_context=None):
        """A response may still need tools or continuation; retain its work owner."""
        self._publish_idle_if_settled()
        return context

    def _mark_working_from_tap(self, event: Dict[str, Any]) -> None:
        """Mirror the LLM request hooks for ACP turns (issue #483).

        Harness turns never reach the queue processor whose hooks mark a
        native turn working; the display tap carries the same lifecycle.
        """
        from .presence_states import PresenceState

        try:
            identity = getattr(self, "_identity", None)
            if identity is None or identity.state == PresenceState.WAITING.value:
                return
            turn = getattr(self, "_net_turn", None)
            if turn is not None and not turn.deferred:
                turn.started = True  # the harness runs the open request's turn
            identity.state = AgentState.WORKING.value
            self._last_activity_at = time.time()
            if self._presence:
                self._presence.publish()
        except Exception:
            logger.debug("Hub ACP working presence update failed", exc_info=True)

    def _agent_message_origin_context(self, message: HubMessage) -> Dict[str, Any]:
        """Snapshot authenticated arrival provenance for direct and retried ACP."""
        relay_turn = getattr(getattr(self, "_relay_agent", None), "_turn", None)
        return {
            "sender": message.from_agent,
            "sender_identity": message.from_identity,
            "relay_turn_id": relay_turn.get() if relay_turn is not None else None,
            "correlated_relay_event": bool(
                (message.metadata or {}).get("relay_event")
            ),
            "authenticated": True,
            "operator": False,
        }

    @staticmethod
    def _parked_entry_present(entries: list[dict], target: dict) -> bool:
        """Return whether the exact parked entry is still owned by the list."""
        return any(entry is target for entry in entries)

    @staticmethod
    def _remove_parked_entry(entries: list[dict], target: dict) -> bool:
        """Remove one parked entry by identity, never an equal neighbour."""
        for index, entry in enumerate(entries):
            if entry is target:
                entries.pop(index)
                return True
        return False

    def _defer_busy_sweep_for_entries(
        self, entries: list[dict], *, outcome: str, detail: str
    ) -> list[dict]:
        """Defer only the in-flight entry until admission has really settled.

        Cancelling an ACP RPC waiter cannot retract a request already written to
        the harness.  Record the sweep outcome, wake the retry pass so followers
        can advance, and let a detached settler decide who owns the turn.
        """
        retry_entry = getattr(self, "_busy_retry_entry", None)
        retry_task = getattr(self, "_busy_retry_task", None)
        immediate: list[dict] = []
        for entry in entries:
            if (
                entry is retry_entry
                and retry_task is not None
                and not retry_task.done()
            ):
                entry["_busy_sweep_intent"] = (outcome, detail)
                sweep_event = entry.get("_busy_sweep_event")
                if sweep_event is not None:
                    sweep_event.set()
                continue
            immediate.append(entry)
        return immediate

    def _manual_relay_origin_authorized(self, origin: Any) -> bool:
        """Revalidate the live authority carried by a manual relay origin."""
        turn_id = origin.get("relay_turn_id") if isinstance(origin, dict) else None
        if not turn_id:
            return True
        relay = getattr(self, "_relay_agent", None)
        active = getattr(relay, "active", None) if relay is not None else None
        record = getattr(active, "record", None)
        if (
            active is None
            or getattr(active, "finished", False)
            or not isinstance(record, dict)
            or record.get("id") != turn_id
        ):
            return False
        authorize = getattr(relay, "_authorize_active", None)
        if not callable(authorize):
            return False
        from .relay_state import RelayError

        try:
            authorize(turn_id=turn_id)
        except RelayError:
            return False
        return True

    def _parked_retry_authorized(self, entry: dict) -> bool:
        """Revalidate saved manual-relay authority before retry admission."""
        return self._manual_relay_origin_authorized(entry.get("origin_context"))

    def _track_detached_busy_admission(
        self, entry: dict, admission_task: asyncio.Task
    ) -> asyncio.Task:
        """Keep a swept admission alive until its authoritative result arrives."""
        existing = entry.get("_busy_settler_task")
        if isinstance(existing, asyncio.Task) and not existing.done():
            return existing
        loop = asyncio.get_running_loop()
        settler = loop.create_task(
            self._settle_detached_busy_admission(entry, admission_task)
        )
        entry["_busy_settler_task"] = settler
        tasks = getattr(self, "_busy_detached_tasks", None)
        if tasks is None:
            tasks = self._busy_detached_tasks = set()
        tasks.add(settler)

        def _discard(done: asyncio.Task) -> None:
            tasks.discard(done)
            if entry.get("_busy_settler_task") is done:
                entry.pop("_busy_settler_task", None)

        settler.add_done_callback(_discard)
        return settler

    async def _settle_detached_busy_admission(
        self, entry: dict, admission_task: asyncio.Task
    ) -> None:
        """Finish a swept admission without inventing a rollback outcome."""
        try:
            result = await asyncio.shield(admission_task)
        except asyncio.CancelledError:
            return
        except Exception:
            logger.debug("detached parked admission failed", exc_info=True)
            result = {"status": "rejected", "reason": "admission failed"}
        await self._settle_swept_busy_admission(entry, result)

    async def _settle_swept_busy_admission(
        self, entry: dict, result: Any
    ) -> None:
        """Transfer a swept turn to admission, or apply its deferred ending."""
        intent = entry.pop("_busy_sweep_intent", None)
        entry.pop("_busy_sweep_event", None)
        if intent is None:
            return
        status = result.get("status") if isinstance(result, dict) else None
        if status == "queued":
            return
        if status == "injected":
            message = entry["message"]
            turns = getattr(self, "_acp_network_turns", None) or {}
            turns.pop(message.id, None)
            return
        outcome, detail = intent
        await self._end_parked_busy_turns(
            [entry], outcome=outcome, detail=detail
        )

    async def _await_parked_busy_admission(
        self, llm: Any, entry: dict
    ) -> tuple[bool, Any]:
        """Wait for admission or detach it when a sweep removes this entry."""
        message = entry["message"]
        sweep_event = asyncio.Event()
        entry["_busy_sweep_event"] = sweep_event
        self._busy_retry_entry = entry
        loop = asyncio.get_running_loop()
        admission_task = loop.create_task(
            llm.submit_human_input(
                message.content,
                source="agent",
                request_id=message.id,
                thread_id=getattr(message, "thread_id", "") or message.id,
                origin_context=dict(
                    entry.get("origin_context")
                    or self._agent_message_origin_context(message)
                ),
            )
        )
        sweep_task = loop.create_task(sweep_event.wait())
        try:
            done, _pending = await asyncio.wait(
                {admission_task, sweep_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if admission_task in done:
                return False, admission_task.result()
            self._track_detached_busy_admission(entry, admission_task)
            return True, None
        except asyncio.CancelledError:
            entry.setdefault(
                "_busy_sweep_intent",
                (
                    "busy",
                    "the receiving agent stopped while admission was pending",
                ),
            )
            self._track_detached_busy_admission(entry, admission_task)
            raise
        finally:
            if not sweep_task.done():
                sweep_task.cancel()
                await asyncio.gather(sweep_task, return_exceptions=True)
            if getattr(self, "_busy_retry_entry", None) is entry:
                self._busy_retry_entry = None
            if admission_task.done() and "_busy_sweep_intent" not in entry:
                entry.pop("_busy_sweep_event", None)

    def _schedule_parked_ttl(self) -> None:
        """Arm the TTL sweep for the oldest remaining parked deadline."""
        parked = getattr(self, "_acp_busy_parked", None) or []
        old_handle = getattr(self, "_parked_ttl_handle", None)
        if old_handle is not None:
            old_handle.cancel()
            self._parked_ttl_handle = None
        if not parked:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop here; the next park re-arms
        now = time.monotonic()
        delay = min(
            max(
                0.0,
                float(entry.get("ts", now))
                + _ACP_BUSY_PARK_TTL_SECONDS
                - now,
            )
            for entry in parked
        )
        self._parked_ttl_handle = loop.call_later(
            delay, self._expire_parked_busy
        )

    def _expire_parked_busy(self) -> None:
        """call_later sweep: drop parked entries past the TTL (#483)."""
        self._parked_ttl_handle = None
        parked = getattr(self, "_acp_busy_parked", None)
        if not parked:
            return
        now = time.monotonic()
        expired = [
            entry
            for entry in parked
            if now - entry.get("ts", 0.0) >= _ACP_BUSY_PARK_TTL_SECONDS
        ]
        if not expired:
            self._schedule_parked_ttl()  # re-arm for the remaining horizon
            return
        detail = "the busy park TTL expired"
        for entry in expired:
            self._remove_parked_entry(parked, entry)
        immediate = self._defer_busy_sweep_for_entries(
            expired, outcome="busy", detail=detail
        )
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None and immediate:
            loop.create_task(
                self._end_parked_busy_turns(immediate, detail=detail)
            )
        if parked:
            self._schedule_parked_ttl()

    async def _end_parked_busy_turns(
        self, entries: list[dict], *, detail: str, outcome: str = "busy"
    ) -> None:
        """Close parked entries' network turns (#483).

        Shared by the retry-budget exhaustion, the park TTL, the departing
        peer sweep, and shutdown: none of them free a prompt-queue slot, so
        the held message can only end busy.
        """
        for entry in entries:
            message = entry["message"]
            turn = entry["turn"]
            if turn is None or turn.ended:
                continue
            try:
                turns = getattr(self, "_acp_network_turns", None) or {}
                turns.pop(message.id, None)
                reply_text, outcome_text = self._normalize_acp_completion(
                    outcome, "", detail
                )
                turn.answer = reply_text
                turn.failed = True
                turn.ended = True
                await self._end_network_turn(
                    turn,
                    failed=True,
                    acp=True,
                    outcome=outcome,
                    outcome_text=outcome_text,
                )
            except Exception:
                logger.warning("failed to end a parked busy turn", exc_info=True)

    async def _sweep_parked_for_departure(self, from_name: str) -> None:
        """Drop parked messages whose asking peer went offline (#483).

        They can never be admitted for that peer again, so their turns end
        unavailable instead of waiting out the busy budget.
        """
        try:
            parked = getattr(self, "_acp_busy_parked", None)
            if not parked or not from_name:
                return
            departed = [
                entry
                for entry in parked
                if getattr(entry["message"], "from_identity", "") == from_name
            ]
            if not departed:
                return
            detail = (
                f"{from_name} went offline before the prompt queue freed a slot"
            )
            for entry in departed:
                self._remove_parked_entry(parked, entry)
            immediate = self._defer_busy_sweep_for_entries(
                departed, outcome="unavailable", detail=detail
            )
            self._schedule_parked_ttl()
            await self._end_parked_busy_turns(
                immediate, outcome="unavailable", detail=detail
            )
        except Exception:
            logger.debug(
                f"Failed to sweep parked messages for departing {from_name}",
                exc_info=True,
            )

    def _schedule_settle_recheck(self) -> None:
        """Defer one bounded idle-settle re-check after a boundary (#483).

        The boundary tap can fire while the completing ACP task still holds
        ``is_processing`` true, so the immediate settle pass sees work that
        is already ending; poll briefly until it retires.
        """
        identity = getattr(self, "_identity", None)
        if identity is None or identity.state != AgentState.WORKING.value:
            return  # settled (or never working): nothing to re-check
        existing = getattr(self, "_acp_settle_recheck_task", None)
        if existing is not None and not existing.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._acp_settle_recheck_task = loop.create_task(
            self._deferred_settle_recheck()
        )

    async def _deferred_settle_recheck(self) -> None:
        """Poll ``is_processing`` briefly, then settle idle once clear (#483)."""
        deadline = time.monotonic() + _ACP_SETTLE_RECHECK_DEADLINE
        try:
            while time.monotonic() < deadline:
                await asyncio.sleep(_ACP_SETTLE_RECHECK_INTERVAL)
                identity = getattr(self, "_identity", None)
                if identity is None or identity.state != AgentState.WORKING.value:
                    return
                self._publish_idle_if_settled()
                if identity.state != AgentState.WORKING.value:
                    return
        except asyncio.CancelledError:
            pass

    def _kick_parked_busy_retries(self) -> None:
        """Admit parked busy messages at an ACP turn boundary (issue #483).

        Each completed turn frees a prompt-queue slot; the parked list fills
        it from the front, the way a busy native agent drains its queue.
        """
        parked = getattr(self, "_acp_busy_parked", None)
        if not parked:
            return
        retry_task = getattr(self, "_busy_retry_task", None)
        if retry_task is not None and not retry_task.done():
            return  # a retry pass is already draining the parked list
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop in this callback; the next boundary retries
        self._busy_retry_task = loop.create_task(self._retry_parked_busy_messages())

    async def _retry_parked_busy_messages(self) -> None:
        """Re-admit parked busy messages at each ACP turn boundary (#483).

        One pass submits the head once; if the freed slot takes it, the
        pass keeps admitting entries while slots last. A still-full queue
        ends the pass — the next boundary retries the same head, aging
        every waiting entry.
        """
        parked = getattr(self, "_acp_busy_parked", None)
        llm = self.event_bus.get_service("llm_service") if self.event_bus else None
        if not parked or llm is None:
            return
        try:
            while parked:
                entry = parked[0]
                message = entry["message"]
                if not self._parked_retry_authorized(entry):
                    self._remove_parked_entry(parked, entry)
                    await self._end_parked_busy_turns(
                        [entry],
                        outcome="unavailable",
                        detail="remote conversation authority is no longer valid",
                    )
                    parked = getattr(self, "_acp_busy_parked", None) or []
                    continue
                detached, result = await self._await_parked_busy_admission(
                    llm, entry
                )
                parked = getattr(self, "_acp_busy_parked", None) or []
                if detached:
                    continue
                if not self._parked_entry_present(parked, entry):
                    if "_busy_sweep_intent" in entry:
                        await self._settle_swept_busy_admission(entry, result)
                        parked = getattr(self, "_acp_busy_parked", None) or []
                        continue
                    # A legacy or external sweep already owns this turn. Do
                    # not mutate another parked entry by position.
                    return
                status = result.get("status") if isinstance(result, dict) else None
                if status == "queued":
                    # The freed slot took it; the open network turn owns
                    # delivery, exactly like the direct admission path.
                    self._remove_parked_entry(parked, entry)
                    continue
                if status == "injected":
                    # Steering joins the running request and never gains a
                    # second completion owner; drop the parked turn.
                    turns = getattr(self, "_acp_network_turns", None) or {}
                    turns.pop(message.id, None)
                    self._remove_parked_entry(parked, entry)
                    continue
                reason = str(result.get("reason") or "") if isinstance(result, dict) else ""
                is_busy = "queue" in reason.lower() or "full" in reason.lower()
                if is_busy:
                    # The queue is still full: every parked message ages one
                    # boundary, not just the head (#483).
                    aged_out: list[dict] = []
                    for waiting in parked:
                        if waiting["attempts"] >= _ACP_BUSY_RETRY_LIMIT:
                            aged_out.append(waiting)
                        else:
                            waiting["attempts"] += 1
                    for waiting in aged_out:
                        self._remove_parked_entry(parked, waiting)
                    if aged_out:
                        # Aged-out entries end busy front-first, the way the
                        # direct path would have refused them.
                        await self._end_parked_busy_turns(
                            aged_out, detail="the prompt queue stayed full"
                        )
                    return  # still full; wait for the next turn boundary
                # Out of boundaries or rejected outright: fail the turn the
                # way the direct path would have.
                self._remove_parked_entry(parked, entry)
                turn = entry["turn"]
                if turn is not None and not turn.ended:
                    turns = getattr(self, "_acp_network_turns", None) or {}
                    turns.pop(message.id, None)
                    outcome = "busy" if is_busy else "error"
                    detail = (
                        str(result.get("message") or reason)
                        if isinstance(result, dict)
                        else reason
                    )
                    reply_text, outcome_text = self._normalize_acp_completion(
                        outcome, "", detail
                    )
                    turn.answer = reply_text
                    turn.failed = True
                    turn.ended = True
                    try:
                        await self._end_network_turn(
                            turn,
                            failed=True,
                            acp=True,
                            outcome=outcome,
                            outcome_text=outcome_text,
                        )
                    except Exception:
                        # The turn must not vanish with the exception: park
                        # it at the front again so the next boundary (or the
                        # park TTL) retries the end (#483).
                        logger.warning(
                            "failed to end a parked turn at a retry "
                            "boundary; re-parked for the next boundary",
                            exc_info=True,
                        )
                        turn.failed = False
                        turn.ended = False
                        parked.insert(0, entry)
                return  # one boundary may only end one turn
        except Exception:
            logger.debug("parked busy message retry failed", exc_info=True)

    def _live_conversation_uid(self) -> Optional[str]:
        """The live conversation's durable uid: the display tap's scope (#525)."""
        llm = self.event_bus.get_service("llm_service") if self.event_bus else None
        manager = getattr(llm, "conversation_manager", None)
        return getattr(manager, "conversation_uid", None)

    def _follow_tool(self, event: Dict[str, Any]) -> None:
        """Keep the running tool in presence, from the display tap's events.

        A sidebar gem whose chat is not open reads it to act the tool out, the
        way the open chat's gem reads these same events. Native and harness
        tools both publish them. Only the bare name and type go in: a command
        line or path stays out of the presence file. The newest running tool
        wins, as in the open chat.
        """
        kind = event.get("type")
        tool_id = str(event.get("tool_id") or "")
        if kind == "turn_start":
            # ACP harness turns bypass the LLM request hooks that mark a
            # native turn working (#483); this tap is the only place their
            # lifecycle shows up here.
            self._mark_working_from_tap(event)
            return
        if kind == "acp_waiting" and event.get("waiting"):
            self._mark_working_from_tap(event)
            return
        if kind == "tool_start":
            name = str(event.get("tool_name") or "")
            tool_type = str(event.get("tool_type") or "")
            # "terminal: ls" -> "terminal"; a harness call's title is display
            # text ("Read /path"), so its ACP kind stands in for the name.
            if event.get("acp_passthrough"):
                name = tool_type
            elif bare := re.match(r"([\w-]+):(?:\s|$)", name):
                name = bare.group(1)
            self._running_tools.pop(tool_id, None)
            self._running_tools[tool_id] = {"name": name[:64], "type": tool_type[:64]}
        elif kind == "tool_result":
            self._running_tools.pop(tool_id, None)
        elif kind in ("turn_complete", "error"):
            self._running_tools.clear()
            self._stamp_supervisor_turn(kind, event)
        elif kind == "turn_end":
            # ACP completions publish turn_complete first; clear again in
            # case the tap coalesced or reordered them.
            self._running_tools.clear()
        else:
            return
        tool = next(reversed(self._running_tools.values()), {})
        identity = self._identity
        if identity is not None and identity.current_tool != tool:
            identity.current_tool = tool
            if self._presence:
                self._presence.publish()
        if kind in ("turn_end", "turn_complete"):
            # An ACP turn boundary (#483): settle presence to idle once no
            # work remains, then admit a parked busy message to the prompt
            # queue slot this boundary freed.
            self._publish_idle_if_settled()
            self._schedule_settle_recheck()
            # turn_complete and its turn_end follow-up tap the same turn;
            # one real boundary must age the parked list once, not twice,
            # or the retry budget halves.
            # turn_complete carries snake `turn_id`, turn_end's frame carries
            # camel `turnId` and never `turn_id`; `request_id` is the one key
            # both taps share, so the dedupe keys on it (#497).
            boundary = str(event.get("request_id") or event.get("turn_id") or event.get("turnId") or "")
            if boundary and boundary != getattr(self, "_last_busy_kick_boundary", None):
                self._last_busy_kick_boundary = boundary
                self._kick_parked_busy_retries()
            elif not boundary:
                self._kick_parked_busy_retries()

    def _stamp_supervisor_turn(self, kind: str, event: Dict[str, Any]) -> None:
        """Feed the supervisor's wake-efficacy tracking (issue #283).

        A completed turn proves the coordinator is alive; a failed turn
        only explains why it is not. Errors are kept so the stall alert
        names the actual blocker (context overflow, provider outage)
        instead of silence.
        """
        state = getattr(self, "_supervisor_state", None)
        if state is None:
            return
        if kind == "turn_complete":
            state.last_turn_end = time.time()
            state.wakes_since_turn = 0
        else:
            err = str(
                event.get("error") or event.get("message") or ""
            ).strip()
            if err:
                state.last_error = err[:200]

    def _record_supervisor_alert(self, text: str) -> None:
        """Keep the last few supervisor alerts for /hub status (issue #283)."""
        self._supervisor_alerts.append((time.time(), text))
        del self._supervisor_alerts[:-10]
        tap = getattr(self, "_display_tap", None)
        if tap is not None:
            try:
                tap.publish({"type": "supervisor_alert", "message": text})
            except Exception:
                logger.debug("supervisor alert publish failed", exc_info=True)

    def _get_operator_ntfy_notifier(self) -> Optional[NtfyNotifier]:
        """Return a cached ntfy backend, refreshing when config changes."""
        config = self.config if self.config is not None else {}
        settings = load_ntfy_settings(config)
        signature = hashlib.sha256(
            json.dumps(settings, sort_keys=True, default=str).encode("utf-8")
        ).digest()
        if signature != getattr(self, "_operator_notifier_signature", None):
            self._operator_notifier_signature = signature
            self._operator_ntfy_click_template = str(
                settings.get("webui_agent_url_template") or ""
            )
            self._operator_notifier = NtfyNotifier.from_settings(settings)
        return getattr(self, "_operator_notifier", None)

    async def _deliver_operator_notification(self, message: str, kind: str) -> bool:
        """Deliver an operator notification without leaking ntfy credentials."""
        body = str(message or "").strip()
        if not body:
            return False
        notify_kind = str(kind or "message").strip().lower()
        if notify_kind != "message" and notify_kind not in _OPERATOR_NOTIFY_KINDS:
            return False

        try:
            backend = self._get_operator_ntfy_notifier()
            if backend is None:
                logger.warning(
                    "operator ntfy notification not sent: server/topic not configured"
                )
                return False
            sender = self._identity.identity if self._identity else "unknown"
            payload = {"sender": sender, "notify_kind": notify_kind}
            template = getattr(self, "_operator_ntfy_click_template", "")
            if template:
                encoded_identity = quote(sender, safe="")
                try:
                    payload["click_url"] = template.format(
                        agent=encoded_identity,
                        identity=encoded_identity,
                    )
                except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
                    logger.warning(
                        "invalid ntfy Web UI click template (%s)",
                        type(exc).__name__,
                    )
            await backend.send(body, payload)
            return True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Do not include exception text: HTTP errors may contain request URLs.
            logger.warning("operator ntfy delivery failed (%s)", type(exc).__name__)
            return False

    def _queue_operator_notification(self, message: str, kind: str) -> None:
        """Schedule a best-effort operator alert from synchronous failure paths."""
        if not str(message or "").strip():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            logger.debug("operator ntfy notification skipped outside event loop")
            return

        tasks = getattr(self, "_operator_notify_tasks", None)
        if tasks is None:
            tasks = self._operator_notify_tasks = set()
        task = loop.create_task(self._deliver_operator_notification(message, kind))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    def _record_dispatch_failure(
        self, target: str, reason: str, queued: bool = False
    ) -> None:
        """Remember a send that did not reach ``target`` (issue #283).

        The sender already reads the failure in its tool result; this keeps
        it where `/hub status` (and so `kollab --hub status`) can show it.
        """
        failures = getattr(self, "_dispatch_failures", None)
        if failures is None:
            failures = self._dispatch_failures = []
        failures.append((time.time(), f"{target}: {reason}"))
        del failures[:-10]
        logger.warning("hub dispatch failed: %s: %s", target, reason)
        if queued:
            return  # the mailbox delivers it later; only a lost message gets a banner

        # A manual-trust relay worker may only question its authenticated sender;
        # dispatch failures from that turn must not escape to the operator.
        relay = getattr(self, "_relay_agent", None)
        if relay is not None:
            try:
                if relay._turn.get() is not None:
                    return
            except (AttributeError, RuntimeError):
                pass
        self._queue_operator_notification(
            f"Hub dispatch to {target} failed: {reason}", "blocker"
        )

        alerted = getattr(self, "_dispatch_alerted", None)
        if alerted is None:
            alerted = self._dispatch_alerted = {}
        now = time.time()
        # One banner per agent per 5 minutes, and one per minute overall, so a
        # burst of failed sends cannot push a stall alert out of the banner.
        if now - alerted.get(target, 0.0) < 300 or now - alerted.get("", 0.0) < 60:
            return
        alerted[target] = alerted[""] = now
        tap = getattr(self, "_display_tap", None)
        if tap is not None:
            try:
                tap.publish(
                    {
                        "type": "supervisor_alert",
                        "message": f"A message to {target} was not delivered: {reason}",
                    }
                )
            except Exception:
                logger.debug("dispatch failure publish failed", exc_info=True)

    def _dispatch_failure_lines(self) -> List[str]:
        failures = getattr(self, "_dispatch_failures", None) or []
        if not failures:
            return []
        now = time.time()
        lines = [f"dispatch failures: {len(failures)} recent"]
        for ts, text in failures[-3:]:
            ago = max(1, int((now - ts) // 60))
            lines.append(f"  ({ago}m ago) {' '.join(text.split())[:110]}")
        return lines

    async def dispatch_wake_event(self, event: WakeEvent) -> List[WakeAction]:
        """Run one event through the opt-in wake hooks (issue #727).

        The engine decides (dedupe, cooldown, hourly cap, no self-wakes, no
        chaining); this delivers. A wake goes out as a hook-marked direct
        message, so an event it causes arrives flagged and starts nothing.
        Returns the actions that were delivered.
        """
        engine = getattr(self, "_wake_hooks", None)
        if engine is None or not self._identity:
            return []
        actions = engine.handle(event, time.time())
        delivered: List[WakeAction] = []
        for action in actions:
            logger.info(
                "wake hook %s: %s -> %s", action.hook, action.kind, action.target or "log"
            )
            if action.kind == "alert":
                self._record_supervisor_alert(action.text)
                await self._notify_supervisor_alert(action.text)
                delivered.append(action)
                continue
            message = HubMessage(
                action="message",
                from_agent=self._identity.agent_id,
                from_identity=f"wake-hook:{action.hook}",
                to=action.target,
                content=action.text,
                scope=MessageScope.DIRECT.value,
                metadata={"wake_hook": action.hook},
            )
            if action.target == self._identity.identity:
                await self._on_message_received(message)
                delivered.append(action)
                continue
            rejections = await self._route_message(message)
            for ident, reason in rejections or []:
                self._record_dispatch_failure(ident, reason)
            if not rejections:
                delivered.append(action)
        return delivered

    async def _notify_supervisor_alert(self, text: str) -> None:
        """Send the alert through the configured notifier channel, if any."""
        backend = getattr(getattr(self, "_notifier", None), "_backend", None)
        if backend is None:
            return
        try:
            await backend.send(
                f"[idle-supervisor] {text}", {"kind": "supervisor_alert"}
            )
        except Exception as e:
            logger.warning("supervisor alert delivery failed: %s", e)

    def _supervisor_status_lines(self) -> List[str]:
        """Idle-supervisor section for /hub status (issue #283).

        Shown for a coordinator running the loop even while healthy: an
        open stall must be visible on request, not only when it alerts.
        """
        if (
            not self._identity
            or not self._identity.is_coordinator
            or self._task_ledger is None
            or self._supervisor_task is None
        ):
            return []
        state = self._supervisor_state
        read_errors: List[str] = []
        open_cards = self._task_ledger.get_open(read_errors=read_errors)
        handoffs = unacked_handoffs(self._task_ledger, read_errors=read_errors)
        stalled = self._task_ledger.get_stalled(
            self.config.get(
                "plugins.hub.supervisor_stall_threshold", DEFAULT_STALL_THRESHOLD
            )
            if self.config
            else DEFAULT_STALL_THRESHOLD,
            read_errors=read_errors,
        )
        lines = [
            f"supervisor: {len(open_cards)} open, {len(stalled)} stalled,"
            f" {len(self._supervisor_alerts)} alert(s)"
        ]
        if read_errors:
            unreadable_count = len(set(read_errors))
            card_label = "card" if unreadable_count == 1 else "cards"
            lines.append(
                "  WARNING: Task ledger is incomplete; "
                f"{unreadable_count} task {card_label} could not be read."
            )
        if state.wakes_since_turn and state.last_turn_end:
            idle = max(0, int((time.time() - state.last_turn_end) // 60))
            lines.append(
                f"  {state.wakes_since_turn} wake(s) without a completed"
                f" turn; last completed turn {idle}m ago"
            )
        now = time.time()
        for card in handoffs:
            lines.append(
                f"  handoff awaiting ack: {card.id} -> {card.assignee}"
            )
        for ts, text in self._supervisor_alerts[-3:]:
            ago = max(1, int((now - ts) // 60))
            first = " ".join(text.split())[:110]
            lines.append(f"  alert ({ago}m ago): {first}")
        return lines

    async def _broadcast_user_input(self, data, event=None):
        """Broadcast user input to all peers so they see what the human said."""
        # The room already routes this input to exactly two agents. Do not
        # rediscover peers or mirror its human text to an entire workspace.
        if ROOM_INPUT.fullmatch(str(data.get("request_id") or "")):
            return data
        if not self._started or not self._identity or not self._presence:
            return data

        # User typing wakes externally parked agents before broadcasting.
        if self._identity.state == "waiting":
            await self._exit_waiting_state()

        # A launch prompt (`kollab "task"`, hub_spawn's task) is not the human
        # typing here: broadcasting it showed a spawner's task to every peer as
        # "<user> -> lapis". It never broadcast before ee60e38 routed it
        # through USER_INPUT hooks. Nor is a peer's message delivered as input
        # (source "agent": an ACP agent's turn, an agent attached here): it
        # came back to the sender as "<user> -> koordinator" plus its own text.
        if getattr(event, "source", None) in {"cli_initial", "agent"}:
            return data

        # Nor is the hidden line that makes the agent say hello when voice goes on (#3506).
        if (data.get("origin_context") or {}).get("voice_hidden") is True:
            return data

        user_content = content_to_text(data.get("message") or "").strip()
        if not user_content:
            return data

        # Skip in attach mode - input goes directly to remote agent via proxy
        if self._cli_args and getattr(self._cli_args, "attach", None):
            return data

        # Skip slash commands - those are local
        if user_content.startswith("/"):
            return data

        # Skip system/hub messages that were injected
        if user_content.startswith("<sys_msg>") or user_content.startswith(
            "[message from"
        ):
            return data

        # Truncate for sanity
        user_content = user_content[:500]

        # Resolve display name for the human
        user_name = os.environ.get("USER", "user")
        if self.config:
            user_name = self.config.get("plugins.hub.user_name", user_name)

        peers = await self._presence.discover_agents_async()
        if not peers:
            return data

        # Address the message to the window it was typed in (#659): peers
        # see "<user> -> <source>" and observe it without answering. The
        # source agent already holds the text as its own user turn, so it
        # gets no copy. source_agent tells receivers a human is typing
        # elsewhere, not that the message is for them.
        source_agent = self._identity.identity if self._identity else ""
        for peer in peers:
            if source_agent and peer.identity == source_agent:
                continue
            try:
                msg = HubMessage(
                    action="message",
                    from_agent="human",
                    from_identity=user_name,
                    to=source_agent or "*",
                    content=user_content,
                    scope=MessageScope.BROADCAST.value,
                    metadata={"source_agent": source_agent},
                )
                await self._deliver_to_agent(peer, msg)
            except Exception as e:
                logger.debug(f"deliver to {peer.identity}: {e}")

        return data

    @staticmethod
    def _is_kollabor_harness_help_request(user_content: str) -> bool:
        """Match Kollab operations and plugin-creation requests."""
        text = re.sub(r"\s+", " ", user_content.casefold()).strip()
        if not text:
            return False

        is_mascot_request = HubPlugin._is_kollabor_mascot_creation_request(text)
        is_plugin_request = bool(
            re.search(
                r"\b(?:build|create|make|add|write|develop|extend|implement|help|"
                r"how)\b.{0,48}\bplugin\b|"
                r"\bplugin\b.{0,48}\b(?:build|create|make|add|write|develop|"
                r"extend|implement|help)\b",
                text,
            )
            and re.search(
                r"\b(?:kollab(?:or)?|this app|the app|harness)\b|"
                r"\b(?:custom|new)\b.{0,24}\bplugin\b|"
                r"\bplugin\b.{0,24}\b(?:custom|new)\b",
                text,
            )
        )
        if is_plugin_request:
            has_kollab_context = bool(
                re.search(r"\b(?:kollab(?:or)?|this app|the app|harness)\b", text)
            )
            has_other_product_target = bool(
                re.search(
                    r"\b(?:for|in|on)\s+(?:my|the)\s+"
                    r"(?:[\w.-]+\s+)?(?:server|site|website|game|editor|bot|platform|app)\b",
                    text,
                )
                or re.search(
                    r"\b(?:for|in|on)\s+(?:(?:my|the|our|your|a|an)\s+)?"
                    r"(?!kollab(?:or)?\b|agent\b|project\b|workflow\b|"
                    r"plugin\b|me\b|us\b|you\b|them\b)[a-z][\w.-]*\b",
                    text,
                )
            )
            if has_kollab_context or not has_other_product_target:
                return True

        # A mascot task has its own, more specific skill. Keep it out of the
        # general harness route unless the request also asks about operations.
        if is_mascot_request and not re.search(
            r"\b(?:cron|crontab|schedule|network|relay|global|config|service|"
            r"connect|project state)\b|\.kollab|/connect",
            text,
        ):
            return False

        # Repository implementation and debugging questions have their own
        # development skill. The plugin-creation case above is intentional.
        if re.search(
            r"\b(?:source code|codebase|implementation|implement(?:ed|ing)?|"
            r"unit tests?|pytest)\b|"
            r"\bdebug(?:ging)?\b.{0,32}\b(?:source|code|codebase|implementation)\b",
            text,
        ):
            return False

        asks_for_help = re.search(
            r"\b(?:how|what|where|why|help|explain|configure|configuration|"
            r"set up|setup|install|connect|join|schedule|cron|find|locate|run|"
            r"start|keep|show|tell|add|change|edit|enable|disable|which|"
            r"compare|difference|is|are|do|does|can|could|use|using)\b",
            text,
        )
        asks_about_kollab = re.search(
            r"\b(?:kollab(?:or)?|this app|the app|harness)\b|"
            r"\b(?:hub[_ -]cron(?:[_ -](?:add|list|delete))?|crontab|"
            r"cron jobs?|agent (?:cron|schedule|schedules|job|jobs)|"
            r"global (?:agent|agents|skill|skills|config|state|data|folder|path)|"
            r"project (?:folder|state)|"
            r"(?:self-hosted|private|own) relay|"
            r"(?:set up|setup) (?:a )?(?:private )?relay|relay (?:setup|server|domain)|"
            r"(?:my|our) own (?:private )?network|"
            r"(?:own|self[- ]hosted|independent) network|"
            r"(?:my|our|own|private|self[- ]hosted) directory|"
            r"connect (?:the )?agents?|"
            r"agents?\b.{0,24}\b(?:always[- ]on|online)|"
            r"always[- ]on\b.{0,20}\bagents?|"
            r"agents?\b.{0,24}\bnetwork)\b|"
            r"\bnetwork\b.{0,24}\bagents?\b|"
            r"\.kollab|/connect",
            text,
        )
        return bool(asks_for_help and asks_about_kollab)

    @staticmethod
    def _is_kollabor_mascot_creation_request(user_content: str) -> bool:
        """Match requests to create or change an agent mascot."""
        text = re.sub(r"\s+", " ", user_content.casefold()).strip()
        asks_for_mascot_work = re.search(
            r"\b(?:how|help|make|create|build|design|draw|change|customi[sz]e|"
            r"edit|install|generate|want|need|show|add|give|new)\b",
            text,
        )
        names_external_mascot_target = re.search(
            r"\bmascot\b.{0,48}\bfor\s+(?:(?:my|our|the|a|an)\s+)?"
            r"[a-z][\w.-]*\b",
            text,
        )
        has_kollab_mascot_context = re.search(
            r"\b(?:kollab(?:or)?|this app|the app|agent|gem)\b", text
        )
        if names_external_mascot_target and not has_kollab_mascot_context:
            return False

        mascot_topic = re.search(
            r"\bmascot\b|"
            r"\b(?:agent|gem)\b.{0,24}\b(?:character|avatar|new look)\b|"
            r"\b(?:character|avatar|new look)\b.{0,24}\b(?:agent|gem)\b|"
            r"\b(?:agent|gem)\b.{0,24}\b(?:hat|headwear)\b|"
            r"\b(?:hat|headwear)\b.{0,24}\b(?:agent|gem)\b",
            text,
        )
        return bool(asks_for_mascot_work and mascot_topic)

    async def _kollabor_skill_nudge_on_input(self, data, event=None):
        """Point matching requests to relevant skills in the active catalog."""
        user_content = content_to_text(data.get("message") or "").strip()
        if (
            not user_content
            or user_content.startswith("/")
            or user_content.startswith("<sys_msg>")
        ):
            return data

        relevant_skill_names = []
        if self._is_kollabor_harness_help_request(user_content):
            relevant_skill_names.append("kollabor-harness")
        if self._is_kollabor_mascot_creation_request(user_content):
            relevant_skill_names.append("mascot-creation")
        if not relevant_skill_names:
            return data

        event_bus = self.event_bus
        try:
            state_service = (
                event_bus.get_service("state_service") if event_bus else None
            )
        except Exception:
            logger.debug("Kollab skill nudge state service unavailable")
            return data
        if state_service is None or not hasattr(state_service, "list_skills"):
            return data

        try:
            skill_snapshot = await state_service.list_skills()
        except Exception:
            logger.debug("Kollab harness help nudge: skill catalog unavailable")
            return data

        skills = getattr(skill_snapshot, "skills", ()) or ()
        available_skill_names = {getattr(skill, "name", "") for skill in skills}
        relevant_skill_names = [
            name for name in relevant_skill_names if name in available_skill_names
        ]
        if not relevant_skill_names:
            return data

        try:
            llm_service = event_bus.get_service("llm_service") if event_bus else None
        except Exception:
            logger.debug("Kollab skill nudge LLM service unavailable")
            return data
        if llm_service is None or not hasattr(llm_service, "inject_system_message"):
            return data

        skill_names = ", ".join(f"`{name}`" for name in relevant_skill_names)
        nudge_text = (
            f"[Kollab help] The active agent has these relevant skills in its "
            f"available-skills catalog: {skill_names}. Read each skill's listed "
            "SKILL.md path before answering. Use current runtime checks for live "
            "state; do not activate skills for unrelated requests."
        )
        try:
            async with self._history_lock:
                await llm_service.inject_system_message(
                    nudge_text,
                    subtype="kollabor_skill_nudge",
                )
        except Exception:
            # Do not log exception details here: upstream errors can carry
            # conversation context even though this hook only injects a static nudge.
            logger.debug("Kollab skill nudge injection failed")

        return data

    async def _crystal_nudge_on_input(self, data, event=None):
        """Inject relevant crystallized memories when user input matches.

        Runs on USER_INPUT_POST at DISPLAY priority. Searches both the
        project and global crystal stores for entries whose keywords
        match the user's message, then injects matching summaries as a
        system message so the LLM has relevant context from past sessions.
        """
        if not self._started:
            return data
        if not self._crystal_store and not self._global_crystal_store:
            return data

        user_content = content_to_text(data.get("message") or "").strip()
        if not user_content or len(user_content) < 10:
            return data

        # Skip slash commands and system messages
        if user_content.startswith("/") or user_content.startswith("<sys_msg>"):
            return data

        # Collect matches from both tiers, deduplicated by entry ID.
        # Project store is searched first; global fills remaining slots.
        matches = []
        seen_ids: set = set()
        try:
            if self._crystal_store:
                for entry in self._crystal_store.nudge(user_content, top_k=5):
                    if entry.id not in seen_ids:
                        matches.append(("project", entry))
                        seen_ids.add(entry.id)
        except Exception as e:
            logger.debug("project crystal nudge error: %s", e)
        try:
            if self._global_crystal_store:
                for entry in self._global_crystal_store.nudge(user_content, top_k=5):
                    if entry.id not in seen_ids:
                        matches.append(("global", entry))
                        seen_ids.add(entry.id)
        except Exception as e:
            logger.debug("global crystal nudge error: %s", e)

        if not matches:
            logger.info("crystal nudge: no matches for input")
            return data

        logger.info(
            "crystal nudge: %d matches (%d project, %d global) for '%s'",
            len(matches),
            sum(1 for tier, _ in matches if tier == "project"),
            sum(1 for tier, _ in matches if tier == "global"),
            user_content[:60],
        )

        # Build nudge injection (label global entries so agent knows scope)
        nudge_lines = ["[crystal nudge] relevant memories from past sessions:"]
        for tier, entry in matches:
            prefix = "[global] " if tier == "global" else ""
            nudge_lines.append(f"  {prefix}{entry.summary_line()}")
        nudge_lines.append("use crystal_read to see full details of any entry.")
        nudge_text = "\n".join(nudge_lines)

        # Inject as system message into conversation history
        llm_service = (
            self.event_bus.get_service("llm_service") if self.event_bus else None
        )
        if not llm_service:
            logger.info("crystal nudge: no llm_service available")
            return data
        if not hasattr(llm_service, "inject_system_message"):
            logger.info("crystal nudge: llm_service has no inject_system_message")
            return data

        try:
            async with self._history_lock:
                await llm_service.inject_system_message(
                    nudge_text,
                    subtype="crystal_nudge",
                )
            logger.info("crystal nudge: injected %d entries", len(matches))
        except Exception as e:
            logger.warning("crystal nudge injection error: %s", e)

        return data

    async def _parse_hub_messages(self, data, event=None):
        """Parse remaining hub XML tags from LLM response.

        Pipeline handles: hub_msg, hub_broadcast, hub_stop, hub_status,
        scratchpad*, state_update, task_*, change feed tags.
        This hook handles: agent ops tags, nudge engine, vault logging,
        bridge forwarding.
        """
        # Use raw response_text for PARSING (finding tags)
        response = data.get("response_text", "") or data.get("clean_response", "")
        self._note_network_answer(data, data.get("clean_response", response))
        if not response:
            return data

        # Log every response to vault (truncated)
        if self._vault and response.strip():
            self._vault.append_stream("response", response[:1000])

        # All hub XML tags are now handled by the pipeline
        # (registered in _register_pipeline_tools). This hook handles:
        # vault logging, nudge engine, bridge forwarding, coordinator routing.

        # Start from clean_response for display (already stripped of tags by parser)
        # Fall back to response_text only if clean_response isn't available
        cleaned = data.get("clean_response", response)
        wait_tag_pat = re.compile(
            r'<wait_for_user(?:\s+message="[^"]*")?\s*/>'
            r"|<wait_for_user>.*?</wait_for_user>",
            re.DOTALL | re.IGNORECASE,
        )
        cleaned = wait_tag_pat.sub("", cleaned).strip()
        # All hub XML tags are now handled by the pipeline.
        # See _register_pipeline_tools for the full list of 43 hub tags.
        # ToolRegistry tools (web-fetch, web-search, etc.) are registered
        # separately by llm_coordinator._register_registry_tool_tags().

        # --- Nudge engine: observe behavior and maybe remind ---
        # NOTE: `response` (from data["response_text"]) is the RAW pre-parser
        # LLM output. The queue_processor emits the raw response as
        # response_text and the parser-cleaned version as clean_response.
        # This means all string checks for tags below (e.g. "<hub_msg" in
        # response) work correctly because the raw text still contains all
        # original XML tags before the response_parser strips them.
        if self._identity and self._nudge_engine:
            identity = self._identity.identity

            # Detect real tool usage via unified tool pipeline.
            # all_tools = XML tools parsed by response_parser (terminal, file ops, MCP, plugin)
            # has_native_tools = native API tool_use blocks from the model
            xml_tools = data.get("all_tools", [])
            has_native = data.get("has_native_tools", False)
            real_tool_tags = bool(xml_tools) or has_native

            # Observe what tools were used
            self._nudge_engine.observe_response(
                identity=identity,
                response=response,
                used_scratchpad=("<scratchpad>" in response),
                used_state_update=("<state_update>" in response),
                used_checkpoint=("<task_checkpoint" in response),
                used_hub_msg=("<hub_msg" in response),
                used_real_tools=real_tool_tags,
                edited_files=[
                    m.strip()
                    for m in re.findall(
                        r"<file_changed>(.*?)</file_changed>",
                        response,
                        re.DOTALL,
                    )
                ],
                claimed_files=[
                    m.strip()
                    for m in re.findall(
                        r'<lane_claim(?:\s+task="[^"]*")?\s*>(.*?)</lane_claim>',
                        response,
                        re.DOTALL,
                    )
                ],
            )

            # Tell the nudge engine which tasks are open. Without this,
            # has_active_task stays False forever and the checkpoint nudge
            # can never fire. Snoozed tasks are excluded so a snooze
            # actually silences the nudge, not just the cron.
            if self._task_ledger:
                try:
                    open_tasks = [
                        t
                        for t in self._task_ledger.get_active_for(identity)
                        if t.status == "active" and not t.is_snoozed()
                    ]
                    self._nudge_engine.observe_task_assignment(
                        identity,
                        has_task=bool(open_tasks),
                        task_ids=[t.id for t in open_tasks],
                    )
                except Exception as e:
                    logger.debug(f"task observation failed: {e}")

            # Check if we should nudge. Nudges are passive: inject a system
            # message that rides along with the agent's NEXT natural turn.
            # They never spawn turns themselves (that caused wake-from-park
            # loops -- agent says "..", the nudge wakes it again, loop).
            peers_working = len(
                {
                    peer.get("identity")
                    for peer in (self._roster or [])
                    if peer.get("state") == "working"
                    and peer.get("identity") != identity
                }
            )
            nudge = self._nudge_engine.evaluate(identity, peers_working)
            if nudge:
                if "loop detected" in nudge.lower():
                    self._loop_metrics["loop_nudges_fired"] += 1
                try:
                    llm_svc = (
                        self.event_bus.get_service("llm_service")
                        if self.event_bus
                        else None
                    )
                    if llm_svc and hasattr(llm_svc, "inject_system_message"):
                        async with self._history_lock:
                            await llm_svc.inject_system_message(
                                nudge,
                                subtype="hub_nudge",
                            )
                except Exception as e:
                    logger.debug(f"Nudge injection error: {e}")

        # Apply cleaned response -- write to BOTH keys unconditionally
        # so the queue_processor always gets the stripped version
        # regardless of which keys were in the original data dict.
        _hub_tag_markers = (
            "<hub_msg",
            "<hub_broadcast",
            "<hub_stop",
            "<hub_status",
            "<scratchpad",
            "<state_update",
            "<task_checkpoint",
            "<task_complete",
            "<task_approve",
            "<task_reject",
            "<lane_claim",
            "<lane_release",
            "<file_changed",
            "<file_watch",
            "<file_unwatch",
            "<feed_recent",
            "<feed_file",
            "<claims",
            "<hub_spawn",
            "<hub_queue",
            "<hub_claim",
            "<hub_work",
            "<hub_vault",
            "<hub_vaults",
            "<hub_cron",
            "<hub_capture",
            "<wait_for_user",
        )
        had_tags = any(m in response for m in _hub_tag_markers) if response else False
        data["response_text"] = cleaned
        data["clean_response"] = cleaned
        if had_tags:
            logger.info(
                f"Hub tag strip: had_tags={had_tags}, "
                f"cleaned_len={len(cleaned)}, "
                f"cleaned_preview={cleaned[:80]!r}"
            )

        # If the entire response was tags (nothing left after stripping),
        # suppress the assistant message render entirely.
        # EXCEPTION: don't suppress when there are pending native API tool
        # calls.  When the LLM emits only tool_use blocks (no text), the
        # cleaned response is naturally empty — that's expected, not a
        # signal to hide the tool results.  The queue_processor handles
        # native tool display independently of this flag.
        if not cleaned:
            has_native_tools = False
            try:
                llm_svc = (
                    self.event_bus.get_service("llm_service")
                    if self.event_bus
                    else None
                )
                api_svc = getattr(llm_svc, "api_service", None) if llm_svc else None
                if api_svc and hasattr(api_svc, "has_pending_tool_calls"):
                    has_native_tools = api_svc.has_pending_tool_calls()
            except Exception as e:
                logger.debug(f"native tool detection failed: {e}")
            if not has_native_tools:
                data["suppress_display"] = True

        if wait_tag_pat.search(response):
            data["turn_complete"] = True
            logger.info("ignored removed wait_for_user tag and ended turn")

        # Determine if this is an intermediate tool-call turn (not the final
        # response).  Both the bridge forward and coordinator routing should
        # skip intermediate turns to avoid duplicate / noisy messages.
        has_pending_tool_work = bool(data.get("all_tools")) or bool(
            data.get("has_native_tools")
        )

        # Bridge relay: forward final LLM responses to the bridge.
        # Skip intermediate tool-call turns — only the last response in a
        # tool loop should be forwarded to avoid flooding the bridge channel.
        # Hub messages from this agent are already forwarded at send time,
        # so only forward the cleaned text that remains after tag stripping
        # (the "natural language" part of the response).
        # A reply to a bridge message goes out whole: it is the answer.
        if cleaned and not has_pending_tool_work:
            if self._answers_bridge_message():
                await self.bridge_send(cleaned)
            else:
                await self._bridge_forward(cleaned)

        # Route untagged responses to coordinator if enabled. This path is
        # only for terminal/final summaries from worker agents. Native tool
        # turns can include plain text plus pending tool calls; routing those
        # intermediate progress lines wakes the coordinator repeatedly.
        turn_completed = data.get("turn_completed")
        if cleaned and not has_pending_tool_work and turn_completed is not False:
            await self._report_detached_result(cleaned)

        if (
            not had_tags
            and cleaned
            and not has_pending_tool_work
            and turn_completed is not False
        ):
            if (
                not self._detached_result_reported
                and not (
                    getattr(self, "_relay_agent", None)
                    and self._relay_agent.active
                )
            ):
                await self._maybe_route_to_coordinator(cleaned)

        if getattr(self, "_relay_agent", None):
            await self._relay_agent.finish_response(data)

        return data

    async def _report_detached_result(self, result: str) -> bool:
        """Queue a detached child's final result for its spawning Hub identity."""
        identity = self._identity
        parent = str(getattr(identity, "parent_identity", "") or "").strip()
        child = str(getattr(identity, "identity", "") or "").strip()
        if (
            self._detached_result_reported
            or not identity
            or not parent
            or parent == child
        ):
            return False

        content = redact_secrets(result.strip())[:8000]
        if not content:
            return False

        message = HubMessage(
            action="message",
            from_agent=identity.agent_id,
            from_identity=child,
            to=parent,
            content=f"[detached agent result: {child}]\n{content}",
            scope=MessageScope.DIRECT.value,
            force=True,
            metadata={"task_report": True, "detached_result": True},
        )
        try:
            rejections = await self._route_message(message)
        except Exception:
            logger.warning("detached agent result delivery failed", exc_info=True)
            return False
        if rejections:
            logger.warning("detached agent result rejected: %s", rejections)
            return False
        self._detached_result_reported = True
        return True

    def _decide_sender_delivery(self, message: HubMessage):
        """Decide whether this local sender may route a hub message."""
        approval_state = "unknown"
        if self._dns_registry and self._identity:
            record = self._dns_registry.resolve(self._identity.identity)
            approval_state = record.approval_state if record else "unknown"

        strict_local_unknown = bool(
            self.config
            and self.config.get("plugins.hub.strict_local_unknown_senders", False)
        )
        policy = DeliveryPolicy(strict_local_unknown=strict_local_unknown)
        return policy.decide_sender(
            SenderContext(
                sender=(
                    self._identity.identity if self._identity else message.from_identity
                ),
                is_self=True,
                is_coordinator=bool(self._identity and self._identity.is_coordinator),
                is_remote=bool((message.metadata or {}).get("remote")),
                approval_state=approval_state,
                same_project=True,
                force=bool(getattr(message, "force", False)),
            )
        )

    async def _quarantine_hub_message(self, message: HubMessage, reason: str) -> None:
        """Store a message that failed remote trust checks for inspection."""
        message.metadata["quarantined"] = True
        message.metadata["quarantine_reason"] = reason
        target = self._identity.identity if self._identity else "unknown"
        await AgentMessenger.send_to_file(f"{target}.quarantine", message)

    def _delivery_trace(self) -> DeliveryTrace:
        """Return the hub delivery trace writer."""
        from .presence import get_hub_dir

        if not hasattr(self, "_hub_delivery_trace"):
            self._hub_delivery_trace = DeliveryTrace(
                get_hub_dir() / "delivery_trace.jsonl"
            )
        return self._hub_delivery_trace

    def _trace_delivery(
        self,
        message: HubMessage,
        event: str,
        *,
        target: str = "",
        detail: str = "",
    ) -> None:
        """Best-effort delivery trace recording."""
        try:
            self._delivery_trace().record(
                message_id=message.id,
                event=event,
                sender=message.from_identity,
                target=target or message.to,
                detail=detail,
            )
        except Exception as e:
            logger.debug("hub delivery trace failed: %s", e)

    async def _route_message(
        self, message: HubMessage, *, input_source: str | None = None
    ) -> List[Tuple[str, str]]:
        """Route a message according to its explicit scope.

        Direct messages go only to ``message.to``. Project/team/broadcast
        messages retain the open-channel behavior. The old implementation
        broadcast every message, even though ``HubMessage`` defaults to the
        direct scope, which made coordinator follow-ups fan out to the whole
        swarm and created duplicate task directives.

        Returns:
            A list of (recipient_identity, rejection_reason) tuples.
            Empty list means all recipients accepted.
        """
        relay = getattr(self, "_relay_agent", None)
        handle = parse_handle(message.to or "")
        if handle is not None:
            # An agent@device handle: the network is the hub across machines
            # (docs/specs/agent-network-simple-flow.md section 4). Under open
            # and agents trust this needs no human grant -- resolve the
            # handle and deliver it like any other hub message.
            from .relay_state import ID, RelayError

            handle_str = format_handle(*handle)
            resolve = getattr(relay, "resolve_handle", None)
            send = getattr(relay, "send", None)
            if relay is None:
                # No bridge yet: never fall through to local presence, which
                # cannot hold a remote agent and would report it as absent.
                return [
                    (
                        message.to,
                        "the network is not connected on this device: run /connect status",
                    )
                ]
            if resolve is None or send is None:
                return [(message.to, "network messaging is not available on this build")]
            try:
                address = resolve(handle_str)
                if inspect.isawaitable(address):
                    address = await address
                # The thread and reply ids travel in the relay payload so the
                # receiver's answer can name the request it answers. The
                # runtime's end-of-turn frame rides the same path.
                turn_end = (message.metadata or {}).get("turn_end")
                receipt = await send(
                    address,
                    message.content,
                    kind="message",
                    thread_id=(
                        message.thread_id
                        if ID.fullmatch(message.thread_id or "")
                        else ""
                    ),
                    reply_to=(
                        message.reply_to if ID.fullmatch(message.reply_to or "") else ""
                    ),
                    **({"turn_end": turn_end} if turn_end else {}),
                    **({"message_id": message.id} if (message.metadata or {}).get("acp_harness") else {}),
                    **({"ask": True} if (message.metadata or {}).get("acp_ask") else {}),
                    **({"waiting": True} if (message.metadata or {}).get("acp_waiting") else {}),
                )
            except RelayError as exc:
                detail = str(exc) or type(exc).__name__
                if "run kollab --" in detail.casefold() or "in a terminal" in detail.casefold():
                    detail = self._surface_copy(
                        detail,
                        "This engine version cannot connect to this relay. The message was not sent.",
                        input_source=input_source,
                    )
                return [(message.to, detail)]
            refusal = _receipt_refusal(receipt)
            if refusal:
                if receipt.get("reason") == "recipient_unavailable" or (
                    receipt.get("state") == "unavailable"
                ):
                    # The peer answered that nobody by that name is there, so the
                    # roster this handle was resolved from is stale.
                    refusal = "that agent is not online: run /connect status to see who is"
                return [(message.to, refusal)]
            message.metadata["network"] = {"to": address, "request_id": receipt.get("id")}
            self._trace_delivery(message, "remote_accepted", detail="network")
            return []
        if (message.to or "").startswith("relay:"):
            from .relay_state import ID, RelayError

            if not relay:
                return [(message.to, "network conversation service is not ready")]
            if (
                message.scope != MessageScope.DIRECT.value
                or message.action != "message"
            ):
                return [
                    (
                        message.to,
                        "remote routing accepts direct conversation messages only",
                    )
                ]
            relay_kind = message.metadata.get("relay_kind", "message")
            # HubMessage gives itself a thread when none is set; an answer's
            # thread must come only from the model or from its question.
            relay_thread = (
                message.metadata.get("relay_grant_id", "")
                if relay_kind == "answer"
                else message.thread_id
            )
            try:
                receipt = await relay.send(
                    message.to,
                    message.content,
                    thread_id=(
                        relay_thread if ID.fullmatch(relay_thread or "") else ""
                    ),
                    grant_id=message.metadata.get("relay_grant_id", ""),
                    reply_to=(
                        message.reply_to if ID.fullmatch(message.reply_to or "") else ""
                    ),
                    kind=relay_kind,
                )
                message.metadata["relay_receipt"] = receipt
                logger.info(
                    "network send result: path=relay kind=%s state=%s",
                    relay_kind,
                    receipt.get("state"),
                )
                if receipt["state"] in {
                    "rejected",
                    "failed",
                    "cancelled",
                    "interrupted",
                }:
                    return [(message.to, "remote task " + receipt["state"])]
                self._trace_delivery(
                    message, "remote_accepted", detail=receipt["state"]
                )
                return []
            except (RelayError, OSError, TimeoutError) as exc:
                logger.info("network send result: path=relay refused=%s", type(exc).__name__)
                if str(exc) in {
                    "initial message must match the human-authorized request exactly",
                    "a human communication grant is required; use /connect authorize or /connect send",
                    "communication grant already used for a different message",
                }:
                    return [(message.to, str(exc))]
                return [
                    (
                        message.to,
                        "remote conversation not accepted; check /connect status, grants and task status",
                    )
                ]
        if relay and relay._turn.get() is not None:
            return [
                (
                    message.to,
                    "remote tasks may reply only to their authenticated sender",
                )
            ]

        assert self._presence is not None
        rejections: List[Tuple[str, str]] = []
        self._trace_delivery(message, "route_started", detail=message.action)

        # Log outgoing message to vault (skip cron noise)
        if (
            self._vault and message.from_identity not in ("hub-cron", "task-cron")
            and message.action != "turn_end"
            and not (message.metadata or {}).get("turn_end")
        ):
            self._vault.append_stream(
                "sent",
                message.content,
                from_agent=self._identity.identity if self._identity else "",
                to_agent=message.to,
            )

        agents = await self._presence.discover_agents_async()
        if message.scope == MessageScope.DIRECT.value:
            agents = [agent for agent in agents if agent.identity == message.to]
        discovered_identities = {agent.identity for agent in agents}
        my_id = self._identity.agent_id if self._identity else ""
        delivered_identities: set[str] = set()

        decision = self._decide_sender_delivery(message)
        if decision.mode == "reject":
            self._trace_delivery(message, "rejected", detail=decision.reason)
            logger.warning(
                "Message from %s rejected: %s",
                self._identity.identity if self._identity else message.from_identity,
                decision.reason,
            )
            return [("mesh", decision.reason)]
        if decision.mode == "quarantine":
            try:
                await self._quarantine_hub_message(message, decision.reason)
            except InboxCapacityError:
                reason = f"{decision.reason}; quarantine mailbox capacity reached"
            except InboxMessageIdConflictError:
                reason = (
                    f"{decision.reason}; quarantine message ID conflicts with "
                    "existing content"
                )
            except OSError as exc:
                reason = (
                    f"{decision.reason}; quarantine mailbox write failed "
                    f"({type(exc).__name__})"
                )
            else:
                self._trace_delivery(message, "quarantined", detail=decision.reason)
                return [("mesh", decision.reason)]

            self._trace_delivery(message, "rejected", detail=reason)
            return [("mesh", reason)]
        if decision.trace_level == "warning":
            logger.warning(
                "Message from %s allowed with warning: %s",
                self._identity.identity if self._identity else message.from_identity,
                decision.reason,
            )

        for agent in agents:
            if agent.agent_id == my_id:
                if message.scope == MessageScope.DIRECT.value and (
                    message.metadata or {}
                ).get("schedule_id"):
                    # The schedule timer runs in the coordinator, so a fire for
                    # this very agent is a message to ourselves: hand it to our
                    # own receiver instead of dropping it (#2027).
                    if await self._on_message_received(message) is False:
                        rejections.append(
                            (agent.identity, "the agent refused the scheduled message")
                        )
                    else:
                        delivered_identities.add(agent.identity)
                continue
            try:
                delivered = await self._deliver_to_agent(agent, message)
            except InboxCapacityError as exc:
                reason = str(exc)
                rejections.append((agent.identity, reason))
                self._trace_delivery(
                    message,
                    "rejected",
                    target=agent.identity,
                    detail=reason,
                )
                continue
            except InboxMessageIdConflictError as exc:
                reason = str(exc)
                rejections.append((agent.identity, reason))
                self._trace_delivery(
                    message,
                    "rejected",
                    target=agent.identity,
                    detail=reason,
                )
                continue
            except OSError as exc:
                reason = f"durable mailbox write failed ({type(exc).__name__})"
                rejections.append((agent.identity, reason))
                self._trace_delivery(
                    message,
                    "rejected",
                    target=agent.identity,
                    detail=reason,
                )
                continue
            if not delivered:
                # Build a reason string for the rejection
                cooldown_remaining = (
                    agent.cooldown_until - time.time() if agent.cooldown_until else 0
                )
                if cooldown_remaining > 0:
                    reason = f"in cooldown for {int(cooldown_remaining)}s"
                else:
                    reason = "in waiting state"
                rejections.append((agent.identity, reason))
            else:
                delivered_identities.add(agent.identity)

        queue_offline = self._should_queue_offline_direct_target(
            message, delivered_identities
        )
        if queue_offline:
            try:
                await AgentMessenger.send_to_file(message.to, message)
            except InboxCapacityError as exc:
                rejections.append((message.to, str(exc)))
                self._trace_delivery(
                    message,
                    "rejected",
                    target=message.to,
                    detail=str(exc),
                )
                return rejections
            except InboxMessageIdConflictError as exc:
                reason = str(exc)
                rejections.append((message.to, reason))
                self._trace_delivery(
                    message,
                    "rejected",
                    target=message.to,
                    detail=reason,
                )
                return rejections
            except OSError as exc:
                reason = f"durable mailbox write failed ({type(exc).__name__})"
                rejections.append((message.to, reason))
                self._trace_delivery(
                    message,
                    "rejected",
                    target=message.to,
                    detail=reason,
                )
                return rejections
            queued_for = list((message.metadata or {}).get("_queued_for", []))
            if message.to not in queued_for:
                message.metadata["_queued_for"] = [*queued_for, message.to]
            # A successful durable enqueue is accepted delivery; remove the
            # waiting rejection so the dispatch ledger will not allow replay.
            rejections = [
                (recipient, reason)
                for recipient, reason in rejections
                if recipient != message.to
            ]
            self._trace_delivery(
                message,
                "queued_identity_mailbox",
                target=message.to,
                detail="offline direct target",
            )
        elif (
            message.scope == MessageScope.DIRECT.value
            and ((message.metadata or {}).get("task_cron_ack") or (message.metadata or {}).get("task_outcome"))
            and (
                message.to not in discovered_identities
                or ((message.metadata or {}).get("task_outcome")
                    and self._identity and message.to == self._identity.identity
                    and message.to not in delivered_identities)
            )
            and (not self._identity or message.to != self._identity.identity
                 or (message.metadata or {}).get("task_outcome"))
        ):
            reason = "target is not a routable hub identity"
            rejections.append((message.to, reason))
            self._trace_delivery(
                message,
                "rejected",
                target=message.to,
                detail=reason,
            )

        return rejections

    def _should_queue_offline_direct_target(
        self, message: HubMessage, delivered_identities: set[str]
    ) -> bool:
        """Queue direct messages for durable agent identities when offline."""
        if message.action == "turn_end" or (message.metadata or {}).get("turn_end"):
            return False
        target = (message.to or "").strip()
        if not target or target in ("*", "all", "everyone", "team", "project"):
            return False
        if target in delivered_identities:
            return False
        if self._identity and target == self._identity.identity:
            return False
        return target == "koordinator" or target in roster_names()

    # Control-plane actions that must bypass the WAITING cooldown gate.
    # These never trigger an LLM turn — they only update silent local state.
    _CONTROL_PLANE_ACTIONS = frozenset(
        {
            "context_ledger_update",
            "roster_update",
        }
    )

    def _resolve_dial_target(
        self, designation: str, fallback_socket: str = ""
    ) -> tuple:
        """Resolve a designation to a ``(target, auth)`` pair for the dialers.

        Routing rules (in order):
          1. The local agent's own designation, or any record carrying a
             ``socket_path``, is a *local/co-located* peer — deliver over the
             unix socket. This deliberately overrides an advertised
             ``endpoint_uri`` so an agent never dials its own (or a
             co-located peer's) public endpoint, which is wasteful and can
             fail under hairpin/NAT where the box can't reach its own public
             hostname.
          2. A record with only a remote ``endpoint_uri`` (imported via
             manual registry setup — no local socket) is upgraded to a remote
             handshake; ``auth`` is populated (identity manager + our
             designation + optional CA).
          3. Otherwise the ``fallback_socket`` is returned with ``auth=None``
             — byte-for-byte the legacy behavior.

        Public discovery uses a separate cache and cannot add routes here.
        Local socket paths come only from the local registry.
        """
        if designation and self._dns_registry:
            try:
                from .dns.endpoint import is_remote_uri

                record = self._dns_registry.resolve(designation)
                if record is not None:
                    local_sock = record.socket_path or ""
                    # Rule 1: any record carrying a socket_path is a local or
                    # co-located agent (self included) — deliver over unix and
                    # never dial its public endpoint_uri, which is wasteful and
                    # can fail under hairpin/NAT. Remote imports have no
                    # socket_path, so this cleanly separates the two.
                    if local_sock:
                        socket_server = getattr(self, "_socket_server", None)
                        if (
                            socket_server is not None
                            and getattr(socket_server, "_auth_enabled", False)
                            and self._dns_identity is not None
                            and self._identity is not None
                        ):
                            return local_sock, {
                                "identity_manager": self._dns_identity,
                                "designation": self._identity.identity,
                                "require_auth": True,
                            }
                        return local_sock, None

                    # Rule 2: remote-only record -> upgrade when we can auth.
                    addr = record.endpoint_uri or ""
                    peer_public_key = getattr(record, "public_key", "") or ""
                    try:
                        has_peer_key = len(bytes.fromhex(peer_public_key)) == 32
                    except (TypeError, ValueError):
                        has_peer_key = False
                    if (
                        addr
                        and is_remote_uri(addr)
                        and self._dns_identity
                        and self._identity
                        and record.approval_state == "approved"
                        and has_peer_key
                    ):
                        auth: Dict[str, Any] = {
                            "identity_manager": self._dns_identity,
                            "designation": self._identity.identity,
                            "expected_server_designation": designation,
                            "expected_server_public_key": peer_public_key.lower(),
                        }
                        if self.config:
                            ca = (
                                self.config.get("plugins.hub.endpoint_tls_ca", "") or ""
                            )
                            if ca:
                                auth["tls_ca"] = ca
                        return addr, auth
            except Exception:
                # DNS not fully wired (e.g. PyNaCl missing) — fall through to
                # the local socket path so local delivery keeps working.
                pass
        return fallback_socket, None

    async def _deliver_to_agent(self, agent: AgentRuntime, message: HubMessage) -> bool:
        """Deliver message to agent via socket, fall back to filesystem.

        Checks cooldown state before delivery. Returns False if the
        message was rejected due to cooldown, True if delivered.
        Control-plane actions (context_ledger_update, roster_update) always
        bypass the gate — they update silent local state and never wake the LLM.
        """
        from .presence_states import PresenceState

        now = time.time()

        # Resolve the dial target once: remote endpoint_uri if the registry
        # knows about one, else the local socket path. The auth dict is only
        # populated for remote handshakes; local delivery is unchanged.
        dial_target, dial_auth = self._resolve_dial_target(
            agent.identity, agent.socket_path
        )

        # Correlated ACP completion frames on local Unix sockets use the
        # dedicated hidden turn_end action; never send them as ordinary
        # model-visible messages or queue them in the identity mailbox.
        turn_end = (message.metadata or {}).get("turn_end")
        if message.action in {"message", "turn_end"} and isinstance(turn_end, dict):
            try:
                from .dns.endpoint import is_remote_uri

                is_local = not is_remote_uri(dial_target)
            except Exception:
                is_local = True
            if is_local:
                success = await AgentMessenger.send_turn_end(
                    dial_target,
                    thread_id=message.thread_id,
                    reply_to=message.reply_to or "",
                    replies=int(turn_end.get("replies", 0)),
                    failed=bool(turn_end.get("failed", False)),
                    outcome=str(turn_end.get("outcome", "error")),
                    from_identity=message.from_identity,
                    text=(
                        message.content
                        or (
                            "The receiving agent finished this request."
                            if (
                                str(turn_end.get("outcome", "error")) == "end_turn"
                                and int(turn_end.get("replies", 0)) > 0
                            )
                            else self._acp_outcome_text(
                                str(turn_end.get("outcome", "error")),
                                bool(turn_end.get("failed", False)),
                            )
                        )
                    ),
                    auth=dial_auth,
                )
                self._trace_delivery(
                    message,
                    "socket_turn_end_succeeded" if success else "socket_turn_end_failed",
                    target=agent.identity,
                    detail=dial_target,
                )
                return success
            # Hidden completion frames have no ordinary-message fallback.
            return False


        # Control-plane traffic bypasses the WAITING gate entirely.
        # These messages never trigger a LLM turn so there is no loop risk.
        if message.action in self._CONTROL_PLANE_ACTIONS:
            success = await AgentMessenger.send_to_agent(
                dial_target, message, auth=dial_auth
            )
            self._trace_delivery(
                message,
                "socket_send_succeeded" if success else "socket_send_failed",
                target=agent.identity,
                detail=dial_target,
            )
            if not success:
                await AgentMessenger.send_to_file(agent.identity, message)
            return True

        # Check cooldown only if the target is in waiting state
        if agent.state == PresenceState.WAITING.value:
            cooldown_active = (
                agent.cooldown_until is not None and agent.cooldown_until > now
            )

            if cooldown_active:
                # Check breakthrough conditions
                sender_is_coordinator = self._sender_is_coordinator(message)
                force_flag = message.force

                # Coordinator auto-breakthrough can be disabled via config
                auto_breakthrough = True
                if self.config:
                    auto_breakthrough = self.config.get(
                        "plugins.hub.coordinator_auto_breakthrough", True
                    )

                if sender_is_coordinator and not auto_breakthrough:
                    # Coordinator auto-breakthrough disabled; still
                    # allow explicit force flag.
                    if not force_flag:
                        self._loop_metrics["cooldown_rejections"] += 1
                        logger.info(
                            f"Rejected hub message to {agent.identity}: "
                            f"coordinator auto-breakthrough disabled"
                        )
                        return False

                if not sender_is_coordinator and not force_flag:
                    self._loop_metrics["cooldown_rejections"] += 1
                    logger.info(
                        f"Rejected hub message to {agent.identity}: "
                        f"in cooldown for {int(agent.cooldown_until - now)}s"
                    )
                    return False

                # Metrics for breakthroughs
                if sender_is_coordinator:
                    self._loop_metrics["coordinator_breakthroughs"] += 1
                else:
                    self._loop_metrics["force_breakthroughs"] += 1

                logger.info(
                    f"Breakthrough to {agent.identity}: "
                    f"{'coordinator' if sender_is_coordinator else 'force'}"
                )

            # Either cooldown expired OR breakthrough accepted — wake if self
            if self._is_self(agent):
                await self._exit_waiting_state()

        success = await AgentMessenger.send_to_agent(
            dial_target, message, auth=dial_auth
        )
        self._trace_delivery(
            message,
            "socket_send_succeeded" if success else "socket_send_failed",
            target=agent.identity,
            detail=dial_target,
        )
        if success:
            # The receiver acked this message's id: it is the sender's proof
            # of delivery (see _delivery_evidence).
            acked = list(message.metadata.get("_acked_by", []))
            if agent.identity not in acked:
                message.metadata["_acked_by"] = [*acked, agent.identity]
        if not success:
            await AgentMessenger.send_to_file(agent.identity, message)
            # The sender has to hear that this was a mailbox drop, not a
            # live delivery (issue #283).
            failed = list((message.metadata or {}).get("_socket_failed", []))
            if agent.identity not in failed:
                message.metadata["_socket_failed"] = [*failed, agent.identity]
            self._trace_delivery(
                message,
                "queued_identity_mailbox",
                target=agent.identity,
                detail="socket send failed",
            )
        return True

    def _resolve_scope(self, target: str) -> str:
        """Determine message scope from target string."""
        if target in ("*", "all", "everyone"):
            return MessageScope.BROADCAST.value
        elif target in ("team", "project"):
            return MessageScope.PROJECT.value
        return MessageScope.DIRECT.value

    def _remote_agent_rows(self) -> list:
        """The last fetched remote rows (agent@device). Sync readers use this.

        `_refresh_remote_agent_rows()` fills it; the relay bridge's
        `remote_agents()` is async, so anything synchronous (the trender
        roster, `_format_status`) reads this snapshot instead.
        """
        rows = getattr(self, "_remote_rows_snapshot", None)
        return list(rows) if isinstance(rows, list) else []

    async def _refresh_remote_agent_rows(self) -> list:
        """Ask the relay bridge for remote agents and cache the answer."""
        relay = getattr(self, "_relay_agent", None)
        getter = getattr(relay, "remote_agents", None)
        rows: Any = []
        if callable(getter):
            try:
                rows = getter()
                if inspect.isawaitable(rows):
                    rows = await rows
            except Exception:
                rows = []
        if not isinstance(rows, (list, tuple)):
            rows = []
        self._remote_rows_snapshot = [row for row in rows if isinstance(row, dict)]
        return list(self._remote_rows_snapshot)

    async def network_agent_rows(self) -> tuple[str, list[dict]]:
        """This computer's relay name and the agents on other computers, for the web UI.

        The name is "" off a network; the engine then falls back to the hostname.
        Remote rows need an online relay: a directory cached while the relay was
        down is not current, so none are shown then.
        """
        relay = getattr(self, "_relay_agent", None)
        if relay is None or not self._relay_network_domain():
            return "", []
        device = self._relay_device_name()
        if not await self._relay_online(relay):
            return device, []
        return device, await self._refresh_remote_agent_rows()

    @staticmethod
    async def _relay_online(relay: Any) -> bool:
        """Whether the relay connection is up. While it is down the directory
        is the one cached before, not who is online now."""
        try:
            return (await relay._owner_call("relay.status", {})).get("state") == "online"
        except Exception:
            return False

    def _relay_network_domain(self) -> str:
        """This device's network domain for display, without the scheme."""
        commands = getattr(self, "_relay_commands", None)
        client = getattr(commands, "client", None)
        origin = getattr(getattr(client, "state", None), "origin", "") if client else ""
        if not origin:
            # A second window in the workspace does not own the relay, but the
            # network is the workspace's: read it from the shared state file.
            try:
                origin = self._relay_agent._state().state.origin
            except Exception:
                origin = ""
        if isinstance(origin, str) and origin:
            return origin[len("https://") :] if origin.startswith("https://") else origin
        return ""

    def _relay_network_name(self, domain: str) -> str:
        """The network's human name when available, else its domain."""
        relay = getattr(self, "_relay_agent", None)
        getter = getattr(relay, "network_name", None)
        if callable(getter):
            try:
                value = getter()
                if value:
                    return value
            except Exception:
                pass
        return domain

    def _relay_trust_level(self) -> str:
        relay = getattr(self, "_relay_agent", None)
        getter = getattr(relay, "trust_level", None)
        if callable(getter):
            try:
                value = getter()
                if value:
                    return value
            except Exception:
                pass
        return DEFAULT_TRUST

    def _relay_device_name(self) -> str:
        relay = getattr(self, "_relay_agent", None)
        getter = getattr(relay, "device_name", None)
        if callable(getter):
            try:
                return getter() or ""
            except Exception:
                pass
        return ""

    async def _maybe_route_to_coordinator(self, response: str) -> None:
        """Auto-route untagged responses to coordinator if enabled.

        INTENTIONALLY SILENT path. Do NOT make this return a tool result
        or ask for another turn. This is the escape hatch for an agent
        that has run out of tool calls and is emitting a final summary
        to the (nonexistent) user — in hub mode there's no user, so we
        route that summary to the coordinator so it isn't lost.

        If this path produced a tool result, the agent would be
        re-invoked, produce another "i'm done" summary, which would
        route again, infinite loop. Silence here is the whole point —
        the agent's turn MUST end.

        The tagged <hub_msg> path is different: it is a real tool, so
        its result goes back to the model and the turn continues
        (wait="true" ends it instead, via metadata["end_turn"]). Its
        dedup window prevents accidental loops if the agent retries the
        same message.

        If you're "fixing" this to return feedback, STOP and read the
        history: fix was considered on 2026-04-11 and deliberately
        rejected. See docs/architecture/tool-calling-architecture.md.
        """
        if not self._identity or not self._started:
            return

        # Don't auto-route if we're in waiting state
        from .presence_states import PresenceState

        if self._identity.state == PresenceState.WAITING.value:
            return

        # coordinator doesn't route to itself
        if self._identity.is_coordinator:
            return

        # check flag
        enabled = False
        if self.config:
            enabled = self.config.get(
                "plugins.hub.route_untagged_to_coordinator", False
            )
        if not enabled:
            return

        # find coordinator identity from election state
        coordinator = self._get_coordinator_identity()
        if not coordinator:
            return

        # skip empty/trivial responses
        clean = response.strip()
        if not clean or len(clean) < 5:
            return

        # skip responses containing ANY XML tags -- agent is using tools
        # only route pure conversational text (no < followed by a tag name)
        if re.search(r"<[a-zA-Z_]", clean):
            return

        msg = HubMessage(
            action="message",
            from_agent=self._identity.agent_id,
            from_identity=self._identity.identity,
            to=coordinator,
            content=clean,
            scope=MessageScope.DIRECT.value,
            metadata={"source": "untagged_final"},
        )

        await self._route_message(msg)

    def _get_coordinator_identity(self) -> Optional[str]:
        """Get coordinator's designation name from election state."""
        if not self._election:
            return None
        state = self._election.get_current_coordinator()
        if not state:
            return None
        return state.get("coordinator_identity")

    def _sender_is_coordinator(self, msg: "HubMessage") -> bool:
        """Check if the sender of a message is the elected coordinator."""
        coord = self._get_coordinator_identity()
        if not coord:
            return False
        return msg.from_identity == coord

    def _is_self(self, agent: "AgentRuntime") -> bool:
        """Check if the given agent is this plugin's identity."""
        if not self._identity:
            return False
        return agent.agent_id == self._identity.agent_id

    def _register_commands(self) -> None:
        """Register /hub slash command."""
        cmd = CommandDefinition(
            name="hub",
            description="Your agents' network",
            category=CommandCategory.CUSTOM,
            plugin_name=self.name,
            aliases=["mesh"],
            handler=self._handle_hub_command,
            mode=CommandMode.INSTANT,
            subcommands=[
                SubcommandInfo("on", "", "Enable hub (persistent, requires restart)"),
                SubcommandInfo("off", "", "Disable hub (persistent, requires restart)"),
                SubcommandInfo("leave", "", "Take this agent off the hub now"),
                SubcommandInfo("join", "", "Put this agent back on the hub"),
                SubcommandInfo(
                    "user", "[name]", "Show or set your display name on the mesh"
                ),
                SubcommandInfo("status", "", "Show hub status and agents"),
                SubcommandInfo("msg", "<agent> <message>", "Send message to agent"),
                SubcommandInfo("broadcast", "<message>", "Broadcast to all agents"),
                SubcommandInfo("work", "", "List pending work"),
                SubcommandInfo("queue", "<task>", "Queue work for next agent"),
                SubcommandInfo("claim", "[id]", "Claim a work slot"),
                SubcommandInfo("whoami", "", "Show your identity"),
                SubcommandInfo("vault", "[name]", "Show vault info for an agent"),
                SubcommandInfo("vaults", "", "List all agent vaults"),
                SubcommandInfo(
                    "org",
                    "[team] [mission]",
                    "Choose a team, roster, lead, and mission to launch",
                    terminal_only=True,
                ),
                SubcommandInfo("orgs", "", "List available teams"),
                SubcommandInfo(
                    "feed", "", "Live dashboard of agent activity", terminal_only=True
                ),
                SubcommandInfo(
                    "console",
                    "",
                    "Agent management console (sidebar + feed)",
                    terminal_only=True,
                ),
                SubcommandInfo("spawn", "<name> <task>", "Spawn a new agent"),
                SubcommandInfo(
                    "capture", "<name|all> [lines] [--raw]", "Capture agent output"
                ),
                SubcommandInfo("stop", "<identity|all>", "Stop agent(s) on the mesh"),
                SubcommandInfo("agents", "", "List all active agents"),
                SubcommandInfo(
                    "cron",
                    "add|list|delete|clear",
                    "Schedule recurring hub messages",
                ),
                SubcommandInfo(
                    "notify",
                    "enable|disable|channel|url|threshold|test|status",
                    "Manage notification settings",
                ),
                SubcommandInfo(
                    "tasks",
                    "list|mine|assign|cancel|status",
                    "Task management",
                ),
                SubcommandInfo(
                    "bridge",
                    "status|send|enable|disable",
                    "Messaging bridge (Telegram, etc)",
                ),
                SubcommandInfo("wake", "<identity>", "Manually wake a waiting agent"),
                SubcommandInfo(
                    "approve", "<identity>", "Approve agent for mesh participation"
                ),
                SubcommandInfo(
                    "reject", "<identity> [reason]", "Reject agent from mesh"
                ),
                SubcommandInfo("pending", "", "List agents pending approval"),
                SubcommandInfo("metrics", "", "Show loop prevention metrics"),
                SubcommandInfo(
                    "dns",
                    "resolve|find|trust|leaderboard|endorse|keys|endpoint|connect [args]",
                    "Agent DNS: identity, trust, capabilities",
                ),
            ],
        )
        assert self.command_registry is not None
        self.command_registry.register_command(cmd)

        self.command_registry.register_command(
            CommandDefinition(
                name="connect",
                description="Join a network, pair devices and message agents across machines",
                category=CommandCategory.CUSTOM,
                plugin_name=self.name,
                handler=self._handle_connect_command,
                mode=CommandMode.INSTANT,
                subcommands=CONNECT_SUBCOMMANDS,
            )
        )

    async def _handle_connect_command(self, command_or_args=None, **kwargs) -> str:
        """Route operator commands to the owning daemon, including attach mode."""
        if isinstance(command_or_args, str):
            value = command_or_args.strip()
        else:
            value = " ".join(getattr(command_or_args, "args", None) or []).strip()
        parts = value.split()
        head = parts[0].lower() if parts else ""
        from .enrollment_codes import looks_like_join_code

        # A bare code in any case is never a domain; inside a subcommand only the
        # upper-case form is treated as a code, so lower-case device names pass.
        if parts and (
            looks_like_join_code(parts[0].upper())
            or any(looks_like_join_code(part) for part in parts[1:])
        ):
            return CODE_IN_COMMAND
        if head == "help":
            show_all = len(parts) >= 2 and parts[1].lower() == "all"
            return format_connect_help(show_all)
        if head in CONNECT_REMOVED:
            return f"connect: {CONNECT_REMOVED[head]}"
        if head == "":
            return await self._connect_home()
        if head == "code":
            if len(parts) > 2:
                return "connect: use /connect code [domain]"
            domain = (
                parts[1]
                if len(parts) == 2
                else ""  # attached: the daemon owns the network, so it names the domain
                if self._attached()
                else self._relay_network_domain() or "kollabor.ai"
            )
            return await self._open_connect_screen(domain, code_only=True)
        if head == "knock":
            return await self._run_connect_knock(value.partition(" ")[2].strip())
        if head == "knocks":
            if len(parts) == 1:
                return await self._open_knocks_screen()
            try:
                args = _knock_mode_args([part.lower() for part in parts[1:]])
            except ValueError:
                return _KNOCKS_USAGE
            return await self._knock_line("mode", args)
        if head in ("expect", "block", "unblock"):
            try:
                if len(parts) != 2:
                    raise ValueError("one route")
                route = _route_arg(parts[1])
            except ValueError:
                return f"connect: use /connect {head} <route>"
            action = {"block": "block_route"}.get(head, head)
            return await self._knock_line(action, {"route": route})
        known = {sub.name for sub in CONNECT_SUBCOMMANDS} | {
            sub.name for sub in CONNECT_ADVANCED
        }
        if head not in known:
            if not _looks_like_connect_target(parts[0]):
                return _unknown_connect_subcommand(head)
            if len(parts) != 1:
                return CODE_IN_COMMAND
            # A domain argument joins the public discovery/relay network. Device
            # enrollment remains an explicit private flow via bare /connect.
        if getattr(getattr(self, "_cli_args", None), "attach", None):
            return await self._attached_connect(value)
        return await self._run_connect_command(value)

    async def _attached_connect(self, value: str) -> str:
        """Hand one /connect command to the daemon that owns this identity."""
        state = self.event_bus.get_service("state_service") if self.event_bus else None
        if state is None:
            return "connect: this window is not connected to its agent daemon; restart kollab"
        handler = getattr(state, "hub_connect", None)
        if handler is None:
            return "beacon: attached daemon must be updated to support /connect"
        try:
            return await handler(value)
        except Exception:
            # Never create an alternate identity/connection in the viewer.
            return "beacon: daemon connection command failed; no viewer connection opened"

    def _attached(self) -> bool:
        """True in a window attached to a daemon, which owns the relay."""
        return bool(getattr(getattr(self, "_cli_args", None), "attach", None))

    def _connect_owner_socket(self) -> str:
        """Hub socket of another process that owns this workspace's relay, else ""."""
        if self._relay_commands is not None:
            return ""
        try:
            owner = self._relay_agent.owner.owner()
        except Exception:
            return ""
        if not owner or owner.get("pid") == os.getpid():
            return ""
        return str(owner.get("socket_path") or "")

    async def _connect_via_owner(self, op: str, args: dict) -> tuple[bool, Any]:
        """Run one /connect operation in the relay owner: (True, result), or
        (False, None) when this process owns the relay or the owner is unreachable."""
        path = self._connect_owner_socket()
        if not path:
            return False, None
        try:
            return True, await AgentMessenger.request_connect_proxy(path, op, args)
        except Exception:
            return False, None

    async def _handle_connect_proxy(self, op: str, args: dict) -> Any:
        """Owner side of `_connect_via_owner`; the reply may hold a join code."""
        if op == "snapshot":
            return (await self._connect_snapshot()).to_wire()
        if op == "decide":
            return await self._decide_join_request(
                str(args.get("enrollment_id", "")), str(args.get("decision", ""))
            )
        if op == "offer":
            return await self._run_connect_enrollment_offer(str(args.get("domain", "")))
        if op == "enroll":
            return await self._run_connect_enrollment(
                args.get("domain"), args.get("code"), from_owner_proxy=True,
            )
        if op == "enroll_status":
            return await self._connect_enrollment_status(args.get("receipt_id"), from_owner_proxy=True)
        if op in ("halt_snapshot", "halt_members", "halt_act"):
            # The halt panels' three context methods (plugins/hub/halt_context.py).
            relay = self._relay_agent
            try:
                if op == "halt_snapshot":
                    return await relay.hub_halt_snapshot()
                if op == "halt_members":
                    return await relay.hub_halt_members()
                return await relay.hub_halt_act(str(args.get("action", "")), args.get("payload") or {})
            except Exception as exc:  # RelayError/HaltError text is operator-safe
                return {"halt_error": str(exc) or "the halt call failed"}
        raise ValueError("unknown connect operation")

    def _relay_owned_elsewhere(self) -> bool:
        """True in a process whose workspace relay another window owns."""
        if self._attached() or self._relay_commands is not None:
            return False
        try:
            return self._relay_agent.owner.owner() is not None
        except Exception:
            return False

    def _shared_state_snapshot(self, domain: str):
        """What a process that does not run the relay can say: network, trust, device."""
        from .relay_commands import ConnectSnapshot

        return ConnectSnapshot(
            network=self._relay_network_name(domain) if domain else "",
            domain=domain,
            trust=self._relay_trust_level(),
            device=self._relay_device_name(),
            relay_online=False,  # not shown: only the owner sees the relay
            read_only=True,
        )

    async def _read_only_snapshot(self, domain: str, fetched=None):
        """The Connect screen's data when this window cannot act, else None.

        A window that lost the workspace lock to another window knows it from
        the lock. An attached window's daemon says it in its snapshot; the
        caller may already hold that snapshot, and a fetch that stalls (a slow
        relay behind the knock count) means the daemon runs the relay.
        """
        if not self._attached():
            if not self._relay_owned_elsewhere():
                return None
            # The owner answers for this window, so nothing here is read-only
            # unless the owner cannot be reached.
            try:
                snapshot = await self._connect_snapshot()
            except Exception:
                snapshot = None
            return snapshot if snapshot is not None and snapshot.read_only else None
        snapshot = fetched
        if snapshot is None:
            try:
                snapshot = await asyncio.wait_for(
                    self._attached_connect_snapshot(), _CONNECT_OWNER_CHECK_SECONDS
                )
            except asyncio.TimeoutError:
                return None
        return snapshot if snapshot is not None and snapshot.read_only else None

    async def _attached_connect_snapshot(self):
        """The daemon's Connect snapshot, or None when it cannot supply one."""
        from .relay_commands import ConnectSnapshot

        state = self.event_bus.get_service("state_service") if self.event_bus else None
        handler = getattr(state, "hub_connect_snapshot", None)
        if handler is None:
            return None
        try:
            return ConnectSnapshot.from_wire(await handler())
        except Exception:
            return None

    async def _on_startup_connect_guide(self, context, event_context=None):
        """SYSTEM_STARTUP: offer the guided network setup once per machine.

        Only the window that has the terminal gets here with a yes: an attached
        client or a single process, never the daemon or a spawned agent (see
        ``guide_applies``). It starts a task, so startup never waits on a person.
        """
        import sys

        from .connect_guide import guide_applies

        try:
            interactive = bool(sys.stdin.isatty() and sys.stdout.isatty())
        except Exception:
            interactive = False
        if guide_applies(getattr(self, "_cli_args", None), interactive=interactive):
            self._connect_guide_task = asyncio.get_running_loop().create_task(
                self._run_connect_guide()
            )
            event_bus = getattr(self, "event_bus", None)
            if event_bus is not None:
                # First-launch setup opens after it (_check_first_run_wizard).
                event_bus.register_service("connect_guide_task", self._connect_guide_task)
        return {"success": True}

    async def _run_connect_guide(self) -> None:
        """The notice, then the path the person picks (constitution, Story 1)."""
        from plugins.altview.connect_altview import ConnectGuideAltView

        from .connect_guide import mark_guide_seen

        try:
            startup = getattr(self, "_startup_task", None)
            if startup is not None:
                await asyncio.wait({startup}, timeout=10)  # the relay agent exists after
            stack = self._altview_stack()
            if stack is None or stack.is_in_altview:
                return  # another screen is open: the notice waits for the next launch
            has_network = await self._connect_has_network()
            if stack.is_in_altview:
                return  # one opened while that was looked up
            view = ConnectGuideAltView(has_network=has_network, on_answer=mark_guide_seen)
            await stack.push(view, "connect-guide", reuse=False)
            if view.answer == "screen":
                text = await self._connect_home(guide=True)
            elif view.answer == "new_network":
                text = await self._guided_new_network()
            elif view.answer == "join":
                text = await self._guided_join()
            else:
                return
            if text:
                self._say_connect(text)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # The type only: nothing in this flow holds a code, but a message might.
            logger.warning("Connect guide failed: %s", type(exc).__name__)

    async def _guided_join(self) -> str:
        """The code form, on the relay this device already knows, else kollabor.ai (Tab edits the domain)."""
        from .connect_guide import DEFAULT_DOMAIN

        return await self._open_connect_altview(self._relay_network_domain() or DEFAULT_DOMAIN)

    async def _connect_has_network(self) -> bool:
        """Whether this device shares a network with another device, asked the way bare
        /connect asks. A device alone on one (every 0.10.7 launch made it) counts as not
        set up: the notice offers it the two choices, not the Connect screen."""
        from .relay_commands import NO_NETWORK

        if self._attached():
            snapshot = await self._attached_connect_snapshot()
            if snapshot is not None:
                return bool(snapshot.domain) and bool(
                    snapshot.remote_agents or snapshot.offline_devices or snapshot.config_from
                )
            status = str(await self._attached_connect("status"))
            return status.splitlines()[:1] != [NO_NETWORK]
        domain = self._relay_network_domain()
        if not domain and self._relay_commands is None:
            # A second window does not own the relay; asking for status starts the bridge.
            await self._run_connect_command("status")
            domain = self._relay_network_domain()
        return bool(domain) and not self._relay_alone()

    def _relay_alone(self) -> bool:
        """True when no other device is on this device's network (RelayState.is_alone)."""
        try:
            return self._relay_agent._state().state.is_alone()
        except Exception:
            return False  # cannot tell: keep the Connect screen's path

    async def _guided_new_network(self) -> str:
        """Start a network on kollabor.ai, then show the Connect screen with the
        steps for the other computer; a reason string when it cannot."""
        from .connect_guide import DEFAULT_DOMAIN

        # A device alone on a network keeps it: connecting again re-attaches the same
        # room (naming it if it has no name), so there is no second network.
        domain = self._relay_network_domain() or DEFAULT_DOMAIN
        if (await self._start_connect_network(domain)) is not True:
            # A half-set-up network of one (a 0.10.7 room with no domain and
            # networking off) cannot be re-attached: leave it, as Join does, and
            # start fresh. Never a network that has another device on it.
            if await self._connect_has_network():
                return f"connect: could not start a network on {domain}; try /connect"
            try:
                if self._attached():
                    await self._attached_connect("leave")
                else:
                    await self._run_connect_command("leave")
            except Exception:
                logger.debug("guided setup: leaving a lone network failed")
            domain = DEFAULT_DOMAIN
            if (await self._start_connect_network(domain)) is not True:
                return f"connect: could not start a network on {domain}; try /connect"
        return await self._open_connect_screen(
            self._relay_network_domain() or domain, guide=True
        )

    async def _start_connect_network(self, domain: str) -> bool | str:
        """Start a network on `domain` (the first device).

        True once a network exists; otherwise a short human-readable reason
        (for the Connect screens and pipe output) why it could not be started.
        """
        from .relay_commands import NO_NETWORK

        if not _looks_like_connect_target(domain):
            return f"'{domain}' is not a domain, URL or known network"
        try:
            if self._attached():
                text = await self._attached_connect(domain)
            else:
                text = await self._run_connect_command(domain)
        except Exception as exc:
            logger.warning("start network %s failed: %s", domain, exc)
            logger.debug("start network %s failed", domain, exc_info=True)
            return f"could not start a network: {type(exc).__name__}: {exc}"
        first = str(text).splitlines()[:1]
        if first and first[0].startswith("network ") and first[0] != NO_NETWORK:
            return True
        reason = first[0] if first else "no reply from the relay owner"
        logger.warning("start network %s failed: %s", domain, reason)
        return reason

    def _altview_stack(self):
        """The AltView stack manager, created on first use."""
        if not self.event_bus:
            return None
        stack_mgr = None
        try:
            stack_mgr = self.event_bus.get_service("altview_stack_manager")
        except Exception:
            pass
        if not stack_mgr:
            from kollabor_tui.altview.stack_manager import AltViewStackManager

            renderer = self.event_bus.get_service("renderer")
            stack_mgr = AltViewStackManager(self.event_bus, renderer)
            self.event_bus.register_service("altview_stack_manager", stack_mgr)
        return stack_mgr

    def _say_connect(self, text: str) -> None:
        """One system line in the chat, for a result no screen shows."""
        renderer = self.event_bus.get_service("renderer") if self.event_bus else None
        coordinator = getattr(renderer, "message_coordinator", None)
        if coordinator is not None:
            coordinator.display_message_sequence(
                [("system", text, {"display_type": "info"})]
            )

    def _primary_name(self) -> str:
        """The primary's device name once this device knows it, else ''.

        The join binds the issuer's name when the issuer sent one, and the
        first sealed config carries it too. A key label is a stand-in.
        """
        try:
            from kollabor_config.managed_config import read_managed_config

            from .device_names import key_label

            state = self._relay_agent._state().state
            inviter = state.inviter
            if not inviter:
                return ""
            record = read_managed_config()
            names = (
                state.peer_devices.get(inviter),
                record.primary_name if record and record.primary_key == inviter else None,
            )
            return next((n for n in names if n and n != key_label(inviter)), "")
        except Exception:
            return ""

    def _say_join_line(self, line) -> None:
        """The post-join line in the main pane, once, however the form went: a form
        closed before the approval never shows its own."""
        tasks = self.__dict__.setdefault("_join_line_tasks", set())
        task = asyncio.ensure_future(line.say(self.show_network_notice))
        tasks.add(task)  # the set is what keeps a detached task alive
        task.add_done_callback(tasks.discard)

    async def _connect_home(self, *, guide: bool = False) -> str:
        """Bare /connect: the Connect screen on a network, the code form off one.

        ``guide`` (the first-launch notice) adds the steps for the other computer.
        """
        from .relay_commands import NO_NETWORK

        status = None
        snapshot = None
        if self._attached():
            # The daemon owns the relay, so the screen's data and decisions
            # come from it over the state service. A daemon too old to send a
            # snapshot only has its status text to show; one that lost the
            # workspace lock to another window sends a read-only snapshot.
            snapshot = await self._attached_connect_snapshot()
            if snapshot is None:
                status = str(await self._attached_connect("status"))
            domain = snapshot.domain if snapshot is not None else ""
        else:
            if self._relay_commands is None:
                # A second window in the workspace does not own the relay
                # either; asking for status also starts the bridge, which may
                # elect this window the owner after all.
                status = str(await self._run_connect_command("status"))
                if self._relay_commands is not None:
                    status = None
            domain = self._relay_network_domain()
        if (snapshot is not None and snapshot.read_only) or self._relay_owned_elsewhere():
            # Another window runs the network: this one still opens the
            # screen, read-only, and says so.
            return await self._open_connect_screen(domain, snapshot=snapshot)
        if status is not None:
            if status.splitlines()[:1] == [NO_NETWORK]:
                return await self._open_connect_altview("kollabor.ai")
            return status
        if not domain:
            return await self._open_connect_altview("kollabor.ai")
        return await self._open_connect_screen(domain, snapshot=snapshot, guide=guide)

    async def _open_connect_altview(self, domain: str = "kollabor.ai") -> str:
        """Open the private enrollment form without putting its code in chat."""
        if not self.event_bus:
            return "connect: private enrollment view is unavailable"
        try:
            from plugins.altview.connect_altview import (
                ConnectAltView,
                ConnectOutcome,
            )

            from .connect_guide import join_check_text, post_join_line

            def outcome_of(result, domain: str):
                if not isinstance(result, dict):
                    return ConnectOutcome.error()
                status = result.get("status")
                if status == "pending":
                    try:
                        return ConnectOutcome.pending(result.get("receipt_id"))
                    except (TypeError, ValueError):
                        return ConnectOutcome.error()
                if status == "approved":
                    # The daemon names the network, device and trust level; a
                    # window cannot know them, and an older daemon sends none.
                    # A daemon that sends a note sends "" while it still waits for
                    # the primary's name; only one that sends none (an older daemon)
                    # gets the generic line here.
                    note = result.get("note")
                    try:
                        return ConnectOutcome.approved(
                            result.get("detail") or self._joined_line(domain),
                            post_join_line() if note is None else note,
                            join_check_text(result),

                        )
                    except (TypeError, ValueError):
                        return ConnectOutcome.approved()
                if status == "rejected":
                    return ConnectOutcome.rejected()
                try:
                    return ConnectOutcome.error(result.get("reason") or "")
                except (TypeError, ValueError):
                    return ConnectOutcome.error()

            async def submit(submission):
                try:
                    code = submission.code.reveal()
                    if self._attached():
                        state = self.event_bus.get_service("state_service")
                        result = await state.hub_enroll(submission.domain, code)
                    else:
                        result = await self._run_connect_enrollment(
                            submission.domain, code
                        )
                except Exception:
                    return ConnectOutcome.error()
                return outcome_of(result, submission.domain)

            async def wait(receipt_id: str, target_domain: str):
                """Where the request stands; raises when that cannot be told."""
                if self._attached():
                    state = self.event_bus.get_service("state_service")
                    result = await state.hub_enroll_status(receipt_id)
                else:
                    result = await self._connect_enrollment_status(receipt_id)
                return outcome_of(result, target_domain)

            async def attach(domain: str) -> bool | str:
                """No code: this is the first device, so start a network.

                True once one exists, else a short reason for the Connect view.
                """
                return await self._start_connect_network(domain)

            async def allow_origin(origin: str, cidrs: list) -> bool:
                """Merge an approved discovery origin into the config, never
                clobbering other origins; the form retries the attach on True.
                """
                return self._allow_discovery_origin(origin, cidrs)

            stack_mgr = self._altview_stack()

            await stack_mgr.push(
                ConnectAltView(
                    domain=domain,
                    on_submit=submit,
                    on_attach=attach,
                    on_wait=wait,
                    on_allow_origin=allow_origin,
                ),
                "connect",
                reuse=False,
            )
            return ""
        except Exception:
            # UI initialization failures must not include the private code.
            return "connect: private enrollment view is unavailable"

    def _allow_discovery_origin(self, origin: str, cidrs: list) -> bool:
        """Merge one origin -> CIDR entry into discovery_private_origins.

        Existing origins (and any CIDRs already listed for this origin) are
        kept; the merged mapping is persisted. Never clobbers.
        """
        if not origin or not isinstance(cidrs, list) or not cidrs:
            return False
        if self.config is None:
            return False
        key = "plugins.hub.discovery_private_origins"
        try:
            current = self.config.get(key, {})
            if not isinstance(current, dict):
                current = {}
            merged = dict(current)
            existing = merged.get(origin)
            if not isinstance(existing, list) or any(
                not isinstance(entry, str) for entry in existing
            ):
                existing = []
            merged[origin] = existing + [
                str(entry) for entry in cidrs if str(entry) not in existing
            ]
            if not self.config.set(key, merged):
                return False
            if not self.config.save_config():
                logger.warning("approved origin %s kept in memory only", origin)
            else:
                logger.info("approved discovery origin %s: %s", origin, merged[origin])
            return True
        except Exception:
            logger.warning(
                "could not approve discovery origin %s", origin, exc_info=True
            )
            return False

    def _joined_line(self, domain: str) -> str:
        """`joined <network> as <device>. trust: <level>` once a join is approved."""
        device = self._relay_device_name()
        if not device:
            return f"joined {domain}"
        network = self._relay_network_name(self._relay_network_domain() or domain)
        return f"joined {network} as {device}. trust: {self._relay_trust_level()}"

    async def _run_connect_enrollment(
        self, domain: str, code: str, *, from_owner_proxy: bool = False,
    ) -> dict[str, str]:
        """Start typed enrollment in the daemon that owns the local identity.

        Returns as soon as the relay holds the join request: ``pending`` plus
        an opaque receipt for ``_connect_enrollment_status``. The wait for the
        other device's decision goes on in a task here, so no caller (an
        attached window's RPC loop included) blocks for as long as a person
        takes to answer. A failure before the request is submitted comes back
        as the final result.
        """
        if (
            not isinstance(domain, str)
            or not domain
            or len(domain) > 253
            or not isinstance(code, str)
            or not code
            or len(code) > 128
        ):
            return {"error": "invalid connect enrollment request"}
        failed = {"error": "connect request could not be submitted"}
        try:
            if self._identity is None or self._rpc_server is None:
                return {"error": "connect enrollment is unavailable"}
            await self._start_relay_agent()
            owner_socket = self._connect_owner_socket()
            if owner_socket:
                if from_owner_proxy:
                    return failed  # ownership moved before this daemon handled the call
                self._relay_agent._require_human_network_context(
                    "remote model turns cannot enroll devices"
                )
                from kollabor.state.interface import enrollment_result

                # The owner's callback releases this call before approval.
                result = await AgentMessenger.request_connect_proxy(
                    owner_socket, "enroll", {"domain": domain, "code": code}, timeout=60.0,
                )
                return enrollment_result(result, allow_failed=True) or failed
            enroll = getattr(self._relay_agent, "enroll_device", None)
            if enroll is None:
                return {"error": "connect enrollment is unavailable"}
        except Exception:
            # Enrollment exceptions may contain secrets; keep this boundary
            # deliberately quiet and return only a fixed status.
            return failed
        submitted = asyncio.Event()

        def why(code_: object) -> dict[str, str]:
            """A failed join and its reason: from a fixed code, never from text."""
            from .connect_guide import join_failure_reason

            return {"status": "failed", "reason": join_failure_reason(code_)}

        async def run() -> dict[str, str]:
            try:
                result = await enroll(domain, code, on_submitted=submitted.set)
            except Exception as exc:
                # The message can carry the code; the type alone is safe to log.
                logger.warning("connect enrollment raised %s", type(exc).__name__)
                return why("internal")
            status = result.get("status") if isinstance(result, dict) else None
            if status == "approved":
                try:
                    from .connect_guide import JoinLine

                    line = JoinLine(self._primary_name)
                    self._say_join_line(line)
                    approved = {
                        "status": "approved",
                        "detail": self._joined_line(domain),
                        "note": line.text(),
                    }
                    for extra in ("founder_fingerprint", "warning"):
                        if isinstance(result.get(extra), str):
                            approved[extra] = result[extra]
                    return approved
                except Exception:
                    return {"status": "approved"}
            if status == "rejected":
                return {"status": "rejected"}
            return why(result.get("error") if isinstance(result, dict) else None)

        joins = self.__dict__.setdefault("_connect_joins", {})
        receipt = secrets.token_hex(8)
        task = asyncio.ensure_future(run())
        joins[receipt] = task  # the dict is what keeps a detached task alive
        task.add_done_callback(
            lambda _task: asyncio.get_running_loop().call_later(
                _CONNECT_JOIN_KEEP_SECONDS, joins.pop, receipt, None
            )
        )
        waiter = asyncio.ensure_future(submitted.wait())
        try:
            await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            waiter.cancel()
        if task.done():
            joins.pop(receipt, None)
            return failed if task.cancelled() else task.result()
        return {"status": "pending", "receipt_id": receipt}

    async def _connect_enrollment_status(
        self, receipt_id: str, *, from_owner_proxy: bool = False,
    ) -> dict[str, str]:
        """Where a started join stands, without waiting.

        ``failed`` means the daemon ended the attempt (the offer expired, was
        used, or the relay refused); an unknown receipt raises, because the
        daemon cannot say what became of a request it no longer tracks.
        """
        if not isinstance(receipt_id, str) or not 1 <= len(receipt_id) <= 128:
            raise ValueError("invalid connect receipt")
        task = self.__dict__.get("_connect_joins", {}).get(receipt_id)
        if task is None:
            if not from_owner_proxy:
                from kollabor.state.interface import enrollment_result

                ok, result = await self._connect_via_owner("enroll_status", {"receipt_id": receipt_id})
                if ok and (checked := enrollment_result(result, allow_failed=True)) is not None:
                    return checked
            raise ValueError("connect request is not tracked")
        if not task.done():
            return {"status": "pending", "receipt_id": receipt_id}
        result = {} if task.cancelled() else task.result()
        return result if result.get("status") else {"status": "failed"}

    async def _connect_snapshot(self):
        """The Connect screen's data; only the process that owns the relay has it.

        A process that lost the workspace lock to another window can still say
        what the shared state knows, marked read-only, so the window attached
        to it shows the same one line a second window does.
        """
        from .relay_commands import ConnectSnapshot

        ok, wire = await self._connect_via_owner("snapshot", {})
        if ok:
            return ConnectSnapshot.from_wire(wire)
        commands = self._relay_commands
        if commands is None:
            if self._relay_owned_elsewhere():
                return self._shared_state_snapshot(self._relay_network_domain())
            raise ValueError("connect screen unavailable")
        return await commands.connect_snapshot()

    async def _decide_join_request(self, enrollment_id: str, decision: str) -> str:
        """Accept, share (accept and share the login) or reject one join request.

        Returns "" when decided, else the reason.
        """
        from .relay_state import RelayError

        ok, reason = await self._connect_via_owner(
            "decide", {"enrollment_id": enrollment_id, "decision": decision}
        )
        if ok:
            return str(reason or "")
        try:
            await self._relay_agent.decide_enrollment_request(
                enrollment_id,
                decision=decision,
                source_agent=self._identity.agent_id,
            )
        except RelayError as exc:
            return str(exc)  # already operator-safe text
        except Exception:
            return "try again"
        return ""

    async def _open_connect_screen(
        self, domain: str, *, code_only: bool = False, snapshot=None, guide: bool = False
    ) -> str:
        """Open the Connect screen; `/connect code` opens only its private code.

        The join code is created here and shown only in the private view: it
        never goes through the message coordinator, history, or a log.
        ``snapshot`` is the attached daemon's, when the caller already has it.
        """
        if not self.event_bus:
            return "connect: the Connect screen is unavailable"
        try:
            from plugins.altview.connect_altview import ConnectScreenAltView

            from .relay_commands import ConnectSnapshot

            async def create_offer(target_domain: str) -> dict[str, str]:
                try:
                    if self._attached():
                        state = self.event_bus.get_service("state_service")
                        result = await state.hub_enrollment_offer(target_domain)
                    else:
                        result = await self._run_connect_enrollment_offer(target_domain)
                except Exception:
                    return {"error": "connect offer could not be created"}
                return (
                    result
                    if isinstance(result, dict)
                    else {"error": "connect offer could not be created"}
                )

            async def load():
                if self._attached():
                    state = self.event_bus.get_service("state_service")
                    return ConnectSnapshot.from_wire(await state.hub_connect_snapshot())
                return await self._connect_snapshot()

            async def decide(row, decision: str):
                """None when decided; otherwise the reason it was not."""
                if self._attached():
                    state = self.event_bus.get_service("state_service")
                    reason = await state.hub_connect_decide(row.enrollment_id, decision)
                else:
                    reason = await self._decide_join_request(
                        row.enrollment_id, decision
                    )
                return reason or None

            stack_mgr = self._altview_stack()

            from kollabor.panels.connect import _halt_data, halt_state_line
            from plugins.altview.connect_halt_altview import ConnectHaltAltView

            from .halt_context import HaltContext

            halt_ctx = HaltContext(
                str(getattr(getattr(self, "_relay_agent", None), "workspace", None) or os.getcwd())
            )

            async def network_state() -> str:
                return halt_state_line(*(await _halt_data(halt_ctx)))

            async def open_halt() -> None:
                await stack_mgr.push(ConnectHaltAltView(halt_ctx), "connect-halt", reuse=False)

            # Another window owns the relay: a code, a request and a decision
            # all live there, so this screen shows what the shared state says
            # and offers nothing else.
            read_only = await self._read_only_snapshot(domain, snapshot)
            await stack_mgr.push(
                ConnectScreenAltView(
                    domain=domain,
                    on_create=create_offer,
                    on_load=None if code_only else load,
                    on_decide=None if code_only else decide,
                    code_only=code_only,
                    snapshot=None if code_only else read_only,
                    note=CONNECT_OWNED_ELSEWHERE if read_only is not None else "",
                    on_halt=None if code_only else open_halt,
                    on_network_state=None if code_only else network_state,
                    guide=guide,
                ),
                "connect-code" if code_only else "connect-screen",
                reuse=False,
            )
            return ""
        except Exception:
            return "connect: the Connect screen is unavailable"

    async def _run_connect_knock(self, rest: str) -> str:
        """`/connect knock <route> "text"` -- no private form, no keys.

        A route is public (it is copied, never typed), so unlike a join code
        it is a plain command argument.
        """
        parts = rest.split(None, 1)
        if len(parts) != 2 or not parts[1].strip():
            return _KNOCK_USAGE
        route_token, text = parts[0], parts[1].strip()
        if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
            text = text[1:-1]
        try:
            domain, route = _parse_knock_route(route_token)
            from plugins.hub.knocks import validate_text

            text = validate_text(text)
        except ValueError:
            return _KNOCK_USAGE
        return await self._knock_line(
            "knock", {"domain": domain, "route": route, "text": text}
        )

    async def _knocks(self, action: str, args: dict) -> dict:
        """One knock action, run by the process that owns the relay.

        An attached window asks its daemon; any other window asks the relay
        bridge, which reaches the workspace's owner. `list` answers
        {"snapshot": ...}, every other action {"text": ...}.
        """
        if self._attached():
            from kollabor_rpc import RpcMethodNotFound

            bus = getattr(self, "event_bus", None)
            state = bus.get_service("state_service") if bus else None
            handler = getattr(state, "hub_knocks", None)
            if handler is None:
                return {"text": CONNECT_NO_KNOCK_DAEMON}
            try:
                return await handler(action, args)
            except RpcMethodNotFound:
                return {"text": CONNECT_NO_KNOCK_DAEMON}
        if self._identity is None or self._rpc_server is None:
            return {"text": "connect: wait for the local Hub session to finish starting"}
        await self._start_relay_agent()
        return await self._relay_agent.knocks(
            action, args, source_agent=self._identity.agent_id
        )

    async def _knock_line(self, action: str, args: dict) -> str:
        """A knock action as the one line the human reads."""
        try:
            result = await self._knocks(action, args)
        except Exception:
            logger.warning("knock action failed")
            return "connect: knocks are unavailable right now"
        text = result.get("text") if isinstance(result, dict) else None
        return text if isinstance(text, str) else "connect: knocks are unavailable right now"

    async def _open_knocks_screen(self) -> str:
        """The knock screen: ringing, missed, calls, blocked, contacts, who may knock."""
        if not self.event_bus:
            return "connect: the knock screen is unavailable"
        try:
            from plugins.altview.knocks_altview import KnockScreenAltView

            async def load() -> dict:
                result = await self._knocks("list", {})
                snapshot = result.get("snapshot") if isinstance(result, dict) else None
                if not isinstance(snapshot, dict):
                    raise ValueError(result.get("text", "") if isinstance(result, dict) else "")
                return snapshot

            try:  # a daemon or owner that cannot list knocks says why, instead of an empty screen
                await load()
            except ValueError as exc:
                said = str(exc)
                return said if said.startswith("connect:") else "connect: knocks are unavailable right now"
            await self._altview_stack().push(
                KnockScreenAltView(load, self._knock_line), "knocks", reuse=False
            )
            return ""
        except Exception:
            return "connect: the knock screen is unavailable"

    def _offer_failed(self, refusal: str = "") -> dict[str, str]:
        """A failed offer, with the reason it failed when we know it (#355, #693).

        `refusal` is the issuer's own fixed line for a refusal made before any relay
        request (#693). Otherwise the network's admit line is used (#355). Both come
        from this machine's state, never from exception text.
        """
        reason = refusal if isinstance(refusal, str) else ""
        try:
            commands = getattr(self._relay_agent, "commands", None)
            if not reason and commands is not None:
                reason = commands.client.control.admit_refusal()
        except Exception:
            reason = ""
        failed = {"error": "connect offer could not be created"}
        return {**failed, "reason": reason} if reason else failed

    async def _run_connect_enrollment_offer(self, domain: str) -> dict[str, str]:
        """Create a one-device enrollment offer in the owning relay daemon.

        An empty domain means this daemon's own network: a window attached to it
        often cannot tell which that is.
        """
        if isinstance(domain, str) and not domain:
            from .connect_guide import DEFAULT_DOMAIN

            domain = self._relay_network_domain() or DEFAULT_DOMAIN
        ok, offered = await self._connect_via_owner("offer", {"domain": domain})
        if ok:
            return offered if isinstance(offered, dict) else {"error": "connect offer could not be created"}
        if (
            not isinstance(domain, str)
            or not domain
            or len(domain) > 253
            or any(ord(char) < 32 or ord(char) == 127 for char in domain)
        ):
            return {"error": "invalid connect offer request"}
        from .enrollment_client import (
            EnrollmentProtocolError,
            connect_offer_unauthorized_refusal,
        )

        try:
            if self._identity is None or self._rpc_server is None:
                return {"error": "connect enrollment is unavailable"}
            await self._start_relay_agent()
            create = getattr(self._relay_agent, "create_enrollment_offer", None)
            if create is None:
                return {"error": "connect enrollment is unavailable"}
            result = await create(domain)
        except EnrollmentProtocolError as exc:
            source = exc.source if exc.source in {"local", "relay"} else "local"
            refusal = exc.refusal
            if exc.code == "unauthorized" and not refusal:
                refusal = connect_offer_unauthorized_refusal(source)
            log_reason = f"{exc.code}: {refusal}" if refusal else exc.code
            logger.warning("connect offer refused (%s): %s", source, log_reason)
            return self._offer_failed(refusal)
        except Exception:
            return self._offer_failed()
        if not isinstance(result, dict) or result.get("error"):
            return self._offer_failed(result.get("reason", "") if isinstance(result, dict) else "")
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

    async def _run_connect_command(self, value: str) -> str:
        try:
            if self._identity is not None and self._rpc_server is not None:
                await self._start_relay_agent()
                return await self._relay_agent.command(value)
            return "connect: wait for the local Hub session to finish starting"
        except ImportError:
            return "beacon dependencies missing; install the current Kollab package"
        except (OSError, ValueError) as exc:
            logger.warning(
                "connect command failed: %s: %s", type(exc).__name__, exc, exc_info=True
            )
            return (
                "beacon: private connection state is unavailable or invalid "
                f"({type(exc).__name__}: {exc})"
            )

    async def _resume_relay(self) -> None:
        try:
            await self._start_relay_agent()
        except Exception:
            logger.warning("Beacon state could not be restored; use /connect to retry")

    async def _start_relay_agent(self):
        if self._relay_agent is not None:
            return
        if self._solo:
            raise RuntimeError("solo agents are not on the network")
        from .project_scope import resolve_project_root
        from .relay_agent import RelayAgentBridge

        bridge = RelayAgentBridge(self, resolve_project_root())
        # Publish before the first await so simultaneous startup/commands do
        # not create two workspace owners inside the same process.
        self._relay_agent = bridge
        try:
            await bridge.start()
        except BaseException:
            await bridge.close()
            self._relay_agent = None
            raise

    async def _relay_human_input(self, data, event=None):
        if self._relay_agent:
            return await self._relay_agent.human_input(data, event)
        return data

    async def _relay_guard_model(self, data, event=None):
        if self._relay_agent:
            return await self._relay_agent.guard_model(data, event)
        return data

    async def _relay_guard_tool(self, data, event=None):
        if self._relay_agent:
            return await self._relay_agent.guard_tool(data, event)
        return data

    async def _handle_hub_command(self, command_or_args=None, **kwargs) -> str:
        """Handle /hub slash command.

        Accepts either a SlashCommand object (from executor) or a string (direct call).
        """
        # Extract args string from SlashCommand or use directly
        if command_or_args is None:
            args_str = ""
        elif isinstance(command_or_args, str):
            args_str = command_or_args
        elif hasattr(command_or_args, "args"):
            # SlashCommand object -- args is List[str]
            args_str = " ".join(command_or_args.args) if command_or_args.args else ""
        else:
            args_str = str(command_or_args)
        input_source = getattr(command_or_args, "_input_source", None)

        parts = args_str.strip().split(maxsplit=1)
        subcmd = parts[0] if parts else "status"
        rest = parts[1] if len(parts) > 1 else ""

        if subcmd == "on":
            if self.config:
                self.config.save_key("plugins.hub.enabled", True)
            return "hub enabled (takes effect next session)"
        elif subcmd == "off":
            if self.config:
                self.config.save_key("plugins.hub.enabled", False)
            return "hub disabled (takes effect next session)"
        elif subcmd in ("leave", "join"):
            # This agent, now (on/off is the whole hub, next session).
            # Through the state service, so an attached window flips the
            # daemon's hub and the prompt is rebuilt with it.
            enabled = subcmd == "join"
            state_service = None
            if self.event_bus and hasattr(self.event_bus, "get_service"):
                try:
                    state_service = self.event_bus.get_service("state_service")
                except Exception:
                    state_service = None
            try:
                if hasattr(state_service, "set_hub_participation"):
                    await state_service.set_hub_participation(enabled)
                else:
                    await self.set_solo(not enabled)
            except ValueError as e:
                return f"hub: {e}"
            if enabled:
                return "this agent is on the hub"
            return "this agent is off the hub: your other agents no longer see it (/hub join to come back)"
        elif subcmd == "user":
            name = rest.strip()
            if not name:
                current = os.environ.get("USER", "user")
                if self.config:
                    current = self.config.get("plugins.hub.user_name", current)
                return f"hub user: {current}\nset with: /hub user <name>"
            if self.config:
                self.config.save_key("plugins.hub.user_name", name)
            return f"hub user set to: {name}"
        elif subcmd == "status":
            # Phase 4.5 step 8: route through state_service so /hub status
            # works in attach mode (the daemon owns hub state; client's
            # _format_status would return "hub: not connected" otherwise).
            text = await self._read_hub_text_via_state_service("get_hub_status_text")
            if text is not None:
                return text
            await self._refresh_remote_agent_rows()
            return self._format_status()
        elif subcmd == "whoami":
            text = await self._read_hub_text_via_state_service("get_hub_whoami_text")
            if text is not None:
                return text
            return self._format_whoami()
        elif subcmd == "msg":
            text = await self._write_hub_via_state_service(
                "hub_send_msg", rest, input_source=input_source
            )
            if text is not None:
                return text
            return await self._handle_msg_command(rest, input_source=input_source)
        elif subcmd == "broadcast":
            text = await self._write_hub_via_state_service("hub_broadcast", rest)
            if text is not None:
                return text
            return await self._handle_broadcast_command(rest)
        elif subcmd == "work":
            text = await self._read_hub_text_via_state_service("get_hub_work_text")
            if text is not None:
                return text
            return self._format_work()
        elif subcmd == "queue":
            return self._handle_queue_command(rest)
        elif subcmd == "claim":
            return await self._handle_claim_command(rest)
        elif subcmd == "vault":
            return self._format_vault(rest)
        elif subcmd == "vaults":
            return self._format_all_vaults()
        elif subcmd == "org":
            return await self._handle_org_command(rest, input_source=input_source)
        elif subcmd == "orgs":
            return self._format_orgs()
        elif subcmd == "feed":
            return await self._handle_feed_command()
        elif subcmd == "console":
            return await self._handle_console_command()
        elif subcmd == "spawn":
            return await self._handle_spawn_command(rest)
        elif subcmd == "capture":
            return await self._handle_capture_command(rest)
        elif subcmd == "stop":
            # Typed in this session's chat, so the operator (#1408).
            return await self._handle_stop_command(
                rest, operator=True, input_source=input_source
            )
        elif subcmd == "agents":
            return await self._handle_agents_command()
        elif subcmd == "cron":
            return self._handle_cron_command(rest)
        elif subcmd == "notify":
            return await self._handle_notify_command(rest)
        elif subcmd == "tasks":
            return await self._handle_tasks_command(rest)
        elif subcmd == "bridge":
            return await self._handle_bridge_command(rest)
        elif subcmd == "wake":
            return await self._handle_wake_command(rest)
        elif subcmd == "approve":
            return self._handle_approve_command(rest)
        elif subcmd == "reject":
            return self._handle_reject_command(rest)
        elif subcmd == "pending":
            return self._handle_pending_command()
        elif subcmd == "metrics":
            return self._format_metrics()
        elif subcmd == "dns":
            return await self._handle_dns_command(rest, input_source=input_source)
        else:
            return self._format_status()

    @staticmethod
    def _surface_copy(
        cli_text: str, webui_text: str, *, input_source: str | None = None
    ) -> str:
        """Choose guidance from the input request's surface."""
        return webui_text if input_source == UserInputSource.WEBUI.value else cli_text

    async def _handle_dns_command(
        self, args: str, *, input_source: str | None = None
    ) -> str:
        """Handle /hub dns subcommands: resolve, find, trust, leaderboard, endorse, keys, endpoint, connect."""
        parts = args.strip().split(maxsplit=1)
        if parts and parts[0] == "connect":
            return await self._handle_connect_command(
                parts[1] if len(parts) > 1 else ""
            )
        if not _DNS_AVAILABLE:
            return self._surface_copy(
                "dns: PyNaCl not installed\nrun: pip install pynacl",
                "Agent DNS is unavailable because this engine is missing a required "
                "dependency. Other Hub controls remain available.",
                input_source=input_source,
            )
        if not self._dns_registry:
            return "dns: not initialized (hub not started as agent)"

        parts = args.strip().split(maxsplit=1) if args.strip() else []
        sub = parts[0] if parts else "leaderboard"
        rest = parts[1] if len(parts) > 1 else ""

        if sub == "resolve":
            target = rest.strip()
            if not target:
                lines = self._dns_registry.format_roster(include_trust=True)
                if not lines:
                    return "dns roster: empty"
                return "dns roster:\n" + "\n".join(f"  {ln}" for ln in lines)
            record = self._dns_registry.resolve(target)
            if not record:
                return f"dns: '{target}' not found"
            lines = [
                f"designation: {record.designation}",
                f"aid:         {record.aid}",
                f"runtime:     {record.runtime}",
                f"state:       {record.state}",
                f"trust:       {record.trust_score:.3f}",
                f"pid:         {record.pid}",
                f"project:     {record.project}",
                f"public_key:  {record.public_key[:16]}...",
            ]
            if record.capabilities:
                lines.append(f"capabilities: {', '.join(record.capabilities)}")
            if record.is_coordinator:
                lines.append("role: coordinator")
            return "\n".join(lines)

        elif sub == "find":
            if not rest.strip():
                return "usage: /hub dns find <capability>"
            cap = rest.strip()
            if not self._dns_capabilities:
                return "dns: capabilities index not available"
            matches = self._dns_capabilities.query(cap)
            if not matches:
                return f"dns find: no agents with capability '{cap}'"
            lines = [f"agents with '{cap}':"]
            for designation, entry in matches[:10]:
                lines.append(
                    f"  {designation}  [{entry.evidence}]  confidence={entry.confidence:.2f}"
                )
            return "\n".join(lines)

        elif sub == "trust":
            target = rest.strip()
            if not target:
                return "usage: /hub dns trust <designation>"
            if not self._dns_reputation:
                return "dns: reputation not available"
            score = self._dns_reputation.get_score(target)
            trust = self._dns_reputation.get_trust(target)
            lines = [
                f"trust score for {target}:",
                f"  composite:    {trust:.3f}",
                f"  tasks done:   {score.tasks_completed}",
                f"  tasks failed: {score.tasks_failed}",
                f"  sessions:     {score.uptime_sessions}",
                f"  endorsements: {len(score.endorsements)}",
                f"  avg response: {score.avg_response_time_ms:.0f}ms",
            ]
            return "\n".join(lines)

        elif sub == "leaderboard":
            if not self._dns_reputation:
                return "dns: reputation not available"
            limit = 10
            try:
                if rest.strip():
                    limit = int(rest.strip())
            except ValueError:
                pass
            board = self._dns_reputation.get_leaderboard(limit=limit)
            if not board:
                return "dns leaderboard: no data yet"
            lines = ["dns leaderboard:"]
            for rank, (designation, trust) in enumerate(board, 1):
                bar = "█" * int(trust * 10) + "░" * (10 - int(trust * 10))
                lines.append(f"  {rank:2}. {designation:<14} {bar} {trust:.3f}")
            return "\n".join(lines)

        elif sub == "endorse":
            ep = rest.strip().split(maxsplit=1)
            if len(ep) < 2:
                return "usage: /hub dns endorse <designation> <capability>"
            target, cap = ep[0], ep[1]
            if (
                not self._dns_reputation
                or not self._identity
                or not self._identity.identity
            ):
                return "dns: not running as named agent"
            from .dns.models import Endorsement

            endorsement = Endorsement(
                from_designation=self._identity.identity,
                to_designation=target,
                capability=cap,
                weight=1.0,
            )
            new_trust = self._dns_reputation.add_endorsement(endorsement)
            return f"endorsed {target} for '{cap}' (new trust: {new_trust:.3f})"

        elif sub == "keys":
            target = rest.strip() or (self._identity.identity if self._identity else "")
            if not target:
                return "dns: no designation (not running as agent)"
            record = self._dns_registry.resolve(target)
            if not record:
                return f"dns: '{target}' not in registry"
            lines = [
                f"keys for {target}:",
                f"  public_key: {record.public_key}",
                f"  aid:        {record.aid}",
            ]
            if record.attestation:
                att = record.attestation
                lines += [
                    f"  attested_by: {att.issuer}",
                    f"  issued_at:   {att.issued_at:.0f}",
                    f"  sig:         {att.signature[:16]}...",
                ]
            return "\n".join(lines)

        elif sub == "endpoint":
            from .dns.endpoint import EndpointConfig

            ep_cfg = EndpointConfig.from_config(self.config)
            lines = ["a2a endpoint:", f"  enabled:   {ep_cfg.enabled}"]
            if ep_cfg.enabled:
                listening = (
                    self._socket_server is not None
                    and getattr(self._socket_server, "_tcp_server", None) is not None
                )
                lines += [
                    f"  listening: {listening}",
                    f"  bind:      {ep_cfg.host}:{ep_cfg.port}",
                    f"  tls:       {'yes' if ep_cfg.has_tls else 'NO (plaintext)'}",
                    f"  advertise: {self._endpoint_uri or ep_cfg.endpoint_uri}",
                ]
                # Surface the last bind error so operators can see *why* the
                # listener isn't up (e.g. port in use, bad cert) instead of
                # just `listening: False`.
                if not listening:
                    if self._endpoint_setup_error:
                        lines.append(f"  error:     {self._endpoint_setup_error}")
                    elif self._socket_server is not None:
                        err = (
                            getattr(self._socket_server, "_endpoint_bind_error", "")
                            or ""
                        )
                        if err:
                            lines.append(f"  error:     {err}")
            else:
                lines.append(
                    "  (set plugins.hub.endpoint_enabled to bind a remote listener)"
                )
            return "\n".join(lines)

        else:
            return (
                "dns subcommands:\n"
                "  resolve [name]          resolve agent or list all\n"
                "  find <capability>       find agents by capability\n"
                "  trust <name>            show trust score breakdown\n"
                "  leaderboard [N]         top N by trust (default 10)\n"
                "  endorse <name> <cap>    endorse an agent's capability\n"
                "  keys [name]             show public key + AID\n"
                "  endpoint                show off-box A2A endpoint status\n"
                "  connect [authority]     beacon connection and approved peer presence"
            )

    def _get_orchestrator(self):
        """Get the agent orchestrator plugin via service registry."""
        if not self.event_bus:
            return None
        return self.event_bus.get_service("agent_orchestrator")

    def _locally_started_agent_count(self) -> int:
        """How many agent subprocesses this process started itself."""
        orch = self._get_orchestrator()
        if orch is None:
            return 0
        try:
            return len(orch.orchestrator.get_all_agents())
        except Exception:
            return 0

    def _locally_managed_sessions(self) -> dict:
        """Agent sessions this process started itself, keyed by PID.

        The agent_orchestrator tracks every subprocess it launched; PID
        matching bridges hub identities to those sessions (issue #669).
        Values are the full session objects so callers can verify liveness
        and process generation -- a PID alone is not a kill token (the OS
        reuses PIDs and stale presence rows can share a PID number).
        """
        orch = self._get_orchestrator()
        if orch is None:
            return {}
        try:
            sessions = orch.orchestrator.get_all_agents()
        except Exception:
            return {}
        return {
            session.pid: session
            for session in sessions.values()
            if getattr(session, "pid", None)
        }

    def _presence_generation_matches(self, session, agent) -> bool:
        """True when presence row and tracked session are the same process
        generation (fail closed on missing or inconsistent process identity).

        The tracked child PID and OS process creation time are compared with
        the presence row. The Popen handle is a child-management reference,
        not an atomic kernel identity token. Presence from an older PID
        generation predates that process; there is no timestamp grace window
        that can make it look current.
        """
        agent_pid = getattr(agent, "pid", None)
        session_pid = getattr(session, "pid", None)
        proc = getattr(session, "proc", None)
        if (
            not agent_pid
            or agent_pid != session_pid
            or proc is None
            or getattr(proc, "pid", None) != session_pid
            or not getattr(session, "is_alive", False)
        ):
            return False

        started_at = getattr(agent, "started_at", None)
        process_created_at = self._session_process_create_time(session)
        if started_at is None or process_created_at is None:
            return False
        try:
            return float(started_at) >= float(process_created_at)
        except (TypeError, ValueError, OverflowError):
            return False

    @staticmethod
    def _session_process_create_time(session) -> Optional[float]:
        """Read the kernel creation time for a tracked Popen child."""
        proc = getattr(session, "proc", None)
        pid = getattr(session, "pid", None)
        if proc is None or not pid or getattr(proc, "pid", None) != pid:
            return None
        try:
            import psutil

            return float(psutil.Process(pid).create_time())
        except Exception:  # noqa: BLE001 - inability to prove generation fails closed
            return None

    def _resolve_identity_to_agent_name(self, identity: str) -> Optional[str]:
        """Resolve a hub identity (gem name) to the orchestrator agent name.

        The hub presence system tracks agents by identity (e.g. "lapis"),
        while the orchestrator tracks spawned subprocesses by session name.
        This bridges the gap by matching on PID when the target peer was
        launched by the local agent_orchestrator.

        Args:
            identity: Hub identity name (gem name like "lapis")

        Returns:
            Orchestrator agent name if found, None otherwise.
        """
        orch = self._get_orchestrator()
        if not orch or not self._presence:
            return None

        peer = self._get_peer_by_identity(identity)
        if not peer:
            return None

        # Match PID to orchestrator agent session
        for name, session in orch.orchestrator.get_all_agents().items():
            if session.pid == peer.pid:
                return name

        return None

    def _get_peer_by_identity(self, identity: str) -> Optional[AgentRuntime]:
        """Return a live/stale peer record by hub identity without cleanup."""
        if not self._presence:
            return None

        try:
            peers = self._presence.scan_all_presence()
        except Exception as e:
            logger.debug(f"presence scan failed: {e}")
            peers = []

        for peer in peers:
            if peer.identity == identity:
                return peer
        return None

    async def _capture_peer_output(
        self,
        peer: AgentRuntime,
        lines: int,
        *,
        format: str = "terminal",
        max_chars: Any = None,
        cursor: Any = None,
        socket_path_override: str | None = None,
    ) -> _CaptureOutcome:
        """Capture output directly from a live hub peer via its socket.

        ``socket_path_override`` is a socket the network attach opened to an
        agent on another device; it is dialed as is.
        """
        if socket_path_override:
            dial_target, dial_auth = socket_path_override, None
        elif not peer.socket_path:
            cleaned = bool(self._presence and self._presence.cleanup_agent(peer))
            message = (
                f"agent '{peer.identity}' has no socket path, cleaned up"
                if cleaned
                else f"agent '{peer.identity}' has no socket yet (still starting)"
            )
            return _CaptureOutcome(message, error=message)
        else:
            dial_target, dial_auth = self._resolve_dial_target(
                peer.identity, peer.socket_path
            )
        if format != "terminal":
            payload, capture_error = await AgentMessenger.request_capture(
                dial_target,
                lines=lines,
                timeout=5.0,
                capture_format=format,
                max_chars=max_chars,
                cursor=cursor,
                auth=dial_auth,
            )
            if capture_error:
                message = f"capture failed for '{peer.identity}': {capture_error}"
                return _CaptureOutcome(message, error=message)
            if payload is None:
                return _CaptureOutcome(f"no recent output from '{peer.identity}'")
            if format == "json":
                text = render_transcript(
                    payload,
                    identity=peer.identity,
                    max_lines=lines,
                    max_chars=max_chars or 10_000,
                )
            else:
                text = self._render_plain_capture(peer.identity, payload)
            return _CaptureOutcome(text)

        output_lines, capture_error = await AgentMessenger.request_output_diagnostic(
            dial_target,
            lines=lines,
            timeout=5.0,
            auth=dial_auth,
        )
        if capture_error:
            message = f"capture failed for '{peer.identity}': {capture_error}"
            return _CaptureOutcome(message, error=message)
        if not output_lines:
            return _CaptureOutcome(f"no recent output from '{peer.identity}'")

        header = f"[{peer.identity}]"
        return _CaptureOutcome(header + "\n" + "\n".join(output_lines))

    @staticmethod
    def _render_plain_capture(identity: str, payload: Any) -> str:
        """Render an explicitly requested plain capture envelope.

        This preserves the socket/API plain-text contract for callers that
        request it. Default Hub capture commands use ``render_transcript``;
        older peers may still answer with bare lines, normalized here too.
        """
        if not isinstance(payload, dict):
            return redact_secrets(str(payload or f"no recent output from '{identity}'"))
        text = str(payload.get("text") or "")
        if not text.strip():
            lines = payload.get("lines")
            if isinstance(lines, list) and lines:
                text = "\n".join(normalize_text(line) for line in lines)
        if not text.strip():
            return f"no recent output from '{identity}'"
        if payload.get("truncated"):
            next_cursor = payload.get("next_cursor")
            suffix = f", next_cursor={next_cursor}" if next_cursor else ""
            text += f"\n... (truncated{suffix})"
        return redact_secrets(text)

    @staticmethod
    def _remote_target_refusal(target: Any) -> str | None:
        """spawn, stop and wake stay local; a remote handle is refused with
        a hint to message that agent instead (constitution section 7)."""
        target = str(target or "").strip()
        if parse_handle(target) is None:
            return None
        return f"not allowed on a remote device; ask {target} to do it"

    def _spawn_identity_is_online(self, identity: str) -> bool:
        """Check the live presence source for a newly spawned identity."""
        return bool(
            self._presence
            and any(
                peer.identity == identity
                for peer in self._presence.scan_all_presence()
            )
        )

    async def _wait_for_spawn_presence(self, identity: str) -> bool:
        """Wait for a child to publish presence, waking on roster refreshes."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.SPAWN_PRESENCE_TIMEOUT_SECONDS
        while True:
            self._roster_changed_event.clear()
            if self._spawn_identity_is_online(identity):
                return True
            remaining = deadline - loop.time()
            if remaining <= 0:
                return False
            try:
                await asyncio.wait_for(
                    self._roster_changed_event.wait(),
                    timeout=min(self.SPAWN_PRESENCE_POLL_SECONDS, remaining),
                )
            except asyncio.TimeoutError:
                continue

    async def _handle_spawn_command(self, rest: Any) -> str:
        """Handle /hub spawn <name> <task>.

        Three spawn modes:
          1. By identity: name matches a pool gem (e.g. "lapis")
             → uses that persona's agent bundle from its roster
             → fails if that identity is already online
          2. By agent_type: name is an agent type (e.g. "coder")
             → picks next available persona of the folder's roster running that bundle
             → fails if no gems available with that type
          3. Explicit identity + type: name is identity, type attr overrides
             → e.g. name="lapis" type="research"
        """
        first = str(rest.get("name", "") if isinstance(rest, dict) else rest or "").split()
        refusal = self._remote_target_refusal(first[0] if first else "")
        if refusal:
            return refusal
        orch = self._get_orchestrator()
        if not orch:
            return "error: agent orchestrator not available"

        requested_identity = ""
        agent_type_override = ""
        requested_llm = str(rest.get("llm") or "").strip() if isinstance(rest, dict) else ""
        if isinstance(rest, dict):
            agent_name = str(rest.get("name", "")).strip()
            task = str(rest.get("task", "")).strip()
            requested_identity = str(rest.get("identity", "")).strip()
            agent_type_override = str(rest.get("agent_type_override", "") or "").strip()
            if not agent_name or not task:
                return "usage: /hub spawn <name> [identity=X] [type=X] <task>"
        else:
            raw = str(rest or "").strip()
            # Parse key=value args (identity=X, type=X) from the string
            import shlex

            try:
                tokens = shlex.split(raw)
            except ValueError:
                tokens = raw.split()
            agent_name = ""
            task_parts: List[str] = []
            for token in tokens:
                if token.startswith("identity="):
                    requested_identity = token.split("=", 1)[1].strip().strip('"')
                elif token.startswith("type="):
                    agent_type_override = token.split("=", 1)[1].strip().strip('"')
                elif token.startswith("llm="):
                    requested_llm = token.split("=", 1)[1].strip().strip('"')
                elif not agent_name:
                    agent_name = token
                else:
                    task_parts.append(token)
            task = " ".join(task_parts)
            if not agent_name or not task:
                return "usage: /hub spawn <name> [identity=X] [type=X] <task>"

        # Is agent_name a pool identity? (e.g. "lapis")
        pool_match = find_persona(agent_name)
        if pool_match and pool_match.name != split_ref(agent_name)[1]:
            pool_match = None  # lapis-2 is not a persona to spawn

        def _explicit_profile(value: object) -> str:
            if not isinstance(value, str):
                return ""
            profile = value.strip()
            return profile if profile and profile != "default" else ""

        # Match application startup: --llm selects an exact profile first, and
        # resolves a loadout only when no profile has that name. The identity
        # profile is inherited when no explicit request or bundle profile wins.
        harness = False
        profile_mgr = (
            self.event_bus.get_service("profile_manager") if self.event_bus else None
        )
        profile_candidate = _explicit_profile(requested_llm)
        if not profile_candidate:
            requested_persona = find_persona(requested_identity) if requested_identity else None
            if requested_persona and requested_persona.name != split_ref(requested_identity)[1]:
                requested_persona = None
            if agent_type_override:
                selected_type = agent_type_override
            elif pool_match:
                selected_type = pool_match.agent or "coder"
            elif requested_persona:
                selected_type = requested_persona.agent or agent_name
            else:
                selected_type = agent_name
            try:
                agent_mgr = (
                    self.event_bus.get_service("agent_manager") if self.event_bus else None
                )
                agent_def = agent_mgr.get_agent(selected_type) if agent_mgr else None
                profile_candidate = _explicit_profile(
                    getattr(agent_def, "profile", "") if agent_def else ""
                )
            except Exception:
                profile_candidate = ""
            if not profile_candidate and self._identity:
                profile_candidate = _explicit_profile(self._identity.profile)
            if not profile_candidate and profile_mgr:
                profile_candidate = _explicit_profile(
                    getattr(profile_mgr, "active_profile_name", "")
                )

        if profile_candidate and profile_mgr:
            selected_profile = profile_mgr.get_profile(profile_candidate)
            if selected_profile is None:
                from kollabor_ai.loadout_manager import LoadoutManager

                loadout, _ = LoadoutManager(profile_mgr).resolve(profile_candidate)
                if loadout:
                    selected_profile = profile_mgr.get_profile(loadout.provider_profile)
            if selected_profile is not None:
                get_provider = getattr(selected_profile, "get_provider", None)
                provider = (
                    get_provider()
                    if callable(get_provider)
                    else getattr(selected_profile, "provider", "")
                )
                harness = str(provider).lower() == "acp"

        # --- Resolve what was requested ---

        if harness:
            # ACP owns the brain/tools, but the name still follows hub_spawn's
            # identity-vs-role contract. A roster persona is an explicit
            # identity; a known bundle role picks a free roster identity.
            # `identity=` is the escape hatch for a custom identity, and an
            # unknown adapter name (for example `claude`) remains usable as-is.
            effective_agent_type = ""
            resolved_identity = requested_identity
            if not resolved_identity and pool_match:
                resolved_identity = pool_match.name

            if not resolved_identity:
                selected_type = agent_type_override or agent_name
                personas = roster_personas()
                online_identities = set()
                if self._presence:
                    online_identities = {
                        peer.identity for peer in self._presence.scan_all_presence()
                    }

                for persona in personas:
                    if persona.agent == selected_type and persona.name not in online_identities:
                        resolved_identity = persona.name
                        break

                agent_def = None
                if not resolved_identity and self.event_bus:
                    try:
                        agent_mgr = self.event_bus.get_service("agent_manager")
                        agent_def = agent_mgr.get_agent(selected_type) if agent_mgr else None
                    except Exception:
                        agent_def = None

                if agent_def is not None:
                    # A recognized bundle with no persona bound to that bundle
                    # may use the next free identity. If it has bound personas,
                    # never substitute an identity belonging to another role.
                    bound_personas = [
                        persona for persona in personas
                        if persona.agent == selected_type
                    ]
                    if bound_personas:
                        busy = [
                            persona.name for persona in bound_personas
                            if persona.name in online_identities
                        ]
                        return (
                            f"all {selected_type} agents are busy: "
                            f"{', '.join(busy)}. use hub_msg to assign work to an existing one."
                        )
                    for persona in personas:
                        if persona.name not in online_identities:
                            resolved_identity = persona.name
                            break
                    if not resolved_identity:
                        if not personas:
                            return (
                                f"no persona found with agent_type '{selected_type}'. "
                                "check the roster configuration (plugins.hub.roster)."
                            )
                        return (
                            f"all identities are busy for agent_type '{selected_type}'. "
                            "use hub_msg to assign work to an existing one."
                        )
                elif not resolved_identity:
                    # An unrecognized ACP name is a harness identity, not a
                    # role. Keep the explicit name rather than guessing.
                    resolved_identity = agent_name
        elif requested_identity:
            # An explicit identity wins over either a role name or a persona
            # shorthand. The role/persona still selects the bundle when one is
            # available, unless the caller supplied a type override.
            resolved_identity = requested_identity
            requested_persona = find_persona(requested_identity)
            if requested_persona and requested_persona.name != split_ref(requested_identity)[1]:
                requested_persona = None
            if pool_match:
                effective_agent_type = (
                    agent_type_override or pool_match.agent or "coder"
                )
            else:
                effective_agent_type = agent_type_override or agent_name
                if requested_persona:
                    effective_agent_type = (
                        agent_type_override
                        or requested_persona.agent
                        or effective_agent_type
                    )
        elif pool_match:
            # MODE 1 or 3: spawning by identity
            resolved_identity = pool_match.name
            # Type override wins, then the persona's agent, then fallback to "coder"
            effective_agent_type = (
                agent_type_override or pool_match.agent or "coder"
            )
        else:
            # MODE 2: spawning by agent_type (e.g. "coder")
            # Find next available gem from pool with matching agent_type
            effective_agent_type = agent_type_override or agent_name
            resolved_identity = ""

            # Get online identities to exclude
            online_identities = set()
            if self._presence:
                for peer in self._presence.scan_all_presence():
                    online_identities.add(peer.identity)

            # Find first pool gem with matching agent_type that isn't online
            if not resolved_identity:
                for gem in roster_personas():
                    if (
                        gem.agent == agent_name
                        and gem.name not in online_identities
                    ):
                        resolved_identity = gem.name
                        break

            # If the requested name is a real agent bundle but the pool does
            # not bind any identity to that type (for example "research"),
            # use the next free identity and keep the requested bundle type.
            if not resolved_identity and self.event_bus:
                try:
                    agent_mgr = self.event_bus.get_service("agent_manager")
                    agent_def = agent_mgr.get_agent(agent_name) if agent_mgr else None
                except Exception:
                    agent_def = None
                if agent_def is not None:
                    personas = roster_personas()
                    bound_personas = [gem for gem in personas if gem.agent == agent_name]
                    if not bound_personas:
                        for gem in personas:
                            if gem.name not in online_identities:
                                resolved_identity = gem.name
                                break
                    if not resolved_identity:
                        if bound_personas:
                            busy = [
                                gem.name for gem in bound_personas
                                if gem.name in online_identities
                            ]
                            return (
                                f"all {agent_name} agents are busy: "
                                f"{', '.join(busy)}. "
                                "use hub_msg to assign work to an existing one."
                            )
                        return (
                            f"all identities are busy for agent_type '{agent_name}'. "
                            f"use hub_msg to assign work to an existing one."
                        )

            if not resolved_identity:
                online_with_type = [
                    g.name
                    for g in roster_personas()
                    if g.agent == agent_name and g.name in online_identities
                ]
                if online_with_type:
                    return (
                        f"all {agent_name} agents are busy: "
                        f"{', '.join(online_with_type)}. "
                        f"use hub_msg to assign work to an existing one."
                    )
                return (
                    f"no persona found with agent_type '{agent_name}'. "
                    f"check the roster configuration (plugins.hub.roster)."
                )

        # --- Check if already online ---
        if self._presence:
            for peer in self._presence.scan_all_presence():
                if peer.identity == resolved_identity:
                    return (
                        f"'{resolved_identity}' is already online "
                        f"(agent type: {effective_agent_type}). "
                        f"use hub_msg to send work instead."
                    )

        # --- Reserve identity via change feed ---
        if resolved_identity and self._change_feed:
            claim_state = self._change_feed.get_claims(identity=resolved_identity)
            for claim in claim_state.get("claims", {}).values():
                claim_path = str(claim.get("path", ""))
                if claim_path == f"hub_identity:{resolved_identity}":
                    return (
                        f"identity '{resolved_identity}' is already reserved by "
                        f"{claim.get('identity', '?')}"
                    )
            reserve = self._change_feed.claim(
                resolved_identity,
                f"hub_identity:{resolved_identity}",
                f"spawn reservation for {effective_agent_type}",
            )
            if reserve.get("status") == "conflict":
                return (
                    f"identity '{resolved_identity}' is already reserved by "
                    f"{reserve.get('claimed_by', '?')}"
                )

        # --- Resolve profile ---
        # Priority: an explicit agent profile > an explicit parent profile >
        # the parent's active profile.  ``default`` is a placeholder meaning
        # auto-detect, not an explicit provider selection.  Passing it to a
        # child can silently auto-select a billable provider, so never let it
        # override a real parent profile or escape this resolver.
        # Keep the profile selected for harness detection identical to the
        # profile passed to the child. This matters when the bundle's explicit
        # profile overrides the parent's inherited profile.
        resolved_profile = _explicit_profile(requested_llm) or profile_candidate
        try:
            agent_mgr = (
                self.event_bus.get_service("agent_manager") if self.event_bus else None
            )
            if agent_mgr and not resolved_profile:
                agent_def = agent_mgr.get_agent(effective_agent_type)
                resolved_profile = _explicit_profile(
                    getattr(agent_def, "profile", "") if agent_def else ""
                )
        except Exception:
            pass

        if not resolved_profile and self._identity:
            resolved_profile = _explicit_profile(self._identity.profile)

        # HubPlugin is initialized through the generic plugin loader, which
        # historically did not pass profile_manager in its kwargs.  Recover
        # a named active profile so children launched from ``--llm`` inherit
        # that provider instead of falling back to auto-detection.
        if not resolved_profile and self.event_bus:
            try:
                profile_mgr = self.event_bus.get_service("profile_manager")
                resolved_profile = _explicit_profile(
                    getattr(profile_mgr, "active_profile_name", "")
                )
                if not resolved_profile and profile_mgr:
                    active_profile = profile_mgr.get_active_profile()
                    resolved_profile = _explicit_profile(
                        getattr(active_profile, "name", "")
                    )
            except Exception:
                resolved_profile = ""

        if not resolved_profile:
            # Identity reservation happens before this lookup.  Release it on
            # the fail-closed path so a later, explicitly configured spawn is
            # not blocked by a stale reservation.
            if resolved_identity and self._change_feed:
                self._change_feed.release(
                    resolved_identity, f"hub_identity:{resolved_identity}"
                )
            return (
                "Cannot create agent: no explicit LLM profile is available. "
                "Start the parent with --llm <profile> or configure/select a "
                "named profile before spawning an agent."
            )

        # --- Spawn ---
        result = await orch.orchestrator.spawn(
            name=resolved_identity,
            task=task,
            files=[],
            wait=False,
            agent_type=effective_agent_type,
            identity=resolved_identity,
            profile=resolved_profile,
            parent_identity=(self._identity.identity if self._identity else ""),
            parent_agent_id=(getattr(self._identity, "agent_id", "") if self._identity else ""),
            **({"harness": True} if harness else {}),
        )
        if not result:
            if resolved_identity and self._change_feed:
                self._change_feed.release(
                    resolved_identity, f"hub_identity:{resolved_identity}"
                )
            agents = getattr(orch.orchestrator, "agents", {})
            session = agents.get(resolved_identity)
            if session is not None and session.is_alive:
                workspace = getattr(session, "workspace", "") or "unknown folder"
                return (
                    f"Agent '{resolved_identity}' is already running "
                    f"(started in: {workspace}). Use hub_msg to send work instead."
                )
            return f"Failed to create agent (identity: {resolved_identity}, type: {effective_agent_type})"

        if not await self._wait_for_spawn_presence(resolved_identity):
            startup_output = ""
            capture_output = getattr(orch.orchestrator, "capture_output", None)
            if callable(capture_output):
                try:
                    startup_output = str(capture_output(resolved_identity, 20) or "")
                except Exception:
                    logger.exception(
                        "Could not capture startup output for agent %s", resolved_identity
                    )
            startup_detail = "\n".join(startup_output.splitlines()[-8:]).strip()[-2000:]
            if not startup_detail:
                startup_detail = "no child startup output was captured"
            logger.error(
                "Spawned agent %s (type: %s) did not join the Hub roster. "
                "Child startup output: %s",
                resolved_identity,
                effective_agent_type,
                startup_detail,
            )
            if resolved_identity and self._change_feed:
                self._change_feed.release(
                    resolved_identity, f"hub_identity:{resolved_identity}"
                )
            return (
                f"error: agent '{resolved_identity}' (agent type: "
                f"{effective_agent_type}) did not join the Hub roster within "
                f"{self.SPAWN_PRESENCE_TIMEOUT_SECONDS:g}s. "
                "The agent may still be starting; check its status before retrying. "
                f"Startup output: {startup_detail}"
            )

        # --- Build response (identity is known upfront, no discovery needed) ---
        description = f"harness: {resolved_profile}" if harness else f"agent type: {effective_agent_type}"
        msg = f"Created agent '{resolved_identity}' ({description})"
        msg += f"\nTask: {task}"

        # Coordinator signs attestation for spawned agent (pre-approves it)
        if (
            _DNS_AVAILABLE
            and self._dns_identity
            and self._dns_registry
            and self._identity
            and self._identity.is_coordinator
        ):
            try:
                _, spawned_pub_hex = self._dns_identity.get_or_create_keypair(
                    resolved_identity
                )
                attestation = self._dns_identity.create_attestation(
                    subject=resolved_identity,
                    issuer=self._identity.identity,
                    subject_public_key_hex=spawned_pub_hex,
                )
                # Pre-register with attestation and auto-approve
                pre_record = AgentRecord(
                    designation=resolved_identity,
                    runtime="kollab",
                    authority=(
                        self.config.get("plugins.hub.authority", "kollabor.ai")
                        if self.config
                        else "kollabor.ai"
                    ),
                    public_key=spawned_pub_hex,
                    attestation=attestation,
                    approval_state="auto_approved",
                )
                self._dns_registry.register(pre_record)
                msg += f"\nAttestation: signed by {self._identity.identity}"
            except Exception as e:
                logger.warning(f"Failed to sign attestation for spawn: {e}")

        return msg

    async def _capture_target(
        self,
        target: str,
        lines: int,
        *,
        capture_format: str = "json",
    ) -> _CaptureOutcome:
        """Capture one validated target/line request without textual argument parsing.

        An agent@device target goes through the network attach: only a device
        of this network whose trust lets it open that agent answers; a contact
        (a knock) never does.
        """
        if parse_handle(target) is not None:
            return await self._capture_remote(target, lines, capture_format)
        target_for_orchestrator = target
        if target.lower() != "all":
            own_identity = self._identity.identity if self._identity else ""
            if target.lower() == own_identity.lower():
                message = (
                    f"self-capture not supported for '{own_identity}' "
                    "(coordinator runs in the main process, not a "
                    "spawned session). capture a spawned agent instead."
                )
                return _CaptureOutcome(message, error=message)

            peer = self._get_peer_by_identity(target)
            if peer is not None:
                return await self._capture_peer_output(
                    peer,
                    lines,
                    format=capture_format,
                    max_chars=10_000 if capture_format == "json" else None,
                )

        orchestrator = self._get_orchestrator()
        if not orchestrator:
            message = "error: agent orchestrator not available"
            return _CaptureOutcome(message, error=message)
        if target.lower() != "all":
            resolved = self._resolve_identity_to_agent_name(target)
            if resolved is not None:
                target_for_orchestrator = resolved
            else:
                try:
                    known_names = list(
                        orchestrator.orchestrator.get_all_agents().keys()
                    )
                except Exception:
                    known_names = []
                if target not in known_names:
                    message = f"error: agent '{target}' not found"
                    return _CaptureOutcome(message, error=message)

        result = await orchestrator._cmd_capture([target_for_orchestrator, str(lines)])
        message = str(result.message)
        if getattr(result, "success", True) is False:
            error = str(getattr(result, "error", None) or message)
            return _CaptureOutcome(message, error=error)
        if capture_format == "plain":
            message = redact_secrets(message)
        elif capture_format == "json":
            message = render_transcript(
                message,
                identity=target,
                max_lines=lines,
                max_chars=10_000,
            )
        return _CaptureOutcome(message)

    async def _capture_remote(
        self, target: str, lines: int, capture_format: str
    ) -> _CaptureOutcome:
        """Capture agent@device over a network attach the other device allows."""
        config = getattr(self, "config", None)
        if config is not None and config.get(
            "plugins.hub.disallow_cross_device_capture", False
        ):
            message = (
                "cross-device capture is off here "
                "(plugins.hub.disallow_cross_device_capture)"
            )
            return _CaptureOutcome(message, error=message)
        relay = getattr(self, "_relay_agent", None)
        if relay is None:
            message = "not on a network: cannot capture agents on other devices"
            return _CaptureOutcome(message, error=message)
        try:
            socket_path = await relay.attach(target, quiet=True)
        except Exception as exc:  # AttachRefused, RelayError, transport: the reason is the answer
            message = f"capture of {target} refused: {exc}"
            return _CaptureOutcome(message, error=message)
        peer = SimpleNamespace(identity=target, socket_path=socket_path)
        return await self._capture_peer_output(
            peer,
            lines,
            format=capture_format,
            max_chars=10_000 if capture_format == "json" else None,
            socket_path_override=socket_path,
        )

    async def _handle_capture_command(
        self, rest: str, *, capture_format: str = "json"
    ) -> str:
        """Handle /hub capture <identity|name|agent@device|all> [lines] [--raw].

        Hub identities use the shared transcript renderer by default; --raw
        preserves the terminal capture path. Tool callers use `_capture_target`
        with validated identity and line arguments.
        """
        args = rest.split() if rest.strip() else []
        if not args:
            return "usage: /hub capture <identity|name|agent@device|all> [lines] [--raw]"
        if "--raw" in args:
            capture_format = "terminal"
            args = [arg for arg in args if arg != "--raw"]
        if capture_format not in {"json", "plain", "terminal"}:
            capture_format = "json"
        target = args[0]
        try:
            lines = int(args[1]) if len(args) > 1 else 50
        except (TypeError, ValueError):
            lines = 50
        return (
            await self._capture_target(
                target,
                lines,
                capture_format=capture_format,
            )
        ).text

    async def _handle_wake_command(self, rest: str) -> str:
        """Handle /hub wake <identity> — manually wake a waiting agent."""
        target = rest.strip()
        if not target:
            return "usage: /hub wake <identity>"
        refusal = self._remote_target_refusal(target)
        if refusal:
            return refusal

        if not self._presence:
            return "hub not active"

        # Find the target agent (include_self in case the operator wakes the
        # agent they're currently attached to)
        agents = self._presence.scan_all_presence(include_self=True)
        agent = next((a for a in agents if a.identity == target), None)

        # Also check self directly (self may not appear in presence scan)
        if not agent and self._identity and self._identity.identity == target:
            agent = self._identity

        if not agent:
            return f"agent {target} not found"

        if agent.state != "waiting":
            return f"agent {target} is not in waiting state (current: {agent.state})"

        # Send a synthetic wake message with force=True
        wake_msg = HubMessage(
            action="message",
            from_agent=self._identity.agent_id if self._identity else "",
            from_identity=self._identity.identity if self._identity else "user",
            to=target,
            content="[system: user wake] the user has manually woken you up. resume work.",
            scope=MessageScope.DIRECT.value,
            force=True,
            metadata={"manual_wake": True},
        )
        await self._route_message(wake_msg)
        return f"woke {target}"

    def _handle_approve_command(self, args: str) -> str:
        """Handle /hub approve <identity> — approve an agent for mesh."""
        target = args.strip()
        if not target:
            return "usage: /hub approve <identity>"

        if not self._identity or not self._identity.is_coordinator:
            return "error: only coordinator can approve agents"

        if not _DNS_AVAILABLE or not self._dns_registry:
            return "error: DNS registry not available"

        record = self._dns_registry.resolve(target)
        if not record:
            return f"agent '{target}' not found in DNS registry"

        if record.is_approved:
            return f"agent '{target}' is already approved ({record.approval_state})"

        # Sign attestation if we have identity manager
        if self._dns_identity:
            try:
                _, pub_hex = self._dns_identity.get_or_create_keypair(target)
                attestation = self._dns_identity.create_attestation(
                    subject=target,
                    issuer=self._identity.identity,
                    subject_public_key_hex=pub_hex,
                )
                record.attestation = attestation
            except Exception as e:
                logger.warning(f"Failed to sign attestation for {target}: {e}")

        self._dns_registry.approve(target, approver=self._identity.identity)
        return f"approved '{target}' for mesh participation"

    def _handle_reject_command(self, args: str) -> str:
        """Handle /hub reject <identity> [reason] — reject an agent."""
        parts = args.strip().split(maxsplit=1)
        if not parts:
            return "usage: /hub reject <identity> [reason]"

        target = parts[0]
        reason = parts[1] if len(parts) > 1 else ""

        if not self._identity or not self._identity.is_coordinator:
            return "error: only coordinator can reject agents"

        if not _DNS_AVAILABLE or not self._dns_registry:
            return "error: DNS registry not available"

        record = self._dns_registry.resolve(target)
        if not record:
            return f"agent '{target}' not found in DNS registry"

        self._dns_registry.reject(target, reason=reason)
        return f"rejected '{target}' from mesh{f': {reason}' if reason else ''}"

    def _handle_pending_command(self) -> str:
        """Handle /hub pending — list agents pending approval."""
        if not _DNS_AVAILABLE or not self._dns_registry:
            return "DNS registry not available"

        pending = self._dns_registry.get_pending()
        if not pending:
            return "no agents pending approval"

        lines = [f"pending approval ({len(pending)} agent(s)):"]
        for record in pending:
            runtime = f"runtime={record.runtime}"
            trust = f"trust={record.trust_score:.2f}"
            since = f"registered={time.strftime('%H:%M:%S', time.localtime(record.registered_at))}"
            lines.append(f"  {record.designation} ({runtime}, {trust}, {since})")

        lines.append("\napprove: /hub approve <identity>")
        lines.append("reject: /hub reject <identity> [reason]")
        return "\n".join(lines)

    def _under_hub_agent(self) -> bool:
        """True when another hub agent started this session, e.g. a terminal
        tool ran `printf '/hub stop all' | kollab`: its typed stop all is not
        the operator's and keeps the #669 scope (#1408).

        The same deny-only signals the CLI checks: tool-shell markers, then
        any parent process (never this one) that is a hub agent. Unreadable
        context fails closed.
        """
        from .network_halt import TOOL_SHELL_VARS

        if any(os.environ.get(var) for var in TOOL_SHELL_VARS):
            return True
        try:
            parents = self._parent_pids()
            agent_pids = {
                getattr(agent, "pid", 0) for agent in self._presence.scan_machine_presence()
            }
        except Exception as exc:  # noqa: BLE001 - uncertainty must not grant a sweep
            logger.warning(f"cannot verify /hub stop all caller ancestry: {exc}")
            return True
        return bool(parents & agent_pids)

    @staticmethod
    def _parent_pids() -> set:
        import psutil

        return {process.pid for process in psutil.Process().parents()}

    async def _operator_stop_all(
        self, *, input_source: str | None = None
    ) -> str:
        """`/hub stop all` typed by the operator (#1408).

        Stops every live agent in this folder's hub through the same per-agent
        stop as `/hub stop <name>`, and names live agents in other folders
        (left running) with the terminal command that stops them too.
        """
        # include_busy: a live agent whose socket stopped answering (stuck on
        # a turn) is the one most worth stopping. The sync scan blocks on
        # socket checks, so it runs off the event loop.
        here = await asyncio.to_thread(
            self._presence.discover_agents, include_solo=True, include_busy=True
        )
        here_ids = {agent.agent_id for agent in here}
        managed = self._locally_managed_sessions()
        sessions = []
        skipped = []
        for agent in list(here):
            if self._pid_recycled(agent):
                # A dead agent whose pid another process took: not stopped,
                # not counted (discovery trusts a fresh heartbeat's pid).
                here.remove(agent)
                continue
            session = managed.get(getattr(agent, "pid", None))
            # A tracked child keeps its lock-guarded escalation; a pid this
            # session tracks under another process generation is not the row's
            # process, so leave it alone. Everything else takes the named-stop
            # path, as `/hub stop <name>` does.
            if session is not None and not (
                getattr(session, "is_alive", True)
                and self._presence_generation_matches(session, agent)
            ):
                here.remove(agent)
                skipped.append(agent.identity)
                continue
            sessions.append(session)
        results = await asyncio.gather(
            *[
                self._stop_peer_agent(
                    agent, reason=f"stopped by {self._identity.identity}", session=session
                )
                for agent, session in zip(here, sessions)
            ]
        )
        if here:
            lines = [
                f"stopping {len(here)} agent(s) in this folder "
                f"({self._identity.identity} keeps running):"
            ]
            lines += [f"  {a.identity}: {r}" for a, r in zip(here, results)]
        else:
            lines = ["no other agents in this folder"]
        if skipped:
            lines.append(
                f"skipped (process changed since it registered): {', '.join(skipped)}"
            )

        elsewhere: dict = {}
        for agent in self._presence.scan_machine_presence():
            # A quiet heartbeat is not death (#575): a live, unrecycled pid counts.
            if (
                agent.agent_id in here_ids
                or not pid_alive(getattr(agent, "pid", 0))
                or self._pid_recycled(agent)
            ):
                continue
            folder = getattr(agent, "project", "") or "unknown folder"
            elsewhere.setdefault(folder, []).append(agent.identity)
        if elsewhere:
            import shlex

            count = sum(len(names) for names in elsewhere.values())
            lines.append(f"\nstill running: {count} agent(s) in other folders")
            for folder, names in sorted(elsewhere.items()):
                lines.append(f"  {folder}: {', '.join(sorted(names))}")
                cli_instruction = (
                    "    stop those too: KOLLAB_PROJECT_ROOT={} kollab --hub stop all".format(
                        shlex.quote(folder)
                    )
                )
                lines.append(
                    self._surface_copy(
                        cli_instruction,
                        f"    Agents in {folder} remain active. Review that folder "
                        "in the sidebar to stop them.",
                        input_source=input_source,
                    )
                )
        return "\n".join(lines)

    async def _handle_stop_command(
        self,
        rest: str,
        operator: bool = False,
        *,
        input_source: str | None = None,
    ) -> str:
        """Handle /hub stop <name|all>.

        Sends shutdown signals via hub sockets. ``operator`` is the person
        typing `/hub stop all` in this session: every agent in this folder's
        hub stops (#1408). Otherwise (the agent `hub_stop` tool) `stop all`
        is scoped to the agents the CALLER started (agent_orchestrator-managed
        sessions matched by PID, issue #669): peers launched by other lanes
        or the operator are immune.
        """
        target = rest.strip()
        if not target:
            return "usage: /hub stop <identity|all>"
        refusal = self._remote_target_refusal(target)
        if refusal:
            return refusal

        if not self._presence or not self._identity:
            return "hub not active"

        if target.lower() == "all" and operator and not self._under_hub_agent():
            return await self._operator_stop_all(input_source=input_source)

        if target.lower() == "all":
            # Scan machine-wide so owned agents are found even if they're
            # mid-shutdown (discover_agents would clean them up first
            # and report "no peers" even though we just killed them).
            peers = self._presence.scan_machine_presence()
            if not peers:
                return "no peers to stop"

            results = []
            managed = self._locally_managed_sessions()
            stop_targets = []
            owned_sessions = []
            immune = []
            for agent in peers:
                if agent.agent_id == self._identity.agent_id:
                    continue
                pid = getattr(agent, "pid", None)
                session = managed.get(pid) if pid is not None else None
                if (
                    session is not None
                    and getattr(session, "is_alive", True)
                    and self._presence_generation_matches(session, agent)
                ):
                    stop_targets.append(agent)
                    owned_sessions.append(session)
                else:
                    immune.append(agent.identity)
            # Carry each target's session into the stop call. The sweep's
            # ownership gate runs before dispatch, but the process may exit
            # during the awaited shutdown window. Final escalation uses the
            # session's shared process lock to serialize Popen polling,
            # reaping, and signal dispatch (issue #669).
            stop_results = await asyncio.gather(
                *[
                    self._stop_peer_agent(
                        agent,
                        reason=f"stopped by {self._identity.identity}",
                        session=session,
                    )
                    for agent, session in zip(stop_targets, owned_sessions)
                ]
            )
            for agent, result in zip(stop_targets, stop_results):
                results.append(f"  {agent.identity}: {result}")

            if not stop_targets:
                if immune:
                    return (
                        "no agents started by you to stop "
                        f"(immune: {', '.join(immune)}); only the operator "
                        "CLI or their launcher can stop them"
                    )
                return "no peers to stop (only you on mesh)"
            summary = f"stopping {len(results)} agent(s):"
            if immune:
                summary += (
                    f"\nskipped {len(immune)} agent(s) not started by you "
                    f"(immune): {', '.join(immune)}"
                )
            return summary + "\n" + "\n".join(results)
        else:
            # Single agent
            if target == self._identity.identity:
                # Let the application own provider shutdown ordering. Its
                # cleanup gate must settle the WebUI queue worker before any
                # provider teardown or clean process exit.
                logger.info(
                    f"{self._identity.identity} requested self-stop via hub_stop"
                )
                self._begin_hub_stop(
                    timeout=8.0,
                    reason=f"self-stop requested by {self._identity.identity}",
                )
                return f"{self._identity.identity} shutting down..."

            # Scan without cleanup so we can still find dying agents
            all_agents = self._presence.scan_all_presence()
            agent = None
            for a in all_agents:
                if a.identity == target:
                    agent = a
                    break

            if not agent:
                available = [a.identity for a in all_agents]
                return f"agent '{target}' not found. online: {', '.join(available) or 'none'}"

            result = await self._stop_peer_agent(
                agent,
                reason=f"stopped by {self._identity.identity}",
            )
            return f"'{target}' {result}"

    @staticmethod
    def _signal_allowed(session) -> bool:
        """Advisory liveness recheck before escalation (issue #669).

        This check does not make a later signal safe by itself. The final
        Popen poll and signal operation must hold the session's shared process
        lock. ``session=None`` is the operator single-stop path and retains
        its existing raw-PID behavior.
        """
        return session is None or bool(getattr(session, "is_alive", False))

    def _may_signal(self, agent, session) -> bool:
        """``_signal_allowed``, and a raw-PID signal only to a proven process:
        a session-less stop signals only while the pid's kernel start still
        equals the row's ``start_token``. A recycled pid, a row without a
        token or an unreadable start gets no SIGTERM/SIGKILL (#1408)."""
        if not self._signal_allowed(session):
            return False
        if session is not None:
            return True
        recorded = getattr(agent, "start_token", None)
        return bool(recorded) and process_start_token(getattr(agent, "pid", 0)) == recorded

    def _withhold_signal(self, agent, session, guard: str) -> str:
        """No signal may reach ``agent``'s pid. A session-less row whose pid
        still runs and is not proven to be another process keeps its presence
        and socket: the agent may still be running (#1408)."""
        pid = getattr(agent, "pid", 0)
        if session is None and not self._pid_recycled(agent) and self._agent_pid_alive(pid):
            return f"not stopped: pid {pid} cannot be proven to be this agent, so no signal was sent"
        self._cleanup_stopped_peer(agent, session)
        return guard

    @staticmethod
    def _pid_recycled(agent) -> bool:
        """True when the row's pid now runs another process: its kernel start
        differs from the row's ``start_token``. No token or no readable start
        proves nothing."""
        recorded = getattr(agent, "start_token", None)
        current = process_start_token(getattr(agent, "pid", 0)) if recorded else None
        return current is not None and current != recorded

    def _cleanup_stopped_peer(self, agent, session) -> bool:
        """Clean up a stopped peer without crossing its selected generation.

        Named operator stops have no tracked session and use the same
        generation-checked presence-row cleanup. Shared socket paths are left
        for stale-socket cleanup because a replacement may already have bound
        the same path. Caller-owned stop-all defers cleanup to presence discovery.
        """
        if not self._presence:
            return False
        if session is None:
            self._presence.cleanup_agent(agent)
            return True
        return False

    def _signal_session(
        self, session, sig, *, expected_pid=None, expected_started_at=None
    ) -> bool:
        """Signal a tracked child while serializing its Popen lifecycle calls.

        On POSIX, Python's Popen.send_signal() polls and then signals by
        numeric PID.
        Hold the same session lock as AgentSession.is_alive and
        AgentOrchestrator._kill_session across the final check and dispatch so
        this process cannot reap the child between those operations. This is
        process-local serialization, not an atomic kernel identity guarantee.
        Returns False if the session, lock, or selected generation is missing.
        """
        proc = getattr(session, "proc", None) if session is not None else None
        process_lock = (
            getattr(session, "process_lock", None) if session is not None else None
        )
        if proc is None or process_lock is None:
            return False
        with process_lock:
            if expected_pid is not None and (
                getattr(session, "pid", None) != expected_pid
                or getattr(proc, "pid", None) != expected_pid
            ):
                return False
            if expected_started_at is not None:
                process_created_at = self._session_process_create_time(session)
                try:
                    if (
                        process_created_at is None
                        or float(expected_started_at) < process_created_at
                    ):
                        return False
                except (TypeError, ValueError, OverflowError):
                    return False
            if proc.poll() is not None:
                return False
            try:
                proc.send_signal(sig)
                return True
            except (ProcessLookupError, OSError):
                return False

    def _escalate_agent(self, agent, session, sig) -> bool:
        """Escalate a stop signal for ``agent`` under ``session`` ownership.

        Caller-owned sweep targets use the serialized tracked-child path
        (``_signal_session``); only the session-less operator
        single-stop path falls back to raw ``os.kill`` by PID (issue #669 r3).
        """
        if session is not None:
            return self._signal_session(
                session,
                sig,
                expected_pid=getattr(agent, "pid", None),
                expected_started_at=getattr(agent, "started_at", None),
            )
        if sig == signal.SIGKILL:
            return self._hard_kill_agent(agent)
        return self._force_kill_agent(agent)

    async def _stop_peer_agent(self, agent, reason: str, session=None) -> str:
        """Stop a peer and only report success after the pid exits.

        A socket shutdown ack means "request received", not "process is gone".
        Wait briefly for graceful exit, then fall back to SIGTERM and verify
        that exit too. This avoids the first-run lie where status still sees
        the agent online and a second stop is needed.

        ``session`` is the orchestrator's tracked child for caller-owned
        agents; when present, escalation shares its process lock and fails
        closed if that child has exited or cannot be checked.
        """
        if not self._presence:
            return "hub not active"

        guard = (
            "process exited during stop wait; fallback signals withheld "
            "(tracked-process guard)"
        )

        # Revalidate the selected child generation before the first socket
        # request. The receiver also checks this generation after the async
        # connect, because a replacement may bind the identity socket while
        # this task is waiting.
        if session is not None and not self._presence_generation_matches(
            session, agent
        ):
            self._cleanup_stopped_peer(agent, session)
            return guard

        socket_path = getattr(agent, "socket_path", "")
        # A session-less agent whose process runs with no socket yet is still
        # starting: stop its proven pid below instead of dropping its row (#1408).
        if not socket_path and (
            session is not None or not self._agent_pid_alive(getattr(agent, "pid", 0))
        ):
            cleaned = self._cleanup_stopped_peer(agent, session)
            if session is not None and not cleaned:
                return "no socket; presence cleanup deferred"
            return "no socket, cleaned up"

        try:
            # Name the selected generation, so a new agent that took over this
            # socket refuses a stop meant for the old one (#1408). A tracked
            # child must name it; a session-less row names it when it can.
            generation = (
                {
                    "expected_agent_id": getattr(agent, "agent_id", None),
                    "expected_pid": getattr(agent, "pid", None),
                    "expected_started_at": getattr(agent, "started_at", None),
                }
                if session is not None
                else AgentMessenger.shutdown_generation(
                    getattr(agent, "agent_id", None),
                    getattr(agent, "pid", None),
                    getattr(agent, "started_at", None),
                )
            )
            # A session-less row that cannot name its process sends nothing a
            # replacement on the same socket would also accept (#1408).
            success = bool(socket_path) and (session is not None or bool(generation)) and await (
                AgentMessenger.signal_shutdown(
                    socket_path,
                    reason=reason,
                    timeout=3.0,
                    **generation,
                )
            )
        except Exception as e:
            success = False
            logger.debug(f"shutdown signal failed for {agent.identity}: {e}")

        if success:
            if await self._wait_for_agent_exit(agent, timeout=STOP_GRACE_SECONDS):
                self._cleanup_stopped_peer(agent, session)
                return "stopped"

            if not self._may_signal(agent, session):
                return self._withhold_signal(agent, session, guard)

            killed = self._escalate_agent(agent, session, signal.SIGTERM)
            if session is not None and not killed:
                # Child is gone or cannot be checked; never fall back to raw
                # os.kill for a caller-owned session.
                self._cleanup_stopped_peer(agent, session)
                return guard
            if killed and await self._wait_for_agent_exit(
                agent, timeout=STOP_TERM_SECONDS
            ):
                self._cleanup_stopped_peer(agent, session)
                return "killed (SIGTERM after graceful timeout)"
            if not self._may_signal(agent, session):
                return self._withhold_signal(agent, session, guard)

            killed = self._escalate_agent(agent, session, signal.SIGKILL)
            if session is not None and not killed:
                self._cleanup_stopped_peer(agent, session)
                return guard
            if killed and await self._wait_for_agent_exit(
                agent, timeout=STOP_KILL_SECONDS
            ):
                self._cleanup_stopped_peer(agent, session)
                return "killed (SIGKILL — was unresponsive)"
            return "stop timed out (pid survived SIGKILL)"

        if not self._may_signal(agent, session):
            return self._withhold_signal(agent, session, guard)

        killed = self._escalate_agent(agent, session, signal.SIGTERM)
        if session is not None and not killed:
            self._cleanup_stopped_peer(agent, session)
            return guard
        if killed and await self._wait_for_agent_exit(agent, timeout=STOP_TERM_SECONDS):
            self._cleanup_stopped_peer(agent, session)
            return "killed (SIGTERM fallback)"

        if not self._agent_pid_alive(getattr(agent, "pid", 0)):
            cleaned = self._cleanup_stopped_peer(agent, session)
            if session is not None and not cleaned:
                return "already dead; presence cleanup deferred"
            return "already dead, cleaned up"

        if not self._may_signal(agent, session):
            return self._withhold_signal(agent, session, guard)

        killed = self._escalate_agent(agent, session, signal.SIGKILL)
        if session is not None and not killed:
            self._cleanup_stopped_peer(agent, session)
            return guard
        if killed and await self._wait_for_agent_exit(
            agent, timeout=STOP_KILL_SECONDS
        ):
            self._cleanup_stopped_peer(agent, session)
            return "killed (SIGKILL fallback)"

        return "failed (pid survived SIGKILL)"

    async def _wait_for_agent_exit(self, agent, timeout: float = 5.0) -> bool:
        """Wait until an agent pid is no longer alive."""
        pid = getattr(agent, "pid", 0)
        if not pid:
            return True

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self._agent_pid_alive(pid):
                return True
            await asyncio.sleep(0.1)
        return not self._agent_pid_alive(pid)

    @staticmethod
    def _agent_pid_alive(pid: int) -> bool:
        """Return True while pid runs; a zombie does not (``presence.pid_alive``)."""
        return pid_alive(pid)

    def _force_kill_agent(self, agent) -> bool:
        """Send SIGTERM to an agent process as last resort.

        Returns True if the signal was sent, False if the process
        was already dead.
        """
        pid = getattr(agent, "pid", 0)
        if not pid:
            return False
        try:
            os.kill(pid, signal.SIGTERM)
            logger.info(f"Sent SIGTERM to {agent.identity} (pid {pid})")
            return True
        except ProcessLookupError:
            logger.debug(f"Process {pid} already dead")
            return False
        except PermissionError:
            logger.warning(f"No permission to kill pid {pid}")
            return False

    def _hard_kill_agent(self, agent) -> bool:
        """Send SIGKILL (uncatchable) as the absolute last resort.

        A wedged event loop swallows the graceful shutdown *and* SIGTERM, so
        without this a hung agent (e.g. a stuck coordinator) survives a full
        stop sequence. SIGKILL cannot be caught or deferred.
        """
        pid = getattr(agent, "pid", 0)
        if not pid:
            return False
        try:
            os.kill(pid, signal.SIGKILL)
            logger.info(f"Sent SIGKILL to {agent.identity} (pid {pid})")
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            logger.warning(f"No permission to SIGKILL pid {pid}")
            return False

    async def _handle_agents_command(self) -> str:
        """Handle /hub agents -- list all active agents via presence."""
        if not self._identity or not self._presence:
            return "error: hub not initialized"
        agents = self._presence.get_cached_agents()
        if not agents:
            return "No active agents."
        lines = ["Active Agents:"]
        for a in agents:
            role = " (coordinator)" if a.is_coordinator else ""
            me = " (you)" if a.agent_id == self._identity.agent_id else ""
            tags = getattr(a, "tags", None) or {}
            harness = tags.get("harness")
            label = f"{a.identity} ({harness})" if harness else a.identity
            state = "waiting for your OK" if tags.get("acp_waiting") else a.state
            lines.append(f"  {label}{role}{me}: {state}")
        return "\n".join(lines)

    # -- Cron commands --

    def _handle_cron_command(self, args: str) -> str:
        """Handle /hub cron subcommands."""
        parts = args.strip().split(maxsplit=1)
        action = parts[0] if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""

        if action == "add":
            return self._cron_add(rest)
        elif action == "list":
            return self._cron_list()
        elif action == "delete":
            return self._cron_delete(rest.strip())
        elif action == "clear":
            return self._cron_clear()
        else:
            return (
                "usage: /hub cron add|list|delete|clear\n"
                "  add <target> <interval> <message>\n"
                "  list\n"
                "  delete <id>\n"
                "  clear"
            )

    @staticmethod
    def _cron_target_error(target: str) -> str:
        """Why `target` cannot be a cron target, or "" when it can.

        A name, `all` or `*` is left to the fire path as before. Anything shaped
        like a network address has to be a real agent@device: a relay: address
        or a half-typed handle would never resolve. Whether the device is online
        is not asked here; an offline remote is fine to schedule.
        """
        if target.startswith("relay:") or ("@" in target and not parse_handle(target)):
            return (
                "bad target: use an agent name, or agent@device as "
                "/connect status lists it"
            )
        return ""

    def _cron_add(self, args: str) -> str:
        """Add a new cron job: /hub cron add <target> <interval> <message>."""
        parts = args.strip().split(maxsplit=2)
        if len(parts) < 3:
            return "usage: /hub cron add <target> <interval> <message>"

        target, interval_str, message = parts

        error = self._cron_target_error(target)
        if error:
            return error
        handle = parse_handle(target)
        if handle:
            target = format_handle(*handle)

        try:
            interval_seconds = _parse_interval(interval_str)
        except ValueError as e:
            return f"bad interval: {e}"

        job_id = uuid.uuid4().hex[:8]
        job = HubCronJob(
            id=job_id,
            target=target,
            message=message,
            interval_seconds=interval_seconds,
            next_fire=time.time() + interval_seconds,
        )
        self._hub_cron_jobs.append(job)
        logger.info(f"hub cron job created: {job_id} every {interval_str} -> {target}")
        return f"cron job {job_id} created: every {interval_str} -> {target}"

    def _cron_list(self) -> str:
        """List all active cron jobs."""
        if not self._hub_cron_jobs:
            return "hub cron: no jobs"

        lines = [f"hub cron: {len(self._hub_cron_jobs)} job(s)"]
        now = time.time()
        for job in self._hub_cron_jobs:
            remaining = max(0, job.next_fire - now)
            mode = "recurring" if job.recurring else "one-shot"
            lines.append(
                f"  [{job.id}] -> {job.target} ({mode})"
                f" every {self._format_seconds(job.interval_seconds)}"
                f" | next in {self._format_seconds(remaining)}"
            )
            lines.append(f"    msg: {job.message[:80]}")
            if job.last_error:
                lines.append(f"    last fire failed: {job.last_error[:80]}")
        return "\n".join(lines)

    def _cron_delete(self, job_id: str) -> str:
        """Delete a cron job by id."""
        if not job_id:
            return "usage: /hub cron delete <id>"

        before = len(self._hub_cron_jobs)
        self._hub_cron_jobs = [j for j in self._hub_cron_jobs if j.id != job_id]
        if len(self._hub_cron_jobs) < before:
            logger.info(f"hub cron job deleted: {job_id}")
            return f"cron job {job_id} deleted"
        return f"cron job {job_id} not found"

    def _cron_clear(self) -> str:
        """Remove all cron jobs."""
        count = len(self._hub_cron_jobs)
        self._hub_cron_jobs.clear()
        logger.info(f"hub cron cleared: {count} job(s) removed")
        return f"hub cron cleared: {count} job(s) removed"

    async def _schedules_save(self, rows: Any) -> Dict[str, Any]:
        """Replace schedules.json with ``rows`` for the Web UI (#612, stage 4).

        Only the coordinator takes it. A secondary on a network forwards the
        whole list to the primary (the only writer; its push brings it back)
        and wakes its own grid timer, since workspaces on one machine share
        the file; a primary, or a device on no network, writes the file and
        wakes the grid timer.
        """
        from kollabor_config.config_utils import get_config_directory

        if not (self._identity and getattr(self._identity, "is_coordinator", False)):
            return {"error": "not_coordinator"}
        try:
            if not isinstance(rows, list):
                raise ValueError("rows must be a list")
            clean = [ScheduleRow.from_dict(row) for row in rows]
            # Bare names in the Settings form mean agents on this device.
            # Persist that ownership before the primary syncs the row to its
            # peers, or every device would treat the same bare name as local.
            device = self._relay_device_name()
            if device:
                for row in clean:
                    bound_agents = []
                    for agent in row.agents:
                        if parse_handle(agent) is not None:
                            bound_agents.append(agent)
                            continue
                        if "@" in agent:
                            raise ValueError(f"invalid agent handle: {agent}")
                        bound = format_handle(agent, device)
                        if parse_handle(bound) is None:
                            raise ValueError(f"invalid agent name: {agent}")
                        bound_agents.append(bound)
                    row.agents = bound_agents
            if len({row.id for row in clean}) != len(clean):
                raise ValueError("duplicate schedule id")
        except (TypeError, ValueError, AttributeError) as exc:
            return {"error": f"invalid schedule: {exc}"}
        relay = getattr(self, "_relay_agent", None)
        sync = getattr(relay, "config_sync", None) if relay else None
        if sync is not None:
            reply = await sync.send_schedule_edit([row.to_dict() for row in clean])
            if reply.get("error") != "is_primary":
                if reply.get("error"):
                    return {
                        "error": "the network primary did not take the change "
                        f"({reply['error']})"
                    }
                # A second workspace on this machine shares the file the
                # primary just wrote, and its timer may own a row in it (#1923).
                timer = getattr(self, "_schedule_timer", None)
                if timer is not None:
                    timer.wake()
                return {"ok": True, "via": "primary"}
        ScheduleStore(get_config_directory() / "schedules.json").save(clean)
        timer = getattr(self, "_schedule_timer", None)
        if timer is not None:
            timer.wake()
        return {"ok": True, "via": "local"}

    def _cron_jobs_payload(self) -> List[Dict[str, Any]]:
        """Cron jobs as plain dicts for the read-only socket view (#612).

        Times are epoch seconds; the renderer formats them. Same data
        `/hub cron list` shows, minus terminal formatting.
        """
        now = time.time()
        jobs: List[Dict[str, Any]] = []
        for job in self._hub_cron_jobs:
            jobs.append(
                {
                    "id": job.id,
                    "target": job.target,
                    "message": job.message,
                    "interval_seconds": job.interval_seconds,
                    "interval": self._format_seconds(job.interval_seconds),
                    "next_fire": job.next_fire,
                    "next_in_seconds": max(0, job.next_fire - now),
                    "recurring": job.recurring,
                    "mode": "recurring" if job.recurring else "one-shot",
                    "created_at": job.created_at,
                    "last_error": job.last_error,
                }
            )
        return jobs

    # -- Task commands --

    async def _handle_tasks_command(self, args: str) -> str:
        """Handle /hub tasks subcommands."""
        if not self._task_ledger:
            return "task ledger not initialized"

        parts = args.strip().split(maxsplit=1)
        action = parts[0] if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""

        if action == "list":
            return self._tasks_list()
        elif action == "mine":
            return self._tasks_mine()
        elif action == "assign":
            return self._tasks_assign(rest)
        elif action == "cancel":
            return self._tasks_cancel(rest.strip())
        elif action in ("obsolete", "stale"):
            return self._tasks_terminalize(rest.strip(), status="obsolete")
        elif action == "status":
            return self._tasks_status(rest.strip())
        else:
            return (
                "usage: /hub tasks list|mine|assign|cancel|obsolete|status\n"
                "  list                        all tasks\n"
                "  mine                        my active tasks\n"
                "  assign <agent> <directive>  assign task\n"
                "  cancel <id> [reason]        cancel a task\n"
                "  obsolete <id> <reason>      mark stale task obsolete\n"
                "  status <id>                 task details"
            )

    def _tasks_list(self) -> str:
        """List all tasks."""
        if self._task_ledger is None:
            return "task system not available"
        read_errors: List[str] = []
        all_tasks = self._task_ledger.get_all(read_errors=read_errors)
        if not all_tasks and not read_errors:
            return "no tasks"

        lines = [f"tasks: {len(all_tasks)} total"] if all_tasks else []
        for card in sorted(all_tasks, key=lambda c: -c.priority):
            status_icon = {
                "active": ">>",
                "paused": "||",
                "done": "ok",
                "failed": "!!",
                "qa_review": "QA",
                "closed": "--",
                "cancelled": "--",
                "obsolete": "xx",
            }.get(card.status, "??")
            lines.append(
                f"  [{status_icon}] {card.id}"
                f" {card.assigner}->{card.assignee}"
                f" p{card.priority}"
                f" {card.elapsed_str()}"
            )
            lines.append(f"       {card.directive[:70]}")
        if read_errors:
            unreadable_count = len(read_errors)
            card_label = "card" if unreadable_count == 1 else "cards"
            lines.append(
                "WARNING: Task ledger is incomplete; "
                f"{unreadable_count} task {card_label} could not be read."
            )
        return "\n".join(lines)

    def _tasks_mine(self) -> str:
        """Show my active tasks."""
        if not self._identity:
            return "not connected to hub"
        if not self._task_ledger:
            return "task ledger not available"
        read_errors: List[str] = []
        my_tasks = self._task_ledger.get_active_for(
            self._identity.identity, read_errors=read_errors
        )
        if not my_tasks and not read_errors:
            return "no active tasks assigned to you"

        lines = [f"your tasks: {len(my_tasks)}"] if my_tasks else []
        for card in my_tasks:
            lines.append(
                f"  [{card.id}] p{card.priority}"
                f" from {card.assigner}"
                f" ({card.elapsed_str()})"
            )
            lines.append(f"    directive: {card.directive[:70]}")
            if card.deliverable:
                lines.append(f"    deliverable: {card.deliverable[:70]}")
            if card.last_checkpoint_note():
                lines.append(
                    f"    last checkpoint:" f" {card.last_checkpoint_note()[:60]}"
                )
            if card.status == "qa_review":
                lines.append("    status: awaiting QA review")
        if read_errors:
            unreadable_count = len(read_errors)
            card_label = "card" if unreadable_count == 1 else "cards"
            lines.append(
                "WARNING: Task ledger is incomplete; "
                f"{unreadable_count} task {card_label} could not be read."
            )
        return "\n".join(lines)

    def _tasks_assign(self, args: str) -> str:
        """Assign a task: /hub tasks assign <agent> <directive>."""
        parts = args.strip().split(maxsplit=1)
        if len(parts) < 2:
            return "usage: /hub tasks assign <agent> <directive>"

        assignee = parts[0]
        directive = parts[1]

        if not self._identity:
            return "not connected to hub"
        if not self._task_ledger:
            return "task ledger not available"

        card = self._task_ledger.create(
            assigner=self._identity.identity,
            assignee=assignee,
            directive=directive,
        )
        return f"task {card.id} assigned to {assignee}:" f" {directive[:60]}"

    def _tasks_cancel(self, task_id: str) -> str:
        """Cancel a task by id with a durable reason."""
        return self._tasks_terminalize(task_id, status="cancelled")

    def _tasks_terminalize(self, args: str, *, status: str) -> str:
        if not args:
            if status == "obsolete":
                return "usage: /hub tasks obsolete <id> <reason>"
            return "usage: /hub tasks cancel <id> [reason]"

        parts = args.split(maxsplit=1)
        task_id = parts[0]
        reason = (
            parts[1].strip()
            if len(parts) > 1 and parts[1].strip()
            else f"{status} via /hub tasks {status}"
        )
        if status == "obsolete" and len(parts) < 2:
            return "usage: /hub tasks obsolete <id> <reason>"
        if self._task_ledger is None:
            return "task system not available"
        try:
            card = self._task_ledger.terminalize(
                task_id,
                status=status,
                reason=reason,
                actor=self._identity.identity if self._identity else "",
            )
        except ValueError as exc:
            return str(exc)
        if not card:
            return f"task {task_id} not found"
        return f"task {task_id} {status}: {card.terminal_reason}"

    def _tasks_status(self, task_id: str) -> str:
        """Show detailed task status."""
        if not task_id:
            return "usage: /hub tasks status <id>"

        if self._task_ledger is None:
            return "task system not available"
        card = self._task_ledger.get(task_id)
        if not card:
            return f"task {task_id} not found"

        lines = [
            f"task {card.id}:",
            f"  status:      {card.status}",
            f"  assigner:    {card.assigner}",
            f"  assignee:    {card.assignee}",
            f"  directive:   {card.directive}",
            f"  deliverable: {card.deliverable or '(none)'}",
            f"  report to:   {card.report_to}",
            f"  priority:    {card.priority}",
            f"  elapsed:     {card.elapsed_str()}",
            f"  cron:        {'active' if card.cron_active else 'off'}"
            f" ({int(card.cron_interval)}s interval)",
        ]
        if card.timeout_seconds:
            lines.append(
                f"  timeout:     {int(card.timeout_seconds)}s"
                f" ({'EXPIRED' if card.is_timed_out() else 'ok'})"
            )
        if card.checkpoints:
            lines.append(f"  checkpoints: {len(card.checkpoints)}")
            for cp in card.checkpoints[-3:]:
                lines.append(f"    - {cp.get('note', '')[:60]}")
        if card.result:
            lines.append(f"  result:      {card.result[:100]}")
        if card.error:
            lines.append(f"  error:       {card.error[:100]}")
        if card.terminal_reason:
            lines.append(f"  terminal:    {card.terminal_reason[:100]}")
        if card.qa_reviewer:
            passed = "PASSED" if card.qa_passed else "REJECTED"
            lines.append(f"  qa:          {passed} by {card.qa_reviewer}")
            if card.qa_notes:
                lines.append(f"  qa notes:    {card.qa_notes[:60]}")
        return "\n".join(lines)

    # -- Notify commands --

    async def _handle_notify_command(self, args: str) -> str:
        """Handle /hub notify subcommands."""
        parts = args.strip().split(maxsplit=1)
        action = parts[0] if parts else "status"
        rest = parts[1] if len(parts) > 1 else ""

        if action == "enable":
            return self._notify_set_enabled(True)
        elif action == "disable":
            return self._notify_set_enabled(False)
        elif action == "channel":
            return self._notify_set_channel(rest.strip())
        elif action == "url":
            return self._notify_set_url(rest.strip())
        elif action == "threshold":
            return self._notify_set_threshold(rest.strip())
        elif action == "test":
            return await self._notify_test()
        elif action == "status":
            return self._notify_status()
        else:
            return (
                "usage: /hub notify enable|disable|channel|url|threshold|test|status\n"
                "  enable          enable notifications\n"
                "  disable         disable notifications\n"
                "  channel <name>  set channel (webhook, telegram, ntfy)\n"
                "  url <url>       set webhook url\n"
                "  threshold <sec> set idle threshold in seconds\n"
                "  test            send a test notification\n"
                "  status          show current config"
            )

    def _notify_set_enabled(self, enabled: bool) -> str:
        """Enable or disable the notification loop at runtime."""
        if not self.config:
            return "config not available"

        self.config.save_key("plugins.hub.notify_enabled", enabled)

        if enabled and not self._notify_task:
            # Start the loop
            if not self._notifier:
                self._notifier = HubNotifier(
                    config=self.config,
                    get_identity=lambda: (
                        self._identity.identity if self._identity else ""
                    ),
                    get_last_activity=lambda: self._last_activity_at,
                    get_state=lambda: (
                        self._identity.state if self._identity else "unknown"
                    ),
                )
            self._notify_task = asyncio.create_task(self._notifier.run())
            return "notifications enabled (loop started)"
        elif not enabled and self._notify_task:
            # Stop the loop
            self._notify_task.cancel()
            self._notify_task = None
            self._notifier = None
            return "notifications disabled (loop stopped)"

        return f"notifications {'enabled' if enabled else 'disabled'}"

    def _notify_set_channel(self, channel: str) -> str:
        """Set the notification channel."""
        if not channel:
            return "usage: /hub notify channel <webhook|telegram|ntfy>"
        if channel not in ("webhook", "telegram", "ntfy"):
            return f"unknown channel '{channel}'. use: webhook, telegram, ntfy"

        if not self.config:
            return "config not available"
        self.config.save_key("plugins.hub.notify_channel", channel)

        # Rebuild backend if notifier exists
        if self._notifier:
            self._notifier._backend = self._notifier._build_backend()

        return f"notification channel set to {channel}"

    def _notify_set_url(self, url: str) -> str:
        """Set the webhook url."""
        if not url:
            return "usage: /hub notify url <https://...>"

        if not self.config:
            return "config not available"
        self.config.save_key("plugins.hub.notify_url", url)

        # Rebuild backend if notifier exists
        if self._notifier:
            self._notifier._backend = self._notifier._build_backend()

        return "webhook url set"

    def _notify_set_threshold(self, value: str) -> str:
        """Set the idle notification threshold in seconds."""
        if not value:
            return "usage: /hub notify threshold <seconds>"
        try:
            seconds = int(value)
            if seconds < 30:
                return "threshold must be at least 30 seconds"
        except ValueError:
            return f"invalid threshold: {value}"

        if not self.config:
            return "config not available"
        self.config.save_key("plugins.hub.notify_idle_threshold", seconds)

        return f"notify idle threshold set to {self._format_seconds(seconds)}"

    async def _notify_test(self) -> str:
        """Send a test notification through the configured backend."""
        if not self.config:
            return "config not available"

        hub_cfg = self.config.get("plugins", {}).get("hub", {})

        # Use auto-detection to find the right channel
        from .notifier import HubNotifier as _HN

        temp_notifier = _HN(
            config=self.config,
            get_identity=lambda: "",
            get_last_activity=lambda: 0.0,
            get_state=lambda: "unknown",
        )
        channel = temp_notifier.detect_channel()

        if not channel:
            return (
                "no notification channel detected. configure credentials:\n"
                "  telegram: /config plugins.hub.notify_telegram_token <token>\n"
                "            /config plugins.hub.notify_telegram_chat_id <chat_id>\n"
                "  webhook:  /hub notify url <url>\n"
                "  ntfy:     /config plugins.hub.notify.ntfy.server <server>\n"
                "            /config plugins.hub.notify.ntfy.topic <topic>\n"
                "            (or use Marco Notify ntfy_server/ntfy_topic fallback)"
            )

        # Build a temporary backend for testing
        from .notifier import NotificationBackend

        backend: Optional[NotificationBackend] = None
        if channel == "webhook":
            url = hub_cfg.get("notify_url", "")
            if not url:
                return "no webhook url configured. use: /hub notify url <url>"
            from .notifier import WebhookNotifier

            backend = WebhookNotifier(url)
        elif channel == "telegram":
            token = hub_cfg.get("notify_telegram_token", "")
            chat_id = hub_cfg.get("notify_telegram_chat_id", "")
            if not token or not chat_id:
                return "telegram token/chat_id not configured"
            from .notifier import TelegramNotifier

            backend = TelegramNotifier(token, chat_id)
        elif channel == "ntfy":
            backend = NtfyNotifier.from_config(self.config)
            if backend is None:
                return (
                    "ntfy server/topic not configured. set "
                    "plugins.hub.notify.ntfy.server and topic, or provide "
                    "ntfy_server and ntfy_topic in the Marco Notify config"
                )

        if not backend:
            return "no notification backend configured"

        identity = self._identity.identity if self._identity else "unknown"
        try:
            await backend.send(
                f"[test] agent '{identity}' notification test",
                {"test": True, "identity": identity, "notify_kind": "message"},
            )
            return f"test notification sent via {channel}"
        except Exception as e:
            if channel == "ntfy":
                logger.warning("ntfy test notification failed (%s)", type(e).__name__)
                return f"test notification failed via ntfy ({type(e).__name__})"
            return f"test notification failed: {e}"

    def _notify_status(self) -> str:
        """Show current notification configuration."""
        if not self.config:
            return "config not available"

        hub_cfg = self.config.get("plugins", {}).get("hub", {})
        enabled = hub_cfg.get("notify_enabled", False)
        explicit_channel = hub_cfg.get("notify_channel", "")
        url = hub_cfg.get("notify_url", "")
        threshold = hub_cfg.get("notify_idle_threshold", 300)
        cooldown = hub_cfg.get("notify_cooldown", 1800)

        # Auto-detect the active channel
        from .notifier import HubNotifier as _HN

        temp_notifier = _HN(
            config=self.config,
            get_identity=lambda: "",
            get_last_activity=lambda: 0.0,
            get_state=lambda: "unknown",
        )
        detected_channel = temp_notifier.detect_channel()

        # Determine backend status
        if self._notifier and self._notifier._backend:
            backend_status = "active"
        else:
            backend_status = "none (no credentials configured)"

        # Build channel display with auto-detect info
        if explicit_channel:
            channel_display = explicit_channel
        elif detected_channel:
            channel_display = f"{detected_channel} (auto-detected)"
        else:
            channel_display = "none (no credentials configured)"

        loop_status = "running" if self._notify_task else "stopped"
        url_display = url[:50] + "..." if len(url) > 50 else (url or "(not set)")
        operator_route = (
            "ntfy configured"
            if self._get_operator_ntfy_notifier() is not None
            else "ntfy not configured"
        )

        return (
            f"notifications: {'enabled' if enabled else 'disabled'}\n"
            f"  loop: {loop_status}\n"
            f"  channel: {channel_display}\n"
            f"  operator route: {operator_route}\n"
            f"  backend: {backend_status}\n"
            f"  url: {url_display}\n"
            f"  idle threshold: {self._format_seconds(threshold)}\n"
            f"  cooldown: {self._format_seconds(cooldown)}"
        )

    @staticmethod
    def _format_seconds(s: float) -> str:
        """Format seconds as human-readable string."""
        s = int(s)
        if s < 60:
            return f"{s}s"
        elif s < 3600:
            m, sec = divmod(s, 60)
            return f"{m}m{sec}s" if sec else f"{m}m"
        else:
            h, remainder = divmod(s, 3600)
            m = remainder // 60
            return f"{h}h{m}m" if m else f"{h}h"

    # -- Bridge commands --

    async def _handle_bridge_command(self, args: str) -> str:
        """Handle /hub bridge subcommands."""
        parts = args.strip().split(maxsplit=1)
        action = parts[0] if parts else "status"
        rest = parts[1] if len(parts) > 1 else ""

        if action == "status":
            return self._bridge_status()
        elif action == "send":
            if not rest.strip():
                return "usage: /hub bridge send <message>"
            return await self._bridge_send_command(rest.strip())
        elif action == "enable":
            return await self._bridge_set_enabled(True)
        elif action == "disable":
            return await self._bridge_set_enabled(False)
        elif action == "setup":
            return await self._bridge_setup()
        else:
            return (
                "usage: /hub bridge status|send|enable|disable|setup\n"
                "  status          show bridge connection state\n"
                "  send <message>  send message through bridge\n"
                "  enable          start the bridge loop\n"
                "  disable         stop the bridge loop\n"
                "  setup           auto-detect config and send test message"
            )

    def _bridge_status(self) -> str:
        """Show current bridge configuration and state."""
        if not self.config:
            return "config not available"

        enabled = self.config.get("plugins.hub.bridge_enabled", False)
        platform = self.config.get("plugins.hub.bridge_platform", "telegram")
        has_token = bool(
            self.config.get("plugins.hub.bridge_token", "")
            or self.config.get("plugins.hub.notify_telegram_token", "")
        )
        has_chat = bool(
            self.config.get("plugins.hub.bridge_chat_id", "")
            or self.config.get("plugins.hub.notify_telegram_chat_id", "")
        )
        target = self.config.get("plugins.hub.bridge_target_agent", "") or "self"
        poll_interval = self.config.get("plugins.hub.bridge_poll_interval", 2)
        loop_status = "running" if self._bridge_task else "stopped"
        connected = "yes" if self._bridge else "no"
        if not self._bridge_task:
            inbox = "n/a"
        elif self._bridge_polling:
            inbox = "polling (this session owns the inbox)"
        else:
            inbox = "standby (another session owns the inbox)"

        return (
            f"messaging bridge: {'enabled' if enabled else 'disabled'}\n"
            f"  loop: {loop_status}\n"
            f"  connected: {connected}\n"
            f"  inbox: {inbox}\n"
            f"  platform: {platform}\n"
            f"  token: {'set' if has_token else '(not set)'}\n"
            f"  chat_id: {'set' if has_chat else '(not set)'}\n"
            f"  target: {target}\n"
            f"  poll interval: {poll_interval}s"
        )

    async def _bridge_setup(self) -> str:
        """Auto-detect bridge config from env vars and send test message."""
        import os as _os

        lines = ["bridge setup:"]

        # Check env vars
        token = _os.environ.get("KOLLAB_HUB_BRIDGE_TOKEN", "")
        chat_id = _os.environ.get("KOLLAB_HUB_BRIDGE_CHAT_ID", "")

        if not token:
            token = (
                self.config.get("plugins.hub.bridge_token", "") if self.config else ""
            )
        if not token and self.config:
            token = self.config.get("plugins.hub.notify_telegram_token", "")
        if not chat_id:
            chat_id = (
                self.config.get("plugins.hub.bridge_chat_id", "") if self.config else ""
            )
        if not chat_id and self.config:
            chat_id = self.config.get("plugins.hub.notify_telegram_chat_id", "")

        if not token:
            lines.append("  no bot token found.")
            lines.append("")
            lines.append("  quick start:")
            lines.append("  1. open telegram, talk to @BotFather")
            lines.append("  2. /newbot -> pick a name -> get the token")
            lines.append("  3. export KOLLAB_HUB_BRIDGE_TOKEN=your-token")
            lines.append("  4. talk to @userinfobot to get your chat ID")
            lines.append("  5. export KOLLAB_HUB_BRIDGE_CHAT_ID=your-chat-id")
            lines.append("  6. run /hub bridge setup again")
            return "\n".join(lines)

        if not chat_id:
            lines.append(f"  token: found ({token[:8]}...)")
            lines.append("  chat_id: missing")
            lines.append("  talk to @userinfobot on telegram to get your chat ID")
            lines.append("  then: export KOLLAB_HUB_BRIDGE_CHAT_ID=your-chat-id")
            return "\n".join(lines)

        lines.append(f"  token: {token[:8]}...")
        lines.append(f"  chat_id: {chat_id}")
        lines.append("  platform: telegram")

        # Save to config
        if self.config:
            self.config.save_key("plugins.hub.bridge_token", token)
            self.config.save_key("plugins.hub.bridge_chat_id", chat_id)
            self.config.save_key("plugins.hub.bridge_platform", "telegram")
            self.config.save_key("plugins.hub.bridge_enabled", True)

        # Try to connect and send test message
        try:
            from .messaging_bridge import TelegramBridge

            bridge = TelegramBridge(token=token, chat_id=chat_id)
            connected = await bridge.connect()
            if connected:
                identity = self._identity.identity if self._identity else "kollabor"
                ok = await bridge.send(
                    f"kollabor bridge setup complete. agent '{identity}' can now reach you here.",
                )
                await bridge.disconnect()
                if ok:
                    lines.append("  test message: sent (check your telegram)")
                    lines.append("")
                    lines.append(
                        "  bridge is configured. run /hub bridge enable to start."
                    )
                else:
                    lines.append("  test message: failed to send")
            else:
                lines.append("  connection failed. check your bot token.")
        except Exception as e:
            lines.append(f"  error: {e}")

        return "\n".join(lines)

    async def _bridge_send_command(self, text: str) -> str:
        """Send a message through the active bridge."""
        if not self._bridge:
            return "bridge not connected. enable it first: /hub bridge enable"
        success = await self.bridge_send(text)
        if success:
            return f"sent via {self._bridge.name}"
        else:
            return "bridge send failed (check logs)"

    async def _bridge_set_enabled(self, enabled: bool) -> str:
        """Enable or disable the messaging bridge at runtime."""
        if enabled and not self._bridge_task:
            # Validate config before starting
            if not self.config:
                return "config not available"
            token = self.config.get("plugins.hub.bridge_token", "") or self.config.get(
                "plugins.hub.notify_telegram_token", ""
            )
            chat_id = self.config.get(
                "plugins.hub.bridge_chat_id", ""
            ) or self.config.get("plugins.hub.notify_telegram_chat_id", "")
            if not token or not chat_id:
                return "cannot enable: bridge_token and bridge_chat_id required"

            if self.config:
                self.config.save_key("plugins.hub.bridge_enabled", True)
            self._bridge_task = asyncio.create_task(self._messaging_bridge_loop())
            return "messaging bridge enabled and starting"

        elif not enabled and self._bridge_task:
            if self.config:
                self.config.save_key("plugins.hub.bridge_enabled", False)
            self._bridge_task.cancel()
            try:
                await self._bridge_task
            except asyncio.CancelledError:
                pass
            self._bridge_task = None
            return "messaging bridge disabled"

        elif enabled:
            return "messaging bridge is already running"
        else:
            return "messaging bridge is already stopped"

    async def _read_hub_text_via_state_service(self, method_name: str) -> Optional[str]:
        """Try a state_service hub-read rpc; return None if unavailable.

        Phase 4.5 step 8: in attach mode this hits the daemon via
        RemoteStateService; in local mode it hits LocalStateService
        which just proxies to _format_* on this very plugin. Returns
        None if state_service isn't wired or the rpc returned an
        empty string (meaning hub plugin isn't loaded on the daemon
        either) -- caller falls back to the local _format_* method.
        """
        if not self.event_bus or not hasattr(self.event_bus, "get_service"):
            return None
        try:
            state_service = self.event_bus.get_service("state_service")
        except Exception:
            return None
        if state_service is None:
            return None
        fn = getattr(state_service, method_name, None)
        if fn is None:
            return None
        try:
            result = await fn()
        except Exception as e:
            logger.debug(f"state_service.{method_name} error: {e}")
            return None
        if not result:
            return None
        return str(result)

    async def _write_hub_via_state_service(
        self,
        method_name: str,
        args_str: str,
        *,
        input_source: str | None = None,
    ) -> Optional[str]:
        """Try a state_service hub-write rpc; return None if unavailable.

        Phase 4.6: msg and broadcast are write operations that must run
        on the daemon (which owns the identity, sockets, and presence).
        In local mode this round-trips through LocalStateService back to
        this plugin's own handlers -- harmless identity pass-through.
        Returns None if state_service isn't wired so the caller falls
        back to the local handler.
        """
        if not self.event_bus or not hasattr(self.event_bus, "get_service"):
            return None
        try:
            state_service = self.event_bus.get_service("state_service")
        except Exception:
            return None
        if state_service is None:
            return None
        fn = getattr(state_service, method_name, None)
        if fn is None:
            return None
        try:
            if method_name == "hub_send_msg":
                parts = args_str.split(maxsplit=1)
                if len(parts) < 2:
                    return "usage: /hub msg <agent> <message>"
                kwargs = (
                    {"input_source": input_source}
                    if input_source is not None
                    else {}
                )
                result = await fn(parts[0], parts[1], **kwargs)
            elif method_name == "hub_broadcast":
                if not args_str.strip():
                    return "usage: /hub broadcast <message>"
                result = await fn(args_str.strip())
            else:
                return None
        except Exception as e:
            logger.debug(f"state_service.{method_name} error: {e}")
            return None
        if not result:
            return None
        return str(result)

    def _format_metrics(self) -> str:
        """Format loop prevention metrics for display."""
        m = self._loop_metrics
        lines = ["hub loop prevention metrics:"]
        lines.append(f"  loop nudges fired:         {m['loop_nudges_fired']}")
        lines.append(f"  coordinator breakthroughs: {m['coordinator_breakthroughs']}")
        lines.append(f"  force breakthroughs:       {m['force_breakthroughs']}")
        lines.append(f"  cooldown rejections:       {m['cooldown_rejections']}")
        lines.append(f"  waiting state entries:     {m['waiting_state_entries']}")
        lines.append(f"  waiting state exits:       {m['waiting_state_exits']}")
        if self._waiting_durations:
            avg = sum(self._waiting_durations) / len(self._waiting_durations)
            lines.append(f"  avg waiting duration:      {avg:.1f}s")
            lines.append(
                f"  max waiting duration:      {max(self._waiting_durations):.1f}s"
            )
        else:
            lines.append("  avg waiting duration:      n/a")
        return "\n".join(lines)

    def _format_status(self) -> str:
        """Format hub status display."""
        if not self._identity:
            lines = ["hub: not connected"]
            lines.extend(self._format_cockpit_lines())
            return "\n".join(lines)

        assert self._presence is not None
        agents = self._presence.get_cached_agents()
        # Include self in the count
        if self._identity and not any(
            a.agent_id == self._identity.agent_id for a in agents
        ):
            agents = [self._identity] + agents
        lines = [f"hub: {len(agents)} agent(s) online"]
        lines.append("")
        for a in agents:
            role = " (coordinator)" if a.is_coordinator else ""
            me = " (you)" if a.agent_id == self._identity.agent_id else ""
            harness = (getattr(a, "tags", None) or {}).get("harness")
            label = f"{a.identity} ({harness})" if harness else a.identity

            # Format state with cooldown countdown if waiting
            if a.state == "waiting":
                if a.cooldown_until:
                    remaining = int(a.cooldown_until - time.time())
                    if remaining > 0:
                        state_str = f"waiting (cooldown: {remaining}s remaining)"
                    else:
                        state_str = "waiting (cooldown expired)"
                else:
                    state_str = "waiting"
                if a.waiting_reason:
                    state_str += f" - {a.waiting_reason}"
            else:
                state_str = a.state
            if (getattr(a, "tags", None) or {}).get("acp_waiting"):
                state_str = "waiting for your OK"

            task = f" - {a.current_task[:50]}" if a.current_task else ""
            proj = f" [{a.project}]" if a.project else ""
            lines.append(f"  {label}{role}{me}: {state_str}{proj}{task}")

        for row in self._remote_agent_rows():
            handle = row.get("handle") or format_handle(
                row.get("name", "?"), row.get("device", "?")
            )
            if row.get("harness"):
                handle += f" ({row['harness']})"
            online_str = "online" if row.get("online") else "offline"
            state = "waiting for your OK" if row.get("acp_waiting") else row.get("state", "unknown")
            lines.append(f"  {handle} - {state} (device {online_str})")

        pending = self._work_queue.get_pending() if self._work_queue else []
        if pending:
            lines.append(f"\nwork queue: {len(pending)} pending")
            for slot in pending[:5]:
                lines.append(f"  [{slot.id}] {slot.task[:60]}")

        lines.extend(self._supervisor_status_lines())
        lines.extend(self._dispatch_failure_lines())
        lines.extend(self._format_cockpit_lines())
        return "\n".join(lines)

    def _format_cockpit_lines(self) -> list[str]:
        lines: list[str] = ["", "cockpit:"]
        if self._task_ledger:
            pending_replies = self._task_ledger.pending_replies()
            lines.append(f"  pending replies: {len(pending_replies)}")
        else:
            lines.append("  pending replies: unavailable")
        try:
            trace_path = self._delivery_trace().path
            lines.append(f"  delivery trace: {trace_path.name} (hub directory)")
        except Exception:
            lines.append("  delivery trace: unavailable")
        # Offline inbox counts — coordinator awareness of pending messages
        try:
            inbox_counts = AgentMessenger.get_all_inbox_counts()
            if inbox_counts:
                parts = ", ".join(f"{k}({v})" for k, v in sorted(inbox_counts.items()))
                lines.append(f"  offline inboxes: {parts}")
        except Exception:
            pass
        return lines

    def _format_whoami(self) -> str:
        if not self._identity:
            return "hub: not connected"
        role = "coordinator" if self._identity.is_coordinator else "agent"
        return (
            f"identity: {self._identity.identity}\n"
            f"role: {role}\n"
            f"agent_id: {self._identity.agent_id}\n"
            f"pid: {self._identity.pid}\n"
            f"project: {self._identity.project}"
        )

    async def list_agent_targets(self) -> List[Dict[str, Any]]:
        """Return live Hub peers plus offline pool identities for the TUI."""
        live_agents: List[AgentRuntime] = []
        if self._presence:
            live_agents = await self._presence.discover_agents_async(include_self=True)

        live_by_identity = {
            agent.identity: agent for agent in live_agents if agent.identity
        }
        my_identity = self._identity.identity if self._identity else ""
        targets: List[Dict[str, Any]] = []

        # Static pool identities are the runnable offline targets. Live
        # presence overlays their current state and task.
        for pool in roster_personas():
            if pool.name == my_identity:
                continue
            runtime = live_by_identity.get(pool.name)
            targets.append(
                {
                    "identity": pool.name,
                    "status": "online" if runtime else "offline",
                    "state": runtime.state if runtime else "offline",
                    "current_task": runtime.current_task if runtime else "",
                    "description": (
                        runtime.description
                        if runtime and runtime.description
                        else pool.personality
                    ),
                    "agent_type": pool.agent,
                    "can_run": runtime is None,
                    "is_coordinator": bool(runtime and runtime.is_coordinator),
                }
            )

        # Keep custom or externally launched identities addressable too. They
        # are messageable while online but are not spawnable from the pool.
        known = {target["identity"] for target in targets}
        for runtime in live_agents:
            identity = runtime.identity
            if not identity or identity == my_identity or identity in known:
                continue
            targets.append(
                {
                    "identity": identity,
                    "status": "online",
                    "state": runtime.state,
                    "current_task": runtime.current_task,
                    "description": runtime.description,
                    "agent_type": runtime.name,
                    "can_run": False,
                    "is_coordinator": runtime.is_coordinator,
                }
            )

        # Agents on the other computers, addressed agent@device like /connect
        # status lists them (network_agent_rows: none while the relay is down).
        _device, remote_rows = await self.network_agent_rows()
        for row in remote_rows:
            handle = row.get("handle") or format_handle(
                str(row.get("name", "")), str(row.get("device", ""))
            )
            if not row.get("online") or not parse_handle(handle):
                continue
            targets.append(
                {
                    "identity": handle,
                    "status": "online",
                    "state": row.get("state") or "online",
                    "current_task": "",
                    "description": f"on {row.get('device', '')}",
                    "agent_type": "",
                    "can_run": False,
                    "is_coordinator": bool(row.get("is_coordinator")),
                    "kind": "remote",
                }
            )

        broadcasts = [
            {
                "identity": name,
                "status": "online",
                "state": "",
                "current_task": "",
                "description": description,
                "agent_type": "",
                "can_run": False,
                "is_coordinator": False,
                "kind": "broadcast",
            }
            for name, description in (
                ("broadcast", "every agent in this project"),
                ("local-broadcast", "every agent on this computer"),
                ("global-broadcast", "every agent on every computer in your network"),
            )
        ]
        return broadcasts + sorted(
            targets,
            key=lambda target: (
                target["status"] != "online",
                str(target["identity"]).lower(),
            ),
        )

    async def send_user_message(self, target: str, content: str) -> str:
        """Send a direct human message, waking or starting the target."""
        target = str(target or "").strip().lower()
        content = str(content or "").strip()
        if not target or not content:
            return "usage: @agent <message>"
        if target in BROADCAST_TARGETS:
            # The human speaking to everyone: wake each agent, like a direct
            # operator message does.
            return await self._handle_broadcast_command(
                content, force=True, scope=BROADCAST_TARGETS[target]
            )

        live_agents: List[AgentRuntime] = []
        if self._presence:
            live_agents = await self._presence.discover_agents_async()
        live_target = next(
            (agent for agent in live_agents if agent.identity == target), None
        )

        user_name = os.environ.get("USER", "user")
        if self.config:
            user_name = self.config.get("plugins.hub.user_name", user_name)
        source_agent = (
            self._identity.identity if self._identity else COORDINATOR_IDENTITY
        )

        # A remote agent@device is never in local presence; the network owns it.
        if live_target is not None or parse_handle(target) is not None:
            message = HubMessage(
                action="message",
                from_agent="human",
                from_identity=user_name,
                to=target,
                content=content,
                scope=MessageScope.DIRECT.value,
                # A direct operator message is an explicit wake request.
                force=True,
                metadata={
                    "source_agent": source_agent,
                    "source": "tui",
                    "operator_message": True,
                },
            )
            rejections = await self._route_message(message)
            if rejections:
                details = "; ".join(
                    f"{identity}: {reason}" for identity, reason in rejections
                )
                return f"rejected: {details}"
            return f"sent to {target} as {user_name} from {source_agent}"

        if target in roster_names():
            # An offline roster identity is started with the operator's message
            # as its first task; preserve provenance in the task text because
            # there is no pre-existing socket message to carry the metadata.
            task = f"[message from {user_name} via {source_agent}] {content}"
            result = await self._handle_spawn_command({"name": target, "task": task})
            if result.lower().startswith(("error", "usage", "failed")):
                return result
            return f"started {target} as {user_name} from {source_agent}\n{result}"

        return (
            f"error: agent '{target}' is not online and has no runnable pool identity"
        )

    async def _handle_msg_command(
        self, args: str, *, input_source: str | None = None
    ) -> str:
        parts = args.split(maxsplit=1)
        if len(parts) < 2:
            return "usage: /hub msg <agent> <message>"
        target, content = parts
        msg = HubMessage(
            action="message",
            from_agent=self._identity.agent_id if self._identity else "",
            from_identity=self._identity.identity if self._identity else "",
            to=target,
            content=content,
            scope=self._resolve_scope(target),
        )
        rejections = await self._route_message(msg, input_source=input_source)
        if rejections:
            parts = [f"{ident}: {reason}" for ident, reason in rejections]
            if parse_handle(target) is not None:
                # A remote reason is complete; force does not apply to it.
                return f"rejected: {'; '.join(parts)}"
            return (
                f"rejected: {'; '.join(parts)}. " f'use force="true" to break through.'
            )
        return f"sent to {target}"

    async def _handle_broadcast_command(
        self, content: str, force: bool = False, scope: str = ""
    ) -> str:
        if not content:
            return "usage: /hub broadcast <message>"
        msg = HubMessage(
            action="message",
            from_agent=self._identity.agent_id if self._identity else "",
            from_identity=self._identity.identity if self._identity else "",
            to="*",
            content=content,
            scope=MessageScope.BROADCAST.value,
            force=force,
        )
        rejections = await self._route_message(msg)
        if not self._presence:
            return "broadcast sent (hub not fully initialized)"
        agents = self._presence.get_cached_agents()
        base = f"broadcast to {len(agents)} agent(s)"
        # "machine" and "network" also reach this computer's other project
        # folders; each folder runs its own mesh.
        if scope in ("machine", "network"):
            base += f"; {await self._broadcast_other_folders(msg)} in other folders"

        # scope="network": under open trust, also reach every online remote
        # agent (docs/specs/agent-network-simple-flow.md section 7). Any
        # other trust level stays local-only -- messaging a stranger's
        # device needs an explicit allow, not a broadcast. Say which.
        # Every launch puts a device on a network of its own; "alone" means no
        # other computer has joined it yet.
        if scope == "network" and (
            getattr(self, "_relay_agent", None) is None or self._relay_alone()
        ):
            base += "; no other computers on your network yet (/connect adds one)"
        elif scope == "network" and self._relay_trust_level() != "open":
            base += (
                f"; other computers skipped: trust is {self._relay_trust_level()}"
                " (/connect trust open lets a broadcast reach them)"
            )
        elif scope == "network":
            relay = getattr(self, "_relay_agent", None)
            resolve = getattr(relay, "resolve_handle", None)
            send = getattr(relay, "send", None)
            is_stranger = getattr(relay, "is_stranger", None)
            reached = 0
            if callable(resolve) and callable(send):
                from .relay_state import RelayError

                for row in await self._refresh_remote_agent_rows():
                    if not row.get("online"):
                        continue
                    if callable(is_stranger) and is_stranger(row.get("address", "")):
                        continue  # an accepted stranger is not on this network
                    handle = row.get("handle") or format_handle(
                        row.get("name", "?"), row.get("device", "?")
                    )
                    try:
                        address = resolve(handle)
                        if inspect.isawaitable(address):
                            address = await address
                        receipt = await send(address, content, kind="message")
                        if not _receipt_refusal(receipt):
                            reached += 1
                    except RelayError:
                        continue
            base += f"; {reached} network agent(s)"

        if rejections:
            parts = [f"{ident}: {reason}" for ident, reason in rejections]
            base += f" (rejected: {'; '.join(parts)})"
        return base

    async def _broadcast_other_folders(self, msg: HubMessage) -> int:
        """Send ``msg`` to every live agent in this computer's other project
        folders, socket to socket; how many took it."""
        from .presence import get_hub_dir, live_agents_on_machine

        # ponytail: an agent whose folder also joined the network as its own
        # device hears a global broadcast twice (here and by relay); dedup by
        # device if one computer ever runs several networked folders.
        here = get_hub_dir().resolve()
        sends = [
            AgentMessenger.send_to_agent(record["socket_path"], msg)
            for hub_dir, record in live_agents_on_machine()
            if hub_dir.resolve() != here
        ]
        return sum(await asyncio.gather(*sends))

    def _format_work(self) -> str:
        return self._format_work_report()[0]

    def _format_work_report(self) -> Tuple[str, bool]:
        lines: List[str] = []
        slots = self._work_queue.get_all() if self._work_queue else []
        ledger_available = self._task_ledger is not None
        read_errors: List[str] = []

        if self._task_ledger is not None:
            try:
                open_cards = self._task_ledger.get_open(read_errors=read_errors)
                if read_errors:
                    ledger_available = False
            except Exception:
                logger.warning("TaskLedger read failed while formatting hub work")
                open_cards = None
                ledger_available = False
        else:
            open_cards = None

        if slots:
            queue_status = "work queue: {} slot(s)".format(len(slots))
            if not ledger_available:
                queue_status += " (partial; TaskLedger unavailable)"
            lines.append(queue_status)
            for s in slots:
                assigned = f" -> {s.assigned_to}" if s.assigned_to else ""
                lines.append(f"  [{s.id}] {s.status}{assigned}: {s.task[:60]}")
        elif not ledger_available:
            lines.append("in-memory queue: empty (partial; TaskLedger unavailable)")

        unreadable_count = len(set(read_errors))
        partial = unreadable_count > 0
        if open_cards:
            suffix = (
                f" (partial; {unreadable_count} unreadable "
                f"{'card' if unreadable_count == 1 else 'cards'})"
                if partial
                else ""
            )
            lines.append(f"open ledger cards: {len(open_cards)}{suffix}")
            for c in open_cards:
                lines.append(f"  [{c.id}] open (p{c.priority}): {c.directive[:60]}")

        if partial and not open_cards:
            lines.append(
                f"TaskLedger: partial ({unreadable_count} unreadable "
                f"{'card' if unreadable_count == 1 else 'cards'}; counts may be incomplete)"
            )

        if not ledger_available:
            reason = "read failed" if self._task_ledger is not None else "not configured"
            lines.append(
                f"TaskLedger: unavailable ({reason}; do not assume empty)"
            )
            return "\n".join(lines), False

        if not lines:
            return "work queue: empty", True
        return "\n".join(lines), not partial

    def _handle_queue_command(
        self, task: str, upstream_refs: Optional[List[str]] = None
    ) -> str:
        if not task:
            return "usage: /hub queue <task description>"
        if not self._work_queue:
            return "work queue: unavailable"
        slot = self._work_queue.add(
            task=task,
            project=self._identity.project if self._identity else "",
            queued_by=self._identity.identity if self._identity else "",
            upstream_refs=upstream_refs or [],
        )
        # Dual-write to the durable open ledger queue (issue #211): open
        # cards are what the idle supervisor watches and what survives
        # coordinator restarts. Persist both a human-readable checkpoint and
        # a durable WorkSlot -> TaskLedger card id for stale-sweep cleanup.
        card = None
        card_warning = None
        if self._task_ledger and self._identity:
            try:
                card = self._task_ledger.enqueue(
                    assigner=self._identity.identity,
                    directive=task,
                    report_to=self._identity.identity,
                    project=self._identity.project,
                )
            except Exception as e:
                logger.warning("Open-card enqueue failed for slot %s: %s", slot.id, e)
                card_warning = "TaskLedger card could not be created"

        if card:
            try:
                card.add_checkpoint(f"queued as slot [{slot.id}]")
                self._task_ledger._save(card)
            except Exception as e:
                logger.warning(
                    "Could not save slot checkpoint for task card %s: %s", card.id, e
                )
                card_warning = "TaskLedger checkpoint could not be saved"

            try:
                linked_slot = self._work_queue.link_task_card(slot.id, card.id)
            except Exception as e:
                linked_slot = None
                logger.warning(
                    "Could not link task card %s to work slot %s: %s",
                    card.id,
                    slot.id,
                    e,
                )
            if linked_slot is None:
                card_warning = "work-slot link failed; card cancellation attempted"
                try:
                    card = (
                        self._task_ledger.terminalize(
                            card.id,
                            status="cancelled",
                            reason=f"work queue slot [{slot.id}] could not be linked",
                            actor="work-queue-link",
                        )
                        or card
                    )
                except Exception as e:
                    card_warning = "work-slot link and card cancellation failed"
                    logger.error(
                        "Could not cancel unlinked task card %s for work slot %s: %s",
                        card.id,
                        slot.id,
                        e,
                    )
            elif linked_slot.status == "retired":
                card_warning = (
                    "slot retired before card link; card cancellation attempted"
                )
                try:
                    card = (
                        self._task_ledger.terminalize(
                            card.id,
                            status="cancelled",
                            reason=(
                                f"work queue slot [{slot.id}] was already retired: "
                                f"{linked_slot.retired_reason or 'stale'}"
                            ),
                            actor="work-queue-sweep",
                        )
                        or card
                    )
                except Exception as e:
                    card_warning = (
                        "slot retired before link and card cancellation failed"
                    )
                    logger.error(
                        "Could not cancel task card %s for already-retired slot %s: %s",
                        card.id,
                        slot.id,
                        e,
                    )

        suffix = f" + {card.status} card [{card.id}]" if card else ""
        if card_warning:
            suffix += f" (warning: {card_warning})"
        return f"queued: [{slot.id}] {task[:60]}{suffix}"

    def _sync_claimed_task_card_slot(self, card_id: str, identity: str) -> None:
        try:
            slot = self._work_queue.claim_task_card(card_id, identity)
        except Exception as e:
            logger.warning(
                "Could not synchronize work slot for claimed task card %s: %s",
                card_id,
                e,
            )
            return
        if slot and (slot.status != "assigned" or slot.assigned_to != identity):
            logger.warning(
                "Claimed task card %s has linked work slot %s in status %s "
                "assigned to %s",
                card_id,
                slot.id,
                slot.status,
                slot.assigned_to or "nobody",
            )

    async def _handle_claim_command(self, slot_id: str) -> str:
        if not self._work_queue or not self._identity:
            return "work queue: unavailable"
        rest = slot_id.strip()
        if rest:
            slot = self._work_queue.claim_by_id(
                rest,
                self._identity.identity,
            )
            if slot:
                return f"claimed: [{slot.id}] {slot.task[:60]}"
            # Fall back to the durable open ledger queue (issue #211):
            # open task cards are claimable by id like work slots.
            card = self._task_ledger.claim(
                rest, self._identity.identity, project=self._identity.project
            )
            if card:
                self._sync_claimed_task_card_slot(card.id, self._identity.identity)
                await self._supervisor_kick()
                return f"claimed: [{card.id}] {card.directive[:60]}"
            return f"slot '{rest}' not found or not pending"
        slot = self._work_queue.claim_next(
            self._identity.identity,
            self._identity.project,
        )
        if slot:
            return f"claimed: [{slot.id}] {slot.task[:60]}"
        card = self._task_ledger.claim_next_open(
            self._identity.identity, project=self._identity.project
        )
        if card:
            self._sync_claimed_task_card_slot(card.id, self._identity.identity)
            await self._supervisor_kick()
            return f"claimed: [{card.id}] {card.directive[:60]}"
        return "no available work to claim"

    def _format_vault(self, args: str = "") -> str:
        """Show vault info or crystal entry details.

        Subcommands:
            /hub vault [identity]     - Show vault summary
            /hub vault read <id>      - Full crystal entry body
            /hub vault list [identity] - List all crystal entries
            /hub vault search <query> - Search crystal entries
            /hub vault stats          - Crystal store statistics
        """
        args = args.strip()
        parts = args.split(maxsplit=1)
        subcmd = parts[0] if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""

        # Crystal subcommands
        if subcmd == "read":
            return self._vault_read_entry(rest)
        elif subcmd == "list":
            return self._vault_list_entries(rest)
        elif subcmd == "search":
            return self._vault_search_entries(rest)
        elif subcmd == "stats":
            return self._vault_stats()

        # Default: show vault summary for identity
        name = args or (self._identity.identity if self._identity else "")
        if not name:
            return (
                "usage: /hub vault [identity]\n"
                "       /hub vault read <id>\n"
                "       /hub vault list [identity]\n"
                "       /hub vault search <query>\n"
                "       /hub vault stats"
            )
        vault = AgentVault(name)
        if not vault.exists():
            return f"no vault for '{name}'"
        info = vault.get_summary()
        project_count = CrystalStore(vault._vault_dir).count()
        global_count = CrystalStore(vault.global_vault_dir).count()
        crystal_line = (
            f"\n  crystals: {project_count} project, {global_count} global"
            if (project_count or global_count)
            else ""
        )
        return (
            f"vault: {info['identity']}\n"
            f"  sessions: {info['session_count']}\n"
            f"  stream entries: {info['stream_entries']}\n"
            f"  last active: {info['last_active']}\n"
            f"  has working memory: {info['has_working_memory']}\n"
            f"  has crystallized: {info['has_crystallized']}"
            f"{crystal_line}"
        )

    def _vault_read_entry(self, entry_id: str) -> str:
        """Read full body of a crystal entry by ID.

        Searches project store first, falls back to global store.
        """
        if not entry_id:
            return "usage: /hub vault read <id> (e.g. crys-001)"
        identity = self._identity.identity if self._identity else "koordinator"
        vault = AgentVault(identity)
        # Search project store first, then global
        project_store = CrystalStore(vault._vault_dir)
        entry = project_store.get_by_id(entry_id)
        tier = "project"
        if not entry:
            global_store = CrystalStore(vault.global_vault_dir)
            entry = global_store.get_by_id(entry_id)
            tier = "global"
        if not entry:
            return f"no crystal entry '{entry_id}' (searched project + global)"
        return (
            f"[{entry.id}] {entry.summary}  [{tier}]\n"
            f"date: {entry.date}\n"
            f"keywords: {', '.join(entry.keywords[:15])}\n"
            f"---\n"
            f"{entry.body}"
        )

    def _vault_list_entries(self, identity: str = "") -> str:
        """List all crystal entries for an agent (both tiers, labeled)."""
        identity = identity.strip() or (
            self._identity.identity if self._identity else ""
        )
        if not identity:
            return "usage: /hub vault list [identity]"
        vault = AgentVault(identity)
        project_entries = CrystalStore(vault._vault_dir).load()
        global_entries = CrystalStore(vault.global_vault_dir).load()
        if not project_entries and not global_entries:
            return f"no crystal entries for '{identity}'"
        lines = [
            f"crystal entries for {identity} "
            f"({len(project_entries)} project, {len(global_entries)} global):"
        ]
        if project_entries:
            lines.append("  project:")
            for entry in project_entries:
                lines.append(f"    {entry.summary_line()}")
        if global_entries:
            lines.append("  global:")
            for entry in global_entries:
                lines.append(f"    {entry.summary_line()}")
        return "\n".join(lines)

    def _vault_search_entries(self, query: str) -> str:
        """Search crystal entries by keyword across both tiers."""
        if not query:
            return "usage: /hub vault search <query>"
        identity = self._identity.identity if self._identity else "koordinator"
        vault = AgentVault(identity)
        seen_ids: set = set()
        results = []
        for tier, store in (
            ("project", CrystalStore(vault._vault_dir)),
            ("global", CrystalStore(vault.global_vault_dir)),
        ):
            for entry in store.nudge(query, top_k=10):
                if entry.id not in seen_ids:
                    results.append((tier, entry))
                    seen_ids.add(entry.id)
        if not results:
            return f"no matches for '{query}'"
        lines = [f"search results for '{query}' ({len(results)} matches):"]
        for tier, entry in results:
            lines.append(f"  [{tier}] {entry.summary_line()}")
        return "\n".join(lines)

    def _vault_stats(self) -> str:
        """Show crystal store statistics for both tiers."""
        identity = self._identity.identity if self._identity else "koordinator"
        vault = AgentVault(identity)
        lines = [f"crystal store: {identity}"]
        for tier_label, store in (
            ("project", CrystalStore(vault._vault_dir)),
            ("global", CrystalStore(vault.global_vault_dir)),
        ):
            entries = store.load()
            if not entries:
                lines.append(f"  {tier_label}: 0 entries")
                continue
            total_keywords = sum(len(e.keywords) for e in entries)
            dates = sorted(set(e.date for e in entries))
            avg_kw = total_keywords / len(entries)
            lines.append(
                f"  {tier_label}: {len(entries)} entries, "
                f"avg {avg_kw:.1f} keywords, "
                f"{dates[0]} to {dates[-1]}"
            )
        return "\n".join(lines)

    def _format_all_vaults(self) -> str:
        """List all agent vaults."""
        from .vault import get_vault_summaries

        summaries = get_vault_summaries()
        if not summaries:
            return "no vaults yet"
        lines = [f"vaults: {len(summaries)} agent(s)"]
        for s in summaries:
            lines.append(
                f"  {s['identity']:12} sessions={s['session_count']} "
                f"entries={s['stream_entries']} last={s['last_active']}"
            )
        return "\n".join(lines)

    async def _handle_org_command(
        self, args: str, *, input_source: str | None = None
    ) -> str:
        """Open the roster picker and launch the selected effective team."""
        from .org_launcher import OrgLauncher, list_organizations, load_organization
        from .rosters import LibraryError, effective_team, team_launch_order

        parts = args.strip().split(maxsplit=1)
        requested_name = parts[0] if parts else ""
        mission = parts[1] if len(parts) > 1 else ""
        project = self._identity.project if self._identity else ""
        teams = list_organizations(project)
        if not teams:
            return "no teams found. try /hub orgs"

        selected_team = None
        if requested_name:
            selected_team = next(
                (team for team in teams if team.name == requested_name), None
            )
            if selected_team is None:
                return f"team '{requested_name}' not found. try /hub orgs"

        if not self.event_bus:
            return "team picker unavailable: hub event bus is not ready"

        try:
            from kollabor_tui.altview.stack_manager import AltViewUnavailable
            from plugins.altview.org_picker_altview import OrgPickerAltView

            stack_mgr = self._altview_stack()
            if stack_mgr is None:
                return "team picker unavailable: alternate-view manager is not ready"
            picker = OrgPickerAltView(teams, team=selected_team, mission=mission)
            pushed = await stack_mgr.push(picker, "hub-org-picker", reuse=False)
        except AltViewUnavailable:
            return self._surface_copy(
                "team picker requires an interactive terminal; use `kollab --hub org`",
                "The team picker is unavailable here. Open Team Launch in the "
                "sidebar to choose a team.",
                input_source=input_source,
            )
        except Exception as exc:
            logger.exception("Failed to open the team picker")
            return f"could not open team picker: {type(exc).__name__}: {exc}"

        if not pushed:
            return "team picker could not open because the alternate-view stack is full"
        selection = picker.result
        if selection is None:
            return "team launch cancelled"

        org_name = selection.team.name
        try:
            team = load_organization(org_name, project)
            if not team:
                return f"team '{org_name}' not found. try /hub orgs"
            effective, _ = effective_team(
                team, members=list(selection.members), lead=selection.lead
            )
            # Waiting for members is blocking; keep the event loop responsive.
            launch = await asyncio.to_thread(
                OrgLauncher(project).launch_org,
                org_name,
                selection.mission,
                members=list(selection.members),
                lead=selection.lead,
            )
        except LibraryError as exc:
            return f"invalid team selection: {exc}"
        except Exception as exc:
            logger.exception("Failed to launch team %s", org_name)
            return f"team launch failed: {type(exc).__name__}: {exc}"

        lines = [f"launched team '{org_name}': {len(launch.started)} agents"]
        reports: Dict[str, list] = {}
        for member in team_launch_order(effective):
            reports.setdefault(member.reports_to or "", []).append(member)

        def add_reports(boss: str, indent: int) -> None:
            for member in reports.get(boss, []):
                name = member.persona.name
                lines.append(f"{'  ' * indent}{name}: {member.role}")
                add_reports(name, indent + 1)

        add_reports("", 0)

        if selection.mission:
            lines.append(f"\nmission: {selection.mission}")

        notes = launch.notes(team, selection.mission)
        for index, note in enumerate(notes):
            if note.startswith("mission not sent,"):
                notes[index] = self._surface_copy(
                    note,
                    f"The mission was not sent because {team.lead} is already "
                    f"online. Open {team.lead}'s chat to send it.",
                    input_source=input_source,
                )
            elif "did not come online, so the launch stopped there" in note:
                failed = note.split(" did not come online", 1)[0]
                notes[index] = self._surface_copy(
                    note,
                    f"The team launch stopped because {failed} did not come online. "
                    "Agents that started remain active.",
                    input_source=input_source,
                )
        lines.extend(notes)
        return "\n".join(lines)

    def _format_orgs(self) -> str:
        """List teams with source, size, and reporting outline."""
        from .org_launcher import list_organizations
        from .rosters import team_launch_order

        teams = list_organizations(self._identity.project if self._identity else None)
        if not teams:
            return "no teams found"

        lines = [f"teams: {len(teams)} available"]
        for team in teams:
            lines.append(
                f"  {team.name} [{team.source}] — {len(team.members)} members: "
                f"{team.description}"
            )
            reports: Dict[str, list] = {}
            for member in team_launch_order(team):
                reports.setdefault(member.reports_to or "", []).append(member)

            def add_outline(parent: str, indent: int) -> None:
                for member in reports.get(parent, []):
                    lines.append(
                        f"    {'  ' * indent}{member.persona.name}: {member.role}"
                    )
                    add_outline(member.persona.name, indent + 1)

            add_outline("", 0)
        lines.append("\nusage: /hub org [team] [mission] (opens the roster picker)")
        lines.append("custom: add a JSON file to ~/.kollab/teams/ or .kollab/teams/")
        return "\n".join(lines)

    async def _handle_feed_command(self) -> str:
        """Open live hub feed dashboard via AltView stack."""
        if not self.event_bus:
            return "event bus not available"

        try:
            from plugins.altview.hub_feed_altview import HubFeedAltView

            # Get or create the altview stack manager
            stack_mgr = None
            try:
                stack_mgr = self.event_bus.get_service("altview_stack_manager")
            except Exception:
                pass

            if not stack_mgr:
                from kollabor_tui.altview.stack_manager import AltViewStackManager

                renderer = self.event_bus.get_service("renderer")
                stack_mgr = AltViewStackManager(self.event_bus, renderer)
                self.event_bus.register_service("altview_stack_manager", stack_mgr)

            altview = HubFeedAltView()
            await stack_mgr.push(altview, "hub-feed")

            return ""

        except Exception as e:
            return f"feed error: {e}"

    async def _handle_console_command(self) -> str:
        """Open hub console (sidebar + feed) via AltView stack."""
        if not self.event_bus:
            return "event bus not available"

        try:
            from plugins.altview.hub_console_altview import HubConsoleAltView

            stack_mgr = None
            try:
                stack_mgr = self.event_bus.get_service("altview_stack_manager")
            except Exception:
                pass

            if not stack_mgr:
                from kollabor_tui.altview.stack_manager import AltViewStackManager

                renderer = self.event_bus.get_service("renderer")
                stack_mgr = AltViewStackManager(self.event_bus, renderer)
                self.event_bus.register_service("altview_stack_manager", stack_mgr)

            altview = HubConsoleAltView()
            altview.set_event_bus(self.event_bus)
            await stack_mgr.push(altview, "hub-console")

            return ""

        except Exception as e:
            return f"console error: {e}"

    @property
    def _solo(self) -> bool:
        """Serving a host (the engine) only: never on the mesh or network."""
        return getattr(getattr(self, "_identity", None), "solo", False) is True

    # What _register_mesh_hooks adds; set_solo takes these off again.
    _MESH_HOOKS = (
        "hub_relay_human",
        "hub_relay_model",
        "hub_relay_tool",
        "hub_roster_inject",
        "hub_msg_parser",
        "hub_user_broadcast",
        "hub_crystal_nudge",
        "hub_connect_guide",
    )

    async def set_solo(self, solo: bool) -> None:
        """Take this agent off the mesh (solo) or back on, without a restart.

        Solo is how a bundle with ``"hub": false`` starts: the socket and
        presence stay so its host can attach, but peers stop seeing it, what
        they send is dropped, and it neither leads the mesh nor holds the
        network. The caller rebuilds the system prompt, whose hub sections
        render only on the mesh.
        """
        if self._identity is None or solo == self._solo:
            return
        self._identity.solo = solo
        if solo:
            for name in self._MESH_HOOKS:
                await self.event_bus.unregister_hook(self.name, name)
            if self._identity.is_coordinator and self._election is not None:
                self._election.release()
                self._identity.is_coordinator = False
            # As shutdown does: stop a relay start in flight, then the relay.
            starting, self._relay_startup_task = self._relay_startup_task, None
            if starting:
                starting.cancel()
                try:
                    await starting
                except asyncio.CancelledError:
                    pass
            relay, self._relay_agent = self._relay_agent, None
            if relay:
                await relay.close()
        else:
            await self._register_mesh_hooks()
            if self._election is not None:
                self._identity.is_coordinator = (
                    self._election.try_become_coordinator(self._identity)
                )
            self._relay_startup_task = asyncio.create_task(self._resume_relay())
        if self._presence is not None:
            # Peers read solo from presence; publish it now, not next beat.
            self._presence.heartbeat()
        logger.info(
            "hub: %s %s the mesh",
            self._identity.identity,
            "left" if solo else "rejoined",
        )

    def _is_enabled(self) -> bool:
        if hub_disabled_by_env():
            return False
        if self.config:
            return bool(self.config.get("plugins.hub.enabled", True))
        return True

    def get_vault(self):
        """Public accessor for vault (used by trender tags and compaction plugin)."""
        return self._vault

    def get_crystal_store(self):
        """Return project-scoped crystal store (default write target)."""
        return self._crystal_store

    def get_global_crystal_store(self):
        """Return global crystal store (cross-project personality/skills)."""
        return self._global_crystal_store

    def get_status_line(self) -> Optional[str]:
        """Status bar widget showing hub state."""
        if self._identity and self._started:
            peers = len(self._roster)
            role = "hub" if self._identity.is_coordinator else "mesh"
            return f"{role}:{self._identity.identity} +{peers}"

        # Attach mode fallback: show remote agent's hub info
        if self.event_bus:
            try:
                info = self.event_bus.get_service("attach_hub_info")
                if info:
                    role = "hub" if info.get("is_coordinator") else "mesh"
                    return f"{role}:{info.get('identity', '?')}"
            except Exception:
                pass

        return None

    def _get_output_lines(
        self,
        limit: int = 50,
        *,
        format: str = "terminal",
        max_chars: Any = None,
        cursor: Any = None,
    ) -> Any:
        """Return terminal lines by default, or opt-in normalized capture."""
        limit = _coerce_line_count(limit, 50)
        if format == "terminal" and not self._display_tap:
            return ["(no display tap)"]
        raw_events = self._display_tap.get_snapshot() if self._display_tap else []
        if format == "terminal":
            if not raw_events:
                return ["(no recent output)"]
            rendered_events = [e for e in raw_events if e.get("type") == "output"]
            if not rendered_events:
                return ["(no recent output)"]
            return [str(e.get("rendered", "")) for e in rendered_events[-limit:]]

        semantic = []
        for index, event in enumerate(raw_events):
            if not isinstance(event, dict) or event.get("type") == "output":
                continue
            if event.get("type") == "message" and index > 0:
                previous = raw_events[index - 1]
                if isinstance(previous, dict) and previous.get("type") == "hub_display":
                    hub_text = normalize_text(
                        str(previous.get("text") or previous.get("content") or "")
                    )
                    message_text = normalize_text(
                        str(event.get("text") or event.get("content") or "")
                    )
                    if hub_text == message_text:
                        continue
            semantic.append(event)
        records = normalize_records(semantic)
        if not records:
            rendered = [
                e
                for e in raw_events
                if isinstance(e, dict) and e.get("type") == "output"
            ]
            records = normalize_records(rendered)
        records = group_transcript_records(records)
        ring_truncated = False
        first_seq = 0
        latest_seq = 0
        if raw_events:
            try:
                first_seq = int(raw_events[0].get("seq", 0))
                ring_truncated = first_seq > 1
                latest_seq = max(int(event.get("seq", 0)) for event in raw_events)
            except (AttributeError, TypeError, ValueError):
                first_seq = 0
                ring_truncated = False
                latest_seq = 0
        cursor_reset = False
        if cursor is not None:
            try:
                cursor_seq = int(cursor)
            except (TypeError, ValueError):
                cursor = None
                cursor_reset = True
            else:
                if latest_seq and cursor_seq > latest_seq:
                    cursor = None
                    cursor_reset = True
                elif ring_truncated and cursor_seq < first_seq - 1:
                    # The requested sequence predates the in-memory ring.
                    # Restart at the oldest retained event and signal the gap.
                    cursor = first_seq - 1
                    cursor_reset = True
                elif not latest_seq:
                    cursor = None
                    cursor_reset = True
        page, truncated, next_cursor = paginate(
            records,
            cursor=cursor,
            max_chars=max_chars,
            limit=limit,
        )
        truncated = truncated or ring_truncated or cursor_reset
        if truncated and next_cursor is None and page:
            next_cursor = str(page[-1].get("seq", "")) or None
        if format == "plain":
            response = {
                "format": "plain",
                "order": "oldest-first",
                "text": plain_text(page),
                "truncated": truncated,
                "next_cursor": next_cursor,
            }
        else:
            response = {
                "format": "json",
                "order": "oldest-first",
                "lines": page,
                "truncated": truncated,
                "next_cursor": next_cursor,
            }
        if cursor_reset:
            response["cursor_reset"] = True
        return response

    async def _inject_attacher_input(
        self,
        text: Any,
        *,
        request_id: str | None = None,
        thread_id: str | None = None,
        sender: str | None = None,
        operator: bool = False,
    ) -> None:
        """Inject input from a remote attacher as if the user typed it.

        Routes through the canonical human-input entry point so all hooks
        (authorization, Hub broadcast, and working state) receive a typed
        authenticated-attachment source. Structured multimodal content is
        preserved across the attach boundary.
        """
        if not self.event_bus:
            return
        try:
            llm = self.event_bus.get_service("llm_service")
            submit = getattr(llm, "submit_human_input", None)
            if not callable(submit):
                logger.debug("Attached input rejected: LLM input pipeline unavailable")
                return
            is_authenticated_agent = bool(sender) and not operator
            submit_kwargs = {
                "source": "agent" if is_authenticated_agent else UserInputSource.HUB_ATTACHMENT,
            }
            thread_id = thread_id or getattr(self, "_active_thread_id", None) or None
            if request_id is not None:
                submit_kwargs["request_id"] = request_id
            if thread_id is not None:
                submit_kwargs["thread_id"] = thread_id
            submit_kwargs["origin_context"] = {
                "sender": sender,
                "operator": bool(operator),
                "authenticated": is_authenticated_agent,
            }
            result = await submit(text, **submit_kwargs)
            if isinstance(result, dict) and result.get("status") in {
                "cancelled",
                "rejected",
            }:
                logger.debug(
                    "Attached input rejected by the LLM input pipeline (%s)",
                    result["status"],
                )
        except Exception as e:
            logger.debug("Attacher input inject error (%s)", type(e).__name__)

    def rotate_acp_hub_binding(self) -> tuple[str, int]:
        """Rotate the child-binding credential for each ACP session owner."""
        runtime = getattr(self, "_acp_hub_tools", None)
        if runtime is not None:
            runtime.stop()
        self._acp_hub_generation += 1
        self._acp_hub_token = secrets.token_urlsafe(32)
        return self._acp_hub_token, self._acp_hub_generation

    async def _handle_acp_hub_status(self, *, token: str | None, generation: str | None) -> Dict[str, Any]:
        if token != self._acp_hub_token or str(generation) != str(self._acp_hub_generation):
            return {"error": "stale or invalid ACP hub binding"}
        roster = self._acp_roster()
        return {"generation": self._acp_hub_generation, "roster": roster}

    def _acp_roster(self) -> list[dict[str, Any]]:
        rows: dict[str, dict[str, Any]] = {}
        for summary in getattr(self, "_roster", []):
            if not isinstance(summary, dict):
                continue
            identity = str(summary.get("identity") or summary.get("agent_id") or "")
            if identity:
                rows[identity] = dict(summary)
        # Coordinator summaries come from an older cache and omit tags. The
        # current presence snapshot wins for state and the complete tag set,
        # including false/removed waiting flags after a turn or profile change.
        live = [agent.to_dict() for agent in self._presence.discover_agents()] if self._presence else []
        for row in sorted(live, key=lambda item: item.get("last_heartbeat") or 0):
            identity = str(row.get("identity") or row.get("agent_id") or "")
            if identity:
                rows[identity] = {**rows.get(identity, {}), **row}
        for remote in self._remote_agent_rows():
            handle = remote.get("handle") or format_handle(remote.get("name", "?"), remote.get("device", "?"))
            rows[handle] = {
                **rows.get(handle, {}),
                "identity": handle,
                "state": remote.get("state"),
                "device": remote.get("device"),
                "tags": {
                    "harness": remote.get("harness") or "",
                    "provider": "acp" if remote.get("harness") else "",
                    "acp_waiting": bool(remote.get("acp_waiting")),
                },
            }
        if self._identity:
            current = self._identity.to_dict()
            identity = str(current.get("identity") or current.get("agent_id") or "")
            rows[identity] = {**rows.get(identity, {}), **current}
        return list(rows.values())

    def _acp_tools(self):
        from .acp_tools import ACPHubTools
        if not hasattr(self, "_acp_hub_tools"):
            self._acp_hub_tools = ACPHubTools(self)
        return self._acp_hub_tools

    async def _handle_acp_hub_call(self, *, token, generation, name, arguments):
        if (
            not token
            or not secrets.compare_digest(str(token), self._acp_hub_token)
            or str(generation) != str(self._acp_hub_generation)
        ):
            return {"error": "stale or invalid ACP hub binding"}
        relay = getattr(self, "_relay_agent", None)
        acp = self.event_bus.get_service("acp_orchestrator") if self.event_bus else None
        active = getattr(getattr(acp, "runner", None), "_active_context", None)
        # ACP tool calls arrive over a separate socket without current_turn.
        if name == "room_reply":
            # Only the local authenticated harness adapter is shared with
            # Hub. Deliver to the session stream, never to the mesh.
            stream = self.event_bus.get_service("chat_stream") if self.event_bus else None
            if not stream or not isinstance(arguments, dict):
                return {"error": "No active room invitation."}
            return stream.post_to_room(
                str(getattr(active, "request_id", "")),
                arguments.get("invitation"), arguments.get("message"),
            )
        if ROOM_INPUT.fullmatch(str(getattr(active, "request_id", ""))):
            return {"error": _ROOM_DENIAL}
        if name == "speak":
            from kollabor.llm.voice_mode import SAID

            llm = self.event_bus.get_service("llm_service")
            said = arguments if isinstance(arguments, dict) else {}
            error = llm.voice_mode.say(said.get("text"), quiet=said.get("quiet"))
            return {"error": error} if error else {"result": SAID}
        origin = getattr(active, "origin", None) or {}
        relay_token = None
        if relay is not None and origin.get("relay_turn_id"):
            relay_token = relay._turn.set(origin["relay_turn_id"])
        try:
            if relay is not None and name in {"hub_msg", "hub_ask", "hub_spawn"}:
                if origin.get("correlated_relay_event"):
                    return {"error": "correlated relay events cannot authorize tools"}
                guarded = await relay.guard_tool({"type": name, "input": dict(arguments)})
                decision = guarded.get("permission_decision") or {}
                if decision.get("allowed") is False:
                    return {"error": decision.get("reason") or "network tool authority was refused"}
            result = await self._acp_tools().call(str(name), dict(arguments))
            return {"result": result}
        except Exception as exc:
            return {"error": str(exc)}
        finally:
            if relay_token is not None:
                relay._turn.reset(relay_token)

    def on_acp_waiting(self, request_id: str, waiting: bool, payload: dict[str, Any]) -> None:
        from kollabor_tui.display_tap import publish_semantic
        if self._identity:
            self._identity.tags["acp_waiting"] = waiting
            if self._presence:
                self._presence.publish()
        turn = getattr(self, "_acp_network_turns", {}).get(request_id)
        if waiting and turn is not None:
            title = payload.get("title") or "Tool permission"
            cli_line = (
                f"{self._identity.identity} is waiting for your OK: {title} · "
                f"open it: kollab --attach {self._identity.identity}"
            )
            line = self._surface_copy(
                cli_line,
                f"{self._identity.identity} is waiting for your approval: {title}. "
                "Review the pending request in this chat.",
                input_source=payload.get("_kollab_input_source"),
            )
            message = HubMessage(action="message", from_agent=self._identity.agent_id,
                from_identity=self._identity.identity, to=turn.handle, content=line,
                thread_id=turn.thread_id, reply_to=turn.message_id, metadata={"acp_waiting": True})
            asyncio.create_task(self._route_message(message))
        publish_semantic(self.event_bus, "acp_waiting", waiting=waiting,
                         identity=self._identity.identity if self._identity else "")

    def _enqueue_bound_ask(self, message: HubMessage, llm: Any) -> None:
        from collections import deque
        if not hasattr(self, "_bound_asks"):
            self._bound_asks = deque()
        relay = getattr(self, "_relay_agent", None)
        if relay is not None:
            message.metadata["_relay_turn_id"] = relay._turn.get()
        self._bound_asks.append(message)
        task = getattr(self, "_bound_ask_task", None)
        if task is None or task.done():
            self._bound_ask_task = asyncio.create_task(self._run_bound_asks(llm))

    async def _run_bound_asks(self, llm: Any) -> None:
        from kollabor_tui.turn_context import current_turn
        while self._bound_asks:
            while llm.is_processing or self.network_turn_open():
                await self.settle_network_turn(llm)
                await asyncio.sleep(0.05)
            message = self._bound_asks.popleft()
            self._open_network_turn(message, "wake")
            turn = self._net_turn
            turn.started = True
            turn.bound_ask = True
            relay = getattr(self, "_relay_agent", None)
            relay_token = (
                relay._turn.set(message.metadata["_relay_turn_id"])
                if relay is not None and message.metadata.get("_relay_turn_id")
                else None
            )
            token = current_turn.set({"request_id": message.id, "thread_id": message.thread_id,
                                      "input_source": "agent"})
            try:
                result = await llm.submit_human_input(
                    f"Message from {message.from_identity} [thread:{message.thread_id}]\n{message.content}",
                    source="agent", request_id=message.id, thread_id=message.thread_id,
                    origin_context={"sender": message.from_agent, "authenticated": True, "operator": False},
                )
                if result.get("status") in {"rejected", "cancelled"}:
                    await self._end_network_turn(turn, failed=True, acp=True, outcome="error")
                else:
                    deadline = time.monotonic() + 600
                    while self._net_turn is turn:
                        if time.monotonic() > deadline:
                            await self._end_network_turn(turn, failed=True, acp=True, outcome="timeout")
                            break
                        await self.settle_network_turn(llm)
                        await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                await self._end_network_turn(turn, failed=True, acp=True, outcome="cancelled")
                raise
            except Exception:
                await self._end_network_turn(turn, failed=True, acp=True, outcome="error")
            finally:
                current_turn.reset(token)
                if relay_token is not None:
                    relay._turn.reset(relay_token)

    async def _handle_health_status_request(self) -> Dict[str, Any]:
        """Answer the CLI's `health_status` socket request (issue #283).

        The supervisor and dispatch sections `/hub status` renders here,
        as line lists. Empty lists when this agent has nothing to show.
        """
        return {
            "supervisor": self._supervisor_status_lines(),
            "dispatch": self._dispatch_failure_lines(),
        }

    async def _handle_network_status_request(self) -> Dict[str, Any]:
        """Answer the CLI's `network_status` socket request.

        docs/specs/agent-network-simple-flow.md, CLI bullet: `kollab --hub
        status` asks one online local agent for the network section instead
        of reading relay state off disk itself. Never raises -- an
        unavailable relay is "not connected", not a CLI crash.
        """
        relay = getattr(self, "_relay_agent", None)
        if relay is None:
            try:
                await self._start_relay_agent()
            except Exception as e:
                logger.debug("network_status: relay agent unavailable: %s", e)
            relay = getattr(self, "_relay_agent", None)
        if relay is None:
            return {"network": "", "device": "", "trust": "", "agents": []}

        agents: List[dict] = []
        try:
            # Same rule as the web UI's rows (network_agent_rows).
            result = relay.remote_agents() if await self._relay_online(relay) else []
            if asyncio.iscoroutine(result):
                result = await result
            if isinstance(result, list):
                # Rows carry the relay: address; the CLI never gets it.
                agents = [
                    {k: v for k, v in row.items() if k not in ("address", "workspace_id")}
                    for row in result
                    if isinstance(row, dict)
                ]
        except Exception as e:
            logger.debug("network_status: remote_agents failed: %s", e)

        network, device, trust = "", "", ""
        try:
            from .relay_commands import network_label

            device = relay.device_name() or ""
            trust = relay.trust_level() or ""
            domain = self._relay_network_domain()
            if domain:
                network = network_label(self._relay_network_name(domain), domain)
        except Exception as e:
            logger.debug("network_status: device/trust unavailable: %s", e)

        answer = {"network": network, "device": device, "trust": trust, "agents": agents}
        knocks = await self._knock_summary()
        if knocks:
            answer["knocks"] = knocks
        return answer

    async def _knock_summary(self) -> Dict[str, Any]:
        """Who is knocking on this device, for the web UI's notice (#3037).

        Knock lines reach only the relay owner's terminal, so the engine reads
        this with the network status it asks for every few seconds. Empty when
        nothing waits or knocks are unavailable; it never holds up the status.
        """
        try:
            # Shielded: this call can be the one that makes this process the
            # relay owner, and a timeout must stop the wait, never that work.
            result = await asyncio.wait_for(
                asyncio.shield(self._knocks("summary", {})), KNOCK_SUMMARY_TIMEOUT
            )
        except Exception as e:
            logger.debug("network_status: knock summary unavailable: %s", e)
            return {}
        summary = result.get("summary") if isinstance(result, dict) else None
        if not isinstance(summary, dict) or not any(
            summary.get(name) for name in ("ringing", "missed", "notices", "waiting")
        ):
            return {}
        return summary

    async def _handle_network_attach_request(self, to: str, *, quiet: bool = False) -> dict:
        """Answer a local `network_attach`: a one-shot socket to agent@device.

        The web UI opens an agent on another computer through this
        (plugins/hub/network_attach.py). Raises with the reason it cannot.
        """
        handle = parse_handle(to)
        if handle is None:
            raise ValueError(f"not an agent@device handle: {to!r}")
        relay = getattr(self, "_relay_agent", None)
        if relay is None:
            await self._start_relay_agent()
            relay = getattr(self, "_relay_agent", None)
        if relay is None:
            raise ValueError("opening agents from the network is not available on this build")
        return await relay.attach_details(format_handle(*handle), quiet=quiet)

    async def _handle_network_send_request(
        self, to: str, content: str, wait_seconds: int
    ) -> AsyncIterator[Dict[str, Any]]:
        """Answer the CLI's `network_send` socket request, one frame at a time.

        docs/specs/agent-network-simple-flow.md, CLI bullet: deliver
        ``content`` to the ``agent@device`` handle ``to`` as an ordinary hub
        message (so it shows on this daemon's screen and the receiving
        agent runs it with its own tools), then stream every reply on that
        request's thread (`network_reply`, in order) until the far agent's
        turn ends (`network_done`, or `error` when that turn failed) or
        ``wait_seconds`` pass (`network_timeout`). ``wait_seconds <= 0``
        returns right after sending (``--no-wait``). Everything the far agent
        wrote, a failed turn's text included, goes out as its `network_reply`
        with control characters removed; the `error` line is only ours.
        """
        handle = parse_handle(to)
        if handle is None:
            yield {"type": "error", "msg": f"not an agent@device handle: {to!r}"}
            return
        handle_str = format_handle(*handle)

        relay = getattr(self, "_relay_agent", None)
        if relay is None:
            try:
                await self._start_relay_agent()
            except Exception:
                pass
            relay = getattr(self, "_relay_agent", None)
        resolve = getattr(relay, "resolve_handle", None)
        if relay is None or resolve is None:
            yield {
                "type": "error",
                "msg": "network messaging is not available on this build",
            }
            return

        from .relay_state import RelayError

        try:
            result = resolve(handle_str)
            if asyncio.iscoroutine(result):
                await result
        except RelayError as exc:
            yield {"type": "error", "msg": str(exc)}
            return

        msg = HubMessage(
            action="message",
            from_agent=(self._identity.agent_id if self._identity else ""),
            from_identity=(self._identity.identity if self._identity else ""),
            to=handle_str,
            content=content,
            scope=MessageScope.DIRECT.value,
        )
        events: asyncio.Queue = asyncio.Queue()
        self._cli_waiters[msg.thread_id] = events
        self._cli_waiter_request_ids[msg.thread_id] = msg.id
        self._cli_waiter_senders[msg.thread_id] = handle_str
        self._cli_waiter_acp_outcomes[msg.thread_id] = False
        try:
            rejections = await self._route_message(msg)
            self._display_outgoing_message(handle_str, content)
            if rejections:
                yield {"type": "error", "msg": rejections[0][1]}
                return
            if wait_seconds <= 0:
                yield {"type": "network_sent", "to": handle_str}
                return
            loop = asyncio.get_running_loop()
            deadline = loop.time() + wait_seconds
            replies = 0
            end = None  # (replies the far turn sent, failed, text)
            # Done only when the far turn has ended AND every reply it sent has
            # come: an end frame can overtake a reply that had to be retried.
            while end is None or replies < end[0]:
                event_reader = None
                try:
                    timeout = max(0.0, deadline - loop.time())
                    wait_for_return = getattr(relay, "wait_for_return", None)
                    request_id = (msg.metadata.get("network") or {}).get("request_id")
                    if request_id and callable(wait_for_return):
                        event_reader = asyncio.create_task(events.get())
                        event = await wait_for_return(event_reader, request_id, timeout=timeout)
                    else:
                        event = await asyncio.wait_for(events.get(), timeout=timeout)
                except RelayError as exc:
                    yield {"type": "error", "msg": str(exc)}
                    return
                except asyncio.TimeoutError:
                    yield {"type": "network_timeout", "replies": replies}
                    return
                finally:
                    if event_reader is not None and not event_reader.done():
                        event_reader.cancel()
                        await asyncio.gather(event_reader, return_exceptions=True)
                if event[0] == "reply":
                    replies += 1
                    yield {
                        "type": "network_reply",
                        "from": _network_display_text(event[1]),
                        "content": _network_display_text(event[2]),
                    }
                else:
                    end = event[1:]
            if end[1]:
                # Native failures carry useful detail in the terminal frame.
                # ACP frames already delivered their visible outcome reply;
                # redisplaying the hidden frame would duplicate cancellation
                # and error text in the CLI.
                said = _network_display_text(end[2]).strip()
                is_acp = bool(
                    getattr(self, "_cli_waiter_acp_outcomes", {}).get(
                        msg.thread_id, False
                    )
                )
                if not is_acp and said and said != _NET_TURN_FAILED:
                    yield {"type": "network_reply", "from": handle_str, "content": said}
                yield {"type": "error", "msg": f"{handle_str} reported that its turn failed"}
            else:
                yield {"type": "network_done", "replies": replies}
        finally:
            self._cli_waiters.pop(msg.thread_id, None)
            self._cli_waiter_request_ids.pop(msg.thread_id, None)
            self._cli_waiter_senders.pop(msg.thread_id, None)
            self._cli_waiter_acp_outcomes.pop(msg.thread_id, None)

    async def _on_remote_shutdown(self, reason: str = "") -> None:
        """Handle shutdown signal received via hub socket.

        Triggers the app's graceful shutdown so the terminal
        gets properly restored from raw mode.
        """
        logger.info(f"Remote shutdown received: {reason}")
        try:
            self._begin_hub_stop(
                timeout=REMOTE_SHUTDOWN_WATCHDOG_SECONDS,
                reason=f"remote stop: {reason}" if reason else "remote stop",
            )
        except Exception as e:
            logger.error(f"Failed to trigger shutdown: {e}")

    def _begin_hub_stop(self, *, timeout: float, reason: str) -> None:
        """Request application cleanup, with a bounded failed-stop fallback."""
        self._self_stop_requested = True
        identity = self._identity.identity if self._identity else "agent"
        self._schedule_stop_watchdog(timeout=timeout, identity=identity)

        app = self.event_bus.get_service("app") if self.event_bus else None
        if app is not None and hasattr(app, "running"):
            app.running = False
            current_task = asyncio.current_task()
            for task in list(getattr(app, "_background_tasks", ()) or ()):
                if task is not current_task and not task.done():
                    task.cancel()
            logger.info("Hub stop handed to application cleanup: %s", reason)
            return

        # A standalone HubPlugin still retries within the same watchdog
        # budget. A failed close leaves providers alive and the watchdog can
        # only report a forced, nonzero exit after that bounded interval.
        asyncio.ensure_future(self._retry_shutdown_until_deadline(timeout))

    def _schedule_stop_watchdog(self, *, timeout: float, identity: str) -> None:
        existing = getattr(self, "_stop_watchdog_task", None)
        if isinstance(existing, asyncio.Task) and not existing.done():
            return

        async def watchdog() -> None:
            try:
                await asyncio.sleep(timeout)
            except asyncio.CancelledError:
                return
            if getattr(self, "_shutdown_complete", False):
                return
            logger.error(
                "%s: Hub stop grace period expired before queue/provider cleanup "
                "was confirmed; forcing nonzero process exit",
                identity,
            )
            os._exit(1)

        self._stop_watchdog_task = asyncio.create_task(
            watchdog(), name="hub-stop-watchdog"
        )

    def _cancel_stop_watchdog(self) -> None:
        task = getattr(self, "_stop_watchdog_task", None)
        current_task = asyncio.current_task()
        if (
            isinstance(task, asyncio.Task)
            and task is not current_task
            and not task.done()
        ):
            task.cancel()

    async def _retry_shutdown_until_deadline(self, timeout: float) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while not getattr(self, "_shutdown_complete", False):
            try:
                if await self.shutdown():
                    return
            except Exception:
                logger.warning("Hub shutdown retry failed", exc_info=True)
            remaining = deadline - loop.time()
            if remaining <= 0:
                return
            await asyncio.sleep(min(0.1, remaining))

    async def shutdown(self, *, exit_process: bool = True) -> bool:
        """Run retryable Hub cleanup and report whether it completed."""
        if getattr(self, "_shutdown_complete", False):
            return True
        # Guard against re-entry (SIGINT can fire multiple times during shutdown).
        if getattr(self, "_shutdown_in_progress", False):
            return False
        self._shutdown_in_progress = True
        try:
            return await self._shutdown_impl(exit_process=exit_process)
        finally:
            self._shutdown_in_progress = False

    async def _shutdown_impl(self, *, exit_process: bool) -> bool:
        """Clean shutdown - save vault, remove presence, close socket, release lock."""
        await self.stop_message_intake()
        queue_runtime = getattr(self, "_web_message_queue_runtime", None)
        if queue_runtime is not None:
            try:
                closed = await queue_runtime.close()
            except Exception:
                logger.warning(
                    "WebUI queue worker shutdown failed; Hub teardown remains pending",
                    exc_info=True,
                )
                return False
            if closed is not True:
                logger.warning(
                    "WebUI queue worker did not confirm clean shutdown; "
                    "Hub providers remain open"
                )
                return False
        runtime = getattr(self, "_acp_hub_tools", None)
        if runtime is not None:
            runtime.stop()
        bound_task = getattr(self, "_bound_ask_task", None)
        if bound_task is not None and not bound_task.done():
            bound_task.cancel()
            await asyncio.gather(bound_task, return_exceptions=True)
        # A pending ACP arrival announce may still be waiting for its harness.
        arrival_task = getattr(self, "_arrival_announce_task", None)
        if arrival_task is not None and not arrival_task.done():
            arrival_task.cancel()
            await asyncio.gather(arrival_task, return_exceptions=True)

        # Parked busy messages (#483) must not vanish with the agent.  An
        # in-flight ACP RPC may already be on the wire, so shutdown signals its
        # deferred outcome instead of cancelling and pretending it rolled back.
        settle_task = getattr(self, "_acp_settle_recheck_task", None)
        if settle_task is not None and not settle_task.done():
            settle_task.cancel()
            await asyncio.gather(settle_task, return_exceptions=True)
        ttl_handle = getattr(self, "_parked_ttl_handle", None)
        if ttl_handle is not None:
            ttl_handle.cancel()
            self._parked_ttl_handle = None
        detail = (
            "the receiving agent shut down before the prompt queue freed a slot"
        )
        parked = list(getattr(self, "_acp_busy_parked", None) or [])
        self._acp_busy_parked = []
        immediate = self._defer_busy_sweep_for_entries(
            parked, outcome="busy", detail=detail
        )
        if immediate:
            await self._end_parked_busy_turns(immediate, detail=detail)
        current_task = asyncio.current_task()
        retry_task = getattr(self, "_busy_retry_task", None)
        wait_tasks: set[asyncio.Task] = set()
        if (
            isinstance(retry_task, asyncio.Task)
            and retry_task is not current_task
            and not retry_task.done()
        ):
            wait_tasks.add(retry_task)
        wait_tasks.update(
            task
            for task in (getattr(self, "_busy_detached_tasks", None) or ())
            if isinstance(task, asyncio.Task)
            and task is not current_task
            and not task.done()
        )
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _ACP_BUSY_SHUTDOWN_WAIT_SECONDS
        while wait_tasks:
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            done, pending = await asyncio.wait(wait_tasks, timeout=remaining)
            if done:
                await asyncio.gather(*done, return_exceptions=True)
            wait_tasks = {task for task in pending if not task.done()}
            retry_task = getattr(self, "_busy_retry_task", None)
            if (
                isinstance(retry_task, asyncio.Task)
                and retry_task is not current_task
                and not retry_task.done()
            ):
                wait_tasks.add(retry_task)
            wait_tasks.update(
                task
                for task in (getattr(self, "_busy_detached_tasks", None) or ())
                if isinstance(task, asyncio.Task)
                and task is not current_task
                and not task.done()
            )
        if wait_tasks:
            logger.warning(
                "timed out waiting for %d in-flight ACP busy admission task(s) "
                "during hub shutdown after %.1f seconds; leaving them running",
                len(wait_tasks),
                _ACP_BUSY_SHUTDOWN_WAIT_SECONDS,
            )

        relay_start = getattr(self, "_relay_startup_task", None)
        if relay_start:
            relay_start.cancel()
            try:
                await relay_start
            except asyncio.CancelledError:
                pass
        relay = getattr(self, "_relay_agent", None) or getattr(
            self, "_relay_commands", None
        )
        if relay:
            await relay.close()

        # Save working memory before dying
        if self._vault and self._identity:
            try:
                recent = self._vault.get_recent_stream(50)
                peer_identities = (
                    [a.identity for a in self._presence.get_cached_agents()]
                    if self._presence
                    else []
                )
                self._vault.update_working_memory(
                    recent, self._identity.current_task, peer_identities
                )
                self._vault.append_stream(
                    "session_end",
                    f"agent {self._identity.identity} shutting down",
                    from_agent=self._identity.identity,
                )
                self._vault.touch()
            except Exception as e:
                logger.error(f"Vault save on shutdown failed: {e}")

        # Save session state (serialize working context for next session)
        if self._vault and self._identity and self._session_state_mgr:
            try:
                # Populate investigation_notes from scratchpad content
                investigation_notes = ""
                if self._scratchpad:
                    investigation_notes = self._scratchpad.get()

                # Populate claimed_lanes from change_feed
                claimed_lanes: list[str] = []
                if self._change_feed:
                    try:
                        claims_result = self._change_feed.get_claims(
                            self._identity.identity
                        )
                        claimed_lanes = list(claims_result.get("claims", {}).keys())
                    except Exception:
                        pass

                # TODO: populate open_files from editor/file tracking
                #   (not yet tracked — agents currently have no file-open registry)

                state = SessionState(
                    identity=self._identity.identity,
                    open_files=[],
                    investigation_notes=investigation_notes,
                    claimed_lanes=claimed_lanes,
                    pending_promises=[],
                    last_command="",
                    focus_file=getattr(self._identity, "current_task", ""),
                )
                if not self._session_state_mgr.save_state(
                    self._vault._vault_dir, state
                ):
                    logger.error("Session state save on shutdown failed")
            except Exception as e:
                logger.error(f"Session state save on shutdown failed: {e}")

        # Release all lane claims
        if self._change_feed and self._identity:
            try:
                self._change_feed.release_all(self._identity.identity)
            except Exception as e:
                logger.debug(f"Lane release on shutdown failed: {e}")

        if self._startup_task:
            self._startup_task.cancel()
            try:
                await self._startup_task
            except asyncio.CancelledError:
                pass

        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            try:
                await self._heartbeat_task
            except asyncio.CancelledError:
                pass

        if self._mailbox_task:
            self._mailbox_task.cancel()
            try:
                await self._mailbox_task
            except asyncio.CancelledError:
                pass

        if self._dreaming_task:
            self._dreaming_task.cancel()
            try:
                await self._dreaming_task
            except asyncio.CancelledError:
                pass
        await self._settle_crystal_write()

        if self._notify_task:
            self._notify_task.cancel()
            try:
                await self._notify_task
            except asyncio.CancelledError:
                pass

        operator_notify_tasks = getattr(self, "_operator_notify_tasks", None)
        if operator_notify_tasks is None:
            operator_notify_tasks = self._operator_notify_tasks = set()
        pending_operator_notifications = tuple(operator_notify_tasks)
        for task in pending_operator_notifications:
            task.cancel()
        if pending_operator_notifications:
            await asyncio.gather(
                *pending_operator_notifications, return_exceptions=True
            )
        operator_notify_tasks.clear()

        if self._cron_task:
            self._cron_task.cancel()
            try:
                await self._cron_task
            except asyncio.CancelledError:
                pass

        # Skeleton plugins (tests) skip __init__, so read defensively.
        schedule_task = getattr(self, "_schedule_timer_task", None)
        if schedule_task:
            schedule_task.cancel()
            try:
                await schedule_task
            except asyncio.CancelledError:
                pass

        if self._autosave_task:
            self._autosave_task.cancel()
            try:
                await self._autosave_task
            except asyncio.CancelledError:
                pass

        if self._supervisor_task:
            self._supervisor_task.cancel()
            try:
                await self._supervisor_task
            except asyncio.CancelledError:
                pass

        if self._presence_sweep_task:
            self._presence_sweep_task.cancel()
            try:
                await self._presence_sweep_task
            except asyncio.CancelledError:
                pass

        for task in (self._bridge_task, self._email_task):
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        # Announce departure to peers before removing presence.
        # Each peer gets a unique HubMessage (unique id) so that
        # the dedup in _on_message_received can catch socket+file
        # double-delivery without id collisions across peers.
        # Only announce departure if the hub fully started (has identity + presence)
        if (
            self._started
            and self._presence
            and self._identity
            and self._identity.identity
        ):
            # Forward own departure to bridge
            await self._bridge_forward(
                f"[hub] {self._identity.identity} is going offline"
            )
            try:
                assert self._presence is not None
                live_peers = self._presence.get_cached_agents()
                # Deduplicate by identity (stale presence files can cause duplicates)
                # Skip self — no point sending departure to ourselves
                my_ident = self._identity.identity
                seen_identities = set()
                for peer in live_peers:
                    ident = peer.identity
                    if ident in seen_identities or ident == my_ident:
                        continue
                    seen_identities.add(ident)
                    try:
                        departure = HubMessage(
                            action="message",
                            from_agent=self._identity.agent_id,
                            from_identity=self._identity.identity,
                            to=ident,
                            content=f"agent '{self._identity.identity}' is going offline.",
                            scope=MessageScope.DIRECT.value,
                            metadata={"lifecycle_event": "departure"},
                        )
                        await self._deliver_to_agent(peer, departure)
                    except Exception as e:
                        logger.debug(f"departure delivery to {peer.identity}: {e}")
            except Exception as e:
                logger.debug(f"departure broadcast failed: {e}")

        # Stop socket server FIRST so peers can't reach us after
        # presence is gone (avoids confusion window).
        if self._socket_server:
            await self._socket_server.stop()

        if self._presence:
            from kollabor_agent.shell_executor import TOOL_SHELL_LISTENERS

            TOOL_SHELL_LISTENERS[:] = []  # a late tool shell must not write the removed presence back
            self._presence.remove()

        if self._election:
            self._election.release()

        # Clean up message directory
        if self._identity:
            msg_dir = get_messages_dir() / self._identity.agent_id
            if msg_dir.exists():
                try:
                    for f in msg_dir.glob("*"):
                        f.unlink()
                    msg_dir.rmdir()
                except Exception:
                    pass

        logger.info("Hub plugin shut down")
        self._shutdown_complete = True
        self._cancel_stop_watchdog()

        # If this was a self-stop request, exit the process after clean teardown
        if getattr(self, "_self_stop_requested", False) and exit_process:
            logger.info(
                f"{self._identity.identity}: self-stop complete, exiting process"
            )
            os._exit(0)
        return True
