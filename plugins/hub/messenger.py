"""Socket-based messaging between agents."""

import asyncio
import contextlib
import inspect
import json
import logging
import math
import os
import re
import secrets
import socket
import stat
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .file_lock import locked_file
from .models import HubMessage
from .presence import _atomic_write, get_messages_dir, get_socket_dir
from .relay_state import failure_text

# --- Durable inbox bounds ---
# Max ordinary messages kept on disk per inbox. Durable task controls are
# preserved until normal receive can classify them; oldest ordinary entries
# are evicted first at write time.
INBOX_MAX_SIZE: int = 50
# Hard cap on durable controls per inbox. Controls bypass ordinary replay
# limits but must not grow without bound. Admission rejects at capacity; it
# never evicts an accepted control before normal receive classification.
INBOX_MAX_CONTROLS: int = 200
# Messages older than this (seconds) are silently discarded on read.
INBOX_TTL_SECS: int = 7 * 86400  # 7 days
# The timestamp field is an epoch-seconds float. Keep arithmetic bounded to
# timestamps representable by datetime, even when the stored JSON is finite.
INBOX_MAX_TIMESTAMP: float = 253402300799.0
# Max ordinary messages replayed to a reconnecting agent per mailbox poll.
# Durable task controls bypass this cap and retain normal receive semantics.
INBOX_MAX_REPLAY: int = 20

# --- Restart boundary (issue #639) ---
# Boot time of this process (module import). Inbox messages written by a
# previous process instance carry timestamps below this boundary: they are
# pre-reboot and must never be replayed as current instructions. Ordinary
# pre-boundary messages are dropped with a log line (and reported in the
# inbox summary when anything survives to deliver); durable task controls
# are preserved so the normal receive path can classify them against the
# TaskLedger (stale cron ACK, assignment classification).
MESSENGER_BOOT_TS: float = time.time()
# Grace window (seconds) around the restart boundary. Traffic written within
# this window before boot is treated as current: brief offline windows
# (agent crash/relaunch churn) produce legitimate offline messages that must
# still be delivered (bounded + summarized). Stale pre-reboot backlogs
# accumulate over hours or days — well beyond this window — and are
# reconciled away. Also absorbs clock adjustments at boot.
INBOX_RESTART_GRACE_SECS: float = 900.0


def set_restart_boundary(ts: float) -> float:
    """Set the restart boundary used to classify pre-reboot inbox messages.

    The module records its own process start at import; an external boot
    mark may override it. Returns the boundary in effect after the call.
    """
    global MESSENGER_BOOT_TS
    MESSENGER_BOOT_TS = float(ts)
    return MESSENGER_BOOT_TS


def get_restart_boundary() -> float:
    """Return the current restart boundary (process boot by default)."""
    return MESSENGER_BOOT_TS


def _validated_mailbox_timestamp(data: Dict[str, Any]) -> Optional[float]:
    """Return a finite, supported epoch timestamp or ``None`` for corruption."""
    value = data.get("timestamp")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        timestamp = float(value)
    except (OverflowError, ValueError):
        return None
    if (
        not math.isfinite(timestamp)
        or timestamp < 0
        or timestamp > INBOX_MAX_TIMESTAMP
    ):
        return None
    return timestamp


def _is_acknowledged_mailbox_record(data: Any) -> bool:
    return isinstance(data, dict) and data.get("_mailbox_acknowledged") is True


def _is_acknowledged_mailbox_path(path: Path) -> bool:
    try:
        with open(path) as fh:
            return _is_acknowledged_mailbox_record(json.load(fh))
    except (OSError, ValueError, TypeError):
        return False


# Idle timeout (seconds) for the off-box read loop. An authenticated remote
# peer that handshakes then sends nothing (or stops between actions) is dropped
# after this long. Combined with REMOTE_MAX_CONNECTIONS this bounds remote
# connection state. Local unix connections are unaffected. Does NOT affect
# the `attach` live-stream path, which exits the read loop before streaming.
REMOTE_IDLE_TIMEOUT: float = 30.0
# Hard limit on concurrently accepted off-box connections per agent. Excess
# connections are closed before a handler task or handshake state is created.
REMOTE_MAX_CONNECTIONS: int = 64
# Read limit for one NDJSON line on the local unix socket. Attached clients
# send pasted images inline as base64: the paste caps allow 20 MB of raw image
# bytes per message, ~27 MB on the wire. asyncio's 64 KB default dropped the
# attach connection on the first pasted image. The TCP endpoint keeps the
# default; off-box peers have their own frame caps.
LOCAL_MAX_LINE_BYTES = 32 * 1024 * 1024
REMOTE_AUTH_VERSION = 2
REMOTE_HANDSHAKE_MAX_LINE_BYTES = 8192
REMOTE_PEER_FORWARD_MAX_FRAME_BYTES = 64 * 1024
REMOTE_PEER_FORWARD_MAX_CONCURRENCY = 8
REMOTE_PEER_FORWARD_MAX_PER_KEY_PER_MINUTE = 120
REMOTE_PEER_FORWARD_TIMEOUT = 4.0
REMOTE_AUTH_DOMAIN = b"kollab.hub.remote-auth.v2\x00"
REMOTE_AUTH_NONCE_RE = re.compile(r"[0-9a-f]{64}\Z")
REMOTE_AUTH_SIGNATURE_RE = re.compile(r"[0-9a-f]{128}\Z")
REMOTE_MESSAGE_AUTH_KEY = "direct_authorization"
REMOTE_MESSAGE_AUTH_FIELDS = frozenset(
    {
        "credential_jws",
        "grant_jws",
        "proof_jws",
        "workspace_id",
        "purpose",
        "conversation_id",
    }
)

# An attach connection may have independent RPCs in flight together. Keep a
# separate, smaller lane for operations that mutate or cancel the active turn;
# one extra slot is reserved so a cancellation is still read at turn capacity.
MAX_ATTACHED_RPC_TASKS = 32
MAX_ATTACHED_TURN_TASKS = 8
MAX_ATTACHED_CANCEL_RESERVE = 1
MAX_ATTACHED_DISPLAY_QUEUE = 500  # as many as the display tap keeps per client
MAX_ATTACHED_OVERLOAD_REPLIES = 64
ORDERED_ATTACHED_RPC_METHODS = frozenset(
    {
        "state.send_message",
        "state.send_message_batch",
        "state.cancel_current_request",
        "state.voice_interrupted_reply",
        # ACP client turns use a separate broker but still require submit/cancel
        # ordering on this connection.
        "state.acp_submit",
        "state.acp_cancel",
    }
)
REMOTE_MESSAGE_ALLOWED_METADATA_FIELDS = frozenset({REMOTE_MESSAGE_AUTH_KEY})
REMOTE_MESSAGE_METHOD = "POST"
REMOTE_MESSAGE_PATH = "/hub/direct/message"
REMOTE_MESSAGE_PURPOSE = "conversation"
REMOTE_MESSAGE_MAX_TOKEN_BYTES = 16_384


def _coerce_line_count(value: Any, default: int) -> int:
    """Normalize optional line counts received from native tools or sockets."""
    try:
        count = int(value)
    except (TypeError, ValueError, OverflowError):
        count = default
    return max(1, count)


def _coerce_wait_seconds(value: Any, default: int) -> int:
    """Normalize an optional wait duration; 0 is valid (``--no-wait``)."""
    try:
        count = int(value)
    except (TypeError, ValueError, OverflowError):
        count = default
    return max(0, count)


def _remote_auth_bytes(kind: str, *values: str) -> bytes:
    """Return canonical, domain-separated bytes for remote endpoint auth."""
    payload = json.dumps(
        [REMOTE_AUTH_VERSION, kind, *values],
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode("ascii")
    return REMOTE_AUTH_DOMAIN + payload


def _valid_remote_designation(value: Any) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value.encode("utf-8")) <= 256
        and not any(ord(char) < 33 or ord(char) == 127 for char in value)
    )


def _valid_ed25519_key_hex(value: Any) -> bool:
    if not isinstance(value, str) or len(value) != 64:
        return False
    try:
        return len(bytes.fromhex(value)) == 32
    except ValueError:
        return False


def _remote_message_authorization(message: HubMessage) -> Optional[Dict[str, str]]:
    """Return a bounded exact-shape owner-grant envelope, or None."""
    metadata = getattr(message, "metadata", None)
    if (
        not isinstance(metadata, dict)
        or set(metadata) != REMOTE_MESSAGE_ALLOWED_METADATA_FIELDS
    ):
        return None
    value = metadata.get(REMOTE_MESSAGE_AUTH_KEY)
    if not isinstance(value, dict) or set(value) != REMOTE_MESSAGE_AUTH_FIELDS:
        return None
    result: Dict[str, str] = {}
    limits = {
        "credential_jws": REMOTE_MESSAGE_MAX_TOKEN_BYTES,
        "grant_jws": REMOTE_MESSAGE_MAX_TOKEN_BYTES,
        "proof_jws": REMOTE_MESSAGE_MAX_TOKEN_BYTES,
        "workspace_id": 256,
        "purpose": 64,
        "conversation_id": 256,
    }
    for name, limit in limits.items():
        field_value = value.get(name)
        if (
            not isinstance(field_value, str)
            or not field_value
            or len(field_value.encode("utf-8")) > limit
            or any(ord(char) < 32 or ord(char) == 127 for char in field_value)
        ):
            return None
        result[name] = field_value
    if result["purpose"] != REMOTE_MESSAGE_PURPOSE:
        return None
    if result["conversation_id"] != getattr(message, "thread_id", ""):
        return None
    return result


def remote_message_proof_body(message: HubMessage) -> bytes:
    """Canonical JSON body signed by the PrivateDirectory request proof.

    The proof envelope itself is omitted to avoid a circular signature. Every
    other HubMessage field, including exact message content and thread binding,
    remains covered by the proof.
    """
    payload = message.to_dict()
    metadata = payload.get("metadata")
    if not isinstance(metadata, dict):
        raise ValueError("remote message metadata must be an object")
    metadata = dict(metadata)
    metadata.pop(REMOTE_MESSAGE_AUTH_KEY, None)
    payload["metadata"] = metadata
    return json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


class PrivateDirectoryRemoteMessageAuthorizer:
    """Adapt the existing recipient-owned PrivateDirectory grant to Hub frames.

    The caller must construct this only from its local private directory and
    exact externally configured HTTPS target URI. It never trusts a target URI
    supplied by the peer. The authenticated Hub designation key must also be
    the enrolled device key in the credential.
    """

    def __init__(self, directory: Any, target_uri: str):
        self._directory = directory
        self._target_uri = target_uri

    async def __call__(
        self, peer_designation: str, peer_public_key: str, message: HubMessage
    ) -> bool:
        authorization = _remote_message_authorization(message)
        if authorization is None:
            return False
        try:
            body = remote_message_proof_body(message)
            principal = await self._directory.authorize_request_async(
                authorization["credential_jws"],
                authorization["grant_jws"],
                authorization["proof_jws"],
                body=body,
                method=REMOTE_MESSAGE_METHOD,
                path=REMOTE_MESSAGE_PATH,
                target_uri=self._target_uri,
                recipient_workspace_id=authorization["workspace_id"],
                purpose=authorization["purpose"],
                conversation_id=authorization["conversation_id"],
                message_id=message.id,
            )
        except (TypeError, ValueError):
            return False
        return principal.public_key.hex() == peer_public_key.lower()


logger = logging.getLogger(__name__)


def _is_durable_control(data: Any) -> bool:
    """Return whether a mailbox payload must bypass ordinary replay limits.

    Task assignments require normal receive classification, and task-cron
    reminders require an explicit stale/active decision plus correlated ACK.
    They therefore have priority over ordinary chatter at every inbox bound.
    Valid JSON scalars and arrays are malformed mailbox records, not controls.
    """
    if not isinstance(data, dict):
        return False
    metadata = data.get("metadata")
    if not isinstance(metadata, dict):
        metadata = {}
    return bool(
        metadata.get("task_cron")
        or metadata.get("task_assignment")
        or data.get("from_identity") == "task-cron"
    )


