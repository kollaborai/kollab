"""Phone-only app access over Kollab's existing /connect transport.

Each phone has an isolated two-party relay room, explicit local approval, and
ephemeral session encryption inside the normal authenticated relay envelopes.
Only the engine's own ASGI application is reachable; it is never a URL proxy.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import gzip
import hashlib
import hmac
import importlib.metadata
import io
import json
import logging
import os
import re
import secrets
import socket
import tempfile
import threading
import time
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit
from zoneinfo import available_timezones

import aiohttp
import dns.asyncresolver
import segno
from nacl.bindings import crypto_scalarmult
from nacl.public import Box, PrivateKey, PublicKey
from nacl.secret import SecretBox

from kollabor_config.config_utils import get_config_directory
from kollabor_config.file_lock import try_lock
from kollabor_config.proc_ctl import pid_alive
from plugins.hub.dns.discovery import _PublicResolver, discover
from plugins.hub.dns.discovery_store import DiscoveryStore
from plugins.hub.relay_client import RelayClient
from plugins.hub.relay_state import ID, KEY, RelayError, canonical_origin, strict_json

from .auth import get_token, read_token_from_disk
from .daemon_pool import get_daemon_pool
from .hub_bridge import network_daemons
from .phone_audio import (
    MAX_CALL_MESSAGE_BYTES,
    MIC_BYTES,
    PhoneAudioManager,
    PhoneCallError,
    wait_capped,
)
from .phone_mux import (
    FRAME_CALL_REQ,
    FRAME_CALL_RES,
    FRAME_DIAG,
    FRAME_HTTP_REQ,
    FRAME_HTTP_REQ_BODY,
    FRAME_HTTP_RES_DATA,
    FRAME_HTTP_RES_HEAD,
    FRAME_PING,
    FRAME_PONG,
    FRAME_STREAM_RESET,
    FRAME_WINDOW_UPDATE,
    FRAME_WS_CLOSE,
    FRAME_WS_MSG,
    FRAME_WS_OPEN,
    FRAME_WS_OPENED,
    MLKEM768_PK_BYTES,
    MUX_INITIAL_WINDOW,
    MUX_MAX_BATCH_BYTES,
    MUX_MAX_CHUNK_BYTES,
    MUX_MAX_STREAMS,
    PQ_KEM,
    PRIORITY_BULK,
    PRIORITY_HIGH,
    PRIORITY_NORMAL,
    WS_MAX_MESSAGE_BYTES,
    WS_MSG_BINARY,
    WS_MSG_TEXT,
    MuxFrame,
    MuxOutboundPump,
    ReplaySequenceWindow,
    decode_data_payload,
    decode_head_payload,
    decode_window_update,
    decode_ws_close_payload,
    decode_ws_msg_payload,
    encode_data_payload,
    encode_head_payload,
    encode_ws_close_payload,
    encode_ws_msg_payload,
    mlkem768_encapsulate,
    open_mux_packet,
    session_keys_pq,
)
from .phone_notify import SWITCHES, PhoneNotifier, chat_title, seal, valid_entry
from .phonelink_events import (
    PhoneLinkEventLog,
    normalize_phone_diagnostic,
    safe_event_label,
)
from .runtime_version import get_engine_runtime_version
from .session import EngineSession
from .session_context import SESSION_READ_CONTEXT_SCOPE_KEY, SessionReadContext, current_phone

PHONE_PROTOCOL = "kollab-phonelink/1"
PHONE_APP_API_VERSION = 1
PHONE_MIN_CLIENT_API = 1
PHONE_APP_TOO_OLD = "app_too_old"
PHONE_FEATURES: tuple[str, ...] = ()
_TIMEZONE_SHAPE = re.compile(r"^[A-Za-z][A-Za-z0-9._+-]*(?:/[A-Za-z0-9._+-]+)*$")
_LANGUAGE_SHAPE = re.compile(r"^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*$")
_IANA_TIMEZONES = available_timezones()
MAX_PHONES = 8
NOTE_LIFE = 300  # seconds a notification may wait for the relay
NOTE_LABELS = {"finished": "Finished", "approval": "Needs approval"}
MIC_B64_CHARS = 4 * -(-MIC_BYTES // 3)  # base64 length of one mic frame
LEGACY_CHUNK = 8192
# A relayed reply is sealed twice (phone session, then device) and base64-encoded three times
# in all; frame compression takes one base64 layer back. A relay passes a message between
# its workers only when the sealed text is at most 48 KiB and drops a longer one without a
# word (#1977), so each chunk size keeps data that does not compress under that: about
# 44 KB sealed with frame compression, about 39 KB without.
CHUNK = 24 * 1024
UNCOMPRESSED_CHUNK = 16 * 1024
APP_CHUNK = CHUNK
PHONE_FRAME_MAX_BYTES = 256 * 1024
_PHONE_FRAME_MAGIC = b"KLPZ1"
_PHONE_FRAME_COMPRESSION_THRESHOLD = 512
MAX_BODY = 8 * 1024 * 1024
# The phone runs the full app (src/phonelink/app-main.tsx renders App): these are the
# roots that app calls (#368). PhoneLink management, the setup panels and the network
# Halt and Resume panels are reached through management_route_allowed (#3081).
API_ROOTS = frozenset(
    {
        "sessions", "agents", "profiles", "workspaces", "mcp", "hub", "sidebar", "rosters", "teams",
        "prompts", "voice", "phone-app", "update", "network", "phonelink", "setup",
        "agent-types", "device-settings", "open-on-computer", "jobs", "loadouts", "media", "skills", "tools",
    }
)
APP_PROTOCOL = "kollab-phonelink-app/1"
# How many requests one phone may have in flight, by kind: ordinary app requests, and reads
# that wait on a response with nothing to send yet (an idle event stream waits 15 seconds per
# read). Named to the phone so those waits never hold up its other requests (#2021). With the
# four call packets they add up to relay_client.MAX_PEER_DISPATCH.
PHONE_REQUEST_LANES = {"normal": 4, "stream": 12}
APP_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,63}")
SEEN_SAVE_SECONDS = 60


def _phone_version_hello() -> dict:
    """Version fields shared by the successful and version-refusal replies."""
    return {
        "api_version": PHONE_APP_API_VERSION,
        "min_client_api": PHONE_MIN_CLIENT_API,
        "kollab_version": get_engine_runtime_version().split("+", 1)[0],
        "features": list(PHONE_FEATURES),
    }


def normalize_phone_locale(payload: dict) -> tuple[str | None, str | None]:
    """Keep only bounded, well-shaped locale values from an optional hello."""
    timezone = payload.get("timezone")
    if (
        not isinstance(timezone, str)
        or len(timezone) > 128
        or not _TIMEZONE_SHAPE.fullmatch(timezone)
        or timezone not in _IANA_TIMEZONES
    ):
        timezone = None
    language = payload.get("language")
    if (
        not isinstance(language, str)
        or len(language) > 64
        or not _LANGUAGE_SHAPE.fullmatch(language)
    ):
        language = None
    return timezone, language


def encode_phone_frame(raw: bytes) -> bytes:
    """Compress a phone protocol JSON packet when gzip meaningfully shrinks it."""
    if not isinstance(raw, bytes) or len(raw) > PHONE_FRAME_MAX_BYTES:
        raise ValueError("PhoneLink packet exceeds the maximum frame size.")
    if len(raw) < _PHONE_FRAME_COMPRESSION_THRESHOLD:
        return raw
    compressed = gzip.compress(raw, mtime=0)
    if len(compressed) + len(_PHONE_FRAME_MAGIC) >= len(raw):
        return raw
    return _PHONE_FRAME_MAGIC + compressed


def decode_phone_frame(raw: bytes) -> bytes:
    """Decode a marked gzip frame without allowing an unbounded expansion."""
    if not isinstance(raw, bytes) or len(raw) > PHONE_FRAME_MAX_BYTES + len(_PHONE_FRAME_MAGIC):
        raise ValueError("PhoneLink packet exceeds the maximum frame size.")
    if not raw.startswith(_PHONE_FRAME_MAGIC):
        if len(raw) > PHONE_FRAME_MAX_BYTES:
            raise ValueError("PhoneLink packet exceeds the maximum frame size.")
        return raw
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw[len(_PHONE_FRAME_MAGIC):])) as stream:
            decoded = stream.read(PHONE_FRAME_MAX_BYTES + 1)
            if len(decoded) > PHONE_FRAME_MAX_BYTES or stream.read(1):
                raise ValueError("Decompressed PhoneLink packet exceeds its size limit.")
            return decoded
    except (gzip.BadGzipFile, EOFError, OSError, zlib.error) as error:
        raise ValueError("Invalid compressed PhoneLink packet.") from error



def pairing_code(key: str) -> str:
    """The code both screens show for a phone key: 12 characters in groups of four."""
    head = key[:12].upper()
    return "-".join(head[i : i + 4] for i in range(0, 12, 4))


def host_fingerprint(host_key: str) -> str:
    """What the computer shows and the phone recomputes from the key in its QR."""
    digest = hashlib.sha256(b"kollab-phonelink-fingerprint/1\n" + bytes.fromhex(host_key)).hexdigest()[:20]
    return "-".join(digest[i : i + 4] for i in range(0, 20, 4)).upper()


def app_directory() -> Path | None:
    """The built phone app. It is served only by this computer, never by the relay."""
    try:
        from kollabor_webui.server import _assistant_static_dir
    except ImportError:
        return None
    root = _assistant_static_dir()
    candidate = root / "phonelink" / "app" if root else None
    return candidate if candidate and (candidate / "phone-app.js.gz").is_file() else None


def _app_serial() -> int:
    """The signed app version: 10**10 + major * 10**6 + minor * 10**3 + patch.

    Phones refuse an app whose serial is below the one they saved. The 10**10
    floor keeps every version above the file-time serials (epoch seconds) phones
    saved before, so the first update is never refused as a downgrade.
    """
    try:
        version = importlib.metadata.version("kollabor-engine")
    except importlib.metadata.PackageNotFoundError:
        version = ""
    match = re.match(r"(\d+)\.(\d+)\.(\d+)", version)
    if not match:
        # Any fallback would sit below a release a phone already saved.
        raise PhoneLinkError("The phone app needs this computer's release version.")
    major, minor, patch = (int(part) for part in match.groups())
    if minor > 999 or patch > 999:
        raise PhoneLinkError("This release version does not fit the phone app serial.")
    return 10**10 + major * 10**6 + minor * 10**3 + patch


def _app_files(directory: Path, gzip_css: bool) -> list[Path]:
    files = [
        path for path in sorted(directory.iterdir())
        if APP_NAME.fullmatch(path.name) and not path.is_symlink() and path.is_file()
    ]
    preferred = "phone-app.css.gz" if gzip_css else "phone-app.css"
    alternate = "phone-app.css" if gzip_css else "phone-app.css.gz"
    if any(path.name == preferred for path in files):
        return [path for path in files if path.name != alternate]
    return files


def signed_app_manifest(directory: Path, host_key: str, sign, *, gzip_css: bool = False) -> bytes:
    """List the app files, then sign that list's hash with the host's device key.

    The phone recomputes the hash from `serial` and `files` and checks the
    signature against the host key from its QR before it runs any of the code.
    """
    files = []
    for path in _app_files(directory, gzip_css):
        data = path.read_bytes()
        files.append({"name": path.name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
    if not files:
        raise PhoneLinkError("The phone app is not built on this computer.")
    serial = _app_serial()
    bundle = app_bundle_hash(serial, files)
    signature = sign(app_signed_message(host_key, bundle))
    return json.dumps(
        {"protocol": APP_PROTOCOL, "serial": serial, "files": files, "bundle": bundle, "host": host_key,
         "signature": signature},
        separators=(",", ":"),
    ).encode()


def app_bundle_hash(serial: int, files: list[dict]) -> str:
    listing = f"{serial}\n" + "\n".join(f"{f['name']} {f['sha256']} {f['size']}" for f in files)
    return hashlib.sha256(listing.encode()).hexdigest()


def app_signed_message(host_key: str, bundle: str) -> bytes:
    return f"{APP_PROTOCOL}\n{host_key}\n{bundle}".encode()


class PhoneLinkError(ValueError):
    pass


logger = logging.getLogger(__name__)

OWNER_RECORD = "owner.json"


class PhoneLinkHeldElsewhere(PhoneLinkError):
    """Another engine holds PhoneLink; ``owner`` is its record, or None if it left none."""

    def __init__(self, owner: dict | None):
        self.owner = owner
        super().__init__(held_elsewhere_message(owner))


def read_owner(directory: Path) -> dict | None:
    """The engine holding PhoneLink, from owner.json, or None (absent, unreadable, gone)."""
    try:
        data = json.loads((directory / OWNER_RECORD).read_text())
        owner = {
            "pid": int(data["pid"]),
            "port": int(data["port"]) if data.get("port") is not None else None,
            "started": float(data.get("started") or 0),
            "cwd": str(data.get("cwd") or ""),
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return owner if pid_alive(owner["pid"]) else None


def _tilde(path: str) -> str:
    home = str(Path.home())
    if path == home or path.startswith(home + os.sep):
        return "~" + path[len(home) :]
    return path


def held_elsewhere_message(owner: dict | None) -> str:
    """The lock error, naming the engine that holds PhoneLink when it left a record."""
    detail = ""
    if owner:
        parts = [f"port {owner['port']}"] if owner.get("port") else []
        parts.append(f"process {owner['pid']}")
        if owner.get("started"):
            at = datetime.fromtimestamp(owner["started"])
            hour = at.hour % 12 or 12
            parts.append(f"started {at:%b} {at.day}, {hour}:{at:%M} {at:%p}")
        if owner.get("cwd"):
            parts.append(f"in {_tilde(owner['cwd'])}")
        detail = " (" + ", ".join(parts) + ")"
    return (
        f"Another Kollab engine is managing PhoneLink on this computer{detail}. "
        "Manage phones there, or close that engine and try again."
    )


def _save_raw(path: Path, payload_text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".phone-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload_text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _save(path: Path, value: dict) -> None:
    _save_raw(path, json.dumps(value, separators=(",", ":")))


def session_keys(shared: bytes, host_session: str, phone_session: str) -> tuple[bytes, bytes]:
    binding = PHONE_PROTOCOL.encode() + bytes.fromhex(host_session + phone_session)
    return (
        hashlib.sha256(shared + binding + b"phone-to-host").digest(),
        hashlib.sha256(shared + binding + b"host-to-phone").digest(),
    )


@dataclass
class MuxHttpStream:
    stream_id: int
    method: str
    path: str
    headers: list[list[str]]
    size: int
    body: bytearray = field(default_factory=bytearray)
    read_context: SessionReadContext | None = None
    app_asset: bool = False
    send_window: int = MUX_INITIAL_WINDOW
    window_event: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    closed: bool = False


@dataclass
class MuxWsStream:
    stream_id: int
    path: str
    recv_queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=128))
    expect_phone_auth: bool = True
    accepted: bool = False
    closed: bool = False
    task: asyncio.Task | None = None
    frag_kind: int | None = None
    frag_buf: bytearray = field(default_factory=bytearray)


@dataclass
class PhoneSession:
    incoming: SecretBox
    outgoing: SecretBox
    host_session: str
    phone_session: str
    received_window: ReplaySequenceWindow = field(default_factory=ReplaySequenceWindow)
    frame_compression: bool = False
    chunk_size: int = LEGACY_CHUNK
    coalesce_reads: bool = False
    zero_body_autorun: bool = False
    one_message: bool = False
    pq_kem: str | None = None
    mux: bool = False
    mux_max_batch: int = MUX_MAX_BATCH_BYTES
    mux_pump: MuxOutboundPump | None = None
    mux_http_streams: dict[int, MuxHttpStream] = field(default_factory=dict)
    mux_ws_streams: dict[int, MuxWsStream] = field(default_factory=dict)
    mux_tasks: set[asyncio.Task] = field(default_factory=set)

    sent: int = 0
    used: float = field(default_factory=time.monotonic)
    last_request_at: float | None = None

    @property
    def received(self) -> int:
        return self.received_window.highest


@dataclass
class HttpExchange:
    method: str
    path: str
    headers: list
    size: int
    body: bytearray = field(default_factory=bytearray)
    chunk_size: int = LEGACY_CHUNK
    coalesce_headers: bool = False

    events: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=16))
    pending: dict | None = None
    static: tuple[str, bytes] | None = None
    task: asyncio.Task | None = None
    used: float = field(default_factory=time.monotonic)
    sequence: int = 0
    read_context: SessionReadContext | None = None


@dataclass
class PhoneWebSocket:
    path: str
    accepted: asyncio.Event = field(default_factory=asyncio.Event)
    incoming: asyncio.Queue = field(default_factory=asyncio.Queue)
    outgoing: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=32))
    task: asyncio.Task | None = None
    closed: bool = False


WS_OPS = frozenset({"WS_OPEN", "WS_MSG", "WS_CLOSE"})


CALL_OPS = frozenset({"call_open", "call_tick", "call_close"})
CALL_FIELDS = {
    "call_open": frozenset({"op", "id", "voice_session_id", "generation"}),
    "call_tick": frozenset({"op", "id", "n", "mic"}),
    "call_close": frozenset({"op", "id"}),
}

# The only voice routes a phone may reach (sprint plan section 2): create, status,
# events and stop, the computer's voice setup (#2976) and Settings > Voice (#3638). Join
# tickets, prompts, turns and worker events stay computer-only.
_PHONE_VOICE_ROUTES = (
    ("POST", re.compile(r"/sessions/[^/]+/voice")),
    ("GET", re.compile(r"/voice/sessions/[^/]+")),
    ("GET", re.compile(r"/voice/sessions/[^/]+/events")),
    ("DELETE", re.compile(r"/voice/sessions/[^/]+")),
    ("GET", re.compile(r"/voice/setup")),
    ("POST", re.compile(r"/voice/setup/(start|pause|voice)")),
    ("GET", re.compile(r"/voice/computers")),
    ("PUT", re.compile(r"/voice/computers")),
    ("POST", re.compile(r"/voice/servers/(server|online)")),
    ("DELETE", re.compile(r"/voice/servers/(server|online)")),
    ("GET", re.compile(r"/voice/settings")),
    ("PUT", re.compile(r"/voice/settings")),
    ("POST", re.compile(r"/voice/models/[a-z]+")),
    ("POST", re.compile(r"/voice/own-voice")),
    ("DELETE", re.compile(r"/voice/own-voice")),
    ("POST", re.compile(r"/voice/voiceprint(/sound)?")),
    ("DELETE", re.compile(r"/voice/voiceprint(/reading)?")),
)


# The only WebSocket route a phone may tunnel over phone_mux (#2053): the session terminal.
_PHONE_WS_TERMINAL_PATH = re.compile(r"^/sessions/[^/]+/code/terminal$")


def ws_route_allowed(path: str) -> str | None:
    """Validate and return decoded path if allowed for phone WebSocket tunneling, else None."""
    if not isinstance(path, str):
        return None
    try:
        parsed = urlsplit(path)
    except ValueError:
        return None
    if parsed.scheme or parsed.netloc or parsed.fragment or parsed.query:
        return None
    decoded = unquote(parsed.path)
    if (
        not decoded.startswith("/")
        or "\\" in decoded
        or "\x00" in decoded
        or any(part in {".", ".."} for part in decoded.split("/"))
        or not _PHONE_WS_TERMINAL_PATH.fullmatch(decoded)
    ):
        return None
    return decoded


_VOICE_CALL_PATH = re.compile(r"(/sessions/[^/]+)?/voice(/.*)?")


def voice_route_allowed(method: str, path: str) -> bool:
    """True unless the path is a voice call route a phone may not reach."""
    if not _VOICE_CALL_PATH.fullmatch(path):
        return True
    return any(
        method == route_method and pattern.fullmatch(path)
        for route_method, pattern in _PHONE_VOICE_ROUTES
    )


# The computer-management routes the app calls, open to a phone the same as to the computer
# (#3081): PhoneLink invite, approve, revoke and status; the setup and connect panels with no
# chat open; and the network Halt and Resume panels. The operator-only review invite
# (docs/specs/review-computer-2642.md) is not part of the app, so it stays on the computer.
_PHONE_MANAGEMENT_ROOTS = frozenset({"phonelink", "setup", "network"})
_PHONE_MANAGEMENT_ROUTES = (
    ("GET", re.compile(r"/phonelink")),
    ("GET", re.compile(r"/phonelink/events")),
    *((method, re.compile(r"/phonelink/notifications")) for method in ("GET", "PUT", "DELETE")),
    ("POST", re.compile(r"/phonelink/refresh")),
    ("POST", re.compile(r"/phonelink/phones")),
    ("POST", re.compile(r"/phonelink/phones/[^/]+/approve")),
    ("DELETE", re.compile(r"/phonelink/phones/[^/]+")),
    ("GET", re.compile(r"/setup/panels/(setup|connect)")),
    ("POST", re.compile(r"/setup/panels/(setup|connect)/actions/[A-Za-z0-9_-]+")),
    ("GET", re.compile(r"/network/halt/(connect-halt|connect-halt-new)")),
    ("POST", re.compile(r"/network/halt/(connect-halt|connect-halt-new)/actions/[A-Za-z0-9_-]+")),
)


def management_route_allowed(method: str, path: str) -> bool:
    """True unless the path is a computer-management route the app does not call."""
    if path.split("/")[1] not in _PHONE_MANAGEMENT_ROOTS:
        return True
    return any(
        method == route_method and pattern.fullmatch(path)
        for route_method, pattern in _PHONE_MANAGEMENT_ROUTES
    )


async def _no_phone_bridge(voice_session_id: str, generation: int):
    raise PhoneCallError("call_unavailable")


class PhoneLink:
    def __init__(
        self,
        app,
        directory: Path | None = None,
        port: int | None = None,
        open_phone_bridge=None,
        review_token: str | None = None,
    ):
        self.port = port

        async def as_phone(scope, receive, send):
            # Each request runs in its own task: whatever it does, its phone did.
            context = scope["state"].get(SESSION_READ_CONTEXT_SCOPE_KEY)
            if context is not None:
                current_phone.set(context.phone_id)
            await app(scope, receive, send)

        self.app = as_phone
        self.review_token = (
            review_token
            if review_token is not None
            else os.environ.get("KOLLAB_REVIEW_PAIRING_TOKEN", "")
        ).strip()
        self.directory = directory or get_config_directory() / "phonelink"
        self.records: dict[str, dict] = {}
        self._read_contexts: dict[str, SessionReadContext] = {}
        self.clients: dict[str, RelayClient] = {}
        self.sessions: dict[str, PhoneSession] = {}
        self._idle_announced: set[str] = set()
        self.exchanges: dict[tuple[str, str], HttpExchange] = {}
        self.websockets: dict[tuple[str, str], PhoneWebSocket] = {}
        # Calls stay unavailable until the voice bridge is injected (lane B).
        self.audio = PhoneAudioManager(open_phone_bridge or _no_phone_bridge)
        self._call_stops: set[asyncio.Task] = set()
        self._lock = asyncio.Lock()
        self._review_lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._loaded = False
        self._owner_fd: int | None = None
        self._network_cache: tuple[float, dict | None] = (0, None)
        self._capabilities: dict[str, tuple[float, bool, float]] = {}
        self._push_platforms: dict[str, list[str]] = {}
        self._notifier = PhoneNotifier()
        self._notify_task: asyncio.Task | None = None
        # The newest note of each (phone, chat) on its way: made at, due at, what it says.
        self._notes: dict[tuple[str, str], tuple[float, float, dict]] = {}
        self._http_client: aiohttp.ClientSession | None = None
        self._static_cache: dict[Path, tuple[int, int, int, bytes]] = {}
        self._manifest_cache: dict[tuple[Path, str, bool], tuple[tuple, bytes]] = {}
        self._save_lock = threading.Lock()
        self._persist_gen = 0
        self._written_gen = 0
        self._touch_tasks: set[asyncio.Task] = set()
        self._closed = False
        self.event_log = PhoneLinkEventLog()
        self._pending_announced: set[tuple[str, str]] = set()
        self._expired_announced: set[str] = set()
        self._maintenance_errors: dict[str, tuple[str, float]] = {}

    def _event(
        self,
        event: str,
        *,
        identifier: str | None = None,
        peer: str | None = None,
        actor: dict | None = None,
        **fields,
    ) -> dict:
        row = self.records.get(identifier) if identifier is not None else None
        if row is not None:
            fields.setdefault("device_name", row.get("name"))
            fields.setdefault("network", row.get("network"))
        return self.event_log.emit(
            event, identifier=identifier, peer=peer, actor=actor, **fields
        )

    def _update_phone_locale(self, identifier: str, payload: dict) -> None:
        """Refresh the approved phone's optional locale on every session hello."""
        row = self.records.get(identifier)
        context = self._read_contexts.get(identifier)
        if row is None or context is None:
            return
        timezone, language = normalize_phone_locale(payload)
        row["timezone"] = timezone
        row["language"] = language
        context.timezone = timezone
        context.language = language
        self._persist()

    async def event_history(self) -> dict:
        return {"events": self.event_log.snapshot()}

    @staticmethod
    def _error_kind(error: BaseException) -> str:
        name = type(error).__name__.casefold()
        module = type(error).__module__.casefold()
        if "timeout" in name:
            return "timeout"
        if any(part in name for part in ("ssl", "tls", "certificate")):
            return "tls"
        if "dns" in name or module.startswith("dns."):
            return "dns"
        if "http" in name or "response" in name:
            return "http"
        if isinstance(error, PhoneLinkError):
            return "configuration"
        if isinstance(error, RelayError):
            return "relay"
        if isinstance(error, (aiohttp.ClientError, OSError)):
            return "socket"
        return "unexpected"

    def _report_error(self, key: str, error: BaseException, identifier: str | None = None) -> None:
        error_kind = self._error_kind(error)
        now = time.monotonic()
        previous = self._maintenance_errors.get(key)
        if previous and previous[0] == error_kind and now - previous[1] < 60:
            return
        self._maintenance_errors[key] = (error_kind, now)
        self._event("relay_error", identifier=identifier, error_kind=error_kind)

    async def network(self) -> dict | None:
        if time.monotonic() - self._network_cache[0] < 5:
            return self._network_cache[1]
        selected = None
        async for row, status in network_daemons():
            # network_status is the existing local /connect interface. Its
            # display contract is '<network> via <domain>', or just <domain>.
            domain = str(status.get("network", "")).rpartition(" via ")[-1]
            try:
                origin = canonical_origin("https://" + domain)
            except RelayError:
                continue
            selected = {
                "origin": origin,
                "network": status["network"],
                "device": status.get("device", ""),
                "workspace": row.get("workspace", ""),
            }
            break
        self._network_cache = (time.monotonic(), selected)
        return selected

    def _get_http_client(self) -> aiohttp.ClientSession:
        if self._http_client is None or self._http_client.closed:
            connector = aiohttp.TCPConnector(
                resolver=_PublicResolver(dns.asyncresolver.Resolver(), ()),
                use_dns_cache=False,
            )
            self._http_client = aiohttp.ClientSession(
                connector=connector,
                trust_env=False,
                timeout=aiohttp.ClientTimeout(total=10),
            )
        return self._http_client

    async def directory_ready(self, origin: str) -> bool:
        cached = self._capabilities.get(origin)
        if cached and time.monotonic() - cached[0] < cached[2]:
            return cached[1]
        # Exactly the discovery + durable publisher pin used by /connect.
        result = await discover(origin)
        await asyncio.to_thread(DiscoveryStore(self.directory / "discovery").accept, result)
        if result.manifest.get("endpoints", {}).get("control") != origin + "/relay/v1":
            self._capabilities[origin] = (time.monotonic(), False, 15.0)
            return False
        http = self._get_http_client()
        async with http.get(origin + "/relay/v1/phone/status", allow_redirects=False) as response:
            if response.status != 200:
                ready = False
            else:
                raw = await response.content.read(2049)
                data = strict_json(raw, limit=2048)
                ready = data.get("protocol") == PHONE_PROTOCOL and data.get("ready") is True
                push = data.get("push")
                self._push_platforms[origin] = push if isinstance(push, list) else []
        self._capabilities[origin] = (time.monotonic(), ready, 30.0)
        return ready

    def _claim_owner(self) -> int:
        """One engine owns the device-wide cache and all of its live rooms."""
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(
            self.directory / "owner.lock",
            os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0),
            0o600,
        )
        try:
            if not try_lock(fd):
                raise PhoneLinkHeldElsewhere(read_owner(self.directory))
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _write_owner(self) -> None:
        """Record this engine as PhoneLink's holder, so other engines can name and reach it."""
        path = self.directory / OWNER_RECORD
        tmp = path.with_name(f".{OWNER_RECORD}.{os.getpid()}.tmp")
        try:
            record = {
                "pid": os.getpid(),
                "port": self.port,
                "started": time.time(),
                "cwd": os.getcwd(),
            }
            fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as handle:
                json.dump(record, handle)
            os.replace(tmp, path)
        except OSError:
            logger.warning("PhoneLink owner record could not be written", exc_info=True)

    def _drop_owner(self) -> None:
        """Remove owner.json while it still names this process (the lock goes with the fd)."""
        path = self.directory / OWNER_RECORD
        try:
            if json.loads(path.read_text()).get("pid") == os.getpid():
                path.unlink()
        except (OSError, ValueError, AttributeError):
            pass

    async def start(self) -> None:
        async with self._lock:
            if self._loaded:
                return
            self.audio.reopen()  # a restart after close() may open calls again
            try:
                owner_fd = self._claim_owner()
            except OSError:
                raise PhoneLinkError(
                    "PhoneLink state could not be locked. Its saved data has been preserved."
                ) from None
            self._read_contexts.clear()

            path = self.directory / "phones.json"
            try:
                data = strict_json(path.read_bytes(), limit=32768)
                records = data["phones"]
                if data.get("version") != 1 or not isinstance(records, dict) or len(records) > MAX_PHONES:
                    raise ValueError()
                for identifier, row in records.items():
                    if not ID.fullmatch(identifier) or not isinstance(row, dict):
                        raise ValueError()
                    origin = canonical_origin(row["origin"])
                    row["origin"] = origin
                    row["network"] = safe_event_label(
                        row.get("network") or urlsplit(origin).hostname or "unknown",
                        max_length=128,
                    )
                    if (
                        not isinstance(row["name"], str)
                        or not 1 <= len(row["name"]) <= 48
                        or not row["name"].isprintable()
                    ):
                        raise ValueError()
                    if type(row["expires"]) is not int or type(row["created"]) is not int:
                        raise ValueError()
                    if not isinstance(row["key"], str) or (row["key"] and not KEY.fullmatch(row["key"])):
                        raise ValueError()
                    if not KEY.fullmatch(row.setdefault("host", "")) and row["host"]:
                        raise ValueError()
                    if type(row.setdefault("seen", 0)) is not int:
                        raise ValueError()
                    if not valid_entry(row.get("notify")):
                        row.pop("notify", None)  # never at the cost of the pairing
                    row["timezone"], row["language"] = normalize_phone_locale(row)
                self.records = records
                self._read_contexts = {
                    identifier: SessionReadContext(
                        owner_id="local",
                        phone_id=identifier,
                        timezone=row.get("timezone"),
                        language=row.get("language"),
                    )
                    for identifier, row in records.items()
                    if row["key"]
                }
            except FileNotFoundError:
                self.records = {}
            except OSError, ValueError, KeyError, TypeError:
                os.close(owner_fd)
                raise PhoneLinkError("Saved PhoneLink data could not be read. It has been preserved.") from None
            except BaseException:
                os.close(owner_fd)
                raise
            self._owner_fd = owner_fd
            self._write_owner()
            self._loaded = True
            self._closed = False
            configured_review_hash = (
                hashlib.sha256(self.review_token.encode()).hexdigest()
                if self.review_token
                else ""
            )
            stale_review_ids = [
                identifier
                for identifier, row in self.records.items()
                if row.get("review")
                and not hmac.compare_digest(
                    str(row.get("review_token_hash", "")), configured_review_hash
                )
            ]
            for identifier in stale_review_ids:
                self.records.pop(identifier, None)
            if stale_review_ids:
                self._persist()
            for identifier, row in self.records.items():
                record_state = (
                    "linked"
                    if row["key"]
                    else "expired"
                    if row["expires"] < time.time()
                    else "pending"
                )
                self._event(
                    "restored_at_startup",
                    identifier=identifier,
                    peer=row["key"] or None,
                    record_state=record_state,
                )
            self._task = asyncio.create_task(self._maintain(), name="kollab-phonelink")
            EngineSession.phone_notifier = self._notifier
            self._notify_task = asyncio.create_task(self._notify_loop(), name="kollab-phone-notify")

    def _persist_write(self, payload_text: str, generation: int) -> None:
        with self._save_lock:
            if generation < self._written_gen:
                return
            _save_raw(self.directory / "phones.json", payload_text)
            self._written_gen = generation

    def _persist_snapshot(self) -> tuple[str, int]:
        self._persist_gen += 1
        return (
            json.dumps({"version": 1, "phones": self.records}, separators=(",", ":")),
            self._persist_gen,
        )

    def _persist(self) -> None:
        payload_text, generation = self._persist_snapshot()
        self._persist_write(payload_text, generation)

    async def _persist_async(self) -> None:
        payload_text, generation = self._persist_snapshot()
        await asyncio.to_thread(self._persist_write, payload_text, generation)

    async def _client(self, identifier: str) -> RelayClient:
        if identifier in self.clients:
            return self.clients[identifier]
        row = self.records[identifier]
        client = RelayClient(self.directory, state_dir=self.directory / identifier)
        if row["key"]:
            # The locally approved metadata pin is authoritative. Recover a
            # crash after its save and before the transport's separate save.
            client.approve(row["key"])
        client.set_request_handler(lambda peer, method, payload: self._receive(identifier, peer, method, payload))
        set_raw_handler = getattr(client, "set_raw_message_handler", None)
        if set_raw_handler is not None:
            set_raw_handler(
                lambda peer, peer_session, host_session, raw: self._receive_mux(
                    identifier, peer, peer_session, host_session, raw
                )
            )

        def peer_session_changed(event) -> None:
            self._invalidate(
                identifier,
                cause=event.kind,
                device_name=row["name"],
                network=row["network"],
            )
            # A phone-initiated unpair must first return its authenticated
            # response. The phone then closes its socket; once that peer
            # session ends, the now-orphaned computer-side relay client can be
            # closed without racing the response.
            if identifier not in self.records:

                async def close_orphan() -> None:
                    if self.clients.get(identifier) is client:
                        self.clients.pop(identifier, None)
                        await client.close()

                asyncio.create_task(close_orphan())

        client.add_peer_session_listener(peer_session_changed)

        def relay_lifecycle(event) -> None:
            event_names = {
                "socket_opened": "relay_socket_opened",
                "socket_closed": "relay_socket_closed",
                "reconnecting": "relay_reconnecting",
                "error": "relay_error",
            }
            event_name = event_names.get(getattr(event, "kind", ""))
            if event_name is None:
                return
            fields = {}
            for field_name in (
                "close_code",
                "close_reason",
                "retry_count",
                "retry_seconds",
                "error_kind",
            ):
                value = getattr(event, field_name, None)
                if value is not None:
                    fields[field_name] = value
            self._event(
                event_name,
                identifier=identifier,
                device_name=row["name"],
                network=row["network"],
                **fields,
            )

        client.add_connection_listener(relay_lifecycle)
        self.clients[identifier] = client
        try:
            await client.connect(row["origin"], ws_url=row["origin"].replace("https://", "wss://", 1) + "/relay/v1/ws")
            if self.records.get(identifier) is not row:
                raise PhoneLinkError("That invitation has been removed.")
        except BaseException:
            self.clients.pop(identifier, None)
            await client.close()
            raise
        return client

    def _invalidate(
        self,
        identifier: str,
        *,
        cause: str = "session_invalidated",
        peer: str | None = None,
        device_name: str | None = None,
        network: str | None = None,
    ) -> None:
        session = self.sessions.pop(identifier, None)
        self._idle_announced.discard(identifier)
        if session is not None:
            if session.mux_pump is not None:
                session.mux_pump.close()
                session.mux_pump = None
            for stream in tuple(session.mux_http_streams.values()):
                stream.closed = True
                stream.window_event.set()
                if stream.task is not None:
                    stream.task.cancel()
            session.mux_http_streams.clear()
            for ws_stream in tuple(session.mux_ws_streams.values()):
                ws_stream.closed = True
                self._enqueue_ws_disconnect(ws_stream, 1001)
                if ws_stream.task is not None:
                    ws_stream.task.cancel()
            session.mux_ws_streams.clear()
            for task in tuple(session.mux_tasks):
                task.cancel()
            session.mux_tasks.clear()
            row = self.records.get(identifier, {})
            self._event(
                "disconnected",
                identifier=identifier,
                peer=peer or row.get("key"),
                cause=cause,
                device_name=device_name or row.get("name"),
                network=network or row.get("network"),
                idle_seconds=time.monotonic() - session.used,
                last_request_at=(
                    int(session.last_request_at)
                    if session.last_request_at is not None
                    else None
                ),
            )
        for key, exchange in tuple(self.exchanges.items()):
            if key[0] == identifier:
                if exchange.task:
                    exchange.task.cancel()
                self.exchanges.pop(key, None)
        for key, websocket in tuple(self.websockets.items()):
            if key[0] == identifier:
                asyncio.create_task(self._close_phone_websocket(key, websocket))
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop: nothing could have opened a call yet
        stop = loop.create_task(
            self.audio.invalidate(identifier, cause=cause, session=session)
        )
        self._call_stops.add(stop)
        stop.add_done_callback(self._call_stops.discard)

    def _announce_idle_sessions(self) -> None:
        """Log a linked phone once when it stops sending requests (the 45 s status() window)."""
        now = time.monotonic()
        for identifier, session in tuple(self.sessions.items()):
            if now - session.used < 45 or identifier in self._idle_announced:
                continue
            self._idle_announced.add(identifier)
            row = self.records.get(identifier, {})
            self._event(
                "disconnected",
                identifier=identifier,
                peer=row.get("key"),
                cause="idle_timeout",
                device_name=row.get("name"),
                network=row.get("network"),
                idle_seconds=now - session.used,
                last_request_at=(
                    int(session.last_request_at)
                    if session.last_request_at is not None
                    else None
                ),
            )

    async def _maintain(self) -> None:
        try:
            while not self._closed:
                if not self.records:
                    await asyncio.sleep(5)
                    continue
                async with self._lock:
                    pruned = {}
                    for identifier, row in tuple(self.records.items()):
                        expired = not row["key"] and row["expires"] < time.time()
                        if expired:
                            if identifier not in self._expired_announced:
                                self._event(
                                    "invite_expired",
                                    identifier=identifier,
                                    cause="ttl_expired",
                                    record_state="expired",
                                )
                                self._expired_announced.add(identifier)
                            self._invalidate(identifier, cause="invite_expired")
                            self._pending_announced = {
                                item for item in self._pending_announced if item[0] != identifier
                            }
                            client = self.clients.pop(identifier, None)
                            if client:
                                await client.close()
                            pruned[identifier] = self.records.pop(identifier)
                    if pruned:
                        # Expired invitations go, so they never count toward
                        # MAX_PHONES or linger in phones.json.
                        try:
                            self._persist()
                        except Exception as error:
                            self.records.update(pruned)
                            self._report_error("prune", error)
                        else:
                            self._expired_announced.difference_update(pruned)
                    for key, exchange in tuple(self.exchanges.items()):
                        if time.monotonic() - exchange.used > 45:
                            if exchange.task:
                                exchange.task.cancel()
                            self.exchanges.pop(key, None)
                    self._announce_idle_sessions()
                # Saved phone approval is device-wide. A busy or absent agent
                # daemon must not disconnect it, and connection attempts must
                # never hold the lock needed to revoke another phone.
                for identifier, row in tuple(self.records.items()):
                    if identifier not in self.clients and (row["key"] or row["expires"] >= time.time()):
                        try:
                            if await self.directory_ready(row["origin"]) and identifier in self.records:
                                await self._client(identifier)
                                self._maintenance_errors.pop(f"maintenance:{identifier}", None)
                        except Exception as exc:
                            # Keep the transport resilient without exposing raw URLs or errors.
                            self._report_error(f"maintenance:{identifier}", exc, identifier)
                    client = self.clients.get(identifier)
                    if (
                        client
                        and self.review_token
                        and hmac.compare_digest(
                            str(row.get("review_token_hash", "")),
                            hashlib.sha256(self.review_token.encode()).hexdigest(),
                        )
                    ):
                        for peer_item in client.peers():
                            if not peer_item["approved"]:
                                try:
                                    await self.approve(
                                        identifier, peer_item["key"], _return_status=False
                                    )
                                except Exception as exc:
                                    self._report_error("review_approve", exc, identifier)
                await asyncio.sleep(5)
        except asyncio.CancelledError:
            pass

    def _asking_phone(self) -> dict:
        row = self.records.get(current_phone.get())
        if row is None:
            raise PhoneLinkError("Open this on a paired phone.")
        return row

    async def notifications(self) -> dict:
        """The asking phone's switches and what its relay can reach, never its token or key."""
        row = self._asking_phone()
        await self.directory_ready(row["origin"])
        entry = row.get("notify") or {}
        return {
            "platforms": self._push_platforms.get(row["origin"], []),
            "on": bool(entry),
            **{name: entry.get(name, True) for name in SWITCHES},
        }

    async def set_notifications(self, entry: dict | None) -> dict:
        """Tell the asking phone from now on, with its token and key; None turns it off."""
        if entry is not None and not valid_entry(entry):
            raise PhoneLinkError("Your computer could not read these notification settings.")
        async with self._lock:
            row = self._asking_phone()
            before, row["notify"] = row.get("notify"), entry
            try:
                self._persist()
            except BaseException:
                row["notify"] = before
                raise
        return {"on": bool(entry)}

    async def _notify_loop(self) -> None:
        while True:
            await asyncio.sleep(1)
            try:
                await self._send_notes()
            except Exception as error:
                self._report_error("notify", error)

    async def _send_notes(self) -> None:
        """Hand each note that is due to every phone that wants it."""
        now = self._notifier.clock()
        for session, kind, text, approval in self._notifier.due():
            phones = [key for key, row in self.records.items() if (row.get("notify") or {}).get(kind)]
            if phones:
                title = await asyncio.to_thread(chat_title, session)
                note = {"title": title, "kind": kind, "text": text, "approval": approval}
                self._notes.update({(phone, session.session_id): (now, now, note) for phone in phones})
        waiting = [key for key, (_, due, _) in self._notes.items() if due <= now]
        for error in await asyncio.gather(*map(self._send_note, waiting), return_exceptions=True):
            if isinstance(error, Exception):
                self._report_error("notify", error)

    async def _send_note(self, key: tuple[str, str]) -> None:
        """Push one note, or keep it while the relay is out of reach."""
        made, due, note = held = self._notes[key]
        phone, chat = key
        row, client, result = self.records.get(phone, {}), self.clients.get(phone), ""
        entry = row.get("notify")
        if entry and self._notifier.clock() - made < NOTE_LIFE:
            if client is None or client.status()["state"] != "online":
                return
            if not await self.directory_ready(row["origin"]):
                return
            if entry["platform"] in self._push_platforms.get(row["origin"], ()):
                body = NOTE_LABELS[note["kind"]]
                if note["text"] and entry["show_text"]:
                    body += ": " + note["text"]
                payload = {"title": note["title"], "body": body, "session": chat, "kind": note["kind"]}
                if note["kind"] == "approval" and note["text"] and entry["show_text"] and note["approval"]:
                    payload["approval"] = note["approval"]
                result = await client.push(
                    platform=entry["platform"],
                    token=entry["token"],
                    sealed=seal(
                        base64.b64decode(entry["key"]),
                        payload,
                    ),
                    replace=hashlib.sha256(chat.encode()).hexdigest()[:32],
                )
        if self._notes.get(key) is held:
            del self._notes[key]
        if result in ("limited", "busy") and due == made:
            self._notes.setdefault(key, (made, self._notifier.clock() + 30, note))  # once more
        elif result == "gone":
            async with self._lock:
                if row.get("notify") is entry:
                    row["notify"] = None
                    self._persist()

    async def status(self, *, refresh: bool = False, actor: dict | None = None) -> dict:
        await self.start()
        if self._touch_tasks:
            await asyncio.gather(*tuple(self._touch_tasks), return_exceptions=True)
        if refresh:
            self._network_cache = (0, None)
            self._capabilities.clear()
        network = await self.network()
        state, message = (
            "connect_needed",
            "PhoneLink needs a Kollab connection. Open Network to check or connect this computer.",
        )
        if network:
            try:
                ready = await self.directory_ready(network["origin"])
                state = "ready" if ready else "service_update"
                message = (
                    "Scan with your phone's camera, then approve it here."
                    if ready
                    else "Your connection service needs a PhoneLink update before it can open Kollab on your phone."
                )
            except Exception as exc:
                self._report_error("status", exc)
                state, message = (
                    "offline",
                    "The connection service could not be reached. Check your connection and try again.",
                )
            else:
                self._maintenance_errors.pop("status", None)
        phones = []
        for identifier, row in self.records.items():
            client = self.clients.get(identifier)
            peers = client.peers() if client else []
            token_hash = hashlib.sha256(self.review_token.encode()).hexdigest()
            if self.review_token and hmac.compare_digest(
                str(row.get("review_token_hash", "")), token_hash
            ):
                for peer_item in peers:
                    if not peer_item["approved"]:
                        try:
                            await self.approve(identifier, peer_item["key"], _return_status=False)
                        except Exception as exc:
                            self._report_error("review_approve", exc, identifier)
                peers = client.peers() if client else []
            pending = []
            if not row["key"] and (row.get("review") or row["expires"] >= time.time()):
                pending = [{"key": p["key"], "code": pairing_code(p["key"])} for p in peers if not p["approved"]]
                for peer_item in pending:
                    marker = (identifier, peer_item["key"])
                    if marker not in self._pending_announced:
                        self._pending_announced.add(marker)
                        self._event(
                            "invite_opened",
                            identifier=identifier,
                            peer=peer_item["key"],
                            # The phone opened the invite; a web UI poll only noticed it.
                            actor=None,
                            record_state="pending",
                        )
                        self._event(
                            "pairing_code_shown",
                            identifier=identifier,
                            peer=peer_item["key"],
                            actor=actor,
                            record_state="pending",
                        )
            session = self.sessions.get(identifier)
            connected = bool(
                session
                and client
                and client.status()["state"] == "online"
                and any(p["key"] == row["key"] and p["session"] == session.phone_session for p in peers)
                and time.monotonic() - session.used < 45
            )
            phones.append(
                {
                    "id": identifier,
                    "name": row["name"],
                    "linked": bool(row["key"]),
                    "connected": connected,
                    "expires_at": row["expires"],
                    "last_seen": row["seen"] or None,
                    "fingerprint": host_fingerprint(row["host"]) if row["host"] else "",
                    "pending": pending,
                }
            )
        return {
            "state": state,
            "message": message,
            "network": network["network"] if network else "",
            "device": network["device"] if network else "",
            "phones": phones,
        }

    async def offer(self, name: str, actor: dict | None = None, *, review: bool = False) -> dict:
        await self.start()
        if not isinstance(name, str) or len(name.strip()) > 48 or (name.strip() and not name.strip().isprintable()):
            self._event(
                "denied", actor=actor, cause="invalid_name", device_name=name
            )
            raise PhoneLinkError("Use a phone name of at most 48 printable characters.")
        status = await self.status(refresh=True, actor=actor)
        if status["state"] != "ready":
            self._event(
                "denied",
                actor=actor,
                cause="service_unavailable",
                device_name=name,
                network=status.get("network"),
            )
            raise PhoneLinkError(status["message"])
        network = await self.network()
        async with self._lock:
            if len(self.records) >= MAX_PHONES:
                self._event(
                    "denied",
                    actor=actor,
                    cause="phone_limit",
                    device_name=name.strip() or "My Phone",
                    network=network.get("network") if network else None,
                )
                raise PhoneLinkError("Up to eight phones can be saved. Remove a phone before adding another.")
            identifier = secrets.token_hex(16)
            self.records[identifier] = {
                "name": name.strip() or "My Phone",
                "origin": network["origin"],
                "network": safe_event_label(network.get("network"), max_length=128),
                "key": "",
                "host": "",
                "seen": 0,
                "created": int(time.time()),
                "expires": 253402300799 if review else int(time.time()) + 300,
                **(
                    {
                        "review": True,
                        "review_token_hash": hashlib.sha256(self.review_token.encode()).hexdigest(),
                    }
                    if review
                    else {}
                ),
            }
        try:
            client = await self._client(identifier)
            async with self._lock:
                if identifier not in self.records:
                    raise PhoneLinkError("That invitation has been removed.")
                self._persist()
        except BaseException:
            async with self._lock:
                self.records.pop(identifier, None)
                self._persist()
                client = self.clients.pop(identifier, None)
                if client:
                    await client.close()
            raise
        async with self._lock:
            if identifier not in self.records:
                raise PhoneLinkError("That invitation has been removed.")
            self.records[identifier]["host"] = client.public_key
            self._persist()
            fragment = urlencode(
                {
                    "v": "1",
                    "id": identifier,
                    "room": client.state.room,
                    "host": client.public_key,
                    "expires": self.records[identifier]["expires"],
                    **({"review": "1"} if review else {}),
                }
            )
            link = network["origin"] + "/relay/v1/phone/#" + fragment
            result = {
                "id": identifier,
                "name": self.records[identifier]["name"],
                "expires_at": self.records[identifier]["expires"],
                "fingerprint": host_fingerprint(client.public_key),
                "link": link,
                "qr_svg": segno.make(link, error="m").svg_inline(scale=4, border=4, dark="#000", light="#fff"),
            }
            self._event(
                "invite_created",
                identifier=identifier,
                actor=actor,
                record_state="pending",
            )
            return result

    async def review_offer(self, token: str) -> dict:
        """Return the single persistent review invite only to a token holder."""
        async with self._review_lock:
            return await self._review_offer(token)

    async def _review_offer(self, token: str) -> dict:
        await self.start()
        candidate = token if isinstance(token, str) else ""
        if not self.review_token or not hmac.compare_digest(
            candidate.encode("utf-8"), self.review_token.encode("utf-8")
        ):
            self._event("denied", cause="review_token_rejected")
            raise PhoneLinkError("Review pairing is unavailable.")
        fingerprint = hashlib.sha256(self.review_token.encode()).hexdigest()
        for identifier, row in self.records.items():
            if (
                row.get("review")
                and hmac.compare_digest(
                    str(row.get("review_token_hash", "")), fingerprint
                )
            ):
                client = self.clients.get(identifier) or await self._client(identifier)
                fragment = urlencode({"v": "1", "id": identifier, "room": client.state.room,
                                      "host": client.public_key, "expires": row["expires"], "review": "1"})
                link = row["origin"] + "/relay/v1/phone/#" + fragment
                return {"id": identifier, "name": row["name"], "expires_at": row["expires"],
                        "fingerprint": host_fingerprint(client.public_key), "link": link,
                        "qr_svg": segno.make(link, error="m").svg_inline(scale=4, border=4, dark="#000", light="#fff")}
        return await self.offer("App Review", review=True)

    async def approve(
        self, identifier: str, key: str, actor: dict | None = None, *, _return_status: bool = True
    ) -> dict:
        await self.start()
        async with self._lock:
            row = self.records.get(identifier)
            client = self.clients.get(identifier)
            if not row or not client or row["key"] or row["expires"] < time.time():
                self._event(
                    "denied",
                    identifier=identifier,
                    actor=actor,
                    cause="invitation_not_waiting",
                )
                raise PhoneLinkError("That invitation is no longer waiting for approval. Create a new QR code.")
            if not any(peer["key"] == key and not peer["approved"] for peer in client.peers()):
                self._event(
                    "denied",
                    identifier=identifier,
                    actor=actor,
                    cause="phone_not_waiting",
                )
                raise PhoneLinkError("That phone is no longer waiting to connect.")
            # Pin in durable metadata first; no incoming request runs before
            # both metadata and the existing transport's approval are saved.
            row["key"] = key
            try:
                self._persist()
                self._read_contexts[identifier] = SessionReadContext(
                    owner_id="local", phone_id=identifier
                )
                client.approve(key)
            except BaseException:
                self._read_contexts.pop(identifier, None)
                row["key"] = ""
                self._persist()
                raise
        self._pending_announced = {
            item for item in self._pending_announced if item[0] != identifier
        }
        self._event(
            "approved",
            identifier=identifier,
            peer=key,
            actor=actor,
            record_state="linked",
        )
        return await self.status(actor=actor) if _return_status else {"approved": True}

    async def revoke(
        self,
        identifier: str,
        actor: dict | None = None,
        *,
        close_client: bool = True,
        return_status: bool = True,
    ) -> dict:
        await self.start()
        async with self._lock:
            row = self.records.get(identifier)
            if row is None:
                self._event(
                    "denied",
                    identifier=identifier,
                    actor=actor,
                    cause="phone_not_saved",
                )
                raise PhoneLinkError("That phone is no longer saved.")
            del self.records[identifier]
            try:
                self._persist()
            except BaseException:
                self.records[identifier] = row
                raise
            context = self._read_contexts.pop(identifier, None)
            if context is not None:
                context.revoked = True
                get_daemon_pool().close_streams_for_context(context)
            self._maintenance_errors.pop(f"maintenance:{identifier}", None)
            event_name = "revoked" if row["key"] else "invitation_cancelled"
            self._event(
                event_name,
                identifier=identifier,
                peer=row["key"] or None,
                actor=actor,
                cause="user_action",
                record_state="linked" if row["key"] else "pending",
                device_name=row["name"],
                network=row["network"],
            )
            self._invalidate(
                identifier,
                cause=event_name,
                peer=row["key"] or None,
                device_name=row["name"],
                network=row["network"],
            )
            self._pending_announced = {
                item for item in self._pending_announced if item[0] != identifier
            }
            self._expired_announced.discard(identifier)
            client = self.clients.pop(identifier, None) if close_client else None
            if client is not None:
                # Disconnect the whole phone-only room. It cannot route to
                # any agent-network peer, and no identity files are deleted.
                await client.close()
        if return_status:
            return await self.status(actor=actor)
        return {"revoked": True}

    async def _receive(
        self, identifier: str, peer: str, method: str, payload: dict
    ) -> dict:
        row = self.records.get(identifier)
        client = self.clients.get(identifier)
        if not row or row["key"] != peer or not client:
            raise RelayError("phone is not approved")
        phone_session = next(
            (p["session"] for p in client.peers() if p["key"] == peer), ""
        )
        host_session = client.status()["session"]
        if method == "phone_unpair":
            # The authenticated relay peer already identifies the phone. Never
            # accept a phone id from this request; a phone can revoke only its
            # own saved link.
            if payload:
                raise RelayError("phone unpair does not accept a phone id or arguments")
            await self.revoke(identifier, close_client=False, return_status=False)
            return {"revoked": True}
        if method == "phone_session":
            client_api_version = payload.get("api_version", PHONE_APP_API_VERSION)
            if type(client_api_version) is not int or client_api_version < 0:
                raise RelayError("invalid phone API version")
            if client_api_version < PHONE_MIN_CLIENT_API:
                return {
                    "error_code": PHONE_APP_TOO_OLD,
                    **_phone_version_hello(),
                }
            if not isinstance(payload.get("public_key"), str) or not KEY.fullmatch(payload["public_key"]):
                raise RelayError("invalid phone session key")
            self._update_phone_locale(identifier, payload)
            phone_x25519_bytes = bytes.fromhex(payload["public_key"])
            private = PrivateKey.generate()
            host_x25519_bytes = private.public_key.encode()
            pq_kem: str | None = None
            pq_ciphertext_b64: str | None = None
            if "pq_kem" in payload or "pq_public_key" in payload:
                if payload.get("pq_kem") != PQ_KEM or not isinstance(payload.get("pq_public_key"), str):
                    raise RelayError("invalid post-quantum session key")
                try:
                    pq_pk = base64.b64decode(payload["pq_public_key"], validate=True)
                    if (
                        len(pq_pk) != MLKEM768_PK_BYTES
                        or base64.b64encode(pq_pk).decode() != payload["pq_public_key"]
                    ):
                        raise ValueError("invalid ML-KEM-768 public key encoding")
                    pq_shared, pq_ct = mlkem768_encapsulate(pq_pk)
                    incoming, outgoing = session_keys_pq(
                        pq_shared,
                        crypto_scalarmult(bytes(private), phone_x25519_bytes),
                        host_session,
                        phone_session,
                        host_x25519_bytes,
                        phone_x25519_bytes,
                        pq_pk,
                        pq_ct,
                    )
                except Exception:
                    raise RelayError("invalid post-quantum session key") from None
                pq_kem = PQ_KEM
                pq_ciphertext_b64 = base64.b64encode(pq_ct).decode()
            else:
                shared = Box(private, PublicKey(phone_x25519_bytes)).shared_key()
                incoming, outgoing = session_keys(shared, host_session, phone_session)

            self._invalidate(identifier, cause="session_replaced")
            frame_compression = payload.get("frame_compression") is True
            coalesce_reads = payload.get("coalesce_reads") is True
            zero_body_autorun = payload.get("zero_body_autorun") is True
            one_message = payload.get("one_message") is True
            mux_enabled = False
            if pq_kem is not None and payload.get("mux") is True:
                set_raw_handler = getattr(client, "set_raw_message_handler", None)
                if set_raw_handler is not None:
                    set_raw_handler(
                        lambda p, ps, hs, raw, _id=identifier: self._receive_mux(
                            _id, p, ps, hs, raw
                        )
                    )
                    mux_enabled = True
            requested_batch = payload.get("mux_max_batch")
            if type(requested_batch) is int and requested_batch >= 4096:
                mux_max_batch = min(requested_batch, MUX_MAX_BATCH_BYTES)
            else:
                mux_max_batch = MUX_MAX_BATCH_BYTES
            requested_chunk = payload.get("max_chunk")
            if type(requested_chunk) is int and requested_chunk >= LEGACY_CHUNK:
                chunk_size = min(requested_chunk, CHUNK if frame_compression else UNCOMPRESSED_CHUNK)
            else:
                chunk_size = LEGACY_CHUNK
            incoming_box = SecretBox(incoming)
            outgoing_box = SecretBox(outgoing)
            session_obj = PhoneSession(
                incoming_box,
                outgoing_box,
                host_session,
                phone_session,
                frame_compression=frame_compression,
                chunk_size=chunk_size,
                coalesce_reads=coalesce_reads,
                zero_body_autorun=zero_body_autorun,
                one_message=one_message,
                pq_kem=pq_kem,
                mux=mux_enabled,
                mux_max_batch=mux_max_batch,
            )
            if mux_enabled:
                def _on_mux_error(
                    _exc: Exception,
                    *,
                    _identifier=identifier,
                    _session_obj=session_obj,
                ) -> None:
                    if self.sessions.get(_identifier) is _session_obj:
                        self._invalidate(_identifier, cause="mux_send_failed")

                async def _send_mux_packet(
                    ciphertext: str,
                    *,
                    _client=client,
                    _peer=peer,
                    _host_session=host_session,
                    _phone_session=phone_session,
                ) -> None:
                    await _client.send_raw_ciphertext(
                        _peer,
                        ciphertext,
                        expected_local_session=_host_session,
                        expected_peer_session=_phone_session,
                        on_error=lambda code: _on_mux_error(
                            RelayError("relay rejected a PhoneLink mux frame: " + code)
                        ),
                    )

                session_obj.mux_pump = MuxOutboundPump(
                    _send_mux_packet,
                    outgoing_box,
                    max_batch=mux_max_batch,
                    compress=frame_compression,
                    on_error=_on_mux_error,
                )
            self.sessions[identifier] = session_obj
            self._event(
                "connected",
                identifier=identifier,
                peer=peer,
                cause="phone_session",
                record_state="linked",
            )
            reply = {
                "public_key": host_x25519_bytes.hex(),
                "name": row["name"],
                "computer_name": socket.gethostname().split(".", 1)[0]
                or "Kollab Computer",
                "protocol": PHONE_PROTOCOL,
                "frame_compression": frame_compression,
                "chunk_size": chunk_size,
                "coalesce_reads": coalesce_reads,
                "zero_body_autorun": zero_body_autorun,
                "one_message": one_message,
                "request_lanes": dict(PHONE_REQUEST_LANES),
                **_phone_version_hello(),
            }
            if pq_kem is not None and pq_ciphertext_b64 is not None:
                reply["pq_kem"] = pq_kem
                reply["pq_ciphertext"] = pq_ciphertext_b64
            if mux_enabled:
                reply["mux"] = True
                reply["mux_max_batch"] = mux_max_batch
            return reply
        session = self.sessions.get(identifier)
        if session is not None and session.mux:
            raise RelayError("this phone session uses the push transport")
        if method == "phone_diagnostic":
            if (
                not session
                or (session.host_session, session.phone_session)
                != (host_session, phone_session)
            ):
                raise RelayError("phone session is unavailable")
            diagnostic = normalize_phone_diagnostic(payload)
            if diagnostic is None:
                # Never valid, so answer rather than fail: the phone drops it
                # instead of resending it ahead of every later report.
                return {"accepted": False}
            self._event(
                "phone_diagnostic",
                identifier=identifier,
                peer=peer,
                phone_event=diagnostic["event"],
                close_code=diagnostic.get("close_code"),
                close_reason=diagnostic.get("close_reason"),
                retry_count=diagnostic.get("retry_count"),
            )
            return {"accepted": True}
        if (
            method != "phone_http"
            or not session
            or (session.host_session, session.phone_session) != (host_session, phone_session)
        ):
            raise RelayError("phone session is unavailable")
        read_context = self._read_contexts.get(identifier)
        if read_context is None or read_context.revoked:
            raise RelayError("phone session is unavailable")
        try:
            raw = base64.b64decode(payload["packet"], validate=True)
            packet = session.incoming.decrypt(raw)
            if not session.frame_compression and packet.startswith(_PHONE_FRAME_MAGIC):
                raise ValueError("compressed frames were not negotiated")
            request = strict_json(decode_phone_frame(packet), limit=PHONE_FRAME_MAX_BYTES)
            sequence = request.pop("seq")
            if not session.received_window.accept(sequence):
                raise ValueError()
        except Exception:
            raise RelayError("invalid phone session packet") from None
        session.used = time.monotonic()
        session.last_request_at = time.time()
        self._idle_announced.discard(identifier)
        self._schedule_touch(identifier, row)
        if request.get("op") in CALL_OPS:
            result = await self._call(identifier, session, request)
        elif request.get("op") in WS_OPS:
            try:
                result = await self._websocket(identifier, session, request)
            except PhoneLinkError as exc:
                result = {"error": str(exc)}
        else:
            try:
                result = await self._http(
                    identifier,
                    request,
                    read_context=read_context,
                    chunk_size=session.chunk_size,
                    coalesce_headers=session.coalesce_reads,
                    zero_body_autorun=session.zero_body_autorun,
                    one_message=session.one_message,
                )
            except PhoneLinkError as exc:
                result = {"error": str(exc)}
        if self.sessions.get(identifier) is not session:
            raise RelayError("phone session changed")
        result["seq"] = session.sent
        session.sent += 1
        response_packet = json.dumps(result, separators=(",", ":")).encode()
        if len(response_packet) > PHONE_FRAME_MAX_BYTES:
            raise RelayError("phone session response exceeds its frame limit")
        if session.frame_compression:
            response_packet = encode_phone_frame(response_packet)
        return {
            "packet": base64.b64encode(session.outgoing.encrypt(response_packet)).decode()
        }

    async def _call(self, identifier: str, session: PhoneSession, request: dict) -> dict:
        """Route one call op to the broker, bound to this phone's session object."""
        op = request.get("op")
        try:
            if (
                set(request) - CALL_FIELDS.get(op, frozenset())
                or len(json.dumps(request, separators=(",", ":"))) > MAX_CALL_MESSAGE_BYTES
            ):
                raise PhoneCallError("call_invalid")  # unknown field or over the cap
            if op == "call_open":
                return await self.audio.open(
                    identifier,
                    session,
                    request.get("id"),
                    request.get("voice_session_id"),
                    request.get("generation"),
                )
            if op == "call_tick":
                mic_text = request.get("mic")
                if not isinstance(mic_text, str) or len(mic_text) != MIC_B64_CHARS:
                    raise PhoneCallError("call_invalid")  # refuse before decoding
                try:
                    mic = base64.b64decode(mic_text, validate=True)
                except (TypeError, ValueError):
                    raise PhoneCallError("call_invalid") from None
                return await self.audio.tick(
                    identifier, session, request.get("id"), request.get("n"), mic
                )
            await self.audio.close(identifier, session, request.get("id"))
            return {"ok": True}
        except PhoneCallError as exc:
            if exc.code == "call_invalid" and op == "call_tick":
                # An invalid tick ends the call (sprint plan section 2: fail closed).
                await self.audio.invalidate(identifier, cause="invalid_tick")
            return {"error": exc.code}

    async def _websocket(self, phone: str, session: PhoneSession, request: dict) -> dict:
        """Bridge a phone mux stream to one authenticated engine ASGI WebSocket."""
        operation = request.get("op")
        mux_id = request.get("id")
        if not isinstance(mux_id, str) or not ID.fullmatch(mux_id):
            raise PhoneLinkError("Invalid WebSocket stream.")
        key = (phone, mux_id)
        websocket = self.websockets.get(key)
        if operation == "WS_OPEN":
            if websocket is not None or sum(item[0] == phone for item in self.websockets) >= 8:
                raise PhoneLinkError("Too many WebSocket streams are open.")
            path = request.get("path")
            parsed = urlsplit(path) if isinstance(path, str) else None
            decoded = unquote(parsed.path) if parsed else ""
            if (
                not parsed
                or parsed.scheme
                or parsed.netloc
                or parsed.fragment
                or parsed.path != decoded
                or not re.fullmatch(r"/sessions/[^/]+/code/terminal", decoded)
                or "\\" in decoded
                or "\x00" in decoded
                or any(part in {".", ".."} for part in decoded.split("/"))
            ):
                raise PhoneLinkError("This WebSocket is not available to PhoneLink.")
            token = get_token() or read_token_from_disk()
            if not isinstance(token, str) or not token:
                raise PhoneLinkError("The engine authentication token is unavailable.")
            websocket = PhoneWebSocket(decoded)
            self.websockets[key] = websocket
            query = parsed.query.encode()
            scope = {
                "type": "websocket",
                "asgi": {"version": "3.0", "spec_version": "2.4"},
                "http_version": "1.1",
                "scheme": "ws",
                "path": decoded,
                "raw_path": parsed.path.encode(),
                "query_string": query,
                "root_path": "",
                "headers": [
                    (b"authorization", ("Bearer " + token).encode()),
                    (b"host", b"127.0.0.1"),
                ],
                "client": ("127.0.0.1", 0),
                "server": ("127.0.0.1", 0),
                "subprotocols": [],
                "state": {},
            }
            first_receive = True

            async def receive():
                nonlocal first_receive
                if first_receive:
                    first_receive = False
                    return {"type": "websocket.connect"}
                if not websocket.accepted.is_set():
                    await websocket.accepted.wait()
                if not getattr(receive, "authenticated", False):
                    receive.authenticated = True
                    return {
                        "type": "websocket.receive",
                        "text": json.dumps({"type": "auth", "token": token}),
                    }
                return await websocket.incoming.get()

            async def send(event):
                if event["type"] == "websocket.accept":
                    websocket.accepted.set()
                elif event["type"] == "websocket.send":
                    text = event.get("text")
                    binary = event.get("bytes")
                    await websocket.outgoing.put({
                        "event": "message",
                        "data": text if text is not None else base64.b64encode(binary or b"").decode(),
                        **({"binary": True} if binary is not None else {}),
                    })
                elif event["type"] == "websocket.close":
                    websocket.closed = True
                    await websocket.outgoing.put({"event": "close", "code": event.get("code", 1000)})

            async def run_app():
                try:
                    await self.app(scope, receive, send)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("PhoneLink WebSocket ASGI bridge failed")
                finally:
                    websocket.closed = True
                    websocket.accepted.set()
                    if websocket.outgoing.full():
                        with contextlib.suppress(asyncio.QueueEmpty):
                            websocket.outgoing.get_nowait()
                    with contextlib.suppress(asyncio.QueueFull):
                        websocket.outgoing.put_nowait({"event": "close", "code": 1000})

            websocket.task = asyncio.create_task(run_app(), name="kollab-phone-websocket")
            try:
                await asyncio.wait_for(websocket.accepted.wait(), timeout=15)
            except TimeoutError:
                await self._close_phone_websocket(key, websocket)
                raise PhoneLinkError("The engine WebSocket did not open.") from None
            return {"opened": True}
        if websocket is None:
            raise PhoneLinkError("This WebSocket stream has ended.")
        if operation == "WS_CLOSE":
            await self._close_phone_websocket(key, websocket)
            return {"closed": True}
        raw = request.get("data")
        if raw is not None:
            if not isinstance(raw, str):
                raise PhoneLinkError("WebSocket message exceeds its limit.")
            try:
                message_size = len(raw.encode("utf-8"))
            except UnicodeEncodeError:
                raise PhoneLinkError("WebSocket message exceeds its limit.") from None
            if message_size > 256 * 1024:
                raise PhoneLinkError("WebSocket message exceeds its limit.")
            await websocket.incoming.put({"type": "websocket.receive", "text": raw})
            return {"sent": True}
        if websocket.closed and websocket.outgoing.empty():
            return {"event": "close", "code": 1000}
        try:
            return await asyncio.wait_for(websocket.outgoing.get(), timeout=240)
        except TimeoutError:
            return {"event": "waiting"}

    async def _close_phone_websocket(self, key: tuple[str, str], websocket: PhoneWebSocket) -> None:
        if self.websockets.get(key) is websocket:
            self.websockets.pop(key, None)
        websocket.closed = True
        task = websocket.task
        if task and not task.done():
            task.cancel()
        with contextlib.suppress(asyncio.QueueFull):
            websocket.incoming.put_nowait({"type": "websocket.disconnect", "code": 1000})
        websocket.task = None
        if task and task is not asyncio.current_task():
            await asyncio.gather(task, return_exceptions=True)

    def _touch(self, identifier: str, row: dict) -> None:
        """Remember when this phone last spoke; saved at most once a minute."""
        now = int(time.time())
        if now - row["seen"] >= SEEN_SAVE_SECONDS:
            row["seen"] = now
            try:
                self._persist()
            except OSError:
                pass  # last-seen is informational; never fail the phone's request
            else:
                self._event(
                    "last_seen_updated",
                    identifier=identifier,
                    peer=row["key"],
                    last_seen_at=now,
                )

    def _schedule_touch(self, identifier: str, row: dict) -> None:
        """Persist last-seen off-thread for hot mux frames without stalling dispatch."""
        now = int(time.time())
        if now - row["seen"] < SEEN_SAVE_SECONDS:
            return
        row["seen"] = now
        peer = row["key"]

        async def _flush() -> None:
            try:
                await self._persist_async()
            except OSError:
                pass
            else:
                self._event(
                    "last_seen_updated",
                    identifier=identifier,
                    peer=peer,
                    last_seen_at=now,
                )

        task = asyncio.create_task(_flush(), name="kollab-phone-touch")
        self._touch_tasks.add(task)
        task.add_done_callback(self._touch_tasks.discard)

    def _phone_app(self, identifier: str, path: str, *, gzip_css: bool = False) -> tuple[str, bytes]:
        directory = app_directory()
        client = self.clients.get(identifier)
        if directory is None or client is None:
            raise PhoneLinkError("The phone app is not built on this computer.")
        name = unquote(urlsplit(path).path).removeprefix("/phone-app/")
        if name == "manifest.json":
            try:
                sig_entries = []
                for entry in _app_files(directory, gzip_css):
                    st = entry.stat()
                    sig_entries.append((entry.name, st.st_ino, st.st_mtime_ns, st.st_size))
                signature = (_app_serial(), tuple(sig_entries))
            except OSError:
                signature = None
            cache_key = (directory, client.public_key, gzip_css)
            cached_manifest = self._manifest_cache.get(cache_key)
            if signature is not None and cached_manifest is not None and cached_manifest[0] == signature:
                return "application/json", cached_manifest[1]
            manifest = signed_app_manifest(directory, client.public_key, client.sign, gzip_css=gzip_css)
            if signature is not None:
                if len(self._manifest_cache) >= 16:
                    self._manifest_cache.clear()
                self._manifest_cache[cache_key] = (signature, manifest)
            return "application/json", manifest
        target = directory / name
        if not APP_NAME.fullmatch(name) or not target.is_file() or target.is_symlink():
            raise PhoneLinkError("That phone app file does not exist.")
        st = target.stat()
        cached_file = self._static_cache.get(target)
        if (
            cached_file is not None
            and cached_file[0] == st.st_ino
            and cached_file[1] == st.st_mtime_ns
            and cached_file[2] == st.st_size
        ):
            return "application/octet-stream", cached_file[3]
        data = target.read_bytes()
        if len(self._static_cache) >= 16:
            self._static_cache.clear()
        self._static_cache[target] = (st.st_ino, st.st_mtime_ns, st.st_size, data)
        return "application/octet-stream", data

    @staticmethod
    def _validate_http_request(
        method: object, path: object, headers: object, size: object
    ) -> tuple[str, list[list[str]]]:
        from .routes.plugins import remote_plugin_route_allowed

        try:
            parsed = urlsplit(path) if isinstance(path, str) else None
        except ValueError:
            raise PhoneLinkError("Invalid app address.") from None
        decoded = unquote(parsed.path) if parsed else ""
        if (
            method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}
            or not parsed
            or parsed.scheme
            or parsed.netloc
            or not decoded.startswith("/")
            or "\\" in decoded
            or "\x00" in decoded
            or any(part in {".", ".."} for part in decoded.split("/"))
            or parsed.fragment
            # Plugin routes use an additional, narrower remote policy below.
            or (decoded.split("/")[1] not in API_ROOTS and decoded.split("/")[1] != "plugins")
            or not voice_route_allowed(str(method), decoded)
            or not management_route_allowed(str(method), decoded)
            or not remote_plugin_route_allowed(str(method), decoded)
        ):
            raise PhoneLinkError("This action is available only on the computer.")
        if type(size) is not int or not 0 <= size <= MAX_BODY or not isinstance(headers, list):
            raise PhoneLinkError("App request is too large.")
        clean_headers: list[list[str]] = []
        for entry in headers:
            if (
                not isinstance(entry, list)
                or len(entry) != 2
                or any(not isinstance(v, str) or len(v) > 2048 or "\r" in v or "\n" in v for v in entry)
            ):
                raise PhoneLinkError("Invalid app headers.")
            # x-kollab-confirmation-shown only records, in the PhoneLink event log, that the person
            # saw the approve or revoke confirmation (#3081); nothing grants access on it.
            if entry[0].lower() in {"content-type", "accept", "x-kollab-confirmation-shown"}:
                clean_headers.append(entry)
        return decoded, clean_headers

    @staticmethod
    def _enqueue_ws_disconnect(ws_stream: MuxWsStream, code: int = 1000) -> None:
        disconnect = {"type": "websocket.disconnect", "code": code}
        try:
            ws_stream.recv_queue.put_nowait(disconnect)
        except asyncio.QueueFull:
            while not ws_stream.recv_queue.empty():
                try:
                    ws_stream.recv_queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
            try:
                ws_stream.recv_queue.put_nowait(disconnect)
            except asyncio.QueueFull:
                pass

    def _track_mux_task(self, session: PhoneSession, task: asyncio.Task) -> None:
        session.mux_tasks.add(task)

        def _done(finished: asyncio.Task) -> None:
            session.mux_tasks.discard(finished)
            if not finished.cancelled():
                exc = finished.exception()
                if exc is not None:
                    logger.debug("PhoneLink mux task finished with %s", type(exc).__name__)

        task.add_done_callback(_done)

    def _receive_mux(
        self,
        identifier: str,
        peer: str,
        phone_session: str,
        host_session: str,
        raw: bytes,
    ) -> None:
        """Decrypt and dispatch one single-encrypted KMX1 multiplexed packet."""
        row = self.records.get(identifier)
        session = self.sessions.get(identifier)
        read_context = self._read_contexts.get(identifier)
        if (
            not row
            or row["key"] != peer
            or session is None
            or not session.mux
            or session.mux_pump is None
            or (session.host_session, session.phone_session) != (host_session, phone_session)
            or read_context is None
            or read_context.revoked
        ):
            raise RelayError("phone mux session is unavailable")
        seq, frames = open_mux_packet(session.incoming, raw)
        if not session.received_window.accept(seq):
            raise RelayError("replayed or expired phone mux packet")
        session.used = time.monotonic()
        session.last_request_at = time.time()
        self._idle_announced.discard(identifier)
        self._schedule_touch(identifier, row)
        for frame in frames:
            self._handle_mux_frame(identifier, peer, session, read_context, frame)

    def _mux_send_reset(self, session: PhoneSession, stream_id: int, error: str = "") -> None:
        pump = session.mux_pump
        if pump is None:
            return
        pump.discard_stream(stream_id)
        payload = json.dumps({"err": error} if error else {}, separators=(",", ":")).encode("utf-8")
        pump.enqueue(MuxFrame(FRAME_STREAM_RESET, stream_id, payload), PRIORITY_HIGH)

    def _handle_mux_frame(
        self,
        identifier: str,
        peer: str,
        session: PhoneSession,
        read_context: SessionReadContext,
        frame: MuxFrame,
    ) -> None:
        pump = session.mux_pump
        if pump is None:
            return
        ftype = frame.type
        sid = frame.stream_id

        if ftype == FRAME_PING:
            if len(frame.payload) <= 64:
                pump.enqueue(MuxFrame(FRAME_PONG, sid, frame.payload), PRIORITY_HIGH)
            return

        if ftype == FRAME_PONG:
            return

        if ftype == FRAME_DIAG:
            try:
                diag_payload = strict_json(frame.payload, limit=1024)
            except (ValueError, TypeError):
                return
            diagnostic = normalize_phone_diagnostic(diag_payload)
            if diagnostic is not None:
                self._event(
                    "phone_diagnostic",
                    identifier=identifier,
                    peer=peer,
                    phone_event=diagnostic["event"],
                    close_code=diagnostic.get("close_code"),
                    close_reason=diagnostic.get("close_reason"),
                    retry_count=diagnostic.get("retry_count"),
                )
            return

        if ftype == FRAME_WINDOW_UPDATE:
            stream = session.mux_http_streams.get(sid)
            if stream is not None and not stream.closed:
                try:
                    credit = decode_window_update(frame.payload)
                except ValueError:
                    return
                stream.send_window = min(stream.send_window + credit, MUX_INITIAL_WINDOW)
                stream.window_event.set()
            return

        if ftype == FRAME_STREAM_RESET:
            pump.discard_stream(sid)
            http_stream = session.mux_http_streams.pop(sid, None)
            if http_stream is not None:
                http_stream.closed = True
                http_stream.window_event.set()
                if http_stream.task is not None:
                    http_stream.task.cancel()
            ws_stream = session.mux_ws_streams.pop(sid, None)
            if ws_stream is not None:
                ws_stream.closed = True
                self._enqueue_ws_disconnect(ws_stream, 1000)
                if ws_stream.task is not None:
                    ws_stream.task.cancel()
            return

        if ftype == FRAME_HTTP_REQ:
            if sid == 0 or sid in session.mux_http_streams or sid in session.mux_ws_streams:
                self._mux_send_reset(session, sid, "Invalid app request.")
                return
            if len(session.mux_http_streams) + len(session.mux_ws_streams) >= MUX_MAX_STREAMS:
                self._mux_send_reset(session, sid, "Too many app requests. Try again shortly.")
                return
            try:
                meta, inline_body = decode_head_payload(frame.payload)
                method = meta.get("m")
                path = meta.get("p")
                headers = meta.get("h", [])
                size = meta.get("s", 0)
                end = meta.get("e") is True
                decoded, clean_headers = self._validate_http_request(method, path, headers, size)
            except (ValueError, TypeError, PhoneLinkError) as exc:
                message = str(exc) if isinstance(exc, PhoneLinkError) else "Invalid app request."
                self._mux_send_reset(session, sid, message)
                return
            if len(inline_body) > size or (end and len(inline_body) != size):
                self._mux_send_reset(session, sid, "Upload changed or exceeded its limit.")
                return
            if size + sum(stream.size for stream in session.mux_http_streams.values()) > 2 * MAX_BODY:
                self._mux_send_reset(session, sid, "Too many concurrent uploads. Try again shortly.")
                return
            app_asset = decoded.split("/")[1] == "phone-app"
            if app_asset and (method != "GET" or size):
                self._mux_send_reset(session, sid, "The phone app can only be read.")
                return
            stream = MuxHttpStream(
                stream_id=sid,
                method=str(method),
                path=str(path),
                headers=clean_headers,
                size=size,
                body=bytearray(inline_body),
                read_context=read_context,
                app_asset=app_asset,
            )
            session.mux_http_streams[sid] = stream
            if end or size == 0:
                task = asyncio.create_task(
                    self._serve_mux_http(identifier, session, stream),
                    name=f"kollab-phone-mux-http-{sid}",
                )
                stream.task = task
                self._track_mux_task(session, task)
            return

        if ftype == FRAME_HTTP_REQ_BODY:
            stream = session.mux_http_streams.get(sid)
            if stream is None or stream.closed or stream.task is not None:
                return
            try:
                chunk, end = decode_data_payload(frame.payload)
            except ValueError:
                session.mux_http_streams.pop(sid, None)
                stream.closed = True
                self._mux_send_reset(session, sid, "Invalid upload chunk.")
                return
            if len(stream.body) + len(chunk) > stream.size:
                session.mux_http_streams.pop(sid, None)
                stream.closed = True
                self._mux_send_reset(session, sid, "Upload changed or exceeded its limit.")
                return
            stream.body.extend(chunk)
            if end:
                if len(stream.body) != stream.size:
                    session.mux_http_streams.pop(sid, None)
                    stream.closed = True
                    self._mux_send_reset(session, sid, "Upload is incomplete.")
                    return
                task = asyncio.create_task(
                    self._serve_mux_http(identifier, session, stream),
                    name=f"kollab-phone-mux-http-{sid}",
                )
                stream.task = task
                self._track_mux_task(session, task)
            return

        if ftype == FRAME_WS_OPEN:
            if sid == 0 or sid in session.mux_ws_streams or sid in session.mux_http_streams:
                pump.enqueue(
                    MuxFrame(FRAME_WS_CLOSE, sid, encode_ws_close_payload(1008, "Invalid stream")),
                    PRIORITY_HIGH,
                )
                return
            if len(session.mux_http_streams) + len(session.mux_ws_streams) >= MUX_MAX_STREAMS:
                pump.enqueue(
                    MuxFrame(FRAME_WS_CLOSE, sid, encode_ws_close_payload(1013, "Too many streams")),
                    PRIORITY_HIGH,
                )
                return
            try:
                meta = strict_json(frame.payload, limit=2048)
                decoded = ws_route_allowed(meta.get("p", ""))
            except (ValueError, TypeError):
                decoded = None
            if decoded is None:
                pump.enqueue(
                    MuxFrame(FRAME_WS_CLOSE, sid, encode_ws_close_payload(1008, "Route not permitted")),
                    PRIORITY_HIGH,
                )
                return
            ws_stream = MuxWsStream(stream_id=sid, path=decoded)
            session.mux_ws_streams[sid] = ws_stream
            task = asyncio.create_task(
                self._serve_mux_ws(identifier, session, ws_stream, read_context),
                name=f"kollab-phone-mux-ws-{sid}",
            )
            ws_stream.task = task
            self._track_mux_task(session, task)
            return

        if ftype == FRAME_WS_MSG:
            ws_stream = session.mux_ws_streams.get(sid)
            if ws_stream is None or ws_stream.closed:
                return
            self._handle_mux_ws_msg(session, ws_stream, frame.payload)
            return

        if ftype == FRAME_WS_CLOSE:
            ws_stream = session.mux_ws_streams.pop(sid, None)
            if ws_stream is not None:
                code, _reason = decode_ws_close_payload(frame.payload)
                ws_stream.closed = True
                self._enqueue_ws_disconnect(ws_stream, code)
            return

        if ftype == FRAME_CALL_REQ:
            if len(session.mux_tasks) >= MUX_MAX_STREAMS + 8:
                return
            try:
                call_req = strict_json(frame.payload, limit=MAX_CALL_MESSAGE_BYTES)
            except (ValueError, TypeError):
                err = json.dumps({"error": "call_invalid"}, separators=(",", ":")).encode("utf-8")
                pump.enqueue(MuxFrame(FRAME_CALL_RES, sid, err), PRIORITY_HIGH)
                return

            async def _run_call() -> None:
                result = await self._call(identifier, session, call_req)
                if self.sessions.get(identifier) is session and session.mux_pump is not None:
                    encoded = json.dumps(result, separators=(",", ":")).encode("utf-8")
                    session.mux_pump.enqueue(MuxFrame(FRAME_CALL_RES, sid, encoded), PRIORITY_HIGH)

            task = asyncio.create_task(_run_call(), name=f"kollab-phone-mux-call-{sid}")
            self._track_mux_task(session, task)

    def _handle_mux_ws_msg(self, session: PhoneSession, ws_stream: MuxWsStream, payload: bytes) -> None:
        try:
            kind, fin, chunk = decode_ws_msg_payload(payload)
        except ValueError:
            return
        if ws_stream.frag_kind is not None and ws_stream.frag_kind != kind:
            ws_stream.frag_kind = None
            ws_stream.frag_buf.clear()
            return
        if len(ws_stream.frag_buf) + len(chunk) > WS_MAX_MESSAGE_BYTES:
            ws_stream.closed = True
            session.mux_ws_streams.pop(ws_stream.stream_id, None)
            self._enqueue_ws_disconnect(ws_stream, 1009)
            if session.mux_pump is not None:
                session.mux_pump.enqueue(
                    MuxFrame(FRAME_WS_CLOSE, ws_stream.stream_id, encode_ws_close_payload(1009, "Message too big")),
                    PRIORITY_HIGH,
                )
            return
        if not fin:
            ws_stream.frag_kind = kind
            ws_stream.frag_buf.extend(chunk)
            return
        if ws_stream.frag_kind is not None:
            ws_stream.frag_buf.extend(chunk)
            data = bytes(ws_stream.frag_buf)
            ws_stream.frag_buf.clear()
            ws_stream.frag_kind = None
        else:
            data = chunk
        if kind == WS_MSG_TEXT:
            text = data.decode("utf-8", errors="replace")
            if ws_stream.expect_phone_auth:
                ws_stream.expect_phone_auth = False
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict) and parsed.get("type") == "auth":
                        return  # Host already injected loopback bearer auth on connect.
                except ValueError:
                    pass
            event = {"type": "websocket.receive", "text": text}
        else:
            ws_stream.expect_phone_auth = False
            event = {"type": "websocket.receive", "bytes": data}
        try:
            ws_stream.recv_queue.put_nowait(event)
        except asyncio.QueueFull:
            ws_stream.closed = True
            session.mux_ws_streams.pop(ws_stream.stream_id, None)
            self._enqueue_ws_disconnect(ws_stream, 1008)
            if session.mux_pump is not None:
                session.mux_pump.enqueue(
                    MuxFrame(FRAME_WS_CLOSE, ws_stream.stream_id, encode_ws_close_payload(1008, "Receive queue full")),
                    PRIORITY_HIGH,
                )

    async def _mux_push_http_chunks(
        self,
        identifier: str,
        session: PhoneSession,
        stream: MuxHttpStream,
        data: bytes,
        *,
        end: bool,
        priority: int,
    ) -> None:
        pump = session.mux_pump
        if pump is None or stream.closed or self.sessions.get(identifier) is not session:
            return
        if not data:
            if end:
                pump.enqueue(
                    MuxFrame(FRAME_HTTP_RES_DATA, stream.stream_id, encode_data_payload(b"", end=True)),
                    priority,
                )
            return
        max_chunk = min(MUX_MAX_CHUNK_BYTES, session.mux_max_batch - 16)
        offset = 0
        total = len(data)
        while offset < total:
            while stream.send_window <= 0 and not stream.closed and self.sessions.get(identifier) is session:
                stream.window_event.clear()
                await stream.window_event.wait()
            if stream.closed or self.sessions.get(identifier) is not session or session.mux_pump is None:
                return
            take = min(max_chunk, stream.send_window, total - offset)
            chunk = data[offset : offset + take]
            offset += take
            stream.send_window -= take
            is_final = end and offset >= total
            session.mux_pump.enqueue(
                MuxFrame(FRAME_HTTP_RES_DATA, stream.stream_id, encode_data_payload(chunk, end=is_final)),
                priority,
            )

    async def _serve_mux_http(
        self, identifier: str, session: PhoneSession, stream: MuxHttpStream
    ) -> None:
        pump = session.mux_pump
        if pump is None:
            session.mux_http_streams.pop(stream.stream_id, None)
            return
        try:
            if stream.app_asset:
                try:
                    content_type, body = await asyncio.to_thread(
                        self._phone_app, identifier, stream.path, gzip_css=True
                    )
                except (OSError, PhoneLinkError):
                    self._mux_send_reset(session, stream.stream_id, "The computer could not send the app.")
                    return
                if stream.closed or self.sessions.get(identifier) is not session:
                    return
                headers = [["content-type", content_type], ["content-length", str(len(body))]]
                meta_end = {"st": 200, "h": headers, "e": True}
                head_with_body = encode_head_payload(meta_end, body)
                if 9 + len(head_with_body) <= session.mux_max_batch and len(body) <= stream.send_window:
                    stream.send_window -= len(body)
                    pump.enqueue(MuxFrame(FRAME_HTTP_RES_HEAD, stream.stream_id, head_with_body), PRIORITY_NORMAL)
                else:
                    head_only = encode_head_payload({"st": 200, "h": headers, "e": False})
                    pump.enqueue(MuxFrame(FRAME_HTTP_RES_HEAD, stream.stream_id, head_only), PRIORITY_NORMAL)
                    await self._mux_push_http_chunks(
                        identifier, session, stream, body, end=True, priority=PRIORITY_BULK
                    )
                return

            parsed = urlsplit(stream.path)
            headers = [(k.lower().encode(), v.encode()) for k, v in stream.headers]
            headers += [
                (b"authorization", ("Bearer " + (get_token() or read_token_from_disk())).encode()),
                (b"host", b"127.0.0.1"),
                (b"x-kollab-plugin-remote", b"1"),
            ]
            scope = {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.4"},
                "http_version": "1.1",
                "method": stream.method,
                "scheme": "http",
                "path": unquote(parsed.path),
                "raw_path": parsed.path.encode(),
                "query_string": parsed.query.encode(),
                "root_path": "",
                "headers": headers,
                "client": ("127.0.0.1", 0),
                "server": ("127.0.0.1", 0),
                "state": (
                    {SESSION_READ_CONTEXT_SCOPE_KEY: stream.read_context}
                    if stream.read_context is not None
                    else {}
                ),
            }
            received = False

            async def receive():
                nonlocal received
                if received:
                    await asyncio.Future()  # cancellation is the disconnect signal
                received = True
                body_bytes = bytes(stream.body)
                stream.body.clear()
                return {"type": "http.request", "body": body_bytes, "more_body": False}

            pending_head: tuple[int, list[list[str]]] | None = None
            is_sse = False
            chunks_sent = 0

            async def send(message):
                nonlocal pending_head, is_sse, chunks_sent
                if stream.closed or self.sessions.get(identifier) is not session or session.mux_pump is None:
                    raise asyncio.CancelledError()
                if message["type"] == "http.response.start":
                    clean: dict[bytes, list[str]] = {}
                    for k, v in message.get("headers", []):
                        name = k.lower()
                        if name in (b"content-type", b"content-disposition") and name not in clean and len(v) <= 1024:
                            clean[name] = [k.decode(), v.decode()]
                    clean_list = list(clean.values())
                    ct = clean.get(b"content-type", ["", ""])[1].lower()
                    is_sse = ct.startswith("text/event-stream")
                    if is_sse:
                        head_payload = encode_head_payload({"st": message["status"], "h": clean_list, "e": False})
                        session.mux_pump.enqueue(
                            MuxFrame(FRAME_HTTP_RES_HEAD, stream.stream_id, head_payload),
                            PRIORITY_NORMAL,
                        )
                    else:
                        pending_head = (message["status"], clean_list)
                elif message["type"] == "http.response.body":
                    body_bytes = message.get("body", b"")
                    more = bool(message.get("more_body", False))
                    if pending_head is not None:
                        status_code, clean_list = pending_head
                        pending_head = None
                        if not more:
                            inline_payload = encode_head_payload(
                                {"st": status_code, "h": clean_list, "e": True},
                                body_bytes,
                            )
                            if (
                                9 + len(inline_payload) <= session.mux_max_batch
                                and len(body_bytes) <= stream.send_window
                            ):
                                stream.send_window -= len(body_bytes)
                                session.mux_pump.enqueue(
                                    MuxFrame(FRAME_HTTP_RES_HEAD, stream.stream_id, inline_payload),
                                    PRIORITY_NORMAL,
                                )
                                return
                        head_payload = encode_head_payload({"st": status_code, "h": clean_list, "e": False})
                        session.mux_pump.enqueue(
                            MuxFrame(FRAME_HTTP_RES_HEAD, stream.stream_id, head_payload),
                            PRIORITY_NORMAL,
                        )
                    priority = PRIORITY_NORMAL if (is_sse or chunks_sent == 0) else PRIORITY_BULK
                    chunks_sent += 1
                    await self._mux_push_http_chunks(
                        identifier,
                        session,
                        stream,
                        body_bytes,
                        end=not more,
                        priority=priority,
                    )

            await self.app(scope, receive, send)
            if (
                pending_head is not None and not stream.closed
                and self.sessions.get(identifier) is session and session.mux_pump is not None
            ):
                status_code, clean_list = pending_head
                head_payload = encode_head_payload({"st": status_code, "h": clean_list, "e": True})
                session.mux_pump.enqueue(
                    MuxFrame(FRAME_HTTP_RES_HEAD, stream.stream_id, head_payload),
                    PRIORITY_NORMAL,
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            if not stream.closed and self.sessions.get(identifier) is session:
                self._mux_send_reset(session, stream.stream_id, "The app request failed on the computer.")
        finally:
            stream.closed = True
            stream.window_event.set()
            session.mux_http_streams.pop(stream.stream_id, None)

    async def _serve_mux_ws(
        self,
        identifier: str,
        session: PhoneSession,
        ws_stream: MuxWsStream,
        read_context: SessionReadContext,
    ) -> None:
        ws_scope = {
            "type": "websocket",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "scheme": "ws",
            "path": ws_stream.path,
            "raw_path": ws_stream.path.encode("utf-8"),
            "query_string": b"",
            "root_path": "",
            "headers": [(b"host", b"127.0.0.1")],
            "client": ("127.0.0.1", 0),
            "server": ("127.0.0.1", 0),
            "subprotocols": [],
            "state": {SESSION_READ_CONTEXT_SCOPE_KEY: read_context},
        }
        # Pre-seed connect + host loopback bearer auth so code_terminal_ws authenticates
        # internally without ever exposing the engine token to the phone.
        host_token = get_token() or read_token_from_disk()
        ws_stream.recv_queue.put_nowait({"type": "websocket.connect"})
        ws_stream.recv_queue.put_nowait(
            {"type": "websocket.receive", "text": json.dumps({"type": "auth", "token": host_token})}
        )

        async def ws_receive():
            return await ws_stream.recv_queue.get()

        async def ws_send(message):
            if ws_stream.closed or self.sessions.get(identifier) is not session or session.mux_pump is None:
                raise RuntimeError("phone mux websocket closed")
            mtype = message["type"]
            if mtype == "websocket.accept":
                ws_stream.accepted = True
                session.mux_pump.enqueue(
                    MuxFrame(FRAME_WS_OPENED, ws_stream.stream_id, b"{}"),
                    PRIORITY_HIGH,
                )
            elif mtype == "websocket.send":
                if message.get("text") is not None:
                    kind = WS_MSG_TEXT
                    raw_bytes = message["text"].encode("utf-8")
                else:
                    kind = WS_MSG_BINARY
                    raw_bytes = bytes(message.get("bytes") or b"")
                max_part = min(MUX_MAX_CHUNK_BYTES, session.mux_max_batch - 16) - 1
                if not raw_bytes:
                    session.mux_pump.enqueue(
                        MuxFrame(FRAME_WS_MSG, ws_stream.stream_id, encode_ws_msg_payload(kind, b"", fin=True)),
                        PRIORITY_HIGH,
                    )
                else:
                    for offset in range(0, len(raw_bytes), max_part):
                        part = raw_bytes[offset : offset + max_part]
                        fin = offset + len(part) >= len(raw_bytes)
                        session.mux_pump.enqueue(
                            MuxFrame(FRAME_WS_MSG, ws_stream.stream_id, encode_ws_msg_payload(kind, part, fin=fin)),
                            PRIORITY_HIGH,
                        )
            elif mtype == "websocket.close":
                code = message.get("code", 1000)
                reason = message.get("reason", "")
                # FastAPI validation can supply structured error details here.
                # Keep those details on the engine and always terminate the phone stream.
                reason = reason if isinstance(reason, str) else ""
                session.mux_pump.enqueue(
                    MuxFrame(FRAME_WS_CLOSE, ws_stream.stream_id, encode_ws_close_payload(code, reason)),
                    PRIORITY_HIGH,
                )
                ws_stream.closed = True

        try:
            await self.app(ws_scope, ws_receive, ws_send)
        except asyncio.CancelledError:
            raise
        except Exception:
            if not ws_stream.closed and self.sessions.get(identifier) is session and session.mux_pump is not None:
                session.mux_pump.enqueue(
                    MuxFrame(FRAME_WS_CLOSE, ws_stream.stream_id, encode_ws_close_payload(1011, "Internal error")),
                    PRIORITY_HIGH,
                )
        finally:
            if not ws_stream.closed and self.sessions.get(identifier) is session and session.mux_pump is not None:
                session.mux_pump.enqueue(
                    MuxFrame(FRAME_WS_CLOSE, ws_stream.stream_id, encode_ws_close_payload(1000)),
                    PRIORITY_HIGH,
                )
            ws_stream.closed = True
            session.mux_ws_streams.pop(ws_stream.stream_id, None)

    async def _http(
        self,
        phone: str,
        request: dict,
        *,
        read_context: SessionReadContext | None = None,
        chunk_size: int = LEGACY_CHUNK,
        coalesce_headers: bool = False,
        zero_body_autorun: bool = False,
        one_message: bool = False,
    ) -> dict:
        operation = request.get("op")
        identifier = request.get("id")
        if not isinstance(identifier, str) or not ID.fullmatch(identifier):
            raise PhoneLinkError("Invalid app request.")
        key = (phone, identifier)
        exchange = self.exchanges.get(key)
        if operation == "start":
            if exchange or sum(k[0] == phone for k in self.exchanges) >= 16:
                raise PhoneLinkError("Too many app requests. Try again shortly.")
            method, path, headers, size = (request.get(n) for n in ("method", "path", "headers", "size"))
            decoded, clean_headers = self._validate_http_request(method, path, headers, size)
            exchange = self.exchanges[key] = HttpExchange(
                method,
                path,
                clean_headers,
                size,
                chunk_size=chunk_size,
                coalesce_headers=coalesce_headers,
                read_context=read_context,
            )
            if decoded.split("/")[1] == "phone-app":
                if method != "GET" or size:
                    self.exchanges.pop(key, None)
                    raise PhoneLinkError("The phone app can only be read.")
                try:
                    exchange.static = await asyncio.to_thread(self._phone_app, phone, path)
                except (OSError, PhoneLinkError, asyncio.CancelledError):
                    if self.exchanges.get(key) is exchange:
                        self.exchanges.pop(key, None)
                    raise
                if self.exchanges.get(key) is not exchange:
                    raise PhoneLinkError("The app request closed before it could start.")
            # One message for a small request (#2033): start carries the whole body and its
            # reply is the first response event, so the phone saves the write, run and read trips.
            one_message = one_message and request.get("read") is True
            if one_message and "data" in request:
                try:
                    chunk = base64.b64decode(request["data"], validate=True)
                except (ValueError, TypeError):
                    self.exchanges.pop(key, None)
                    raise PhoneLinkError("Invalid upload chunk.") from None
                if len(chunk) != size or len(chunk) > exchange.chunk_size:
                    self.exchanges.pop(key, None)
                    raise PhoneLinkError("Upload changed or exceeded its limit.")
                exchange.body.extend(chunk)
            if (size == 0 and zero_body_autorun) or (one_message and len(exchange.body) == size):
                serve = self._serve_static if exchange.static else self._serve
                exchange.task = asyncio.create_task(serve(exchange), name="kollab-phone-http")
            if not (one_message and exchange.task):
                return {"ok": True}
            operation = "read"
        if operation == "cancel":
            if exchange and exchange.task:
                exchange.task.cancel()
            self.exchanges.pop(key, None)
            return {"ok": True}
        if exchange is None:
            raise PhoneLinkError("This app request has ended. Try again.")
        exchange.used = time.monotonic()
        if operation == "write":
            try:
                chunk = base64.b64decode(request["data"], validate=True)
            except KeyError, ValueError, TypeError:
                raise PhoneLinkError("Invalid upload chunk.") from None
            if (
                exchange.task
                or request.get("offset") != len(exchange.body)
                or len(chunk) > exchange.chunk_size
                or len(exchange.body) + len(chunk) > exchange.size
            ):
                raise PhoneLinkError("Upload changed or exceeded its limit.")
            exchange.body.extend(chunk)
            return {"offset": len(exchange.body)}
        if operation == "run":
            if exchange.task is None:
                if len(exchange.body) != exchange.size:
                    raise PhoneLinkError("Upload is incomplete.")
                serve = self._serve_static if exchange.static else self._serve
                exchange.task = asyncio.create_task(serve(exchange), name="kollab-phone-http")
            return {"ok": True}
        if operation == "read" and exchange.task:
            try:
                if exchange.pending is not None:
                    event, exchange.pending = exchange.pending, None
                else:
                    event = await asyncio.wait_for(exchange.events.get(), timeout=15)
            except TimeoutError:
                return {"type": "waiting"}
            event_type = event.get("type")
            if (event_type == "headers" and exchange.coalesce_headers) or event_type == "data":
                # Piggyback initial headers with the first body bytes. A short
                # bounded wait lets the ASGI sender queue the body and end marker
                # without turning streaming responses into an unbounded poll.
                body = bytearray(
                    base64.b64decode(event["data"]) if event_type == "data" else b""
                )
                expected_length = None
                if event_type == "headers":
                    for name, value in event.get("headers", []):
                        if str(name).lower() == "content-length":
                            try:
                                expected_length = max(0, int(value))
                            except (TypeError, ValueError):
                                expected_length = None
                            break
                # Headers in this reply take their written length out of the body's share, so
                # the two together are no longer than a reply that is all body (#1977).
                room = exchange.chunk_size
                if event_type == "headers":
                    room = max(0, room - len(json.dumps(event.get("headers", []))))
                target = min(room, expected_length) if expected_length is not None else room
                loop = asyncio.get_running_loop()
                deadline = loop.time() + 0.02 if event_type == "headers" else loop.time()
                ended = expected_length == 0
                while not ended and len(body) < target:
                    try:
                        extra = exchange.events.get_nowait()
                    except asyncio.QueueEmpty:
                        remaining = deadline - loop.time()
                        if event_type != "headers" or remaining <= 0:
                            break
                        try:
                            extra = await asyncio.wait_for(exchange.events.get(), timeout=remaining)
                        except asyncio.TimeoutError:
                            break
                    if extra.get("type") == "end":
                        if exchange.coalesce_headers:
                            ended = True
                        else:
                            exchange.pending = extra
                        break
                    if extra.get("type") != "data":
                        exchange.pending = extra
                        break
                    chunk = base64.b64decode(extra["data"])
                    if len(body) + len(chunk) > room:
                        exchange.pending = extra
                        break
                    body.extend(chunk)
                if expected_length is not None and len(body) >= expected_length:
                    ended = True
                    try:
                        trailing = exchange.events.get_nowait()
                    except asyncio.QueueEmpty:
                        trailing = None
                    if trailing is not None and trailing.get("type") != "end":
                        exchange.pending = trailing
                if body:
                    encoded_body = base64.b64encode(body).decode()
                    if event_type == "headers":
                        event["data"] = encoded_body
                    else:
                        event = {"type": "data", "data": encoded_body}
                if ended:
                    event["end"] = True
            if event.get("type") in ("end", "error") or event.get("end") is True:
                self.exchanges.pop(key, None)
            return event
        raise PhoneLinkError("Unknown app request.")

    async def _serve_static(self, exchange: HttpExchange) -> None:
        content_type, body = exchange.static
        exchange.static = None
        await exchange.events.put({"type": "headers", "status": 200, "headers": [["content-type", content_type]]})
        for offset in range(0, len(body), exchange.chunk_size):
            await exchange.events.put(
                {"type": "data", "data": base64.b64encode(body[offset : offset + exchange.chunk_size]).decode()}
            )
        await exchange.events.put({"type": "end"})

    async def _serve(self, exchange: HttpExchange) -> None:
        parsed = urlsplit(exchange.path)
        headers = [(k.lower().encode(), v.encode()) for k, v in exchange.headers]
        headers += [
            (b"authorization", ("Bearer " + (get_token() or read_token_from_disk())).encode()),
            (b"host", b"127.0.0.1"),
            (b"x-kollab-plugin-remote", b"1"),
        ]
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "method": exchange.method,
            "scheme": "http",
            "path": unquote(parsed.path),
            "raw_path": parsed.path.encode(),
            "query_string": parsed.query.encode(),
            "root_path": "",
            "headers": headers,
            "client": ("127.0.0.1", 0),
            "server": ("127.0.0.1", 0),
            "state": (
                {SESSION_READ_CONTEXT_SCOPE_KEY: exchange.read_context}
                if exchange.read_context is not None
                else {}
            ),
        }
        received = False

        async def receive():
            nonlocal received
            if received:
                await asyncio.Future()  # cancellation is the disconnect signal
            received = True
            body = bytes(exchange.body)
            exchange.body.clear()
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                # The headers go to the phone in one reply, so their written length has a ceiling:
                # one content-type and one content-disposition, each at most 1024 bytes (#1977).
                headers = {}
                for k, v in message.get("headers", []):
                    name = k.lower()
                    if name in (b"content-type", b"content-disposition") and name not in headers and len(v) <= 1024:
                        headers[name] = [k.decode(), v.decode()]
                await exchange.events.put(
                    {"type": "headers", "status": message["status"], "headers": list(headers.values())}
                )
            elif message["type"] == "http.response.body":
                body = message.get("body", b"")
                for offset in range(0, len(body), exchange.chunk_size):
                    await exchange.events.put(
                        {"type": "data", "data": base64.b64encode(body[offset : offset + exchange.chunk_size]).decode()}
                    )
                if not message.get("more_body", False):
                    await exchange.events.put({"type": "end"})

        try:
            await self.app(scope, receive, send)
        except asyncio.CancelledError:
            raise
        except Exception:
            await exchange.events.put({"type": "error", "error": "The app request failed on the computer."})

    async def close(self) -> None:
        async with self._lock:
            self._closed = True
            try:
                if EngineSession.phone_notifier is self._notifier:
                    EngineSession.phone_notifier = None
                for task in filter(None, (self._task, self._notify_task)):
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                for identifier in tuple(self.clients):
                    self._invalidate(identifier, cause="shutdown")
                # Each invalidation's call stop (and the bridge close it runs) must finish
                # before close returns, or a phone call's voice bridge outlives the app.
                # Capped, so a stuck child cannot hang the app's exit.
                await wait_capped(tuple(self._call_stops))
                if self._touch_tasks:
                    await wait_capped(tuple(self._touch_tasks))
                await self.audio.shutdown()
                await asyncio.gather(*(client.close() for client in self.clients.values()), return_exceptions=True)
                if self._http_client is not None and not self._http_client.closed:
                    await self._http_client.close()
                self._http_client = None
            finally:
                self.clients.clear()
                self._notes.clear()
                self.records.clear()
                self._static_cache.clear()
                self._manifest_cache.clear()
                self._task = None
                self._loaded = False
                if self._owner_fd is not None:
                    self._drop_owner()
                    os.close(self._owner_fd)
                    self._owner_fd = None