def _same_durable_payload(existing: Any, payload: dict[str, Any]) -> bool:
    """Compare message content while ignoring mutable delivery evidence."""
    if not isinstance(existing, dict):
        return False

    def without_delivery_metadata(data: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(data)
        normalized.pop("_mailbox_delivery_uncertain", None)
        metadata = normalized.get("metadata")
        if isinstance(metadata, dict):
            metadata = dict(metadata)
            for key in (
                "_queued_for", "_acked_by", "_socket_failed",
                "_mailbox_delivery_uncertain",
            ):
                metadata.pop(key, None)
            normalized["metadata"] = metadata
        return normalized

    return without_delivery_metadata(existing) == without_delivery_metadata(payload)


def _read_mailbox_record(path: Path) -> Optional[Dict[str, Any]]:
    """Read a classifiable record; unknown records confer no deletion authority.

    Admission, pruning and replay use this same boundary. Invalid records remain
    on disk and occupy retained capacity until repaired or explicitly resolved.
    Never cache classification: a failed or changed read must not reuse an old
    ordinary verdict to authorize deletion.
    """
    try:
        with open(path) as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            logger.warning("Preserving mailbox record %s: expected JSON object", path.name)
            return None
        if _is_acknowledged_mailbox_record(data):
            return data
        if _validated_mailbox_timestamp(data) is None:
            logger.warning("Preserving mailbox record %s: invalid timestamp", path.name)
            return None
        if (
            not isinstance(data.get("id"), str)
            or not data["id"]
            or not isinstance(data.get("metadata"), dict)
        ):
            logger.warning("Preserving mailbox record %s: invalid message fields", path.name)
            return None
        HubMessage.from_dict(data)
        return data
    except OSError as exc:
        logger.warning(
            "Could not read mailbox record %s; preserving it (%s)",
            path.name,
            type(exc).__name__,
        )
    except Exception as exc:
        logger.warning(
            "Could not classify mailbox record %s; preserving it (%s)",
            path.name,
            type(exc).__name__,
        )
    return None


class InboxCapacityError(RuntimeError):
    """Raised when a durable control cannot be admitted to a full mailbox."""


class InboxMessageIdConflictError(RuntimeError):
    """Raised when a retry reuses a durable message ID for different content."""


def _prune_inbox(msg_dir: Path, max_size: int = INBOX_MAX_SIZE) -> None:
    """Evict oldest ordinary messages while preserving durable controls.

    ``max_size`` bounds ordinary chatter, not task controls that still require
    normal receive classification or an explicit stale ACK. Unreadable or
    undecodable files are treated as controls until they can be classified.

    Durable controls are admitted separately by ``send_to_file``. This helper
    never evicts them; capacity exhaustion rejects the new control instead.

    Only successfully read, validated ordinary records authorize eviction.
    """
    try:
        files = sorted(msg_dir.glob("*.json"))
        ordinary_files: List[Path] = []
        control_files: List[Path] = []
        for path in files:
            data = _read_mailbox_record(path)
            if (
                data is None
                or _is_durable_control(data)
                or data.get("_mailbox_delivery_uncertain") is True
            ):
                control_files.append(path)
            else:
                ordinary_files.append(path)

        # Evict oldest ordinary messages first
        excess_ordinary = len(ordinary_files) - max_size
        if excess_ordinary > 0:
            for path in ordinary_files[:excess_ordinary]:
                try:
                    path.unlink(missing_ok=True)
                except Exception:
                    pass
            logger.info(
                "Inbox prune: evicted %d oldest ordinary message(s) from %r "
                "(ordinary_limit=%d, controls_preserved=%d)",
                excess_ordinary,
                msg_dir.name,
                max_size,
                len(control_files),
            )

    except Exception as e:
        logger.debug(f"Inbox prune failed for {msg_dir}: {e}")


def require_own_socket(path: str) -> None:
    """Refuse a unix hub socket another local user planted or took over.

    Hub sockets live in shared /tmp path space; a swapped socket file would
    receive everything we send. A missing path falls through so the connect
    attempt raises the real error.
    """
    if os.name == "nt":
        # An endpoint file, not a socket: local_ipc checks its owner and the
        # key handshake (#268).
        return
    try:
        info = os.lstat(path)
    except OSError:
        return
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
        raise ConnectionError(
            f"refusing hub socket {path}: not a socket owned by this user"
            f" (uid {info.st_uid})"
        )


class AgentSocketServer:
    """Per-agent unix domain socket server for receiving messages.

    Each agent runs one of these. Other agents connect to deliver
    messages directly (peer-to-peer, no hub in the middle).
    """

    def __init__(
        self,
        agent_id: str,
        on_message: Callable,
        on_get_output: Optional[Callable] = None,
        on_shutdown: Optional[Callable] = None,
        on_input_inject: Optional[Callable] = None,
        on_network_status: Optional[Callable] = None,
        on_health_status: Optional[Callable] = None,
        on_network_send: Optional[Callable] = None,
        on_network_attach: Optional[Callable] = None,
        on_connect_proxy: Optional[Callable] = None,
        on_acp_hub_status: Optional[Callable] = None,
        on_acp_hub_call: Optional[Callable] = None,
        on_cron_jobs: Optional[Callable] = None,
        on_schedules_save: Optional[Callable] = None,
        socket_name: Optional[str] = None,
    ):
        self.agent_id = agent_id
        # Use identity-based name when provided, fall back to agent_id
        self.socket_path = get_socket_dir() / f"{socket_name or agent_id}.sock"
        self._server: Optional[asyncio.AbstractServer] = None
        self._socket_identity: tuple[int, int] | None = None
        self._endpoint: Any = None  # Windows: the local_ipc endpoint behind _server
        self._on_message = on_message
        self._on_get_output = on_get_output
        self._on_shutdown = on_shutdown
        self._on_input_inject = on_input_inject
        # Agent network CLI (docs/specs/agent-network-simple-flow.md): local
        # operator only, same gate as get_output/get_status below.
        self._on_network_status = on_network_status
        self._on_health_status = on_health_status
        self._on_network_send = on_network_send
        self._on_network_attach = on_network_attach
        # /connect from a window that does not own the relay: the owner runs it.
        self._on_connect_proxy = on_connect_proxy
        self._on_acp_hub_status = on_acp_hub_status
        self._on_acp_hub_call = on_acp_hub_call
        # Read-only view of this agent's scheduled hub cron jobs (#612):
        # the local operator (and the engine on its behalf) may list them,
        # nobody may create or delete them through this action.
        self._on_cron_jobs = on_cron_jobs
        self._on_schedules_save = on_schedules_save
        self._identity: Optional[Dict] = None
        self._started_at: float = time.time()
        self._shutdown_requested = False
        self._display_tap = None  # Set by hub plugin for live attach
        self._identity_info = None  # Set by hub plugin (AgentRuntime)
        self._rpc_server = None  # Set by hub plugin; kollabor_rpc.RpcServer instance

        # Ed25519 challenge-response authentication
        self._auth_enabled: bool = False  # OFF until set_dns_auth() enables it
        self._dns_registry: Optional[Any] = None  # AgentRegistry for pubkey lookup
        self._dns_identity: Optional[Any] = None  # IdentityManager for verify
        self._local_designation: str = ""
        # Remote Hub messages need a recipient-owned scoped-grant validator.
        # No callback is installed by the historical endpoint wiring, so the
        # safe default is to reject remote conversation messages.
        self._remote_message_authorizer: Optional[Callable[..., Any]] = None
        # The only remote operator-like action admitted by the off-box server
        # is an opaque, authenticated peer carrier frame. No Hub message or
        # model hook is involved in this callback.
        self._peer_forward_handler: Optional[Callable[..., Any]] = None
        self._peer_secure_handler: Optional[Callable[..., Any]] = None
        # Resolves a designation to the endpoint key an approved device signed
        # into its locator. It admits a peer to the carrier actions only.
        self._peer_identity_resolver: Optional[Callable[[str], str]] = None
        self._peer_forward_semaphore = asyncio.Semaphore(
            REMOTE_PEER_FORWARD_MAX_CONCURRENCY
        )
        self._peer_forward_rate_minute: int | None = None
        self._peer_forward_rate_counts: dict[str, int] = {}

        # Off-box TCP/TLS endpoint (None until enable_endpoint() is called).
        # Remote connections share _handle_connection but ALWAYS require the
        # Ed25519 handshake regardless of the local-socket auth setting.
        self._tcp_server: Optional[asyncio.AbstractServer] = None
        self._tcp_host: Optional[str] = None
        self._tcp_port: Optional[int] = None
        self._tcp_ssl: Optional[Any] = None
        # Last bind error (or "") so `/hub dns endpoint` can explain *why*
        # the off-box listener isn't up. Cleared on a successful bind.
        self._endpoint_bind_error: str = ""
        # Idle read timeout for off-box connections (overridable for tests).
        self._remote_idle_timeout: float = REMOTE_IDLE_TIMEOUT
        self._remote_connection_limit: int = REMOTE_MAX_CONNECTIONS
        self._remote_connection_count: int = 0
        self._remote_connections_rejected: int = 0

        # Listening-server shutdown does not close already accepted streams.
        # Own both sides explicitly so stop() can drain connection handlers
        # before their event loop is torn down.
        self._connection_tasks: set[asyncio.Task[None]] = set()
        self._connection_writers: set[asyncio.StreamWriter] = set()

    async def start(self) -> str:
        """Start the socket server. Returns the socket path."""
        if not self.socket_path.parent.exists():
            # A /tmp cleanup deleted the socket directory under this running
            # agent: make it again (ours, 0700), or every re-bind fails with
            # "No such file or directory" until another agent starts (#542).
            get_socket_dir()
        # A path may survive its listener, but never remove one that still
        # answers: another live daemon may own it (or have just replaced ours).
        if self.socket_path.exists():
            try:
                before = self.socket_path.lstat()
            except FileNotFoundError:
                before = None
            if before is not None:
                try:
                    from kollabor_config import local_ipc

                    local_ipc.connect_blocking(str(self.socket_path), 0.2).close()
                except OSError:
                    pass
                else:
                    raise RuntimeError(
                        f"socket path is already accepting connections: {self.socket_path}"
                    )
                try:
                    after = self.socket_path.lstat()
                except FileNotFoundError:
                    after = None
                if after is not None and (before.st_dev, before.st_ino) != (
                    after.st_dev,
                    after.st_ino,
                ):
                    raise RuntimeError(
                        f"socket path changed while checking its owner: {self.socket_path}"
                    )
                if after is not None:
                    self.socket_path.unlink()

        try:
            if os.name == "nt":
                # No unix sockets: a loopback port behind an endpoint file at the same
                # path; local_ipc's handshake proves the peer is this user (#268).
                from kollabor_config import local_ipc

                self._endpoint = await asyncio.wait_for(
                    local_ipc.serve(
                        self._accept_connection,
                        self.socket_path,
                        limit=LOCAL_MAX_LINE_BYTES,
                    ),
                    timeout=10.0,
                )
                self._server = self._endpoint.server
            else:
                self._server = await asyncio.wait_for(
                    asyncio.start_unix_server(
                        self._accept_connection,
                        path=str(self.socket_path),
                        limit=LOCAL_MAX_LINE_BYTES,
                    ),
                    timeout=10.0,
                )
        except asyncio.TimeoutError:
            raise RuntimeError(f"socket bind timeout: {self.socket_path}")
        except Exception as e:
            raise RuntimeError(f"socket bind failed: {e}")
        os.chmod(str(self.socket_path), 0o600)
        self._remember_socket_identity()
        logger.info(f"Agent socket listening: {self.socket_path}")

        # Off-box TCP/TLS listener (optional). Same handler as the unix
        # socket; remote connections are forced through the Ed25519
        # handshake. A bind failure here is non-fatal — the unix socket
        # keeps the local mesh working.
        if self._tcp_host is not None and self._tcp_port is not None:
            try:
                self._tcp_server = await asyncio.wait_for(
                    asyncio.start_server(
                        lambda r, w: self._accept_connection(r, w, require_auth=True),
                        host=self._tcp_host,
                        port=self._tcp_port,
                        ssl=self._tcp_ssl,
                    ),
                    timeout=10.0,
                )
                bound = (
                    self._tcp_server.sockets[0].getsockname()
                    if self._tcp_server.sockets
                    else (self._tcp_host, self._tcp_port)
                )
                self._endpoint_bind_error = ""
                logger.info(
                    "Agent endpoint listening: %s:%s (%s)",
                    bound[0],
                    bound[1],
                    "TLS" if self._tcp_ssl else "plaintext",
                )
            except (asyncio.TimeoutError, OSError) as e:
                self._endpoint_bind_error = f"{type(e).__name__}: {e}"
                logger.error(
                    "endpoint bind failed (%s:%s): %s — unix socket still active",
                    self._tcp_host,
                    self._tcp_port,
                    e,
                )
                self._tcp_server = None

        return str(self.socket_path)

    def _remember_socket_identity(self) -> None:
        try:
            info = self.socket_path.lstat()
        except OSError:
            self._socket_identity = None
        else:
            self._socket_identity = (info.st_dev, info.st_ino)

    def socket_path_matches_bound_socket(self) -> bool:
        """Whether the path still names the filesystem socket we bound."""
        if self._socket_identity is None:
            return False
        try:
            info = self.socket_path.lstat()
        except OSError:
            return False
        return (info.st_dev, info.st_ino) == self._socket_identity

    async def reconnect_if_socket_path_changed(self) -> bool:
        """Rebind when the path vanished or was replaced; leave live owners alone."""
        if self._server is not None and self.socket_path_matches_bound_socket():
            return False
        if self._server is not None:
            await self.stop()
        await self.start()
        return True

    @staticmethod
    def _get_peer_credentials(
        writer: asyncio.StreamWriter,
    ) -> Optional[tuple]:
        """Get (pid, uid) of the connecting process from the unix socket.

        Returns (pid, uid) on success, (None, uid) if pid unavailable,
        or None if peer credentials are not supported on this platform.

        - Linux: uses SO_PEERCRED (struct ucred)
        - macOS: uses getpeereid() via ctypes
        - Other: returns None (graceful degradation)
        """
        import struct
        import sys

        try:
            transport = writer.transport
            sock = transport.get_extra_info("socket")
            if sock is None:
                logger.debug("peer cred: no underlying socket available")
                return None

            if sys.platform == "linux":
                # SO_PEERCRED returns struct ucred { pid_t, uid_t, gid_t }
                SO_PEERCRED = 17  # linux-specific, not always in socket module
                cred_size = struct.calcsize("3i")
                raw = sock.getsockopt(socket.SOL_SOCKET, SO_PEERCRED, cred_size)
                pid, uid, _gid = struct.unpack("3i", raw)
                return (pid, uid)

            elif sys.platform == "darwin":
                # macOS: getpeereid() via ctypes (not exposed in Python socket)
                import ctypes
                import ctypes.util

                lib_path = ctypes.util.find_library("c")
                if not lib_path:
                    logger.debug("peer cred: could not locate libc on macOS")
                    return None
                libc = ctypes.CDLL(lib_path)

                fd = sock.fileno()
                euid = ctypes.c_uint32()
                egid = ctypes.c_uint32()

                # getpeereid(int fd, uid_t *euid, gid_t *egid) -> 0 on success
                if libc.getpeereid(fd, ctypes.byref(euid), ctypes.byref(egid)) == 0:
                    return (None, euid.value)  # pid not available on macOS

                logger.debug("peer cred: getpeereid() failed on macOS")
                return None

            else:
                logger.debug(
                    "peer cred: unsupported platform '%s', skipping check",
                    sys.platform,
                )
                return None

        except (OSError, AttributeError, TypeError) as exc:
            logger.debug("peer cred: could not retrieve credentials: %s", exc)
            return None

    async def _do_handshake(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> Optional[str]:
        """Ed25519 challenge-response handshake.

        Protocol:
          1. Server sends {"type": "auth_challenge", "nonce": "<hex>"}
          2. Client sends {"type": "auth_response", "designation": "lapis",
                           "signature": "<hex>"}
          3. Server verifies signature against DNS registry public key
          4. On success: returns the authenticated designation
          5. On failure: sends auth_rejected and returns None

        Returns the authenticated designation on success, None on failure.
        """
        nonce = secrets.token_hex(32)

        # Send challenge
        challenge = (
            json.dumps(
                {
                    "type": "auth_challenge",
                    "nonce": nonce,
                }
            )
            + "\n"
        )
        writer.write(challenge.encode())
        await writer.drain()

        # Wait for response (10s timeout)
        try:
            resp_line = await asyncio.wait_for(reader.readline(), timeout=10.0)
        except asyncio.TimeoutError:
            rej = (
                json.dumps(
                    {
                        "type": "auth_rejected",
                        "reason": "handshake timeout",
                    }
                )
                + "\n"
            )
            writer.write(rej.encode())
            await writer.drain()
            return None

        if not resp_line:
            return None

        try:
            resp = json.loads(resp_line.decode().strip())
        except (json.JSONDecodeError, UnicodeDecodeError):
            rej = (
                json.dumps(
                    {
                        "type": "auth_rejected",
                        "reason": "invalid auth_response JSON",
                    }
                )
                + "\n"
            )
            writer.write(rej.encode())
            await writer.drain()
            return None

        if resp.get("type") != "auth_response":
            rej = (
                json.dumps(
                    {
                        "type": "auth_rejected",
                        "reason": f"expected auth_response, got {resp.get('type', 'none')}",
                    }
                )
                + "\n"
            )
            writer.write(rej.encode())
            await writer.drain()
            return None

        designation = resp.get("designation", "")
        signature_hex = resp.get("signature", "")

        if not designation or not signature_hex:
            rej = (
                json.dumps(
                    {
                        "type": "auth_rejected",
                        "reason": "missing designation or signature",
                    }
                )
                + "\n"
            )
            writer.write(rej.encode())
            await writer.drain()
            return None

        # Look up public key from DNS registry
        if self._dns_registry is None:
            rej = (
                json.dumps(
                    {
                        "type": "auth_rejected",
                        "reason": "DNS registry not available",
                    }
                )
                + "\n"
            )
            writer.write(rej.encode())
            await writer.drain()
            logger.warning("auth rejected: DNS registry not initialized")
            return None

        record = self._dns_registry.resolve(designation)
        if record is None or not getattr(record, "public_key", ""):
            rej = (
                json.dumps(
                    {
                        "type": "auth_rejected",
                        "reason": f"unknown designation: {designation}",
                    }
                )
                + "\n"
            )
            writer.write(rej.encode())
            await writer.drain()
            logger.warning(f"auth rejected: unknown designation '{designation}'")
            return None

        # Verify Ed25519 signature of nonce
        if self._dns_identity is None:
            rej = (
                json.dumps(
                    {
                        "type": "auth_rejected",
                        "reason": "identity manager not available",
                    }
                )
                + "\n"
            )
            writer.write(rej.encode())
            await writer.drain()
            logger.warning("auth rejected: identity manager not initialized")
            return None

        nonce_bytes = nonce.encode("utf-8")
        valid = self._dns_identity.verify_signature(
            record.public_key, nonce_bytes, signature_hex
        )

        if not valid:
            rej = (
                json.dumps(
                    {
                        "type": "auth_rejected",
                        "reason": "signature verification failed",
                    }
                )
                + "\n"
            )
            writer.write(rej.encode())
            await writer.drain()
            logger.warning(
                f"auth rejected: bad signature for '{designation}' "
                f"(pub={record.public_key[:16]}...)"
            )
            return None

        # Authenticated — send success
        ack = (
            json.dumps(
                {
                    "type": "auth_ok",
                    "designation": designation,
                }
            )
            + "\n"
        )
        writer.write(ack.encode())
        await writer.drain()
        logger.info(f"socket auth succeeded for '{designation}'")
        return designation

    async def _do_remote_handshake(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> Optional[tuple[str, str]]:
        """Authenticate both endpoint identities using the pinned v2 protocol.

        The server signs its fresh challenge before the client reveals its
        designation. The client response signs both identities and nonces;
        the final server signature confirms that same transcript. Remote
        endpoints never fall back to the legacy greeting behavior.
        """

        async def reject() -> None:
            try:
                writer.write(
                    b'{"type":"auth_rejected","reason":"authentication failed"}\n'
                )
                await writer.drain()
            except Exception:
                pass

        server_designation = self._local_designation
        if (
            not _valid_remote_designation(server_designation)
            or self._dns_registry is None
            or self._dns_identity is None
        ):
            await reject()
            return None

        server_record = self._dns_registry.resolve(server_designation)
        server_key = getattr(server_record, "public_key", "")
        if not _valid_ed25519_key_hex(server_key):
            await reject()
            return None

        server_nonce = secrets.token_hex(32)
        challenge_bytes = _remote_auth_bytes(
            "server_challenge", server_designation, server_nonce
        )
        try:
            server_signature = self._dns_identity.sign_message(
                server_designation, challenge_bytes
            )
        except Exception:
            await reject()
            return None
        if not self._dns_identity.verify_signature(
            server_key, challenge_bytes, server_signature
        ):
            await reject()
            return None

        challenge = {
            "type": "auth_challenge",
            "version": REMOTE_AUTH_VERSION,
            "designation": server_designation,
            "nonce": server_nonce,
            "signature": server_signature,
        }
        writer.write((json.dumps(challenge, separators=(",", ":")) + "\n").encode())
        await writer.drain()

        try:
            response_line = await asyncio.wait_for(reader.readline(), timeout=10.0)
        except (asyncio.TimeoutError, ValueError, asyncio.LimitOverrunError):
            await reject()
            return None
        if (
            not response_line
            or len(response_line) > REMOTE_HANDSHAKE_MAX_LINE_BYTES
            or not response_line.endswith(b"\n")
        ):
            await reject()
            return None
        try:
            response = json.loads(response_line.decode("utf-8").strip())
        except (json.JSONDecodeError, UnicodeDecodeError):
            await reject()
            return None
        if (
            not isinstance(response, dict)
            or set(response)
            != {"type", "version", "designation", "client_nonce", "signature"}
            or response.get("type") != "auth_response"
            or response.get("version") != REMOTE_AUTH_VERSION
        ):
            await reject()
            return None

        client_designation = response.get("designation")
        client_nonce = response.get("client_nonce")
        client_signature = response.get("signature")
        if (
            not _valid_remote_designation(client_designation)
            or not isinstance(client_nonce, str)
            or not REMOTE_AUTH_NONCE_RE.fullmatch(client_nonce)
            or not isinstance(client_signature, str)
            or not REMOTE_AUTH_SIGNATURE_RE.fullmatch(client_signature)
        ):
            await reject()
            return None

        # Remote traffic requires a human-approved peer: a registry record the
        # human approved, or the endpoint an approved device's own locator
        # names (which reaches the peer carrier only). Runtime allowlists and
        # unknown or pending records are not communication authorization.
        client_key, _via_locator = self._remote_peer_identity(client_designation)
        if not client_key:
            await reject()
            return None

        transcript = _remote_auth_bytes(
            "client_response",
            server_designation,
            client_designation,
            server_nonce,
            client_nonce,
        )
        if not self._dns_identity.verify_signature(
            client_key, transcript, client_signature
        ):
            await reject()
            return None

        server_proof = _remote_auth_bytes(
            "server_response",
            server_designation,
            client_designation,
            server_nonce,
            client_nonce,
        )
        try:
            final_signature = self._dns_identity.sign_message(
                server_designation, server_proof
            )
        except Exception:
            await reject()
            return None
        final = {
            "type": "auth_ok",
            "version": REMOTE_AUTH_VERSION,
            "designation": server_designation,
            "signature": final_signature,
        }
        writer.write((json.dumps(final, separators=(",", ":")) + "\n").encode())
        await writer.drain()
        return client_designation, client_key.lower()

    def set_remote_message_authorizer(
        self, authorizer: Optional[Callable[..., Any]]
    ) -> None:
        """Install a trusted local validator for recipient-scoped remote grants.

        The callback receives ``(peer_designation, peer_public_key, message)``
        and must validate the recipient-issued communication grant, its scope,
        target workspace, message binding, expiry and replay. The endpoint
        does not trust fields merely because the peer signed them. With no
        callback, all remote Hub messages are rejected.
        """
        if authorizer is not None and not callable(authorizer):
            raise TypeError("remote message authorizer must be callable")
        self._remote_message_authorizer = authorizer

    def set_peer_forward_handler(
        self, handler: Optional[Callable[[str, str, dict], Any]]
    ) -> None:
        """Install the opaque peer-carrier handler for authenticated TLS peers.

        The callback receives the designation and key verified by the remote
        Ed25519 handshake plus the bounded wire frame. It is never called for
        Unix/local operator requests and has no access to Hub message dispatch.
        """
        if handler is not None and not callable(handler):
            raise TypeError("peer forward handler must be callable")
        self._peer_forward_handler = handler

    def set_peer_secure_handler(
        self, handler: Optional[Callable[[str, str, str, dict], Any]]
    ) -> None:
        """Install the direct secure-record handler for authenticated TLS peers.

        Same boundary as ``set_peer_forward_handler``: called only for a peer
        verified by the remote Ed25519 handshake, with the record method and
        payload, and never for Unix/local operator requests.
        """
        if handler is not None and not callable(handler):
            raise TypeError("peer secure handler must be callable")
        self._peer_secure_handler = handler

    def set_peer_identity_resolver(
        self, resolver: Optional[Callable[[str], str]]
    ) -> None:
        """Install the locator lookup that admits approved devices' endpoints.

        The callback maps an endpoint designation to the key a signed locator of
        an approved device names for it, or to an empty string. A connection
        admitted this way reaches ``peer_forward`` and ``peer_secure`` only: no
        Hub message, ping or operator action.
        """
        if resolver is not None and not callable(resolver):
            raise TypeError("peer identity resolver must be callable")
        self._peer_identity_resolver = resolver

    def _remote_peer_identity(self, designation: str) -> tuple[str, bool]:
        """The key for a remote endpoint designation, and whether a locator gave it.

        A designation this device's registry holds as approved keeps its
        registered key. Otherwise the resolver may name the key an approved
        device signed into its locator, never one that contradicts what the
        registry already records for that designation.
        """
        record = self._dns_registry.resolve(designation) if self._dns_registry else None
        registered = str(getattr(record, "public_key", "") or "").lower()
        if record is not None and getattr(record, "approval_state", "") == "approved":
            return (registered, False) if _valid_ed25519_key_hex(registered) else ("", False)
        resolver = self._peer_identity_resolver
        if resolver is None:
            return "", False
        try:
            located = str(resolver(designation) or "").lower()
        except Exception:
            return "", False
        if not _valid_ed25519_key_hex(located):
            return "", False
        if record is not None and (
            getattr(record, "approval_state", "") == "rejected" or registered != located
        ):
            return "", False
        return located, True

    def _allow_peer_forward_rate(self, public_key: str) -> bool:
        minute = int(time.monotonic() // 60)
        if minute != self._peer_forward_rate_minute:
            self._peer_forward_rate_minute = minute
            self._peer_forward_rate_counts.clear()
        count = self._peer_forward_rate_counts.get(public_key)
        if count is None:
            if len(self._peer_forward_rate_counts) >= 256:
                return False
            count = 0
        if count >= REMOTE_PEER_FORWARD_MAX_PER_KEY_PER_MINUTE:
            return False
        self._peer_forward_rate_counts[public_key] = count + 1
        return True

    def _remote_peer_is_current(self, designation: str, public_key: str) -> bool:
        """Recheck peer approval and key pin between remote requests."""
        if not self._dns_registry or not designation or not public_key:
            return False
        return self._remote_peer_identity(designation)[0] == public_key

    def _accept_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        require_auth: bool = False,
    ) -> None:
        """Own an accepted stream until its connection handler is drained."""
        if require_auth:
            if self._remote_connection_count >= self._remote_connection_limit:
                self._remote_connections_rejected += 1
                logger.debug(
                    "rejecting remote connection: active limit %d reached",
                    self._remote_connection_limit,
                )
                writer.close()
                return
            # This callback runs synchronously on the event loop. Claim the
            # slot before scheduling a task so a burst cannot race past it.
            self._remote_connection_count += 1
        self._connection_writers.add(writer)
        try:
            task = asyncio.create_task(
                self._own_connection(reader, writer, require_auth=require_auth)
            )
        except Exception:
            if require_auth:
                self._remote_connection_count -= 1
            self._connection_writers.discard(writer)
            writer.close()
            raise
        self._connection_tasks.add(task)

    async def _own_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        require_auth: bool = False,
    ) -> None:
        """Run and clean up one accepted connection owned by this server."""
        task = asyncio.current_task()
        try:
            await self._handle_connection(reader, writer, require_auth=require_auth)
        finally:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
            except (Exception, asyncio.CancelledError):
                pass
            self._connection_writers.discard(writer)
            if task is not None:
                self._connection_tasks.discard(task)
            if require_auth:
                self._remote_connection_count -= 1

    async def _handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        require_auth: bool = False,
    ):
        """Handle incoming connection.

        ``require_auth=True`` is set by the off-box TCP listener and forces
        the Ed25519 handshake regardless of the local-socket auth setting.
        """
        # --- Peer credential check ---
        # Verify the connecting process runs under the same UID. This is a
        # same-host gate and is meaningless off-box, where the Ed25519
        # handshake is the real gate — so skip it for remote connections.
        peer_cred = None if require_auth else self._get_peer_credentials(writer)
        if require_auth:
            pass  # remote connection — UID check skipped, handshake enforced below
        elif peer_cred is not None:
            peer_pid, peer_uid = peer_cred
            our_uid = os.getuid()
            if peer_uid != our_uid:
                logger.warning(
                    "Rejected socket connection from UID %d "
                    "(expected %d, pid=%s) — closing",
                    peer_uid,
                    our_uid,
                    peer_pid if peer_pid is not None else "unknown",
                )
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass
                return
            # Credentials OK — store for connection-context logging
            logger.debug(
                "Accepted socket connection from UID %d (pid=%s)",
                peer_uid,
                peer_pid if peer_pid is not None else "unknown",
            )
        else:
            # Platform doesn't support peer credentials — log but allow
            logger.info(
                "Peer credential check skipped (unsupported platform or "
                "socket type) — connection allowed"
            )

        # Keep the sender identity defined for local same-UID connections as
        # well; hidden local turn_end frames are authenticated by peer creds
        # rather than the Ed25519 designation handshake.
        authenticated_as = None
        # --- Ed25519 challenge-response auth ---
        if self._auth_enabled or require_auth:
            if self._dns_registry is None or self._dns_identity is None:
                # DNS subsystem not initialized yet — reject
                logger.warning("auth required but DNS not ready — closing connection")
                try:
                    rej = (
                        json.dumps(
                            {
                                "type": "auth_rejected",
                                "reason": "authentication service not ready",
                            }
                        )
                        + "\n"
                    )
                    writer.write(rej.encode())
                    await writer.drain()
                except Exception:
                    pass
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass
                return

            authenticated_public_key = ""
            if require_auth:
                remote_peer = await self._do_remote_handshake(reader, writer)
                if remote_peer is None:
                    writer.close()
                    try:
                        await writer.wait_closed()
                    except Exception:
                        pass
                    return
                authenticated_as, authenticated_public_key = remote_peer
            else:
                authenticated_as = await self._do_handshake(reader, writer)
                if authenticated_as is None:
                    # Handshake failed — connection already cleaned up in _do_handshake
                    writer.close()
                    try:
                        await writer.wait_closed()
                    except Exception:
                        pass
                    return
            # Connection is now authenticated as `authenticated_as`
            logger.debug(f"connection authenticated as '{authenticated_as}'")

        try:
            while True:
                # Off-box connections get an idle read timeout so an
                # authenticated-but-idle peer can't hold connections open
                # forever. Local unix peers are cooperative same-UID processes
                # and stay unbounded. (`attach` exits this loop before it
                # streams, so live attach is unaffected.)
                if require_auth:
                    try:
                        line = await asyncio.wait_for(
                            reader.readline(), timeout=self._remote_idle_timeout
                        )
                    except asyncio.TimeoutError:
                        logger.debug(
                            "remote connection idle >%ss — closing",
                            self._remote_idle_timeout,
                        )
                        break
                    except (ValueError, asyncio.LimitOverrunError):
                        logger.warning("remote connection frame exceeded the read limit")
                        break
                else:
                    line = await reader.readline()
                if not line:
                    break

                # Bound off-box JSON before decoding or invoking any handler.
                # The relay peer-forward envelope is smaller than this cap;
                # ordinary Hub requests keep their existing local behavior.
                if require_auth and len(line) > REMOTE_PEER_FORWARD_MAX_FRAME_BYTES:
                    writer.write(b'{"type":"error","msg":"remote frame too large"}\n')
                    await writer.drain()
                    return

                try:
                    msg_data = json.loads(line.decode().strip())
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if not isinstance(msg_data, dict):
                    continue

                action = msg_data.get("action", "")

                carrier_only = False
                if require_auth:
                    current_key, carrier_only = self._remote_peer_identity(
                        authenticated_as
                    )
                    if not authenticated_public_key or current_key != authenticated_public_key:
                        writer.write(
                            b'{"type":"error","msg":"remote peer is not approved"}\n'
                        )
                        await writer.drain()
                        return

                # A verified peer key grants peer messaging, never operator
                # access to the local daemon. The same dispatcher backs the
                # off-box listener and Unix attach/RPC transport, so enforce
                # this boundary here before any administrative handler runs.
                if os.name == "nt":
                    # No peer uid on Windows. Its only unauthenticated listener is
                    # local_ipc, whose handshake proved the peer holds this user's
                    # endpoint key (#268).
                    from kollabor_config import local_ipc

                    local_operator = not require_auth and local_ipc.peer_is_me(writer)
                else:
                    local_operator = (
                        not require_auth
                        and peer_cred is not None
                        and peer_cred[1] == os.getuid()
                    )
                rpc_caller_context = None
                if local_operator:
                    # This value is created only after the socket's local
                    # operator check succeeds. RPC params never choose it.
                    from kollabor_rpc import RpcCallerContext

                    if os.name == "nt":
                        rpc_caller_context = (
                            RpcCallerContext.from_windows_local_ipc()
                        )
                    elif peer_cred is not None:
                        rpc_caller_context = RpcCallerContext.from_unix_peer(
                            peer_cred[1]
                        )
                remote_admin = require_auth and action not in (
                    ("peer_forward", "peer_secure")
                    if carrier_only
                    else ("message", "ping", "peer_forward", "peer_secure")
                )
                local_admin = not require_auth and action not in ("message", "ping")
                if remote_admin or (local_admin and not local_operator):
                    if action == "rpc_request":
                        rejection = {
                            "action": "rpc_reply",
                            "request_id": msg_data.get("request_id", ""),
                            "error": "local operator authorization required",
                            "error_kind": "handler",
                        }
                    else:
                        rejection = {
                            "type": "error",
                            "msg": "local operator authorization required",
                        }
                    writer.write((json.dumps(rejection) + "\n").encode())
                    await writer.drain()
                    return

                if action in ("message", "context_ledger_update"):
                    msg = HubMessage.from_dict(msg_data)
                    if require_auth:
                        if (
                            msg.from_identity != authenticated_as
                            or msg.scope != "direct"
                            or msg.action != "message"
                            or msg.type != "message"
                            or msg.to != self._local_designation
                            or msg.force is not False
                            or _remote_message_authorization(msg) is None
                        ):
                            writer.write(
                                b'{"type":"error","msg":"remote message identity or scope rejected"}\n'
                            )
                            await writer.drain()
                            return
                        authorizer = self._remote_message_authorizer
                        if authorizer is None:
                            writer.write(
                                b'{"type":"error","msg":"scoped conversation authorization unavailable"}\n'
                            )
                            await writer.drain()
                            return
                        try:
                            authorized = authorizer(
                                authenticated_as, authenticated_public_key, msg
                            )
                            if inspect.isawaitable(authorized):
                                authorized = await authorized
                        except Exception:
                            # Do not expose authorization proof or message
                            # contents through logs or the remote error reply.
                            logger.warning("remote conversation authorization failed")
                            authorized = False
                        if authorized is not True:
                            writer.write(
                                b'{"type":"error","msg":"remote conversation is not authorized"}\n'
                            )
                            await writer.drain()
                            return
                        # The proof material is transport authorization, not
                        # conversation content. Do not pass bearer credentials
                        # or one-use proofs into Hub hooks, persistence, or logs.
                        msg.from_agent = authenticated_as
                        msg.metadata.clear()
                    admitted = await self._on_message(msg)
                    if admitted is False:
                        # Refused, not admitted (#581): no ack, so the sender
                        # never counts the message as delivered.
                        writer.write(
                            b'{"type":"error","msg":"message not accepted"}\n'
                        )
                        await writer.drain()
                        return
                    ack = json.dumps({"type": "ack", "id": msg.id}) + "\n"
                    writer.write(ack.encode())
                    await writer.drain()

                elif action in ("peer_forward", "peer_secure"):
                    # These routes are only for a TLS-authenticated peer. They
                    # bypass Hub message hooks, task admission and RPC.
                    # peer_forward carries a routed frame; peer_secure carries
                    # the end-to-end TLS records that bootstrap a direct link.
                    if action == "peer_forward":
                        handler = self._peer_forward_handler
                        fields = {"action", "frame"}
                        carried = (msg_data.get("frame"),)
                        well_formed = isinstance(carried[0], dict)
                    else:
                        handler = self._peer_secure_handler
                        fields = {"action", "method", "payload"}
                        carried = (msg_data.get("method"), msg_data.get("payload"))
                        well_formed = carried[0] in (
                            "secure_identity",
                            "secure_packet",
                        ) and isinstance(carried[1], dict)
                    ssl_object = writer.get_extra_info("ssl_object")
                    if (
                        not require_auth
                        or ssl_object is None
                        or handler is None
                        or set(msg_data) != fields
                        or not well_formed
                        or not self._allow_peer_forward_rate(authenticated_public_key)
                    ):
                        writer.write(
                            b'{"type":"error","msg":"peer forwarding unavailable"}\n'
                        )
                        await writer.drain()
                        return
                    try:
                        async with self._peer_forward_semaphore:
                            async with asyncio.timeout(REMOTE_PEER_FORWARD_TIMEOUT):
                                result = handler(
                                    authenticated_as,
                                    authenticated_public_key,
                                    *carried,
                                )
                                if inspect.isawaitable(result):
                                    result = await result
                        if not isinstance(result, dict):
                            raise ValueError("invalid peer forward response")
                        response_line = json.dumps(
                            {"type": f"{action}_result", "response": result},
                            separators=(",", ":"),
                        ).encode("utf-8") + b"\n"
                        if len(response_line) > REMOTE_PEER_FORWARD_MAX_FRAME_BYTES:
                            raise ValueError("peer forward response too large")
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        # Never expose payloads, callback text, or exception
                        # messages through a remote protocol reply; the log
                        # gets the class, and the text only when it is fixed.
                        logger.warning(
                            "authenticated peer forwarding failed: %s", failure_text(exc)
                        )
                        writer.write(
                            b'{"type":"error","msg":"peer forwarding failed"}\n'
                        )
                        await writer.drain()
                        return
                    writer.write(response_line)
                    await writer.drain()

                elif action == "acp_hub_call":
                    if require_auth:
                        result = {"error": "ACP child calls require a local connection"}
                    elif self._on_acp_hub_call is None:
                        result = {"error": "ACP hub tools are unavailable"}
                    else:
                        result = await self._on_acp_hub_call(
                            token=msg_data.get("token"), generation=msg_data.get("generation"),
                            name=msg_data.get("name"), arguments=msg_data.get("arguments") or {},
                        )
                    writer.write((json.dumps({"type": "acp_hub_call", **result}) + "\n").encode())
                    await writer.drain()
                elif action == "acp_hub_status":
                    result = None
                    if self._on_acp_hub_status:
                        result = self._on_acp_hub_status(
                            token=msg_data.get("token"),
                            generation=msg_data.get("generation"),
                        )
                        if asyncio.iscoroutine(result):
                            result = await result
                    if not isinstance(result, dict):
                        result = {"error": "stale or unavailable ACP hub binding"}
                    writer.write((json.dumps({"type": "acp_hub_status", **result}) + "\n").encode())
                    await writer.drain()

                elif action == "turn_end":
                    required = {"action", "thread_id", "reply_to", "turn_end"}
                    frame = msg_data.get("turn_end")
                    sender = msg_data.get("from_identity", "")
                    if (
                        not required <= set(msg_data) <= required | {"from_identity"}
                        or not isinstance(sender, str)
                        or len(sender) > 128
                        or (sender and not sender.isprintable())
                        or not isinstance(frame, dict)
                        or set(frame)
                        not in (
                            {"replies", "failed", "outcome"},
                            {"replies", "failed", "outcome", "text"},
                        )
                    ):
                        writer.write(b'{"type":"error","msg":"invalid turn_end"}\n')
                        await writer.drain()
                        return
                    end_message = HubMessage(
                        action="turn_end",
                        content=str(frame.get("text", "")),
                        from_identity=authenticated_as or sender or "local",
                        from_agent=authenticated_as or sender or "local",
                        thread_id=str(msg_data["thread_id"]),
                        reply_to=str(msg_data["reply_to"]), metadata={"turn_end": frame},
                    )
                    await self._on_message(end_message)
                    writer.write((json.dumps({"type": "ack", "id": end_message.id}) + "\n").encode())
                    await writer.drain()

                elif action == "ping":
                    pong = (
                        json.dumps(
                            {
                                "type": "pong",
                                "agent_id": self.agent_id,
                            }
                        )
                        + "\n"
                    )
                    writer.write(pong.encode())
                    await writer.drain()

                elif action == "get_context":
                    # Return recent conversation context for social awareness
                    lines_requested = _coerce_line_count(msg_data.get("lines"), 200)
                    context = await self._get_context(lines_requested)
                    resp = (
                        json.dumps(
                            {
                                "type": "context",
                                "content": context,
                            }
                        )
                        + "\n"
                    )
                    writer.write(resp.encode())
                    await writer.drain()

                elif action == "roster_update":
                    # Hub pushing updated roster
                    await self._on_message(
                        HubMessage(
                            action="roster_update",
                            content=json.dumps(msg_data.get("agents", [])),
                            from_identity="hub",
                        )
                    )
                    ack = json.dumps({"type": "ack"}) + "\n"
                    writer.write(ack.encode())
                    await writer.drain()

                elif action == "get_output":
                    lines_requested = _coerce_line_count(msg_data.get("lines"), 100)
                    capture_format = str(msg_data.get("format") or "terminal").lower()
                    if capture_format not in {"terminal", "plain", "json"}:
                        capture_format = "terminal"
                    max_chars = msg_data.get("max_chars")
                    cursor = msg_data.get("cursor")
                    output_lines: List[str] = []
                    output_payload: Dict[str, Any] | None = None
                    if self._on_get_output:
                        try:
                            try:
                                result = self._on_get_output(
                                    lines_requested,
                                    format=capture_format,
                                    max_chars=max_chars,
                                    cursor=cursor,
                                )
                            except TypeError:
                                # Existing plugin callbacks only accept a line count.
                                result = self._on_get_output(lines_requested)
                            if asyncio.iscoroutine(result):
                                result = await result
                            if isinstance(result, dict):
                                output_payload = result
                            elif isinstance(result, list):
                                output_lines = result
                            elif isinstance(result, str):
                                output_lines = result.splitlines()
                        except Exception as exc:
                            logger.debug(f"get_output callback error: {exc}")
                    body: Dict[str, Any] = {"type": "output", "lines": output_lines}
                    if output_payload is not None:
                        body.update(output_payload)
                    resp = json.dumps(body) + "\n"
                    writer.write(resp.encode())
                    await writer.drain()

                elif action in ("subscribe", "attach"):
                    # Live attach: stream display events to client
                    mode = msg_data.get("mode", "readonly")
                    client_id = msg_data.get("client_id", f"attach-{id(writer)}")

                    if not self._display_tap:
                        resp = (
                            json.dumps(
                                {"type": "error", "msg": "display tap not available"}
                            )
                            + "\n"
                        )
                        writer.write(resp.encode())
                        await writer.drain()
                    else:
                        # Build hub info for client status bar
                        hub_info = {}
                        if self._identity_info:
                            hub_info["identity"] = getattr(
                                self._identity_info, "identity", ""
                            )
                            hub_info["is_coordinator"] = getattr(
                                self._identity_info, "is_coordinator", False
                            )

                        # Register the subscriber before ack/snapshot so the
                        # daemon can see a visible attach client immediately.
                        # Permission prompts may be requested as soon as input
                        # is accepted, while the snapshot can still be draining.
                        sub_queue = self._display_tap.subscribe(
                            client_id, detach_on_overflow=True
                        )

                        # Send ack. The version is the one this image runs: a window
                        # that attaches again after a restart in place (#968) says it.
                        from kollabor_agent.runtime import own_build

                        ack = (
                            json.dumps(
                                {
                                    "type": "attach_ack",
                                    "agent_id": self.agent_id,
                                    "version": own_build()[0],
                                    "mode": mode,
                                    "uptime": int(time.time() - self._started_at),
                                    "hub": hub_info,
                                }
                            )
                            + "\n"
                        )
                        writer.write(ack.encode())
                        await writer.drain()

                        # The stream writer owns the bounded snapshot lane.
                        # Start the request reader alongside it so a slow
                        # snapshot consumer cannot block RPC admission.
                        snapshot = self._display_tap.get_snapshot()
                        await self._stream_to_attacher(
                            reader,
                            writer,
                            client_id,
                            mode,
                            sub_queue=sub_queue,
                            sender=(authenticated_as if require_auth else self._local_designation) or None,
                            operator=not require_auth,
                            rpc_caller_context=rpc_caller_context,
                            initial_snapshot=snapshot,
                        )
                        return  # Connection ends when attacher detaches

                elif action == "get_status":
                    status_data = {
                        "type": "status",
                        "identity": "",
                        "state": "unknown",
                        "pid": os.getpid(),
                        "uptime": int(time.time() - self._started_at),
                        "current_task": "",
                        # Windows streaming this agent; a bare relaunch only
                        # reattaches to a daemon with none.
                        "attached": (
                            self._display_tap.subscriber_count
                            if self._display_tap
                            else 0
                        ),
                        # systemd/launchd runs this agent (`kollab service`,
                        # kollabor.daemon.SERVICE_PID_ENV): a window attaches
                        # to it but never stops it.
                        "service": os.environ.get("KOLLAB_SERVICE_PID")
                        == str(os.getpid()),
                    }
                    if self._identity:
                        status_data["identity"] = self._identity.get(
                            "identity", ""
                        )  # external attr
                        status_data["state"] = self._identity.get("state", "unknown")
                        status_data["pid"] = self._identity.get("pid", os.getpid())
                        status_data["current_task"] = self._identity.get(
                            "current_task", ""
                        )
                    resp = json.dumps(status_data) + "\n"
                    writer.write(resp.encode())
                    await writer.drain()

                elif action == "cron_jobs":
                    # Read-only schedule view for the Web UI (#612). Local
                    # operator only: like get_status/get_output, remote
                    # connections are never admitted to this branch because
                    # it is absent from the remote allowlist.
                    jobs: List[Any] = []
                    error = ""
                    if self._on_cron_jobs is None:
                        error = "cron jobs handler unavailable"
                    else:
                        try:
                            result = self._on_cron_jobs()
                            if asyncio.iscoroutine(result):
                                result = await result
                            if isinstance(result, list):
                                jobs = result
                            else:
                                error = "cron jobs callback returned a non-list"
                        except Exception as exc:
                            logger.debug(f"cron_jobs callback error: {exc}")
                            error = str(exc)
                    resp = json.dumps(
                        {"type": "cron_jobs", "jobs": jobs, "error": error}
                    ) + "\n"
                    writer.write(resp.encode())

                elif action == "schedules_save":
                    # Web UI schedule edits (#612, stage 4). Local operator
                    # only, like cron_jobs: absent from the remote allowlist.
                    # The coordinator answers; every other agent declines.
                    if self._on_schedules_save is None:
                        result = {"error": "not_coordinator"}
                    else:
                        try:
                            result = await self._on_schedules_save(msg_data.get("rows"))
                        except Exception as exc:
                            logger.warning(f"schedules_save callback error: {exc}")
                            result = {"error": f"save failed ({type(exc).__name__})"}
                    writer.write(
                        (json.dumps({"type": "schedules_save", **result}) + "\n").encode()
                    )

                elif action == "shutdown_generation_check":
                    if all(
                        key in msg_data
                        for key in (
                            "expected_agent_id",
                            "expected_pid",
                            "expected_started_at",
                        )
                    ) and self._shutdown_target_matches(msg_data):
                        identity = self._identity_info
                        response = {
                            "type": "generation_ok",
                            "agent_id": self.agent_id,
                            "pid": identity.pid,
                            "started_at": identity.started_at,
                        }
                    else:
                        response = {"type": "stale_target"}
                    writer.write((json.dumps(response) + "\n").encode())
                    await writer.drain()

                elif action == "shutdown":
                    if not self._shutdown_target_matches(msg_data):
                        writer.write(b'{"type":"stale_target"}\n')
                        await writer.drain()
                        continue
                    reason = msg_data.get("reason", "")
                    logger.info(f"Shutdown requested: {reason or 'no reason given'}")
                    ack = json.dumps({"type": "ack"}) + "\n"
                    writer.write(ack.encode())
                    await writer.drain()
                    self._shutdown_requested = True
                    if self._on_shutdown:
                        try:
                            result = self._on_shutdown(reason)
                            if asyncio.iscoroutine(result):
                                await result
                        except Exception as exc:
                            logger.debug(f"shutdown callback error: {exc}")

                elif action == "network_status":
                    # docs/specs/agent-network-simple-flow.md, CLI bullet:
                    # `kollab --hub status` asks one online local agent for
                    # the network section. Local operator only (see the
                    # local_admin/remote_admin gate above) -- never exposed
                    # to a remote peer.
                    payload: Dict[str, Any] = {}
                    if self._on_network_status:
                        try:
                            result = self._on_network_status()
                            if asyncio.iscoroutine(result):
                                result = await result
                            if isinstance(result, dict):
                                payload = result
                        except Exception as exc:
                            logger.debug(f"network_status callback error: {exc}")
                    frame: Dict[str, Any] = {
                        "type": "network_status",
                        "network": payload.get("network", ""),
                        "device": payload.get("device", ""),
                        "trust": payload.get("trust", ""),
                        "agents": payload.get("agents", []),
                    }
                    if isinstance(payload.get("knocks"), dict):
                        frame["knocks"] = payload["knocks"]  # who is knocking here (#3037)
                    resp = json.dumps(frame, default=str) + "\n"
                    writer.write(resp.encode())
                    await writer.drain()

                elif action == "health_status":
                    # `kollab --hub status` asks for the handoff health
                    # sections (issue #283): the same lines `/hub status`
                    # renders here. Local operator only, like network_status.
                    sections: Dict[str, List[str]] = {
                        "supervisor": [],
                        "dispatch": [],
                    }
                    if self._on_health_status:
                        try:
                            result = self._on_health_status()
                            if asyncio.iscoroutine(result):
                                result = await result
                            if isinstance(result, dict):
                                sections = {
                                    "supervisor": [
                                        str(line)
                                        for line in result.get("supervisor", [])
                                    ],
                                    "dispatch": [
                                        str(line)
                                        for line in result.get("dispatch", [])
                                    ],
                                }
                        except Exception as exc:
                            logger.debug(f"health_status callback error: {exc}")
                    resp = (
                        json.dumps(
                            {"type": "health_status", **sections}, default=str
                        )
                        + "\n"
                    )
                    writer.write(resp.encode())
                    await writer.drain()

                elif action == "connect_proxy":
                    # A daemon that lost the workspace lock asks the relay owner
                    # to run one /connect operation. Local operator only (the
                    # gate above); the reply can hold a one-time join code, so
                    # nothing here is logged.
                    reply: Dict[str, Any] = {"type": "connect_proxy", "error": "unavailable"}
                    if self._on_connect_proxy:
                        from .halt_runtime import HALT_CALLER, peer_pid

                        # F10/NEW-1: a halt act is judged by who sent it, not by this daemon
                        caller = HALT_CALLER.set(peer_pid(writer.get_extra_info("socket")))
                        try:
                            result = self._on_connect_proxy(
                                str(msg_data.get("op", "")), msg_data.get("args") or {}
                            )
                            if asyncio.iscoroutine(result):
                                result = await result
                            reply = {"type": "connect_proxy", "result": result}
                        except Exception:
                            reply = {"type": "connect_proxy", "error": "failed"}
                        finally:
                            HALT_CALLER.reset(caller)
                    writer.write((json.dumps(reply, default=str) + "\n").encode())
                    await writer.drain()

                elif action == "network_send":
                    # docs/specs/agent-network-simple-flow.md, CLI bullet:
                    # `kollab --hub msg agent@device text` delivers through
                    # this local agent's daemon and optionally waits for the
                    # reply to it. Local operator only, same as above.
                    to = str(msg_data.get("to", "") or "")
                    content = str(msg_data.get("content", "") or "")
                    wait_seconds = _coerce_wait_seconds(
                        msg_data.get("wait_seconds"), 600
                    )
                    # One frame per reply on the request's thread, then a
                    # terminal frame (network_done, network_timeout,
                    # network_sent or error). aclosing: a CLI that hangs up
                    # mid-wait ends the handler's wait now, not at its timeout.
                    frames = self._network_send_frames(to, content, wait_seconds)
                    async with contextlib.aclosing(frames):
                        async for frame in frames:
                            writer.write((json.dumps(frame, default=str) + "\n").encode())
                            await writer.drain()

                elif action == "network_attach":
                    # Open agent@device here through the network
                    # (plugins/hub/network_attach.py): answers a one-shot
                    # socket the caller attaches on like any agent socket.
                    # Local operator only, same as network_send.
                    reply = await self._network_attach_reply(
                        str(msg_data.get("to", "") or ""), quiet=msg_data.get("quiet") is True
                    )
                    writer.write((json.dumps(reply) + "\n").encode())
                    await writer.drain()

                elif action == "rpc_request":
                    # Handshake-phase RPC: no concurrent writer, safe to write
                    # directly without a lock. Attached-phase RPC is handled
                    # separately in _recv_input below with a write lock.
                    resp_line: str | None = None
                    if self._rpc_server is None:
                        resp = {
                            "action": "rpc_reply",
                            "request_id": msg_data.get("request_id", ""),
                            "error": "rpc server not initialized",
                            "error_kind": "handler",
                        }
                    else:
                        try:
                            resp_line = await self._rpc_server.handle_wire_line(
                                msg_data, caller_context=rpc_caller_context
                            )
                        except Exception as exc:
                            logger.warning(
                                "rpc handle_wire failed: %s", exc, exc_info=True
                            )
                            resp = {
                                "action": "rpc_reply",
                                "request_id": msg_data.get("request_id", ""),
                                "error": repr(exc),
                                "error_kind": "handler",
                            }
                    if resp_line is None:
                        resp_line = json.dumps(resp, default=str) + "\n"
                    writer.write(resp_line.encode("utf-8"))
                    await writer.drain()

                elif action:
                    # A newer kollab asking for something this one does not
                    # know: answer now, or the asker waits out its timeout.
                    unknown = {
                        "type": "error",
                        "msg": f"this agent does not know {str(action)[:64]!r}: restart it on the current kollab",
                    }
                    writer.write((json.dumps(unknown) + "\n").encode())
                    await writer.drain()

        except Exception as e:
            logger.debug(f"Connection handler error: {e}")

    async def _network_attach_reply(self, to: str, *, quiet: bool = False) -> dict:
        if not self._on_network_attach:
            return {"type": "error", "msg": "this agent cannot open agents from the network"}
        try:
            reply = await (self._on_network_attach(to, quiet=True) if quiet else self._on_network_attach(to))
        except Exception as exc:
            return {"type": "error", "msg": str(exc) or type(exc).__name__}
        if isinstance(reply, str):
            reply = {"socket_path": reply}
        return {**reply, "type": "network_attach"}

    async def _network_send_frames(self, to: str, content: str, wait_seconds: int):
        """The frames that answer one `network_send`: the handler's stream, or
        one terminal frame when it has none (or fails)."""
        if not self._on_network_send:
            yield {
                "type": "error",
                "msg": "network messaging is not available on this build",
            }
            return
        try:
            frames = self._on_network_send(to, content, wait_seconds)
            if asyncio.iscoroutine(frames):
                frames = await frames
            if isinstance(frames, dict):
                yield frames
            elif hasattr(frames, "__aiter__"):
                async with contextlib.aclosing(frames):
                    async for frame in frames:
                        yield frame
            else:
                yield {
                    "type": "error",
                    "msg": "network send handler returned no result",
                }
        except Exception as exc:
            logger.debug(f"network_send callback error: {exc}")
            yield {"type": "error", "msg": "network send failed"}

    async def _get_context(self, lines: int) -> str:
        """Get recent context - override in plugin integration."""
        return ""

    def set_identity(self, identity_dict: Dict) -> None:
        """Set the identity dict used for get_status responses."""
        self._identity = identity_dict

    def _shutdown_target_matches(self, message: Dict[str, Any]) -> bool:
        """Reject a stale stop-all request before it reaches a replacement.

        Operator single-agent requests omit generation fields and keep their
        existing behavior. Caller-owned stop-all supplies all three fields;
        this socket instance must still be the exact selected Hub process.
        """
        keys = ("expected_agent_id", "expected_pid", "expected_started_at")
        supplied = tuple(key in message for key in keys)
        if not any(supplied):
            return True
        if not all(supplied):
            return False

        expected_agent_id = message.get("expected_agent_id")
        expected_pid = message.get("expected_pid")
        expected_started_at = message.get("expected_started_at")
        identity = self._identity_info
        if (
            not isinstance(expected_agent_id, str)
            or not expected_agent_id
            or type(expected_pid) is not int
            or expected_pid <= 0
            or type(expected_started_at) not in (int, float)
            or identity is None
        ):
            return False

        actual_agent_id = getattr(identity, "agent_id", None)
        actual_pid = getattr(identity, "pid", None)
        actual_started_at = getattr(identity, "started_at", None)
        if (
            not isinstance(actual_agent_id, str)
            or not actual_agent_id
            or type(actual_pid) is not int
            or actual_pid <= 0
            or type(actual_started_at) not in (int, float)
        ):
            return False
        try:
            expected_start = float(expected_started_at)
            actual_start = float(actual_started_at)
        except (TypeError, ValueError, OverflowError):
            return False
        if not math.isfinite(expected_start) or not math.isfinite(actual_start):
            return False
        return (
            expected_agent_id == self.agent_id == actual_agent_id
            and expected_pid == actual_pid
            and expected_start == actual_start
        )

    def set_dns_auth(
        self,
        registry: Any,
        identity_manager: Any,
        require_auth: bool = False,
        local_designation: str = "",
    ) -> None:
        """Wire DNS registry + identity manager for Ed25519 handshake auth.

        Called by HubPlugin after DNS subsystem initializes.
        If require_auth is False, handshake is skipped (dev mode).
        """
        self._dns_registry = registry
        self._dns_identity = identity_manager
        self._auth_enabled = require_auth
        self._local_designation = local_designation
        if require_auth:
            logger.info("socket auth enabled (Ed25519 challenge-response)")
        else:
            logger.info("socket auth DISABLED (dev mode)")

    def enable_endpoint(self, host: str, port: int, ssl_ctx: Any = None) -> None:
        """Enable an off-box TCP/TLS listener sharing the same handler.

        Must be called BEFORE ``start()`` so the listener binds. Remote
        connections are always required to complete the Ed25519 handshake
        (the local-socket ``require_auth`` setting does not relax this);
        the handshake still needs ``set_dns_auth()`` to have wired the
        registry + identity manager.
        """
        self._tcp_host = host
        self._tcp_port = port
        self._tcp_ssl = ssl_ctx
        logger.info(
            "endpoint configured: %s:%s [%s]",
            host,
            port,
            "TLS" if ssl_ctx is not None else "plaintext",
        )

    @property
    def shutdown_requested(self) -> bool:
        """Whether a remote shutdown has been requested."""
        return self._shutdown_requested

    async def _stream_to_attacher(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        client_id: str,
        mode: str,
        sub_queue: Any | None = None,
        sender: str | None = None,
        operator: bool = False,
        rpc_caller_context: Any | None = None,
        initial_snapshot: list[dict[str, Any]] | None = None,
    ) -> None:
        """Persistent streaming loop for an attached client.

        Streams display events from DisplayTap to the attacher.
        Optionally accepts input from the attacher (interactive mode).
        """
        import queue as queue_mod

        if self._display_tap is None:
            return
        if sub_queue is None:
            sub_queue = self._display_tap.subscribe(
                client_id, detach_on_overflow=True
            )

        # Display frames use bounded per-connection queues. RPC replies bypass
        # them and append their complete frame while display drain is pending.
        # Reconnect supplies a snapshot if either display queue overflows.
        display_queue: asyncio.Queue[bytes] = asyncio.Queue(
            maxsize=MAX_ATTACHED_DISPLAY_QUEUE
        )
        writer_ready = asyncio.Event()
        display_overflow = asyncio.Event()
        snapshot = initial_snapshot or []
        snapshot_seqs = frozenset(
            seq
            for event in snapshot
            if isinstance(event, dict)
            and isinstance((seq := event.get("seq")), int)
        )

        async def _write_frame(frame: bytes) -> None:
            # write() appends one complete NDJSON frame synchronously. No lock
            # is held during drain(), so an RPC reply can follow a stalled
            # display frame without waiting for its flow-control drain.
            writer.write(frame)
            await writer.drain()

        async def _send_events():
            # DisplayTap is thread-safe and publish() may run outside asyncio.
            # Feed one bounded async queue; never write on the socket here.
            def _get_event():
                try:
                    return sub_queue.get(timeout=5.0)
                except queue_mod.Empty:
                    return None

            try:
                while True:
                    try:
                        event = await asyncio.to_thread(_get_event)
                    except Exception:
                        # The to_thread executor itself failed (e.g. default
                        # executor torn down while the owning process is
                        # dying). Never let a transient executor failure kill
                        # a live attach stream: retry after a short backoff.
                        # A genuinely dead client is still detected by the
                        # recv side and by write errors on the next drained
                        # event. CancelledError is not swallowed: it derives
                        # from BaseException in 3.8+ and passes through.
                        await asyncio.sleep(0.5)
                        continue

                    if getattr(sub_queue, "overflowed", False):
                        logger.warning(
                            "Detached attach %s: DisplayTap subscriber overflow",
                            client_id,
                        )
                        display_overflow.set()
                        writer_ready.set()
                        return

                    if event is None:
                        # The writer owns heartbeats while this feeder waits.
                        continue

                    # Queued before a /resume or new session: not for this window.
                    if not isinstance(event, dict) or not self._display_tap.in_live_conversation(event):
                        continue
                    seq = event.get("seq")
                    if isinstance(seq, int) and seq in snapshot_seqs:
                        continue

                    frame = (json.dumps(event, default=str) + "\n").encode("utf-8")
                    try:
                        display_queue.put_nowait(frame)
                        writer_ready.set()
                    except asyncio.QueueFull:
                        # The client must reconnect for the retained snapshot;
                        # continuing would silently omit chat output.
                        logger.warning(
                            "Detached attach %s: socket display queue overflow",
                            client_id,
                        )
                        display_overflow.set()
                        writer_ready.set()
                        return
            except (ConnectionError, BrokenPipeError, OSError):
                pass

        async def _write_display():
            snapshot_index = 0
            try:
                while True:
                    if display_overflow.is_set():
                        return

                    frame: bytes | None = None
                    while snapshot_index < len(snapshot):
                        event = snapshot[snapshot_index]
                        snapshot_index += 1
                        if self._display_tap.in_live_conversation(event):
                            frame = (
                                json.dumps(event, default=str) + "\n"
                            ).encode("utf-8")
                            break
                    if frame is None:
                        try:
                            frame = display_queue.get_nowait()
                        except asyncio.QueueEmpty:
                            writer_ready.clear()
                            if (
                                display_queue.qsize()
                                or snapshot_index < len(snapshot)
                                or display_overflow.is_set()
                            ):
                                continue
                            try:
                                await asyncio.wait_for(
                                    writer_ready.wait(), timeout=5.0
                                )
                            except TimeoutError:
                                frame = b'{"type":"heartbeat"}\n'
                            else:
                                continue

                    if frame is None:
                        continue
                    await _write_frame(frame)
            except (ConnectionError, BrokenPipeError, OSError):
                return

        async def _recv_input():
            work_tasks: set[asyncio.Task[Any]] = set()
            regular_tasks: set[asyncio.Task[Any]] = set()
            turn_tasks: set[asyncio.Task[Any]] = set()
            reserved_cancel_tasks: set[asyncio.Task[Any]] = set()
            ordered_tail: asyncio.Task[Any] | None = None
            urgent_reply_count = 0

            def _write_urgent_frame(frame: bytes) -> None:
                nonlocal urgent_reply_count
                if urgent_reply_count >= MAX_ATTACHED_OVERLOAD_REPLIES:
                    logger.warning(
                        "Detached attach %s: too many overload frames", client_id
                    )
                    writer.close()
                    return
                urgent_reply_count += 1
                writer.write(frame)

            def _reply_overloaded(msg: dict[str, Any]) -> None:
                reply = {
                    "action": "rpc_reply",
                    "request_id": msg.get("request_id", ""),
                    "error": "attached RPC task limit reached",
                    "error_kind": "handler",
                }
                _write_urgent_frame(
                    (json.dumps(reply, default=str) + "\n").encode()
                )

            def _track_work(
                factory: Callable[[], Any],
                *,
                name: str,
                ordered: bool,
                cancellation: bool = False,
                rpc_message: dict[str, Any] | None = None,
            ) -> asyncio.Task[Any] | None:
                nonlocal ordered_tail
                extra_cancel_slot = cancellation and (
                    len(turn_tasks) >= MAX_ATTACHED_TURN_TASKS
                    or len(work_tasks)
                    >= MAX_ATTACHED_RPC_TASKS + MAX_ATTACHED_TURN_TASKS
                )
                if (
                    len(work_tasks)
                    >= MAX_ATTACHED_RPC_TASKS
                    + MAX_ATTACHED_TURN_TASKS
                    + MAX_ATTACHED_CANCEL_RESERVE
                    or (
                        not ordered
                        and len(regular_tasks) >= MAX_ATTACHED_RPC_TASKS
                    )
                    or (
                        ordered
                        and len(turn_tasks) >= MAX_ATTACHED_TURN_TASKS
                        and not extra_cancel_slot
                    )
                    or (extra_cancel_slot and reserved_cancel_tasks)
                    or (
                        len(work_tasks)
                        >= MAX_ATTACHED_RPC_TASKS + MAX_ATTACHED_TURN_TASKS
                        and not extra_cancel_slot
                    )
                ):
                    if rpc_message is not None:
                        _reply_overloaded(rpc_message)
                    else:
                        logger.warning(
                            "Rejected interactive input from %s: turn task limit reached",
                            client_id,
                        )
                        _write_urgent_frame(
                            b'{"type":"error","msg":"interactive input queue is full"}\n'
                        )
                    return None

                previous = ordered_tail if ordered else None

                async def _run() -> None:
                    if previous is not None:
                        # wait, not await: its cancellation must not end the lane
                        await asyncio.wait({previous})
                    await factory()

                task = asyncio.create_task(
                    _run(),
                    name=f"attached-rpc:{client_id}:{name}"
                    if rpc_message is not None
                    else f"attached-input:{client_id}",
                )
                work_tasks.add(task)
                if ordered:
                    turn_tasks.add(task)
                    ordered_tail = task
                else:
                    regular_tasks.add(task)
                if extra_cancel_slot:
                    reserved_cancel_tasks.add(task)

                def _task_done(done: asyncio.Task[Any]) -> None:
                    work_tasks.discard(done)
                    regular_tasks.discard(done)
                    turn_tasks.discard(done)
                    reserved_cancel_tasks.discard(done)
                    try:
                        error = done.exception()
                    except asyncio.CancelledError:
                        return
                    if error is not None:
                        logger.debug(
                            "attached task %s failed: %s",
                            done.get_name(),
                            type(error).__name__,
                        )

                task.add_done_callback(_task_done)
                return task

            async def _run_rpc(msg: dict[str, Any]) -> None:
                if self._rpc_server is None:
                    line = json.dumps(
                        {
                            "action": "rpc_reply",
                            "request_id": msg.get("request_id", ""),
                            "error": "rpc server not initialized",
                            "error_kind": "handler",
                        },
                        default=str,
                    ) + "\n"
                else:
                    try:
                        line = await self._rpc_server.handle_wire_line(
                            msg, caller_context=rpc_caller_context
                        )
                    except Exception as exc:
                        logger.warning(
                            "rpc request failed on attached connection: %s",
                            exc,
                            exc_info=True,
                        )
                        line = json.dumps(
                            {
                                "action": "rpc_reply",
                                "request_id": msg.get("request_id", ""),
                                "error": repr(exc),
                                "error_kind": "handler",
                            },
                            default=str,
                        ) + "\n"
                try:
                    await _write_frame(line.encode("utf-8"))
                except (ConnectionError, BrokenPipeError, OSError):
                    return

            async def _inject_input(msg: dict[str, Any]) -> None:
                text = msg.get("text", "")
                if not text or self._on_input_inject is None:
                    return
                try:
                    callback = self._on_input_inject
                    context = {
                        "request_id": msg.get("request_id"),
                        "thread_id": msg.get("thread_id"),
                        "sender": sender,
                        "operator": operator,
                    }
                    try:
                        signature = inspect.signature(callback)
                        context_names = {
                            "request_id",
                            "thread_id",
                            "sender",
                            "operator",
                        }
                        accepts_context = any(
                            parameter.kind == inspect.Parameter.VAR_KEYWORD
                            or (
                                name in context_names
                                and parameter.kind
                                in {
                                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                                    inspect.Parameter.KEYWORD_ONLY,
                                }
                            )
                            for name, parameter in signature.parameters.items()
                        )
                    except (TypeError, ValueError):
                        accepts_context = False
                    if accepts_context:
                        has_var_kwargs = any(
                            parameter.kind == inspect.Parameter.VAR_KEYWORD
                            for parameter in signature.parameters.values()
                        )
                        callback_context = (
                            context
                            if has_var_kwargs
                            else {
                                name: value
                                for name, value in context.items()
                                if name in signature.parameters
                            }
                        )
                        result = callback(text, **callback_context)
                    else:
                        result = callback(text)
                    if asyncio.iscoroutine(result):
                        await result
                except Exception as exc:
                    logger.debug("Input inject error: %s", exc)

            try:
                while True:
                    try:
                        data = await reader.readline()
                    except ValueError:
                        # Line over the read limit. asyncio already discarded
                        # it; drop the frame, not the attached session.
                        logger.warning("Dropped oversized frame from %s", client_id)
                        continue
                    if not data:
                        break
                    try:
                        msg = json.loads(data.decode().strip())
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        continue
                    if not isinstance(msg, dict):
                        continue

                    # RPC request on attached connection - dispatch to
                    # RpcServer. Must be checked before the msg_type branches
                    # because rpc frames use "action", not "type".
                    if msg.get("action") == "rpc_request":
                        method = msg.get("method")
                        ordered = (
                            isinstance(method, str)
                            and method in ORDERED_ATTACHED_RPC_METHODS
                        )
                        is_cancel = method == "state.cancel_current_request"
                        _track_work(
                            lambda msg=msg: _run_rpc(msg),
                            name=str(method or "unknown"),
                            ordered=ordered,
                            cancellation=is_cancel,
                            rpc_message=msg,
                        )
                        continue

                    msg_type = msg.get("type", "")
                    if msg_type == "detach":
                        break
                    elif msg_type == "input" and mode == "interactive":
                        if msg.get("text") and self._on_input_inject:
                            _track_work(
                                lambda msg=msg: _inject_input(msg),
                                name="interactive-input",
                                ordered=True,
                            )
            except (ConnectionError, BrokenPipeError, OSError):
                pass
            else:
                # The client left. Turn requests it already sent still take
                # effect, in order; other requests end with the connection.
                if turn_tasks:
                    await asyncio.wait(tuple(turn_tasks))
            finally:
                pending = tuple(work_tasks)
                for task in pending:
                    if not task.done():
                        task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

        send_task = asyncio.create_task(
            _send_events(), name=f"attached-display:{client_id}"
        )
        recv_task = asyncio.create_task(
            _recv_input(), name=f"attached-input-reader:{client_id}"
        )
        write_task = asyncio.create_task(
            _write_display(), name=f"attached-writer:{client_id}"
        )

        try:
            await asyncio.wait(
                [send_task, recv_task, write_task],
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            # Always stop both child loops, including when this stream task is
            # cancelled externally (for example during server shutdown). A
            # normal detach cancels the still-running sender; cancellation of
            # this coroutine must do the same or the sender leaks indefinitely.
            for task in (send_task, recv_task, write_task):
                if not task.done():
                    task.cancel()
            # Cancelling to_thread does not stop the queue.get already running
            # in the executor. Wake it so detach/shutdown need not wait for the
            # five-second heartbeat timeout when the event loop closes.
            try:
                sub_queue.put_nowait(None)
            except queue_mod.Full:
                pass  # A full queue already has something to wake the reader.
            await asyncio.gather(
                send_task, recv_task, write_task, return_exceptions=True
            )
            if self._display_tap is not None:
                self._display_tap.unsubscribe(client_id)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            logger.info(f"Attacher {client_id} disconnected")

    async def stop(self) -> None:
        """Stop the socket server."""
        listeners: list[asyncio.AbstractServer] = []
        if self._tcp_server:
            self._tcp_server.close()
            listeners.append(self._tcp_server)
            self._tcp_server = None
        if self._endpoint is not None:  # Windows: also removes the endpoint file
            self._endpoint.close()
            self._endpoint = None
        if self._server:
            self._server.close()
            listeners.append(self._server)
            self._server = None

        # Closing a listening server leaves accepted connections alive. Close
        # their transports, give handlers a short chance to finish naturally,
        # then cancel anything still blocked before callers tear down the loop.
        writers = tuple(self._connection_writers)
        for writer in writers:
            writer.close()
        tasks = tuple(self._connection_tasks)
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=1.0)
            if pending:
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
        self._connection_tasks.difference_update(tasks)
        self._connection_writers.difference_update(writers)

        for listener in listeners:
            try:
                await asyncio.wait_for(listener.wait_closed(), timeout=1.0)
            except Exception:
                pass

        if self.socket_path_matches_bound_socket():
            try:
                self.socket_path.unlink()
            except OSError:
                pass
        self._socket_identity = None
        logger.info("Agent socket stopped")


class AgentMessenger:
    """Send messages to other agents via their sockets."""

    @staticmethod
    async def do_client_handshake(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        identity_manager: Any,
        designation: str,
        timeout: float = 10.0,
    ) -> bool:
        """Client side of the Ed25519 challenge-response handshake.

        Called after opening a connection to a peer's socket server.
        Waits for auth_challenge, signs the nonce, sends auth_response.

        Returns True if authenticated, False if rejected.
        If no challenge arrives (peer doesn't require auth), returns True.
        """
        try:
            # Read server greeting — should be auth_challenge or a normal ack
            greeting_line = await asyncio.wait_for(reader.readline(), timeout=timeout)
        except asyncio.TimeoutError:
            logger.debug("client handshake: timeout waiting for server greeting")
            return False

        if not greeting_line:
            return False

        try:
            greeting = json.loads(greeting_line.decode().strip())
        except (json.JSONDecodeError, UnicodeDecodeError):
            # Not JSON — peer doesn't speak handshake protocol, allow
            return True

        gtype = greeting.get("type", "")

        # If this isn't a challenge, the server doesn't require auth
        if gtype != "auth_challenge":
            # It's a normal response (ack, pong, etc) — auth not required
            # Caller should handle this line as normal protocol
            return True

        nonce = greeting.get("nonce", "")
        if not nonce:
            logger.warning("client handshake: challenge missing nonce")
            return False

        # Sign the nonce with our private key
        nonce_bytes = nonce.encode("utf-8")
        try:
            signature = identity_manager.sign_message(designation, nonce_bytes)
        except (ValueError, Exception) as e:
            logger.warning(f"client handshake: signing failed: {e}")
            return False

        # Send auth_response
        auth_resp = (
            json.dumps(
                {
                    "type": "auth_response",
                    "designation": designation,
                    "signature": signature,
                }
            )
            + "\n"
        )
        writer.write(auth_resp.encode())
        await writer.drain()

        # Wait for auth_ok or auth_rejected
        try:
            result_line = await asyncio.wait_for(reader.readline(), timeout=timeout)
        except asyncio.TimeoutError:
            logger.debug("client handshake: timeout waiting for auth result")
            return False

        if not result_line:
            return False

        try:
            result = json.loads(result_line.decode().strip())
        except (json.JSONDecodeError, UnicodeDecodeError):
            return False

        if result.get("type") == "auth_ok":
            logger.debug(f"client handshake: authenticated as '{designation}'")
            return True

        # auth_rejected or anything else
        reason = result.get("reason", "unknown")
        logger.warning(f"client handshake: rejected for '{designation}': {reason}")
        return False

    @staticmethod
    async def do_remote_client_handshake(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        identity_manager: Any,
        designation: str,
        expected_server_designation: str,
        expected_server_public_key: str,
        timeout: float = 10.0,
    ) -> bool:
        """Complete mutual v2 auth against a pre-pinned server key.

        Unlike the local Unix handshake, every remote greeting must be a
        valid signed v2 challenge. A malformed, legacy, or ordinary greeting
        is a hard failure before the client sends its designation.
        """
        if (
            not _valid_remote_designation(designation)
            or not _valid_remote_designation(expected_server_designation)
            or not _valid_ed25519_key_hex(expected_server_public_key)
        ):
            return False

        try:
            greeting_line = await asyncio.wait_for(reader.readline(), timeout=timeout)
        except (asyncio.TimeoutError, ValueError, asyncio.LimitOverrunError):
            return False
        if (
            not greeting_line
            or len(greeting_line) > REMOTE_HANDSHAKE_MAX_LINE_BYTES
            or not greeting_line.endswith(b"\n")
        ):
            return False
        try:
            greeting = json.loads(greeting_line.decode("utf-8").strip())
        except (json.JSONDecodeError, UnicodeDecodeError):
            return False
        if (
            not isinstance(greeting, dict)
            or set(greeting) != {"type", "version", "designation", "nonce", "signature"}
            or greeting.get("type") != "auth_challenge"
            or greeting.get("version") != REMOTE_AUTH_VERSION
            or greeting.get("designation") != expected_server_designation
        ):
            return False

        server_nonce = greeting.get("nonce")
        server_signature = greeting.get("signature")
        if (
            not isinstance(server_nonce, str)
            or not REMOTE_AUTH_NONCE_RE.fullmatch(server_nonce)
            or not isinstance(server_signature, str)
            or not REMOTE_AUTH_SIGNATURE_RE.fullmatch(server_signature)
        ):
            return False

        challenge = _remote_auth_bytes(
            "server_challenge", expected_server_designation, server_nonce
        )
        if not identity_manager.verify_signature(
            expected_server_public_key, challenge, server_signature
        ):
            return False

        client_nonce = secrets.token_hex(32)
        transcript = _remote_auth_bytes(
            "client_response",
            expected_server_designation,
            designation,
            server_nonce,
            client_nonce,
        )
        try:
            client_signature = identity_manager.sign_message(designation, transcript)
        except Exception:
            return False
        response = {
            "type": "auth_response",
            "version": REMOTE_AUTH_VERSION,
            "designation": designation,
            "client_nonce": client_nonce,
            "signature": client_signature,
        }
        writer.write((json.dumps(response, separators=(",", ":")) + "\n").encode())
        await writer.drain()

        try:
            result_line = await asyncio.wait_for(reader.readline(), timeout=timeout)
        except (asyncio.TimeoutError, ValueError, asyncio.LimitOverrunError):
            return False
        if (
            not result_line
            or len(result_line) > REMOTE_HANDSHAKE_MAX_LINE_BYTES
            or not result_line.endswith(b"\n")
        ):
            return False
        try:
            result = json.loads(result_line.decode("utf-8").strip())
        except (json.JSONDecodeError, UnicodeDecodeError):
            return False
        if (
            not isinstance(result, dict)
            or set(result) != {"type", "version", "designation", "signature"}
            or result.get("type") != "auth_ok"
            or result.get("version") != REMOTE_AUTH_VERSION
            or result.get("designation") != expected_server_designation
        ):
            return False
        final_signature = result.get("signature")
        if not isinstance(
            final_signature, str
        ) or not REMOTE_AUTH_SIGNATURE_RE.fullmatch(final_signature):
            return False
        server_proof = _remote_auth_bytes(
            "server_response",
            expected_server_designation,
            designation,
            server_nonce,
            client_nonce,
        )
        return identity_manager.verify_signature(
            expected_server_public_key, server_proof, final_signature
        )

    @staticmethod
    async def _open(
        target: str,
        *,
        timeout: float,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
    ):
        """Open a connection to a peer (unix socket path OR endpoint URI).

        ``target`` is a unix socket path, or a remote endpoint URI
        (``wss://host:port`` / ``ws://`` / ``a2a://``). For remote targets —
        or whenever ``auth`` is supplied and the peer challenges — the
        Ed25519 client handshake runs first, leaving the stream positioned
        for normal protocol traffic.

        ``auth`` is ``{"identity_manager": IdentityManager,
        "designation": str, "require_auth"?: bool, "tls_ca"?: str}``. When
        ``auth`` is None and ``target`` is a unix path, behavior is identical
        to a plain ``open_unix_connection`` — existing local callers unchanged.

        Returns ``(reader, writer)``. Raises on connect/handshake failure.
        """
        from .dns.endpoint import (
            build_client_ssl_context,
            is_remote_uri,
            parse_endpoint_uri,
            uri_is_tls,
        )

        remote = is_remote_uri(target)
        if remote and (
            not isinstance(auth, dict)
            or not _valid_remote_designation(auth.get("designation"))
            or not _valid_remote_designation(auth.get("expected_server_designation"))
            or not _valid_ed25519_key_hex(auth.get("expected_server_public_key"))
            or auth.get("identity_manager") is None
        ):
            raise ConnectionError("remote endpoint requires pinned identity auth")
        if remote:
            parsed = parse_endpoint_uri(target)
            if parsed is None:
                raise ValueError(f"invalid endpoint URI: {target}")
            host, port = parsed
            ctx = ssl_ctx
            if ctx is None and uri_is_tls(target):
                ca = auth.get("tls_ca", "") if auth else ""
                ctx = build_client_ssl_context(ca)
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port, ssl=ctx),
                timeout=timeout,
            )
        elif os.name == "nt":
            # ``target`` is an endpoint file naming a loopback port; local_ipc checks
            # it is ours and runs the handshake (#268).
            from kollabor_config import local_ipc

            reader, writer = await asyncio.wait_for(
                local_ipc.connect(target),
                timeout=timeout,
            )
        else:
            require_own_socket(target)
            reader, writer = await asyncio.wait_for(
                asyncio.open_unix_connection(target),
                timeout=timeout,
            )

        if remote:
            try:
                ok = await AgentMessenger.do_remote_client_handshake(
                    reader,
                    writer,
                    auth["identity_manager"],
                    auth["designation"],
                    auth["expected_server_designation"],
                    auth["expected_server_public_key"],
                    timeout=timeout,
                )
            except Exception:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass
                raise
            if not ok:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass
                raise ConnectionError(
                    f"remote endpoint authentication failed for {target}"
                )
        elif auth is not None and auth.get("require_auth"):
            # Preserve the legacy, same-host Unix behavior. Remote streams use
            # only the strict pinned v2 handshake above.
            ok = await AgentMessenger.do_client_handshake(
                reader,
                writer,
                auth["identity_manager"],
                auth["designation"],
                timeout=timeout,
            )
            if not ok:
                writer.close()
                raise ConnectionError(f"handshake failed for {target}")

        return reader, writer

    @staticmethod
    async def send_to_agent(
        target_socket: str,
        message: HubMessage,
        timeout: float = 5.0,
        *,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
    ) -> bool:
        """Send a message to an agent's socket or remote endpoint.

        ``target_socket`` may be a unix socket path or an endpoint URI.
        Pass ``auth`` to authenticate over a remote / auth-required peer.
        Returns True only if the receiver acked this message's id.
        """
        writer = None
        try:
            reader, writer = await AgentMessenger._open(
                target_socket, timeout=timeout, auth=auth, ssl_ctx=ssl_ctx
            )

            msg_line = json.dumps(message.to_dict()) + "\n"
            writer.write(msg_line.encode())
            await writer.drain()

            # Wait for ack
            ack_line = await asyncio.wait_for(reader.readline(), timeout=timeout)

            if ack_line:
                ack = json.loads(ack_line.decode().strip())
                if isinstance(ack, dict):
                    # The receiver acks a message with its id once its handler
                    # returned. An ack naming another message confirms nothing
                    # here; an ack without an id is a control-plane frame's.
                    return ack.get("type") == "ack" and ack.get(
                        "id", message.id
                    ) == message.id
            return False

        except Exception as e:
            logger.debug(f"Send to {target_socket} failed: {e}")
            return False
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    async def send_turn_end(
        target_socket: str,
        *,
        thread_id: str,
        reply_to: str,
        replies: int,
        failed: bool,
        outcome: str,
        text: str,
        from_identity: str = "",
        timeout: float = 5.0,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
    ) -> bool:
        """Send a correlated terminal frame on a fresh authenticated connection."""
        if (
            not isinstance(thread_id, str)
            or not isinstance(reply_to, str)
            or not isinstance(replies, int)
            or isinstance(replies, bool)
            or replies < 0
            or not isinstance(failed, bool)
            or not isinstance(text, str)
            or not text.strip()
            or outcome not in {
                "end_turn", "cancelled", "refusal", "max_tokens",
                "max_turn_requests", "busy", "skipped", "timeout", "error",
            }
        ):
            return False
        writer = None
        try:
            reader, writer = await AgentMessenger._open(
                target_socket, timeout=timeout, auth=auth, ssl_ctx=ssl_ctx
            )
            payload = {
                "action": "turn_end",
                "thread_id": thread_id,
                "reply_to": reply_to,
                "from_identity": from_identity,
                "turn_end": {
                    "replies": replies,
                    "failed": failed,
                    "outcome": outcome,
                    "text": text,
                },
            }
            writer.write((json.dumps(payload, separators=(",", ":")) + "\n").encode())
            await writer.drain()
            line = await asyncio.wait_for(reader.readline(), timeout=timeout)
            response = json.loads(line.decode().strip()) if line else {}
            return isinstance(response, dict) and response.get("type") == "ack"
        except Exception:
            return False
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    async def ping_agent(
        socket_path: str,
        timeout: float = 3.0,
        *,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
    ) -> bool:
        """Ping an agent (unix socket or remote endpoint) to check liveness."""
        writer = None
        try:
            reader, writer = await AgentMessenger._open(
                socket_path, timeout=timeout, auth=auth, ssl_ctx=ssl_ctx
            )
            ping = json.dumps({"action": "ping"}) + "\n"
            writer.write(ping.encode())
            await writer.drain()

            resp_line = await asyncio.wait_for(reader.readline(), timeout=timeout)

            if resp_line:
                resp = json.loads(resp_line.decode().strip())
                if isinstance(resp, dict):
                    return resp.get("type") == "pong"
            return False
        except Exception:
            return False
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    async def request_context(
        socket_path: str,
        lines: int = 200,
        timeout: float = 5.0,
        *,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
    ) -> str:
        """Request recent context from an agent (unix socket or endpoint)."""
        lines = _coerce_line_count(lines, 200)
        writer = None
        try:
            reader, writer = await AgentMessenger._open(
                socket_path, timeout=timeout, auth=auth, ssl_ctx=ssl_ctx
            )
            req = json.dumps({"action": "get_context", "lines": lines}) + "\n"
            writer.write(req.encode())
            await writer.drain()

            resp_line = await asyncio.wait_for(reader.readline(), timeout=timeout)

            if resp_line:
                resp = json.loads(resp_line.decode().strip())
                if isinstance(resp, dict):
                    content = resp.get("content", "")
                    return content if isinstance(content, str) else ""
            return ""
        except Exception:
            return ""
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    async def request_output(
        socket_path: str,
        lines: int = 100,
        timeout: float = 5.0,
        *,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
    ) -> List[str]:
        """Request recent output lines from an agent (unix socket or endpoint)."""
        result, _error = await AgentMessenger.request_output_diagnostic(
            socket_path,
            lines=lines,
            timeout=timeout,
            auth=auth,
            ssl_ctx=ssl_ctx,
        )
        return result

    @staticmethod
    async def request_output_diagnostic(
        socket_path: str,
        lines: int = 100,
        timeout: float = 5.0,
        *,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
        capture_format: str = "terminal",
        max_chars: Optional[int] = None,
        cursor: Any = None,
    ) -> tuple[List[str], Optional[str]]:
        """Request output while distinguishing transport failure from empty output."""
        lines = _coerce_line_count(lines, 100)
        writer = None
        try:
            reader, writer = await AgentMessenger._open(
                socket_path, timeout=timeout, auth=auth, ssl_ctx=ssl_ctx
            )
            request = {"action": "get_output", "lines": lines}
            if capture_format != "terminal":
                request["format"] = capture_format
            if max_chars is not None:
                request["max_chars"] = max_chars
            if cursor is not None:
                request["cursor"] = cursor
            req = json.dumps(request) + "\n"
            writer.write(req.encode())
            await writer.drain()

            resp_line = await asyncio.wait_for(reader.readline(), timeout=timeout)

            if not resp_line:
                return [], "empty response"

            try:
                resp = json.loads(resp_line.decode().strip())
            except (UnicodeDecodeError, json.JSONDecodeError):
                return [], "invalid JSON response"

            if not isinstance(resp, dict):
                return [], "invalid response envelope"
            if resp.get("type") != "output":
                return [], f"unexpected response type: {resp.get('type')!r}"

            result = resp.get("lines", [])
            if not isinstance(result, list):
                return [], "output lines were not a list"
            return result, None
        except asyncio.TimeoutError:
            return [], f"timeout after {timeout:g}s"
        except Exception as exc:
            logger.debug("Output request failed for %s: %s", socket_path, exc)
            detail = str(exc).strip()
            if detail:
                return [], f"{type(exc).__name__}: {detail}"
            return [], type(exc).__name__
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    async def request_capture(
        socket_path: str,
        lines: int = 100,
        timeout: float = 5.0,
        *,
        capture_format: str = "json",
        max_chars: Optional[int] = None,
        cursor: Any = None,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
    ) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Request an opt-in structured/plain capture envelope."""
        writer = None
        try:
            reader, writer = await AgentMessenger._open(
                socket_path, timeout=timeout, auth=auth, ssl_ctx=ssl_ctx
            )
            request: Dict[str, Any] = {
                "action": "get_output",
                "lines": _coerce_line_count(lines, 100),
                "format": capture_format,
            }
            if max_chars is not None:
                request["max_chars"] = max_chars
            if cursor is not None:
                request["cursor"] = cursor
            writer.write((json.dumps(request) + "\n").encode())
            await writer.drain()
            raw = await asyncio.wait_for(reader.readline(), timeout=timeout)
            if not raw:
                return None, "empty response"
            response = json.loads(raw.decode().strip())
            if not isinstance(response, dict) or response.get("type") != "output":
                return None, "invalid output response"
            return response, None
        except asyncio.TimeoutError:
            return None, f"timeout after {timeout:g}s"
        except Exception as exc:
            return None, f"{type(exc).__name__}: {exc}"
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    async def request_status(
        socket_path: str,
        timeout: float = 3.0,
        *,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
    ) -> dict:
        """Request status from an agent (unix socket or remote endpoint)."""
        writer = None
        try:
            reader, writer = await AgentMessenger._open(
                socket_path, timeout=timeout, auth=auth, ssl_ctx=ssl_ctx
            )
            req = json.dumps({"action": "get_status"}) + "\n"
            writer.write(req.encode())
            await writer.drain()

            resp_line = await asyncio.wait_for(reader.readline(), timeout=timeout)

            if resp_line:
                resp = json.loads(resp_line.decode().strip())
                if isinstance(resp, dict) and resp.get("type") == "status":
                    return resp
            return {}
        except Exception:
            return {}
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    async def request_network_status(
        socket_path: str,
        timeout: float = 5.0,
        *,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
    ) -> Optional[dict]:
        """Ask a local agent's daemon for the network section.

        docs/specs/agent-network-simple-flow.md, CLI bullet: `kollab --hub
        status` merges this into the local rows. Returns None on any
        transport failure or malformed response -- callers print
        "network: not connected" in that case.
        """
        writer = None
        try:
            reader, writer = await AgentMessenger._open(
                socket_path, timeout=timeout, auth=auth, ssl_ctx=ssl_ctx
            )
            req = json.dumps({"action": "network_status"}) + "\n"
            writer.write(req.encode())
            await writer.drain()

            resp_line = await asyncio.wait_for(reader.readline(), timeout=timeout)

            if resp_line:
                resp = json.loads(resp_line.decode().strip())
                if isinstance(resp, dict) and resp.get("type") == "network_status":
                    return resp
            return None
        except Exception as exc:
            logger.debug("network_status request failed for %s: %s", socket_path, exc)
            return None
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    async def request_health_status(
        socket_path: str,
        timeout: float = 3.0,
        *,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
    ) -> Optional[dict]:
        """Ask a local agent for its supervisor and dispatch-failure lines.

        Issue #283: `kollab --hub status` prints the same handoff health
        sections `/hub status` shows in that agent. Returns None on any
        transport failure or malformed response -- the caller prints nothing
        extra in that case.
        """
        writer = None
        try:
            reader, writer = await AgentMessenger._open(
                socket_path, timeout=timeout, auth=auth, ssl_ctx=ssl_ctx
            )
            req = json.dumps({"action": "health_status"}) + "\n"
            writer.write(req.encode())
            await writer.drain()

            resp_line = await asyncio.wait_for(reader.readline(), timeout=timeout)

            if resp_line:
                resp = json.loads(resp_line.decode().strip())
                if isinstance(resp, dict) and resp.get("type") == "health_status":
                    return resp
            return None
        except Exception as exc:
            logger.debug("health_status request failed for %s: %s", socket_path, exc)
            return None
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    async def request_connect_proxy(
        socket_path: str,
        op: str,
        args: Optional[Dict[str, Any]] = None,
        timeout: float = 20.0,
    ) -> Any:
        """Run one /connect operation in the daemon that owns the relay.

        Raises on any transport failure so the caller can fall back.
        """
        writer = None
        try:
            reader, writer = await AgentMessenger._open(socket_path, timeout=timeout)
            req = json.dumps({"action": "connect_proxy", "op": op, "args": args or {}})
            writer.write((req + "\n").encode())
            await writer.drain()
            line = await asyncio.wait_for(reader.readline(), timeout=timeout)
            resp = json.loads(line.decode().strip()) if line else {}
            if not isinstance(resp, dict) or "result" not in resp:
                raise RuntimeError("connect proxy failed")
            return resp["result"]
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    async def request_network_send(
        socket_path: str,
        handle: str,
        content: str,
        wait_seconds: int = 600,
        *,
        on_reply: Optional[Callable[[dict], Any]] = None,
        connect_timeout: float = 5.0,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
    ) -> dict:
        """Ask a local agent's daemon to deliver to agent@device and wait.

        docs/specs/agent-network-simple-flow.md, CLI bullet: `kollab --hub
        msg agent@device text`. The daemon holds the connection open while
        it waits, streaming a `network_reply` frame for every reply on the
        request's thread; each is handed to ``on_reply`` as it arrives. The
        wait ends with one terminal frame, returned as-is (`network_done` when
        the far agent's turn ended, `network_timeout`, `network_sent`, or
        `error`); a transport failure is normalized to `{"type": "error",
        "msg": ...}` so callers have one shape to check.
        """
        wait_seconds = _coerce_wait_seconds(wait_seconds, 600)
        writer = None
        try:
            reader, writer = await AgentMessenger._open(
                socket_path, timeout=connect_timeout, auth=auth, ssl_ctx=ssl_ctx
            )
            req = (
                json.dumps(
                    {
                        "action": "network_send",
                        "to": handle,
                        "content": content,
                        "wait_seconds": wait_seconds,
                    }
                )
                + "\n"
            )
            writer.write(req.encode())
            await writer.drain()

            # The daemon enforces wait_seconds; this deadline only covers a
            # daemon that stops answering, with slack for the final frame.
            deadline = time.monotonic() + wait_seconds + connect_timeout + 5.0
            while True:
                resp_line = await asyncio.wait_for(
                    reader.readline(), timeout=max(0.0, deadline - time.monotonic())
                )
                if not resp_line:
                    return {"type": "error", "msg": "empty response"}
                resp = json.loads(resp_line.decode().strip())
                if not isinstance(resp, dict):
                    return {"type": "error", "msg": "invalid response envelope"}
                if resp.get("type") != "network_reply":
                    return resp
                if on_reply is not None:
                    on_reply(resp)
        except asyncio.TimeoutError:
            return {"type": "error", "msg": "timed out waiting for the daemon"}
        except Exception as exc:
            logger.debug("network_send request failed for %s: %s", socket_path, exc)
            return {"type": "error", "msg": str(exc) or type(exc).__name__}
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    async def request_network_attach(
        socket_path: str, handle: str, *, timeout: float = 60.0, quiet: bool = False
    ) -> dict:
        """Ask a local agent's daemon to open agent@device through the network.

        ``quiet`` is a capture: the far device posts no open/close line.

        Answers ``{"type": "network_attach", "socket_path": ...}``, a one-shot
        socket to attach on like any agent socket, ``{"type": "error",
        "msg": ...}`` saying why not (the far device's own words when it
        refused), or ``{"type": "timeout"}`` when the agent asked never
        answered: the far device's wait is bounded inside it, so the silence
        is this agent's.
        """
        writer = None
        try:
            reader, writer = await AgentMessenger._open(socket_path, timeout=5.0)
            request = {"action": "network_attach", "to": handle}
            if quiet:
                request["quiet"] = True
            writer.write((json.dumps(request) + "\n").encode())
            await writer.drain()
            line = await asyncio.wait_for(reader.readline(), timeout=timeout)
            reply = json.loads(line.decode().strip()) if line else None
            if not isinstance(reply, dict):
                return {"type": "error", "msg": "the agent did not answer"}
            return reply
        except asyncio.TimeoutError:
            return {"type": "timeout"}
        except Exception as exc:
            logger.debug("network_attach request failed for %s: %s", socket_path, exc)
            return {"type": "error", "msg": str(exc) or type(exc).__name__}
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    def shutdown_generation(agent_id: Any, pid: Any, started_at: Any) -> Dict[str, Any]:
        """``signal_shutdown`` keywords naming one selected process generation,
        or none when the record cannot name a whole one (an unbound request,
        which a replacement process would also accept, #1408)."""
        try:
            whole = (
                isinstance(agent_id, str)
                and bool(agent_id)
                and type(pid) is int
                and pid > 0
                and type(started_at) in (int, float)
                and math.isfinite(float(started_at))
            )
        except (TypeError, ValueError, OverflowError):
            whole = False
        if not whole:
            return {}
        return {
            "expected_agent_id": agent_id,
            "expected_pid": pid,
            "expected_started_at": started_at,
        }

    @staticmethod
    async def signal_shutdown(
        socket_path: str,
        reason: str = "",
        timeout: float = 3.0,
        *,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
        expected_agent_id: Optional[str] = None,
        expected_pid: Optional[int] = None,
        expected_started_at: Optional[float] = None,
        generation_check: bool = True,
    ) -> bool:
        """Signal graceful shutdown; optionally skip the separate generation-check action.

        With ``generation_check=False``, a receiver can validate the expected
        generation on the legacy ``shutdown`` action itself.
        """
        writer = None
        try:
            target = (expected_agent_id, expected_pid, expected_started_at)
            if any(value is not None for value in target) and (
                not isinstance(expected_agent_id, str)
                or not expected_agent_id
                or type(expected_pid) is not int
                or expected_pid <= 0
                or type(expected_started_at) not in (int, float)
            ):
                return False
            if any(value is not None for value in target):
                try:
                    if not math.isfinite(float(expected_started_at)):
                        return False
                except (TypeError, ValueError, OverflowError):
                    return False
            reader, writer = await AgentMessenger._open(
                socket_path, timeout=timeout, auth=auth, ssl_ctx=ssl_ctx
            )
            generation = {}
            if expected_agent_id is not None:
                generation = {
                    "expected_agent_id": expected_agent_id,
                    "expected_pid": expected_pid,
                    "expected_started_at": expected_started_at,
                }
                if generation_check:
                    check = {
                        "action": "shutdown_generation_check",
                        **generation,
                    }
                    writer.write((json.dumps(check) + "\n").encode())
                    await writer.drain()
                    check_line = await asyncio.wait_for(reader.readline(), timeout=timeout)
                    if not check_line:
                        return False
                    check_response = json.loads(check_line.decode().strip())
                    if (
                        not isinstance(check_response, dict)
                        or check_response.get("type") != "generation_ok"
                        or check_response.get("agent_id") != expected_agent_id
                        or check_response.get("pid") != expected_pid
                        or type(check_response.get("pid")) is not int
                        or type(check_response.get("started_at")) not in (int, float)
                    ):
                        return False
                    try:
                        if float(check_response["started_at"]) != float(
                            expected_started_at
                        ):
                            return False
                    except (TypeError, ValueError, OverflowError):
                        return False
            request = {"action": "shutdown", "reason": reason}
            request.update(generation)
            req = json.dumps(request) + "\n"
            writer.write(req.encode())
            await writer.drain()

            resp_line = await asyncio.wait_for(reader.readline(), timeout=timeout)

            if resp_line:
                resp = json.loads(resp_line.decode().strip())
                if isinstance(resp, dict):
                    return resp.get("type") == "ack"
            return False
        except Exception:
            return False
        finally:
            if writer:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
                except Exception:
                    pass

    @staticmethod
    async def subscribe(
        socket_path: str,
        timeout: float = 5.0,
        *,
        auth: Optional[Dict[str, Any]] = None,
        ssl_ctx: Any = None,
    ) -> dict:
        """Subscribe to an agent's output stream (unix or remote). Returns ack dict."""
        try:
            reader, writer = await AgentMessenger._open(
                socket_path, timeout=timeout, auth=auth, ssl_ctx=ssl_ctx
            )
            req = json.dumps({"action": "subscribe"}) + "\n"
            writer.write(req.encode())
            await writer.drain()

            resp_line = await asyncio.wait_for(reader.readline(), timeout=timeout)
            writer.close()
            await writer.wait_closed()

            if resp_line:
                resp = json.loads(resp_line.decode().strip())
                if isinstance(resp, dict):
                    return resp
            return {}
        except Exception:
            return {}

    @staticmethod
    async def send_to_file(target_agent_id: str, message: HubMessage) -> bool:
        """Fallback: write message to agent's filesystem mailbox.

        Ordinary traffic is written and pruned to INBOX_MAX_SIZE entries
        (oldest first). Durable task controls are admitted under the shared
        mailbox root lock up to INBOX_MAX_CONTROLS; a full mailbox raises
        ``InboxCapacityError`` without evicting accepted controls. Retrying an
        identical durable message ID is idempotent. Storage failures propagate
        so callers cannot report an unpersisted message as queued.

        Returns True when the message is durably admitted, including an
        idempotent retry. Capacity exhaustion and storage errors are explicit.
        """
        if _validated_mailbox_timestamp(message.to_dict()) is None:
            raise ValueError("Cannot write mailbox message with invalid timestamp")
        messages_dir = get_messages_dir()
        messages_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        msg_dir = messages_dir / target_agent_id
        with locked_file(messages_dir / ".delivery.lock", private=True):
            msg_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = message.to_dict()

            if _is_durable_control(payload):
                retained_count = 0
                for path in msg_dir.glob("*.json"):
                    existing = _read_mailbox_record(path)
                    if (
                        existing is None
                        or _is_durable_control(existing)
                        or existing.get("_mailbox_delivery_uncertain") is True
                    ):
                        retained_count += 1
                    if existing is not None and existing.get("id") == message.id:
                        if not _same_durable_payload(existing, payload):
                            raise InboxMessageIdConflictError(
                                "durable message ID already exists with different content"
                            )
                        return True

                if retained_count >= INBOX_MAX_CONTROLS:
                    logger.warning(
                        "Durable mailbox full for %r (control_cap=%d); "
                        "new control was not admitted",
                        target_agent_id,
                        INBOX_MAX_CONTROLS,
                    )
                    raise InboxCapacityError(
                        "durable inbox capacity reached; retry after "
                        "the receiver drains controls"
                    )

                filename = (
                    f"{time.time():.6f}-{uuid.uuid4().hex[:8]}-"
                    f"from-{message.from_identity}.json"
                )
                _atomic_write(msg_dir / filename, payload)
                _prune_inbox(msg_dir, INBOX_MAX_SIZE)
                logger.info("Wrote durable control to mailbox: %s", filename)
                return True

            # Timestamp + UUID filename avoids seq race under concurrency
            filename = f"{time.time():.6f}-{uuid.uuid4().hex[:8]}-from-{message.from_identity}.json"
            _atomic_write(msg_dir / filename, payload)
            logger.info(f"Wrote message to mailbox: {filename}")

            # Enforce the independent ordinary-message bound.
            _prune_inbox(msg_dir, INBOX_MAX_SIZE)
            return True

    @staticmethod
    def read_mailbox(
        agent_id: str,
        max_replay: int = 0,
        restart_boundary: Optional[float] = None,
        consume: bool = True,
    ) -> List[HubMessage]:
        """Read messages from filesystem mailbox.

        Args:
            agent_id: Agent identity or agent_id to read from.
            max_replay: If > 0, cap ordinary messages returned to this many
                (newest first). Durable task controls bypass the cap so normal
                receive can classify them. A synthetic
                ``inbox_summary`` reports dropped ordinary traffic. TTL also
                applies only to ordinary traffic; controls must be classified.
            restart_boundary: Explicit restart boundary (epoch seconds).
                Defaults to the process boot boundary (``MESSENGER_BOOT_TS``).
                Ordinary messages older than the boundary (minus a small
                clock-skew grace) are pre-reboot: they are dropped with a log
                line and never delivered as current instructions, but durable
                task controls are preserved for TaskLedger classification.
            consume: Remove validated ordinary records after parsing. Controls
                always require acknowledgment after receive classification.
                The live delivery loop disables consumption for all records.
        """
        msg_dir = get_messages_dir() / agent_id
        if not msg_dir.exists():
            return []

        with locked_file(msg_dir.parent / ".delivery.lock", private=True):
            # A refusal release can be fully written but fail its atomic
            # replacement. Keep that staged record and retry promotion on the
            # next read instead of leaving the persisted claim stuck forever.
            for staged in msg_dir.glob(".*.json.release.*.tmp"):
                target_name = staged.name[1:].split(".release.", 1)[0]
                target = msg_dir / target_name
                try:
                    with open(staged) as fh:
                        staged_data = json.load(fh)
                    with open(target) as fh:
                        target_data = json.load(fh)
                    if (
                        isinstance(staged_data, dict)
                        and isinstance(target_data, dict)
                        and staged_data.get("id") == target_data.get("id")
                        and staged_data.get("_mailbox_delivery_uncertain") is False
                    ):
                        os.replace(staged, target)
                except (OSError, ValueError, TypeError):
                    # Leave a failed promotion staged for the next poll.
                    pass

            now = time.time()
            boundary = (
                MESSENGER_BOOT_TS if restart_boundary is None else float(restart_boundary)
            )
            messages: List[HubMessage] = []
            message_files: Dict[str, Path] = {}
            expired_count = 0
            stale_preboot_count = 0

            for f in sorted(msg_dir.glob("*.json")):
                data = _read_mailbox_record(f)
                if data is None:
                    continue

                if _is_acknowledged_mailbox_record(data):
                    try:
                        f.unlink()
                    except OSError:
                        logger.warning("Could not clean acknowledged mailbox record")
                    continue

                delivery_uncertain = data.get("_mailbox_delivery_uncertain") is True

                timestamp = _validated_mailbox_timestamp(data)
                if timestamp is None:
                    continue

                # TTL bounds ordinary chatter only. Durable task controls must
                # reach normal receive so stale cron reminders are explicitly
                # ACKed and assignments are classified instead of disappearing.
                is_control = _is_durable_control(data)
                if (
                    not delivery_uncertain
                    and not is_control
                    and (now - timestamp) > INBOX_TTL_SECS
                ):
                    expired_count += 1
                    try:
                        f.unlink()
                    except OSError:
                        logger.warning("Could not discard TTL-expired mailbox record")
                    continue

                try:
                    msg = HubMessage.from_dict(data)
                except Exception as e:
                    logger.warning(
                        "Could not parse mailbox record %s; preserving it (%s)",
                        f.name,
                        type(e).__name__,
                    )
                    continue

                # Reading never frees a control's admission slot. Only receive
                # classification followed by acknowledgment may retire it.
                if consume and not is_control and not delivery_uncertain:
                    try:
                        f.unlink()
                    except OSError:
                        logger.warning("Could not consume mailbox record after parsing")

                # Issue #639: reconcile pre-restart messages against the boot
                # boundary. Ordinary chatter written by a previous process
                # instance is dropped with a log line — never delivered as
                # current instructions. Durable controls are preserved for
                # TaskLedger classification on the normal receive path.
                if (
                    not delivery_uncertain
                    and not is_control
                    and timestamp
                    and timestamp < boundary - INBOX_RESTART_GRACE_SECS
                ):
                    stale_preboot_count += 1
                    try:
                        f.unlink()
                    except OSError:
                        logger.warning("Could not discard pre-restart mailbox record")
                    continue

                if delivery_uncertain:
                    msg.metadata = {
                        **(msg.metadata or {}),
                        "_mailbox_delivery_uncertain": True,
                    }

                messages.append(msg)
                message_files[msg.id] = f

            if expired_count:
                logger.info(
                    f"Discarded {expired_count} TTL-expired inbox message(s) for {agent_id}"
                )

            if stale_preboot_count:
                logger.info(
                    "Dropped %d pre-restart inbox message(s) for %s (written before "
                    "restart boundary %.0f)",
                    stale_preboot_count,
                    agent_id,
                    boundary,
                )

            # Truthful summary accounting: "total" counts everything that
            # arrived, including pre-reboot messages reconciled away below.
            total = len(messages) + stale_preboot_count
            uncertain = [
                message
                for message in messages
                if (message.metadata or {}).get("_mailbox_delivery_uncertain") is True
            ]
            controls = [
                message
                for message in messages
                if message not in uncertain and _is_durable_control(message.to_dict())
            ]
            ordinary = [
                message
                for message in messages
                if message not in controls and message not in uncertain
            ]

            def _unique_senders() -> List[str]:
                return list(
                    dict.fromkeys(
                        m.from_identity or m.from_agent
                        for m in messages
                        if m.from_identity or m.from_agent
                    )
                )

            def _build_summary(showing: int, dropped: int) -> HubMessage:
                senders = _unique_senders()
                sender_str = ", ".join(senders[:5])
                if len(senders) > 5:
                    sender_str += f" and {len(senders) - 5} more"

                content = (
                    f"[offline inbox] {total} message(s) arrived while offline"
                    f" (senders: {sender_str or 'unknown'}). "
                    f"Showing most recent {showing} ordinary message(s) and "
                    f"{len(controls)} preserved task control(s)."
                )
                if stale_preboot_count:
                    content += (
                        f" {stale_preboot_count} stale pre-restart message(s) were"
                        f" dropped (written before the last restart)."
                    )
                if dropped:
                    content += (
                        f" {dropped} older ordinary message(s) have been dropped"
                        f" to prevent flooding."
                    )
                return HubMessage(
                    action="inbox_summary",
                    from_identity="hub",
                    content=content,
                    # timestamp=0 ensures this summary sorts before all real
                    # messages when read_mailboxes does its chronological sort.
                    timestamp=0.0,
                    metadata={
                        "total": total,
                        "showing": showing,
                        "controls_preserved": len(controls),
                        "senders": senders,
                        "dropped": dropped,
                        "stale_preboot_dropped": stale_preboot_count,
                    },
                )

            if max_replay > 0 and len(ordinary) > max_replay:
                replayed_ordinary = ordinary[-max_replay:]
                dropped = len(ordinary) - len(replayed_ordinary)
                replayed_ordinary_ids = {message.id for message in replayed_ordinary}
                for message in ordinary:
                    if message.id in replayed_ordinary_ids:
                        continue
                    path = message_files.get(message.id)
                    if path is not None:
                        try:
                            path.unlink()
                        except OSError:
                            logger.warning("Could not discard replay-bounded mailbox record")
                replayed_ids = {
                    message.id for message in controls + replayed_ordinary + uncertain
                }
                replayed = [message for message in messages if message.id in replayed_ids]

                summary = _build_summary(len(replayed_ordinary), dropped)
                logger.info(
                    "Inbox replay bounded for %s: %d total, replaying %d ordinary "
                    "and preserving %d control(s)",
                    agent_id,
                    total,
                    len(replayed_ordinary),
                    len(controls),
                )
                return [summary] + replayed

            if stale_preboot_count and messages:
                # Issue #639: make pre-reboot drops visible even when bounded
                # replay did not trigger. Delivery coalesces this summary with
                # the surviving messages into one stale-flagged block.
                return [_build_summary(len(ordinary), 0)] + messages

            if stale_preboot_count:
                logger.info(
                    "Dropped %d pre-restart inbox message(s) for %s; nothing "
                    "current remained to deliver",
                    stale_preboot_count,
                    agent_id,
                )

            return messages

    @staticmethod
    def read_mailboxes(
        agent_keys: List[str],
        max_replay: int = 0,
        restart_boundary: Optional[float] = None,
        consume: bool = True,
    ) -> List[HubMessage]:
        """Read mailboxes for all durable addresses, optionally consuming them.

        Agents get a fresh agent_id on restart, but their hub identity
        stays stable. Reading both prevents offline messages from being
        stranded in the old session's mailbox. Durable controls remain counted
        until receive classification acknowledges them, including when ordinary
        messages are consumed. The live delivery loop consumes no records.

        Args:
            agent_keys: List of agent_id and identity strings to drain.
            max_replay: Forwarded to read_mailbox — caps per-inbox replay.
            restart_boundary: Forwarded to read_mailbox — pre-reboot
                reconciliation boundary (defaults to process boot).
            consume: Forwarded to read_mailbox. Set false to acknowledge only
                after the returned messages have been delivered.
        """
        messages: List[HubMessage] = []
        seen: set[str] = set()
        for key in dict.fromkeys(k for k in agent_keys if k):
            try:
                mailbox_messages = AgentMessenger.read_mailbox(
                    key,
                    max_replay=max_replay,
                    restart_boundary=restart_boundary,
                    consume=consume,
                )
            except Exception:
                logger.exception("Mailbox read failed; preserving unreturned records")
                continue
            for msg in mailbox_messages:
                if msg.id in seen:
                    continue
                seen.add(msg.id)
                messages.append(msg)
        return sorted(messages, key=lambda msg: msg.timestamp)

    @staticmethod
    def acknowledge_mailboxes(
        agent_keys: List[str],
        message_ids: set[str],
        *,
        persist_receipt: bool = False,
    ) -> None:
        """Consume matching mailbox records after their receiver accepts them."""
        if not message_ids:
            return
        messages_dir = get_messages_dir()
        if not messages_dir.exists():
            return
        with locked_file(messages_dir / ".delivery.lock", private=True):
            for key in dict.fromkeys(k for k in agent_keys if k):
                mailbox_dir = messages_dir / key
                try:
                    for path in mailbox_dir.glob("*.json"):
                        try:
                            with open(path) as fh:
                                data = json.load(fh)
                            message_id = (
                                data.get("id") if isinstance(data, dict) else None
                            )
                        except (OSError, ValueError, TypeError):
                            continue
                        if not isinstance(message_id, str) or message_id not in message_ids:
                            continue
                        try:
                            path.unlink()
                        except OSError:
                            if not persist_receipt:
                                logger.warning(
                                    "Could not acknowledge delivered mailbox record"
                                )
                                continue
                            try:
                                timestamp = _validated_mailbox_timestamp(data)
                                receipt = {
                                    "id": message_id,
                                    "timestamp": timestamp or time.time(),
                                    "_mailbox_acknowledged": True,
                                }
                                # Keep the claimed payload intact unless the complete
                                # receipt can replace it. A failed in-place write
                                # would destroy the evidence of an uncertain effect.
                                temp_name = ""
                                try:
                                    fd, temp_name = tempfile.mkstemp(
                                        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
                                    )
                                    with os.fdopen(fd, "w") as fh:
                                        json.dump(receipt, fh)
                                        fh.flush()
                                        os.fsync(fh.fileno())
                                    os.replace(temp_name, path)
                                    temp_name = ""
                                finally:
                                    if temp_name:
                                        with contextlib.suppress(OSError):
                                            os.unlink(temp_name)
                            except OSError:
                                logger.error(
                                    "Could not persist mailbox acknowledgment"
                                )
                            else:
                                logger.warning(
                                    "Could not remove acknowledged mailbox record; "
                                    "persisted receipt"
                                )
                except OSError:
                    logger.warning("Could not scan mailbox while acknowledging delivery")

    @staticmethod
    def mark_mailbox_delivery_uncertain(
        agent_keys: List[str], message_ids: set[str]
    ) -> bool:
        """Exclusively claim a complete set of queued records before any effect.

        A stale parsed batch confers no ownership: every ID must still exist,
        and none of its copies may already be claimed or acknowledged. The
        shared lock serializes this comparison and transition across pollers.
        A partial persistence failure holds the records already marked; no
        receiver is invoked without the entire claim succeeding.
        """
        if not message_ids:
            return False
        messages_dir = get_messages_dir()
        try:
            with locked_file(messages_dir / ".delivery.lock", private=True):
                records: List[tuple[Path, Dict[str, Any]]] = []
                found: set[str] = set()
                for key in dict.fromkeys(k for k in agent_keys if k):
                    for path in (messages_dir / key).glob("*.json"):
                        with open(path) as fh:
                            data = json.load(fh)
                        if not isinstance(data, dict):
                            continue
                        message_id = data.get("id")
                        if not isinstance(message_id, str) or message_id not in message_ids:
                            continue
                        if (
                            data.get("_mailbox_delivery_uncertain") is True
                            or data.get("_mailbox_acknowledged") is True
                        ):
                            logger.warning("Mailbox delivery is already claimed")
                            return False
                        records.append((path, data))
                        found.add(message_id)
                if found != message_ids:
                    logger.warning("Mailbox delivery source is incomplete; skipping effect")
                    return False

                for path, data in records:
                    temp_name = ""
                    try:
                        data["_mailbox_delivery_uncertain"] = True
                        fd, temp_name = tempfile.mkstemp(
                            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
                        )
                        with os.fdopen(fd, "w") as fh:
                            json.dump(data, fh)
                            fh.flush()
                            os.fsync(fh.fileno())
                        os.replace(temp_name, path)
                        temp_name = ""
                    finally:
                        if temp_name:
                            with contextlib.suppress(OSError):
                                os.unlink(temp_name)
                return True
        except (OSError, ValueError, TypeError) as exc:
            logger.error(
                "Could not persist mailbox delivery claim (%s); skipping effect",
                type(exc).__name__,
            )
            return False

    @staticmethod
    def clear_mailbox_delivery_uncertain(
        agent_keys: List[str], message_ids: set[str]
    ) -> None:
        """Release a persisted no-replay claim after an explicit refusal."""
        if not message_ids:
            return
        messages_dir = get_messages_dir()
        if not messages_dir.exists():
            return
        with locked_file(messages_dir / ".delivery.lock", private=True):
            for key in dict.fromkeys(k for k in agent_keys if k):
                mailbox_dir = messages_dir / key
                try:
                    paths = list(mailbox_dir.glob("*.json"))
                except OSError:
                    logger.error("Could not scan mailbox to release delivery claim")
                    continue
                for path in paths:
                    temp_name = ""
                    preserve_temp = False
                    try:
                        with open(path) as fh:
                            data = json.load(fh)
                        if (
                            not isinstance(data, dict)
                            or data.get("id") not in message_ids
                            or data.get("_mailbox_delivery_uncertain") is not True
                        ):
                            continue
                        data["_mailbox_delivery_uncertain"] = False
                        fd, temp_name = tempfile.mkstemp(
                            prefix=f".{path.name}.release.",
                            suffix=".tmp",
                            dir=path.parent,
                        )
                        with os.fdopen(fd, "w") as fh:
                            json.dump(data, fh)
                            fh.flush()
                            os.fsync(fh.fileno())
                        for attempt in range(2):
                            try:
                                os.replace(temp_name, path)
                                temp_name = ""
                                break
                            except OSError:
                                if attempt == 1:
                                    preserve_temp = True
                                    raise
                    except (OSError, ValueError, TypeError) as exc:
                        logger.error(
                            "Could not release mailbox delivery claim %s (%s)",
                            path.name,
                            type(exc).__name__,
                        )
                    finally:
                        if temp_name and not preserve_temp:
                            try:
                                os.unlink(temp_name)
                            except OSError:
                                pass

    @staticmethod
    def get_inbox_count(identity: str) -> int:
        """Return the number of pending messages in an identity's inbox.

        Does NOT consume (delete) the messages.  Safe to call at any time.
        """
        msg_dir = get_messages_dir() / identity
        if not msg_dir.exists():
            return 0
        try:
            return sum(
                1
                for path in msg_dir.glob("*.json")
                if not _is_acknowledged_mailbox_path(path)
            )
        except Exception:
            return 0

    @staticmethod
    def get_all_inbox_counts() -> Dict[str, int]:
        """Return {identity: count} for every non-empty offline inbox.

        Used by the coordinator to surface "agent X has N pending" in
        the hub status view.  Non-destructive (does not consume messages).
        """
        messages_dir = get_messages_dir()
        if not messages_dir.exists():
            return {}
        counts: Dict[str, int] = {}
        try:
            for d in messages_dir.iterdir():
                if not d.is_dir():
                    continue
                count = sum(
                    1
                    for path in d.glob("*.json")
                    if not _is_acknowledged_mailbox_path(path)
                )
                if count > 0:
                    counts[d.name] = count
        except Exception:
            pass
        return counts
