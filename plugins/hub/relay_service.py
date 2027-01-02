"""Shared-backend WSS rendezvous and opaque ciphertext relay for Kollab.

The service authenticates room possession with an Ed25519 challenge, exposes
only pseudonymous online peer keys/sessions, and routes bounded ciphertext to
an online peer in the same room, or in another room when both keys declared
each other (a `links` frame). A knock from outside a device's rooms rings that
device and its answer travels back under the knocker's signed ticket; the
service stores no knock. It never decrypts messages, fetches caller URLs,
executes agent tools, or stores an offline queue.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
import contextlib
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import signal
import socket
import stat
import sys
import time
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

# POSIX-only stdlib. Windows has no RLIMIT_NOFILE (the per-process descriptor
# budget is effectively unbounded) and no setrlimit to call, so raise_fd_limit
# takes an nt branch and this import never runs there.
if os.name != "nt":
    import resource

from aiohttp import WSCloseCode, WSMsgType, hdrs, web
from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

from . import knock_wire
from .device_names import NAME_RE
from .push_sender import PushConfig, PushSender, load_config
from .relay_backend import (
    ENROLLMENT_MAX_NONCES,
    ENROLLMENT_MAX_NONCES_PER_PRINCIPAL,
    ENROLLMENT_MAX_RATE_SOURCES,
    ENROLLMENT_RATE_LIMIT,
    ENROLLMENT_RATE_WINDOW_MS,
    LEASE_RENEW_SECONDS,
    LINK_TTL_SECONDS,
    MAX_ACTIVE_ENROLLMENT_OFFERS,
    MAX_CIPHERTEXT_CHARS,
    MAX_LINK_PEERS,
    InMemoryBackend,
    PeerRecord,
    RedisRelayBackend,
    RelayBackendError,
    RelayLimits,
    RelayRouteTooLargeError,
    _utc_today,
    validate_backend_url,
)

try:  # POSIX only: this module is imported on Windows too
    import grp
    import resource
except ImportError:  # Windows has no groups or descriptor limits
    grp = resource = None

_LOGGER = logging.getLogger(__name__)


def _debug_member_event(
    action: str, key: str | None, room_hash: str | None, reason: str
) -> None:
    """Trace every room-member row deletion and peer disconnect.

    Set KOLLAB_RELAY_DEBUG=1 to enable. The 2026-10-30 phone-link reconnect
    loop was driven by a server-side member-row deletion ~0.5s after the
    phone registered whose trigger was never pinned from logs alone; this
    makes the next live occurrence attributable by key, room and reason.
    """
    if os.environ.get("KOLLAB_RELAY_DEBUG") != "1":
        return
    _LOGGER.debug(
        "relay member %s key=%s room=%s reason=%s", action, key, room_hash, reason
    )


PROTOCOL = "kollab-relay/1"
# The relay protocol versions this relay serves, newest first. A client names
# the ones it speaks in the WebSocket subprotocol header; naming none means
# kollab-relay/1. Within a version both sides ignore fields and frames they do
# not know; a breaking change adds a version and keeps the old one for a while
# (docs/specs/agent-public-beacon.md#versioning).
PROTOCOLS = (PROTOCOL,)
PROTOCOLS_HEADER = "X-Kollab-Relay-Protocols"
HEALTH_PATH = "/relay/v1/health"
WEBSOCKET_PATH = "/relay/v1/ws"
MAX_FRAME_BYTES = 512 * 1024
# The client rejects a peers snapshot longer than this; linked devices only fill what
# the room leaves.
MAX_SNAPSHOT_PEERS = 256
MAX_CONNECTIONS_PER_NODE = 4096
MAX_CONNECTIONS_PER_ROOM = 16
MAX_CONNECTIONS_PER_SOURCE = 64
REGISTRATION_TIMEOUT_SECONDS = 10
SEND_DEADLINE_SECONDS = 3
HEARTBEAT_SECONDS = 20
ENROLLMENT_POLL_RATE_LIMIT = 60
TOKEN_BUCKET_RATE = 10.0
TOKEN_BUCKET_BURST = 20.0
BYTE_BUCKET_RATE = 1024 * 1024
BYTE_BUCKET_BURST = 2 * 1024 * 1024
RATE_LIMIT_STRIKE_WINDOW_SECONDS = 10.0
RATE_LIMIT_STRIKES = 8
_HEX_32 = re.compile(r"[0-9a-f]{32}\Z")
_HEX_64 = re.compile(r"[0-9a-f]{64}\Z")
_HEX_128 = re.compile(r"[0-9a-f]{128}\Z")
_B64URL = re.compile(r"[A-Za-z0-9_-]+\Z")
_SHORT_ENROLLMENT_CODE = re.compile(
    r"([0-9A-HJKMNP-TV-Z]{4})-?([0-9A-HJKMNP-TV-Z]{4})\Z",
    re.IGNORECASE,
)

ENROLLMENT_OFFERS_PATH = "/relay/v1/enrollment/offers"
ENROLLMENT_LOOKUP_PATH = "/relay/v1/enrollment/lookup"
ENROLLMENT_REQUEST_PATH = "/relay/v1/enrollment/offers/{offer_id}/request"
ENROLLMENT_ISSUER_POLL_PATH = "/relay/v1/enrollment/offers/{offer_id}/poll"
ENROLLMENT_CHALLENGE_PATH = "/relay/v1/enrollment/offers/{offer_id}/challenge"
ENROLLMENT_PROOF_PATH = "/relay/v1/enrollment/offers/{offer_id}/proof"
ENROLLMENT_DECISION_PATH = "/relay/v1/enrollment/offers/{offer_id}/decision"
ENROLLMENT_REPLY_POLL_PATH = "/relay/v1/enrollment/offers/{offer_id}/reply/poll"
ENROLLMENT_ACK_PATH = "/relay/v1/enrollment/offers/{offer_id}/ack"
ENROLLMENT_ACK_POLL_PATH = "/relay/v1/enrollment/offers/{offer_id}/ack/poll"
ENROLLMENT_SIGNATURE_DOMAIN = b"kollab-relay-enrollment-http/1\x00"
ENROLLMENT_CODE_KDF_DOMAIN = b"kollab-relay-enrollment-code-v1\x00"
ENROLLMENT_VERIFIER_DOMAIN = b"kollab-relay-enrollment-verifier-v1\x00"
ENROLLMENT_LOOKUP_DOMAIN = b"kollab-relay-enrollment-lookup-v1\x00"
ENROLLMENT_CODE_SCRYPT_N = 1 << 14
ENROLLMENT_CODE_SCRYPT_R = 8
ENROLLMENT_CODE_SCRYPT_P = 1
ENROLLMENT_MAX_TTL_SECONDS = 10 * 60
ENROLLMENT_MIN_TTL_SECONDS = 30
ENROLLMENT_MAX_ENVELOPE_BYTES = 24 * 1024
ENROLLMENT_MAX_ENVELOPE_CHARS = 4 * ENROLLMENT_MAX_ENVELOPE_BYTES // 3
ENROLLMENT_TIMESTAMP_SKEW_SECONDS = 120
ENROLLMENT_NONCE_TTL_MS = 2 * ENROLLMENT_TIMESTAMP_SKEW_SECONDS * 1000
ENROLLMENT_MAX_ROUNDS = 4
# Knocks and route lookups each get this many a minute per connection and per
# sending address block (a /24 for IPv4, a /56 for IPv6). The directory keeps no
# knock, so these are the only knock state it holds.
KNOCKS_PER_CONNECTION = 6
KNOCKS_PER_ADDRESS_BLOCK = 60
KNOCK_WINDOW_SECONDS = 60

# Client-facing schema: each endpoint enforces these exact properties and types.
# The code is 100 random Crockford Base32 bits, grouped 4-4-4-4-4. The HTTP API
# never accepts it; clients send only the 32-byte scrypt-derived verifier. That
# verifier is bearer-equivalent at the relay and must stay out of logs/history.
_STRING = {"type": "string"}
_HEX32 = {"type": "string", "pattern": "^[0-9a-f]{32}$"}
_HEX64 = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
_HEX128 = {"type": "string", "pattern": "^[0-9a-f]{128}$"}
_INTEGER = {"type": "integer", "minimum": 0}
_BASE64URL_32 = {"type": "string", "pattern": "^[A-Za-z0-9_-]{43}$"}
_DEVICE_NAME = {"type": "string", "pattern": f"^{NAME_RE.pattern}$", "maxLength": 63}
_ENVELOPE_SCHEMA = {
    "type": "string",
    "pattern": "^[A-Za-z0-9_-]+$",
    "maxLength": ENROLLMENT_MAX_ENVELOPE_CHARS,
}


def _schema(
    properties: dict[str, dict[str, Any]], *, optional: tuple[str, ...] = ()
) -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": [key for key in properties if key not in optional],
        "optional": list(optional),
        "properties": properties,
    }


_ISSUER_PROPERTIES = {
    "v": {"const": 1},
    "offer_id": _HEX32,
    "issuer_key": _HEX64,
    "room_capability": _HEX64,
    "session": _HEX32,
    "issued_at": _INTEGER,
    "nonce": _HEX32,
    "signature": _HEX128,
}
_DESTINATION_PROPERTIES = {
    "v": {"const": 1},
    "offer_id": _HEX32,
    "destination_key": _HEX64,
    "issued_at": _INTEGER,
    "nonce": _HEX32,
    "signature": _HEX128,
}

_LOOKUP_PROPERTIES = {
    "v": {"const": 1},
    "destination_key": _HEX64,
    "lookup": _BASE64URL_32,
    "issued_at": _INTEGER,
    "nonce": _HEX32,
    "signature": _HEX128,
}

ENROLLMENT_JSON_SCHEMAS = {
    "create_offer": _schema(
        {
            **_ISSUER_PROPERTIES,
            "expires_at": _INTEGER,
            "code_verifier_hash": _HEX64,
            "lookup_hash": _HEX64,
        },
        optional=("lookup_hash",),
    ),
    "submit_request": _schema(
        {
            **_DESTINATION_PROPERTIES,
            "round_id": _HEX32,
            "code_verifier": _BASE64URL_32,
            "envelope": _ENVELOPE_SCHEMA,
            "device_name": _DEVICE_NAME,
        },
        optional=("device_name",),
    ),
    "lookup_offer": _schema(_LOOKUP_PROPERTIES),
    "issuer_poll": _schema({**_ISSUER_PROPERTIES, "claim_id": _HEX32}),
    "publish_challenge": _schema(
        {
            **_ISSUER_PROPERTIES,
            "round_id": _HEX32,
            "destination_key": _HEX64,
            "envelope": _ENVELOPE_SCHEMA,
        }
    ),
    "submit_proof": _schema(
        {
            **_DESTINATION_PROPERTIES,
            "round_id": _HEX32,
            "envelope": _ENVELOPE_SCHEMA,
        }
    ),
    "publish_decision": _schema(
        {
            **_ISSUER_PROPERTIES,
            "round_id": _HEX32,
            "destination_key": _HEX64,
            "envelope": _ENVELOPE_SCHEMA,
        }
    ),
    "reply_poll": _schema(_DESTINATION_PROPERTIES),
    "submit_install_ack": _schema(
        {
            **_DESTINATION_PROPERTIES,
            "round_id": _HEX32,
            "envelope": _ENVELOPE_SCHEMA,
        }
    ),
    "poll_install_ack": _schema(_ISSUER_PROPERTIES),
}


def generate_enrollment_code(offer_id: str) -> str:
    """Generate the local-only 40-bit short join code; the offer id is looked up.

    Kept validating ``offer_id`` even though it is no longer embedded, since
    every call site already has it in hand and a bad id here is a caller bug.
    """
    if not isinstance(offer_id, str) or not _HEX_32.fullmatch(offer_id):
        raise ValueError("invalid enrollment offer id")
    alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    secret = "".join(secrets.choice(alphabet) for _ in range(8))
    return f"{secret[:4]}-{secret[4:]}"


def _normalize_enrollment_code(code: str) -> str:
    """Return the normalized secret for a short join code.

    A short code carries no offer id; the caller must resolve one first
    through the lookup route.
    """
    if not isinstance(code, str):
        raise ValueError("invalid enrollment code")
    stripped = code.strip()
    match = _SHORT_ENROLLMENT_CODE.fullmatch(stripped)
    if match is not None:
        return (match.group(1) + match.group(2)).upper()
    raise ValueError("invalid enrollment code")


def derive_enrollment_code_verifier(code: str, offer_id: str | None = None) -> tuple[str, str]:
    """Derive `(offer_id, verifier)` locally; never call this with an HTTP body.

    A short code has no offer id embedded, so the resolved id from the
    lookup route must be passed in.
    """
    secret = _normalize_enrollment_code(code)
    resolved_offer_id = offer_id
    if not isinstance(resolved_offer_id, str) or not _HEX_32.fullmatch(resolved_offer_id):
        raise ValueError("invalid enrollment offer id")
    salt = hashlib.sha256(
        ENROLLMENT_CODE_KDF_DOMAIN + bytes.fromhex(resolved_offer_id)
    ).digest()
    verifier = hashlib.scrypt(
        secret.encode("ascii"),
        salt=salt,
        n=ENROLLMENT_CODE_SCRYPT_N,
        r=ENROLLMENT_CODE_SCRYPT_R,
        p=ENROLLMENT_CODE_SCRYPT_P,
        dklen=32,
    )
    return resolved_offer_id, _base64url_encode(verifier)


def derive_enrollment_lookup_tag(code: str, origin: str) -> str:
    """Derive the base64url lookup tag a joiner sends to find its offer."""
    secret = _normalize_enrollment_code(code)
    if not isinstance(origin, str) or not origin:
        raise ValueError("invalid origin")
    salt = hashlib.sha256(
        ENROLLMENT_LOOKUP_DOMAIN + origin.encode("ascii")
    ).digest()
    tag = hashlib.scrypt(
        secret.encode("ascii"),
        salt=salt,
        n=ENROLLMENT_CODE_SCRYPT_N,
        r=ENROLLMENT_CODE_SCRYPT_R,
        p=ENROLLMENT_CODE_SCRYPT_P,
        dklen=32,
    )
    return _base64url_encode(tag)


def enrollment_lookup_hash(lookup: str) -> str:
    """Return the relay-storable hash of a lookup tag; the tag is bearer-equivalent."""
    tag_bytes = _base64url_decode(lookup, expected_bytes=32)
    return hashlib.sha256(tag_bytes).hexdigest()


def enrollment_verifier_hash(offer_id: str, verifier: str) -> str:
    """Return the relay-storable verifier hash; the verifier is bearer-equivalent."""
    if not isinstance(offer_id, str) or not _HEX_32.fullmatch(offer_id):
        raise ValueError("invalid enrollment offer id")
    verifier_bytes = _base64url_decode(verifier, expected_bytes=32)
    key = ENROLLMENT_VERIFIER_DOMAIN + bytes.fromhex(offer_id)
    return hmac.new(key, verifier_bytes, hashlib.sha256).hexdigest()


def enrollment_signature_message(
    origin: str, method: str, path: str, body: dict[str, Any]
) -> bytes:
    """Canonical relay signature bytes; `signature` itself is omitted."""
    if not isinstance(body, dict):
        raise ValueError("signed request must be a JSON object")
    signed_body = {key: value for key, value in body.items() if key != "signature"}
    canonical_json = json.dumps(
        signed_body, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return (
        ENROLLMENT_SIGNATURE_DOMAIN
        + method.upper().encode("ascii")
        + b"\n"
        + origin.encode("ascii")
        + b"\n"
        + path.encode("ascii")
        + b"\n"
        + canonical_json
    )


def sign_enrollment_request(
    signing_key: Any, origin: str, method: str, path: str, body: dict[str, Any]
) -> dict[str, Any]:
    """Sign a protocol body for an enrollment HTTP request."""
    if "signature" in body:
        raise ValueError("request already has a signature")
    message = enrollment_signature_message(origin, method, path, body)
    signed = signing_key.sign(message)
    return {**body, "signature": signed.signature.hex()}


def verify_enrollment_request_signature(
    public_key: str,
    origin: str,
    method: str,
    path: str,
    body: dict[str, Any],
) -> bool:
    """Verify the canonical protocol signature without exposing exceptions."""
    signature = body.get("signature")
    if (
        not isinstance(public_key, str)
        or not _HEX_64.fullmatch(public_key)
        or not isinstance(signature, str)
        or not _HEX_128.fullmatch(signature)
    ):
        return False
    try:
        VerifyKey(bytes.fromhex(public_key)).verify(
            enrollment_signature_message(origin, method, path, body),
            bytes.fromhex(signature),
        )
        return True
    except (BadSignatureError, ValueError, TypeError, UnicodeEncodeError):
        return False


def _base64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _base64url_decode(value: str, *, expected_bytes: int | None = None) -> bytes:
    if not isinstance(value, str) or not _B64URL.fullmatch(value):
        raise ValueError("invalid base64url value")
    try:
        decoded = base64.b64decode(
            value + "=" * (-len(value) % 4), altchars=b"-_", validate=True
        )
    except (binascii.Error, ValueError) as exc:
        raise ValueError("invalid base64url value") from exc
    if _base64url_encode(decoded) != value:
        raise ValueError("non-canonical base64url value")
    if expected_bytes is not None and len(decoded) != expected_bytes:
        raise ValueError("invalid base64url length")
    return decoded


def _validate_enrollment_schema(name: str, frame: dict[str, Any]) -> None:
    _validate_json_schema(ENROLLMENT_JSON_SCHEMAS[name], frame)
    if "envelope" in frame:
        envelope = _base64url_decode(frame["envelope"])
        if not envelope or len(envelope) > ENROLLMENT_MAX_ENVELOPE_BYTES:
            raise ValueError("invalid envelope")
    if "code_verifier" in frame:
        _base64url_decode(frame["code_verifier"], expected_bytes=32)


def _validate_json_schema(schema: dict[str, Any], frame: dict[str, Any]) -> None:
    properties = schema["properties"]
    required = set(schema["required"])
    allowed = required | set(schema.get("optional", ()))
    if not required <= set(frame) <= allowed:
        raise ValueError("unexpected request shape")
    for field_name, rules in properties.items():
        if field_name not in frame:
            continue
        value = frame[field_name]
        expected_type = rules.get("type")
        if expected_type == "string":
            if not isinstance(value, str):
                raise ValueError("invalid request field")
            pattern = rules.get("pattern")
            if pattern and re.fullmatch(pattern, value) is None:
                raise ValueError("invalid request field")
            if len(value) > rules.get("maxLength", len(value)):
                raise ValueError("invalid request field")
        elif expected_type == "integer":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError("invalid request field")
            if value < rules.get("minimum", 0):
                raise ValueError("invalid request field")
        elif expected_type == "array":
            if not isinstance(value, list) or len(value) > rules["maxItems"]:
                raise ValueError("invalid request field")
            item_rules = rules["items"]
            for item in value:
                if not isinstance(item, str) or re.fullmatch(item_rules["pattern"], item) is None:
                    raise ValueError("invalid request field")
        elif "const" in rules and value != rules["const"]:
            raise ValueError("invalid request field")
    if frame.get("v") != 1 or isinstance(frame.get("v"), bool):
        raise ValueError("invalid request version")


class RelayConfigError(ValueError):
    """Invalid relay process configuration."""


def normalize_origin(value: str) -> str:
    """Validate a canonical HTTPS origin with no path, query, or fragment."""
    if not isinstance(value, str) or len(value) > 512:
        raise RelayConfigError("origin must be an absolute HTTPS origin")
    try:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname:
            raise RelayConfigError("origin must use HTTPS and include a host")
        if (
            parsed.username
            or parsed.password
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise RelayConfigError("origin must contain only scheme and authority")
        host = parsed.hostname.encode("idna").decode("ascii").lower()
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        port = parsed.port
        if port == 443:
            port = None
        canonical = f"https://{host}" + (f":{port}" if port is not None else "")
        if value != canonical:
            raise RelayConfigError(
                "origin must be canonical lowercase HTTPS without a trailing slash"
            )
        return canonical
    except (UnicodeError, ValueError) as exc:
        if isinstance(exc, RelayConfigError):
            raise
        raise RelayConfigError(f"invalid HTTPS origin: {exc}") from exc


@dataclass(frozen=True)
class RelayConfig:
    origin: str
    node_id: str
    backend_url: str | None = None
    backend_cluster: bool = False
    dev_in_memory: bool = False
    bind: str = "127.0.0.1"
    port: int = 8765
    trusted_proxies: frozenset[ipaddress.IPv4Address | ipaddress.IPv6Address] = (
        frozenset()
    )
    limits: RelayLimits = RelayLimits()
    push: PushConfig = PushConfig()

    def __post_init__(self) -> None:
        object.__setattr__(self, "origin", normalize_origin(self.origin))
        if not _HEX_32.fullmatch(self.node_id):
            raise RelayConfigError(
                "node_id must be 32 lowercase hexadecimal characters"
            )
        if self.dev_in_memory:
            if self.backend_url is not None or self.backend_cluster:
                raise RelayConfigError(
                    "in-memory development mode cannot use a shared backend"
                )
        else:
            if not self.backend_url:
                raise RelayConfigError("a Redis-compatible backend URL is required")
            try:
                validate_backend_url(self.backend_url, cluster=self.backend_cluster)
            except ValueError as exc:
                raise RelayConfigError(str(exc)) from exc
        try:
            ipaddress.ip_address(self.bind)
        except ValueError as exc:
            raise RelayConfigError(
                "bind must be a literal IPv4 or IPv6 address"
            ) from exc
        if (
            isinstance(self.port, bool)
            or not isinstance(self.port, int)
            or not 1 <= self.port <= 65535
        ):
            raise RelayConfigError("port must be in 1..65535")
        if not isinstance(self.trusted_proxies, frozenset):
            raise RelayConfigError(
                "trusted_proxies must be a frozenset of exact IP addresses"
            )


@dataclass(eq=False, slots=True)
class PeerConnection:
    websocket: web.WebSocketResponse
    source_ip: str
    connection_id: str = field(default_factory=lambda: secrets.token_hex(16))
    reservation: str | None = None
    tokens: float = field(default_factory=lambda: TOKEN_BUCKET_BURST)
    last_refill: float = field(default_factory=time.monotonic)
    byte_tokens: float = field(default_factory=lambda: BYTE_BUCKET_BURST)
    byte_last_refill: float = field(default_factory=time.monotonic)
    rate_limit_strikes: int = 0
    rate_limit_strike_started: float = 0.0
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    room_hash: str | None = None
    key: str | None = None
    session: str | None = None
    announced: bool = False
    knock_times: list[float] = field(default_factory=list)
    lookup_times: list[float] = field(default_factory=list)
    # Set by the first lookup, knock, knock_answer or links frame. Only such a
    # client is rung: a 0.11 client drops its connection on a frame it does not
    # know, so ringing it would let any stranger knock it offline.
    speaks_knocks: bool = False


@dataclass(slots=True)
class AddressRateBucket:
    tokens: float = field(default_factory=lambda: TOKEN_BUCKET_BURST)
    last_refill: float = field(default_factory=time.monotonic)
    connections: int = 0


class RelayState:
    """Worker sockets plus shared-backend leases and presence."""

    def __init__(self, config: RelayConfig):
        self.config = config
        self.backend = (
            InMemoryBackend(config.node_id, config.limits)
            if config.dev_in_memory
            else RedisRelayBackend(
                config.backend_url or "",
                config.node_id,
                cluster=config.backend_cluster,
                limits=config.limits,
            )
        )
        self.push_sender = PushSender(config.push)
        self.push_tasks: set[asyncio.Task] = set()
        self.connections: set[PeerConnection] = set()
        self.connections_by_id: dict[str, PeerConnection] = {}
        self.rooms: dict[str, dict[str, PeerConnection]] = {}
        self.room_snapshots: dict[str, tuple] = {}
        self.address_rate_buckets: dict[str, AddressRateBucket] = {}
        self.ready = False
        self.shutting_down = False
        self.maintenance_task: asyncio.Task[None] | None = None
        self._room_sync_locks: dict[str, asyncio.Lock] = {}
        self._room_sync_users: dict[str, int] = {}
        self._peer_update_semaphore = asyncio.Semaphore(32)
        self.metrics = {
            **{f"relay_push_{result}_total": 0 for result in ("sent", "gone", "limited", "unavailable", "failed")},
            "relay_forward_attempts_total": 0,
            "relay_forward_delivered_total": 0,
            "relay_forward_errors_total": 0,
            "relay_registration_rejections_total": 0,
            "relay_rate_rejections_total": 0,
            "relay_knocks_rung_total": 0,
            "relay_knocks_unavailable_total": 0,
            "relay_knocks_busy_total": 0,
        }

    async def start(self) -> None:
        await self.backend.start(self)
        self.ready = True
        self.maintenance_task = asyncio.create_task(
            self._maintain(), name=f"kollab-relay-maintenance-{self.config.node_id}"
        )

    async def reserve(self, client: PeerConnection) -> str | None:
        if self.shutting_down:
            return "shutting_down"
        if not self.ready:
            raise RelayBackendError("relay backend is not ready")
        client.reservation = await self.backend.reserve_connection(
            client.connection_id, client.source_ip
        )
        if client.reservation is None:
            return "capacity"
        self.connections.add(client)
        self.connections_by_id[client.connection_id] = client
        address_bucket = self.address_rate_buckets.setdefault(
            client.source_ip, AddressRateBucket()
        )
        address_bucket.connections += 1
        address_bucket.tokens = min(
            TOKEN_BUCKET_BURST * address_bucket.connections,
            address_bucket.tokens + TOKEN_BUCKET_BURST,
        )
        return None

    async def register(
        self, client: PeerConnection, *, room_hash: str, key: str, session: str
    ) -> tuple[str | None, list[PeerRecord]]:
        member = PeerRecord(key, session, self.config.node_id, client.connection_id)
        # Retain expected identity before the backend mutation so disconnect
        # cleanup can conditionally remove it even if the reply is lost.
        client.room_hash = room_hash
        client.key = key
        client.session = session
        error, records = await self.backend.register_room(room_hash, member)
        if error is not None:
            return error, []
        return None, records

    async def activate(self, client: PeerConnection, records: list[PeerRecord]) -> None:
        if client.room_hash is None or client.key is None:
            raise RelayBackendError("cannot activate an incomplete room registration")
        client.announced = True
        self.rooms.setdefault(client.room_hash, {})[client.key] = client
        nodes = {record.node_id for record in records} - {self.config.node_id}
        await self.backend.notify_room_change(client.room_hash, nodes)
        await self.room_changed(
            client.room_hash, exclude_connection_id=client.connection_id
        )
        await self.notify_linked(client.key)

    async def release(self, client: PeerConnection) -> None:
        if client in self.connections:
            self.connections.remove(client)
            self.connections_by_id.pop(client.connection_id, None)
            address_bucket = self.address_rate_buckets.get(client.source_ip)
            if address_bucket is not None:
                address_bucket.connections -= 1
                if address_bucket.connections <= 0:
                    self.address_rate_buckets.pop(client.source_ip, None)
                else:
                    address_bucket.tokens = min(
                        address_bucket.tokens,
                        TOKEN_BUCKET_BURST * address_bucket.connections,
                    )
        room_hash, key = client.room_hash, client.key
        if room_hash is not None and key is not None:
            room = self.rooms.get(room_hash)
            if room is not None and room.get(key) is client:
                room.pop(key, None)
                if not room:
                    self.rooms.pop(room_hash, None)
            try:
                member = PeerRecord(
                    key, client.session or "", self.config.node_id, client.connection_id
                )
                removed, records = await self.backend.remove_peer(room_hash, member)
                if removed:
                    _debug_member_event(
                        "row_removed", key, room_hash, "connection released"
                    )
                    await self.backend.notify_room_change(
                        room_hash,
                        {record.node_id for record in records} - {self.config.node_id},
                    )
                    await self.room_changed(room_hash)
                    await self.notify_linked(key)
            except RelayBackendError:
                _debug_member_event(
                    "row_remove_failed", key, room_hash, "backend error"
                )
        try:
            await self.backend.release_connection(
                client.connection_id, client.source_ip, client.reservation
            )
        except RelayBackendError:
            pass
        client.room_hash = client.key = client.session = None
        client.reservation = None
        client.announced = False

    async def destination(self, room_hash: str, key: str) -> PeerRecord | None:
        return await self.backend.get_peer(room_hash, key)

    async def forward(self, destination: PeerRecord, route: dict[str, str]) -> bool:
        return await self.backend.forward(destination, route)

    async def linked_online(self, key: str) -> list[tuple[PeerRecord, str]]:
        """Devices in other rooms that mutually linked with `key` and are online."""
        return (await self.backend.linked_online_many([key]))[key]

    async def linked_entries(
        self, key: str, room_keys: frozenset[str] | set[str] = frozenset()
    ) -> list[dict[str, str]]:
        """Snapshot rows for the linked devices `key` can currently reach."""
        rows = [
            {"key": record.key, "session": record.session}
            for record, _ in await self.linked_online(key)
            if record.key not in room_keys
        ]
        return sorted(rows, key=lambda row: row["key"])

    async def linked_destination(
        self, sender: str, recipient: str
    ) -> tuple[PeerRecord, str] | None:
        """The recipient and its room, only when both keys consented to the link."""
        if not await self.backend.is_linked(sender, recipient):
            return None
        return await self.backend.locate(recipient)

    async def _refresh_room_everywhere(self, room_hash: str) -> None:
        records, _ = await self.backend.list_room(room_hash)
        nodes = {record.node_id for record in records}
        if self.config.node_id in nodes:
            await self.room_changed(room_hash)
        await self.backend.notify_room_change(room_hash, nodes - {self.config.node_id})

    async def notify_linked(self, key: str) -> None:
        """A device came or went: refresh the rooms of the devices linked to it."""
        for room_hash in sorted({room for _, room in await self.linked_online(key)}):
            await self._refresh_room_everywhere(room_hash)

    async def links_changed(self, key: str, changed: list[str]) -> None:
        """A consent set changed: refresh the rooms of `key` and of each changed peer."""
        rooms = set()
        for member in (key, *changed):
            located = await self.backend.locate(member)
            if located is not None:
                rooms.add(located[1])
        for room_hash in sorted(rooms):
            await self._refresh_room_everywhere(room_hash)

    async def deliver_local(self, route: dict[str, Any]) -> bool:
        client = self.connections_by_id.get(str(route.get("connection_id", "")))
        if (
            client is None
            or client.websocket.closed
            or not client.announced
            or client.room_hash != route.get("room_hash")
            or client.key != route.get("to")
            or client.session != route.get("to_session")
        ):
            return False
        if not await self.backend.owner_valid():
            return False
        kind = route.get("kind", "message")
        if kind == "knock" and not client.speaks_knocks:
            return False  # the knocker hears unavailable
        payload: dict[str, Any] = {
            "type": kind,
            "from": route["from"],
            "session": route["session"],
            "id": route["id"],
            "ciphertext": route["ciphertext"],
        }
        if kind == "knock":
            payload["ticket"] = json.loads(route["ticket"])
        delivered = await _send_json(client, payload)
        if not delivered:
            _debug_member_event(
                "disconnect", client.key, client.room_hash, "delivery failed"
            )
            await _disconnect_peer(self, client)
        return delivered

    async def room_changed(
        self, room_hash: str, *, exclude_connection_id: str | None = None
    ) -> None:
        await self._sync_room(
            room_hash, force=True, exclude_connection_id=exclude_connection_id
        )

    async def _sync_room(
        self,
        room_hash: str,
        *,
        force: bool,
        exclude_connection_id: str | None = None,
    ) -> None:
        failed: list[PeerConnection] = []
        lock = self._room_sync_locks.setdefault(room_hash, asyncio.Lock())
        self._room_sync_users[room_hash] = self._room_sync_users.get(room_hash, 0) + 1
        try:
            async with lock:
                await self._sync_room_locked(
                    room_hash,
                    force=force,
                    exclude_connection_id=exclude_connection_id,
                    failed=failed,
                )
        finally:
            users = self._room_sync_users[room_hash] - 1
            if users:
                self._room_sync_users[room_hash] = users
            else:
                self._room_sync_users.pop(room_hash)
                self._room_sync_locks.pop(room_hash)
        await asyncio.gather(*(_disconnect_peer(self, peer) for peer in failed))

    async def _sync_room_locked(
        self,
        room_hash: str,
        *,
        force: bool,
        exclude_connection_id: str | None = None,
        failed: list[PeerConnection],
    ) -> None:
        local = list(self.rooms.get(room_hash, {}).values())
        if not local:
            self.room_snapshots.pop(room_hash, None)
            return
        records, pruned = await self.backend.list_room(room_hash)
        room_keys = frozenset(record.key for record in records)
        try:
            online = await self.backend.linked_online_many(
                [peer.key for peer in local if peer.key is not None]
            )
            linked = {
                key: sorted(
                    (
                        {"key": record.key, "session": record.session}
                        for record, _ in entries
                        if record.key not in room_keys
                    ),
                    key=lambda row: row["key"],
                )
                for key, entries in online.items()
            }
        except RelayBackendError:
            # Links are secondary: keep the last snapshot and let the next
            # reconciliation retry rather than flash linked devices offline.
            return
        signature = (
            tuple(
                (record.key, record.session)
                for record in sorted(records, key=lambda item: item.key)
            ),
            tuple(
                sorted(
                    (key, tuple((row["key"], row["session"]) for row in rows))
                    for key, rows in linked.items()
                    if rows
                )
            ),
        )
        changed = signature != self.room_snapshots.get(room_hash)
        if not force and not pruned and not changed:
            return
        self.room_snapshots[room_hash] = signature
        if pruned:
            _debug_member_event(
                "rows_pruned", None, room_hash, f"{len(pruned)} expired leases"
            )
            nodes = {record.node_id for record in records} - {self.config.node_id}
            if nodes:
                await self.backend.notify_room_change(room_hash, nodes)
        async def update_peer(peer: PeerConnection) -> None:
            if (
                peer.key is None
                or peer not in self.connections
                or peer.connection_id == exclude_connection_id
            ):
                return
            snapshot = [
                {"key": record.key, "session": record.session}
                for record in sorted(records, key=lambda item: item.key)
                if record.key != peer.key
            ]
            snapshot += linked.get(peer.key, [])[
                : max(0, MAX_SNAPSHOT_PEERS - len(snapshot))
            ]
            async with self._peer_update_semaphore:
                delivered = await _send_json(
                    peer, {"type": "peers", "peers": snapshot}
                )
            if not delivered:
                _debug_member_event(
                    "disconnect", peer.key, peer.room_hash, "peers push failed"
                )
                failed.append(peer)

        await asyncio.gather(*(update_peer(peer) for peer in local))

    async def backend_failed(self) -> None:
        self.ready = False
        self.shutting_down = True
        _debug_member_event(
            "backend_failed", None, None, f"{len(self.connections)} clients dropped"
        )
        await _close_websockets(
            list(self.connections),
            code=WSCloseCode.SERVICE_RESTART,
            message=b"relay backplane unavailable",
        )

    async def _maintain(self) -> None:
        tasks = {
            asyncio.create_task(self._maintain_health()),
            asyncio.create_task(self._maintain_connections()),
            asyncio.create_task(self._maintain_rooms()),
        }
        try:
            done, _pending = await asyncio.wait(
                tasks, return_when=asyncio.FIRST_COMPLETED
            )
            for task in done:
                task.result()
        except asyncio.CancelledError:
            raise
        except Exception:
            await self.backend_failed()
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _maintain_health(self) -> None:
        loop = asyncio.get_running_loop()
        next_run = loop.time()
        while not self.shutting_down:
            next_run += LEASE_RENEW_SECONDS
            if not await self.backend.health():
                await self.backend_failed()
                return
            await asyncio.sleep(max(0, next_run - loop.time()))

    async def _maintain_connections(self) -> None:
        semaphore = asyncio.Semaphore(32)
        loop = asyncio.get_running_loop()
        next_run = loop.time()
        while not self.shutting_down:
            next_run += LEASE_RENEW_SECONDS
            clients = list(self.connections)
            invalid: list[PeerConnection] = []

            async def renew_client(client: PeerConnection) -> None:
                async with semaphore:
                    member = None
                    if client.room_hash and client.key and client.session:
                        member = PeerRecord(
                            client.key,
                            client.session,
                            self.config.node_id,
                            client.connection_id,
                        )
                    valid = await self.backend.renew(
                        client.connection_id,
                        client.source_ip,
                        client.reservation,
                        member,
                        client.room_hash,
                    )
                if not valid:
                    invalid.append(client)

            await asyncio.gather(*(renew_client(client) for client in clients))
            if invalid:
                for client in invalid:
                    _debug_member_event(
                        "lease_renewal_invalid",
                        client.key,
                        client.room_hash,
                        "lease renewal rejected",
                    )
                await _close_websockets(
                    invalid,
                    code=WSCloseCode.GOING_AWAY,
                    message=b"relay lease expired",
                )
            await asyncio.sleep(max(0, next_run - loop.time()))

    async def _maintain_rooms(self) -> None:
        semaphore = asyncio.Semaphore(32)
        loop = asyncio.get_running_loop()
        next_run = loop.time()
        while not self.shutting_down:
            next_run += LEASE_RENEW_SECONDS
            rooms = list(self.rooms)

            async def reconcile(room_hash: str) -> None:
                async with semaphore:
                    await self._sync_room(room_hash, force=False)

            await asyncio.gather(*(reconcile(room) for room in rooms))
            await asyncio.sleep(max(0, next_run - loop.time()))


def create_app(config: RelayConfig) -> web.Application:
    """Build the standalone aiohttp application for one configured origin."""
    state = RelayState(config)
    app = web.Application(client_max_size=MAX_FRAME_BYTES)
    app["relay_state"] = state
    app.router.add_get(HEALTH_PATH, health_handler)
    app.router.add_get("/relay/v1/metrics", metrics_handler)
    app.router.add_get(WEBSOCKET_PATH, websocket_handler)
    from .phone_portal import install_phone_portal

    install_phone_portal(app)
    app.router.add_post(ENROLLMENT_OFFERS_PATH, enrollment_offer_handler)
    app.router.add_post(ENROLLMENT_LOOKUP_PATH, enrollment_lookup_handler)
    app.router.add_post(ENROLLMENT_REQUEST_PATH, enrollment_request_handler)
    app.router.add_post(ENROLLMENT_ISSUER_POLL_PATH, enrollment_issuer_poll_handler)
    app.router.add_post(ENROLLMENT_CHALLENGE_PATH, enrollment_challenge_handler)
    app.router.add_post(ENROLLMENT_PROOF_PATH, enrollment_proof_handler)
    app.router.add_post(ENROLLMENT_DECISION_PATH, enrollment_decision_handler)
    app.router.add_post(ENROLLMENT_REPLY_POLL_PATH, enrollment_reply_poll_handler)
    app.router.add_post(ENROLLMENT_ACK_PATH, enrollment_install_ack_handler)
    app.router.add_post(ENROLLMENT_ACK_POLL_PATH, enrollment_install_ack_poll_handler)
    app.on_startup.append(start_relay)
    app.on_shutdown.append(shutdown_relay)
    app.on_cleanup.append(cleanup_relay)
    return app


SUPERVISOR_PID_ENV = "KOLLAB_RELAY_SUPERVISOR_PID"
SUPERVISOR_CHECK_SECONDS = 2.0


async def _watch_supervisor(supervisor_pid: int) -> None:
    """Stop this worker once the runtime that spawned it is gone.

    Workers run in their own session, so a supervisor that dies without a
    clean stop would otherwise leave them serving and renewing their owner
    lease, which blocks every replacement runtime.
    """
    while True:
        if os.getppid() != supervisor_pid:
            os.kill(os.getpid(), signal.SIGTERM)
            return
        await asyncio.sleep(SUPERVISOR_CHECK_SECONDS)


async def start_relay(app: web.Application) -> None:
    state: RelayState = app["relay_state"]
    try:
        await state.start()
    except RelayBackendError:
        # Do not include backend connection details in startup logs.
        raise RuntimeError("relay backend startup failed") from None
    supervisor = os.environ.get(SUPERVISOR_PID_ENV, "")
    if supervisor.isdigit():
        app["supervisor_watch"] = asyncio.create_task(_watch_supervisor(int(supervisor)))


async def health_handler(request: web.Request) -> web.Response:
    if request.query_string:
        raise web.HTTPBadRequest(text="query parameters are not accepted")
    state: RelayState = request.app["relay_state"]
    healthy = state.ready and state.backend.is_ready and not state.shutting_down
    return web.json_response(
        {
            "status": "ok" if healthy else "unavailable",
            "protocol": PROTOCOL,
            "protocols": list(PROTOCOLS),
            "origin": state.config.origin,
            "node_id": state.config.node_id,
        },
        status=200 if healthy else 503,
        headers={"Cache-Control": "no-store"},
    )


async def metrics_handler(request: web.Request) -> web.Response:
    if request.query_string:
        raise web.HTTPBadRequest(text="query parameters are not accepted")
    state: RelayState = request.app["relay_state"]
    admission_metrics_available = 1
    try:
        admission_usage = await state.backend.enrollment_admission_usage()
    except RelayBackendError:
        admission_metrics_available = 0
        admission_usage = {"rate_sources": -1, "nonce_records": -1}
    values = {
        **state.metrics,
        "relay_active_connections": len(state.connections),
        "relay_active_rooms": len(state.rooms),
        "relay_enrollment_admission_metrics_available": admission_metrics_available,
        "relay_enrollment_rate_buckets_tracked": admission_usage["rate_sources"],
        "relay_enrollment_rate_buckets_limit": ENROLLMENT_MAX_RATE_SOURCES,
        "relay_enrollment_nonce_records_tracked": admission_usage["nonce_records"],
        "relay_enrollment_nonce_records_limit": ENROLLMENT_MAX_NONCES,
        "relay_backend_ready": int(
            state.ready and state.backend.is_ready and not state.shutting_down
        ),
    }
    body = "".join(f"{name} {value}\n" for name, value in sorted(values.items()))
    try:
        counts = await state.backend.devices_joined()
    except RelayBackendError:
        counts = {}
    today = _utc_today()
    for offset in range(30, -1, -1):
        day = (today - timedelta(days=offset)).isoformat()
        if day in counts:
            body += f'relay_devices_joined{{day="{day}"}} {counts[day]}\n'
    return web.Response(
        text=body,
        content_type="text/plain",
        charset="utf-8",
        headers={"Cache-Control": "no-store"},
    )


async def websocket_handler(request: web.Request, *, phone: bool = False) -> web.StreamResponse:
    state: RelayState = request.app["relay_state"]
    if request.query_string:
        raise web.HTTPBadRequest(
            text="credentials and parameters are not accepted in the URL"
        )
    if phone and request.headers.get("Origin") not in {
        state.config.origin,
        "tauri://localhost",
        "http://tauri.localhost",
    }:
        raise web.HTTPForbidden(text="PhoneLink requires the directory's own browser origin")
    if not phone and "Origin" in request.headers:
        raise web.HTTPForbidden(text="browser Origin headers are not accepted")
    source_ip = _source_ip(request, state.config.trusted_proxies)
    if source_ip is None:
        raise web.HTTPForbidden(text="could not determine a literal source IP")
    offered = {
        name.strip()
        for name in request.headers.get(hdrs.SEC_WEBSOCKET_PROTOCOL, "").split(",")
        if name.strip()
    }
    if offered and not offered & set(PROTOCOLS):
        # The client speaks only versions this relay does not serve: say which
        # it does, so the client can tell its human which side to update.
        raise web.HTTPUpgradeRequired(
            text=json.dumps({"error": "unsupported_protocol", "protocols": list(PROTOCOLS)}),
            content_type="application/json",
            headers={PROTOCOLS_HEADER: ",".join(PROTOCOLS)},
        )

    ws = web.WebSocketResponse(
        protocols=PROTOCOLS,
        max_msg_size=MAX_FRAME_BYTES,
        heartbeat=HEARTBEAT_SECONDS,
        autoping=True,
        autoclose=True,
        compress=False,
    )
    client = PeerConnection(websocket=ws, source_ip=source_ip)
    try:
        reservation_error = await state.reserve(client)
    except RelayBackendError:
        raise web.HTTPServiceUnavailable(text="relay backend unavailable")
    if reservation_error is not None:
        state.metrics["relay_registration_rejections_total"] += 1
        raise web.HTTPServiceUnavailable(text=reservation_error)

    try:
        await ws.prepare(request)
        nonce = os.urandom(32).hex()
        await _send_json(
            client,
            {
                "type": "challenge",
                "protocol": PROTOCOL,
                "origin": state.config.origin,
                "nonce": nonce,
            },
        )
        try:
            message = await asyncio.wait_for(
                ws.receive(), timeout=REGISTRATION_TIMEOUT_SECONDS
            )
        except asyncio.TimeoutError:
            await _send_error(client, "registration_timeout")
            await ws.close(code=WSCloseCode.POLICY_VIOLATION)
            return ws

        if message.type != WSMsgType.TEXT:
            await _send_error(client, "invalid_registration")
            await ws.close(code=WSCloseCode.POLICY_VIOLATION)
            return ws
        try:
            frame = _strict_json(message.data)
            key, room_capability, session = _parse_registration_shape(frame)
            signature = bytes.fromhex(frame["signature"])
            message_to_sign = _registration_message(
                state.config.origin, nonce, key, room_capability, session
            )
            VerifyKey(bytes.fromhex(key)).verify(message_to_sign, signature)
        except (ValueError, TypeError, KeyError, BadSignatureError):
            await _send_error(client, "invalid_registration")
            await ws.close(code=WSCloseCode.POLICY_VIOLATION)
            return ws

        room_hash = room_digest(room_capability)
        try:
            registration_error, room_records = await state.register(
                client, room_hash=room_hash, key=key, session=session
            )
        except RelayBackendError:
            await state.backend_failed()
            await _send_error(client, "backend_unavailable")
            await ws.close(code=WSCloseCode.SERVICE_RESTART)
            return ws
        if registration_error is not None:
            state.metrics["relay_registration_rejections_total"] += 1
            await _send_error(client, registration_error)
            await ws.close(code=WSCloseCode.POLICY_VIOLATION)
            return ws

        if not await _send_json(
            client,
            {
                "type": "registered",
                "protocol": PROTOCOL,
                "key": key,
                "session": session,
            },
        ):
            return ws
        roster = [
            {"key": peer.key, "session": peer.session}
            for peer in sorted(room_records, key=lambda item: item.key)
            if peer.key != client.key
        ]
        try:
            roster += (
                await state.linked_entries(key, frozenset(row["key"] for row in roster))
            )[: max(0, MAX_SNAPSHOT_PEERS - len(roster))]
        except RelayBackendError:
            pass  # the next reconciliation adds them
        if not await _send_json(client, {"type": "peers", "peers": roster}):
            return ws
        try:
            await state.activate(client, room_records)
        except RelayBackendError:
            await state.backend_failed()
            await _send_error(client, "backend_unavailable")
            await ws.close(code=WSCloseCode.SERVICE_RESTART)
            return ws
        async for message in ws:
            if message.type == WSMsgType.ERROR:
                break
            if message.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING):
                break
            if message.type != WSMsgType.TEXT:
                await _send_error(client, "invalid_frame")
                await ws.close(code=WSCloseCode.POLICY_VIOLATION)
                break
            try:
                frame = _strict_json(message.data)
            except (ValueError, TypeError, KeyError):
                frame = None
            frame_bytes = len(message.data.encode("utf-8"))
            try:
                admitted = await _consume_rate_token(state, client, frame_bytes)
            except RelayBackendError:
                message_id = frame.get("id") if frame is not None else None
                await _send_error(
                    client,
                    "backend_unavailable",
                    message_id
                    if isinstance(message_id, str) and _HEX_32.fullmatch(message_id)
                    else None,
                )
                await state.backend_failed()
                break
            if not admitted:
                state.metrics["relay_rate_rejections_total"] += 1
                message_id = frame.get("id") if frame is not None else None
                await _send_error(
                    client,
                    "rate_limited",
                    message_id
                    if isinstance(message_id, str) and _HEX_32.fullmatch(message_id)
                    else None,
                )
                if _record_rate_limit_strike(client):
                    await ws.close(code=WSCloseCode.POLICY_VIOLATION)
                    break
                continue
            if frame is None:
                await _send_error(client, "invalid_frame")
                continue
            if client.room_hash is None or client.key is None or client.session is None:
                await _send_error(client, "not_registered")
                await ws.close(code=WSCloseCode.POLICY_VIOLATION)
                break
            handler = _FRAME_HANDLERS.get(frame.get("type"))
            if handler is None:
                await _send_error(client, "invalid_frame")
                continue
            if handler not in (_handle_send, _handle_push):
                client.speaks_knocks = True
            await handler(state, client, frame)
        return ws
    finally:
        await asyncio.shield(state.release(client))


async def _handle_send(
    state: RelayState, client: PeerConnection, frame: dict[str, Any]
) -> None:
    try:
        recipient_key, message_id, ciphertext = _parse_send_shape(frame)
    except (ValueError, TypeError, KeyError):
        await _send_error(client, "invalid_frame")
        return
    state.metrics["relay_forward_attempts_total"] += 1
    route_room = client.room_hash
    try:
        recipient = await state.destination(client.room_hash, recipient_key)
        if recipient is None:
            # Not in this room: reachable only through a link both
            # keys consented to. Anything else looks like an offline peer.
            linked = await state.linked_destination(client.key, recipient_key)
            if linked is not None:
                recipient, route_room = linked
    except RelayBackendError:
        state.metrics["relay_forward_errors_total"] += 1
        await _send_error(client, "backend_unavailable", message_id)
        await state.backend_failed()
        return
    if recipient is None:
        state.metrics["relay_forward_errors_total"] += 1
        await _send_error(client, "peer_offline", message_id)
        return
    route = {
        "room_hash": route_room,
        "from": client.key,
        "session": client.session,
        "id": message_id,
        "ciphertext": ciphertext,
    }
    try:
        delivered = await state.forward(recipient, route)
    except RelayRouteTooLargeError:
        state.metrics["relay_forward_errors_total"] += 1
        await _send_error(client, "frame_too_large", message_id)
        return
    except RelayBackendError:
        state.metrics["relay_forward_errors_total"] += 1
        await _send_error(client, "backend_unavailable", message_id)
        await state.backend_failed()
        return
    if not delivered:
        state.metrics["relay_forward_errors_total"] += 1
        await _send_error(client, "peer_offline", message_id)
    else:
        state.metrics["relay_forward_delivered_total"] += 1


async def _handle_push(state: RelayState, client: PeerConnection, frame: dict[str, Any]) -> None:
    message_id = frame.get("id")
    valid_id = isinstance(message_id, str) and _HEX_32.fullmatch(message_id)
    platform, token, sealed, replace_id = (frame.get(k) for k in ("platform", "token", "sealed", "replace"))
    token_pattern = {"ios": r"[0-9a-f]{64,200}", "android": r"[A-Za-z0-9_:-]{20,4096}"}
    try:
        if (not valid_id or not isinstance(platform, str) or platform not in token_pattern
                or not isinstance(token, str) or not re.fullmatch(token_pattern[platform], token)
                or not isinstance(sealed, str) or len(sealed) > 3000
                or not isinstance(replace_id, str) or not re.fullmatch(r"[0-9a-f]{16,64}", replace_id)):
            raise ValueError()
        base64.b64decode(sealed, validate=True)
    except (ValueError, binascii.Error):
        await _send_error(client, "invalid_frame", message_id if valid_id else None)
        return

    async def answer(result: str) -> None:
        state.metrics[f"relay_push_{result}_total"] += 1
        await _send_json(client, {"type": "push_result", "id": message_id, "result": result})

    try:
        room_bucket = hashlib.sha256(f"push\0{client.room_hash}".encode("ascii")).hexdigest()
        address_bucket = hashlib.sha256(f"push\0{_address_block(client.source_ip)}".encode("ascii")).hexdigest()
        admitted = (len(state.push_tasks) < 100
                    and await state.backend.consume_enrollment_rate(room_bucket, limit=20, window_ms=600000,
                                                                    rate_scope="push")
                    and await state.backend.consume_enrollment_rate(address_bucket, limit=300, window_ms=600000,
                                                                    rate_scope="push"))
    except RelayBackendError:
        admitted = False
    if not admitted or len(state.push_tasks) >= 100:
        await answer("limited")
        return

    async def deliver() -> None:
        try:
            async with asyncio.timeout(10):
                result = await state.push_sender.send(platform, token, sealed, replace_id)
        except Exception:
            result = "failed"
        await answer(result)

    task = asyncio.create_task(deliver(), name="relay-push")
    state.push_tasks.add(task)
    task.add_done_callback(state.push_tasks.discard)


_ROUTE_HEX = re.compile(r"[0-9a-f]{16}\Z")
_CIPHERTEXT_B64 = re.compile(r"[A-Za-z0-9+/]+={0,2}\Z")


def _address_block(source_ip: str) -> str:
    address = ipaddress.ip_address(source_ip)
    prefix = 24 if address.version == 4 else 56
    return str(ipaddress.ip_network(f"{address}/{prefix}", strict=False))


def _within_window(times: list[float], limit: int, now: float) -> bool:
    """Record one more event if fewer than `limit` happened in the last window."""
    times[:] = [t for t in times if t > now - KNOCK_WINDOW_SECONDS]
    if len(times) >= limit:
        return False
    times.append(now)
    return True


async def _admit_knock(state: RelayState, client: PeerConnection, kind: str) -> bool:
    """Admit one knock or route lookup (`kind`), each with its own budget."""
    times = client.knock_times if kind == "knock" else client.lookup_times
    if not _within_window(times, KNOCKS_PER_CONNECTION, time.monotonic()):
        return False
    bucket = hashlib.sha256(
        f"{kind}\0{_address_block(client.source_ip)}".encode("ascii")
    ).hexdigest()
    return await state.backend.consume_enrollment_rate(
        bucket,
        limit=KNOCKS_PER_ADDRESS_BLOCK,
        window_ms=KNOCK_WINDOW_SECONDS * 1000,
        rate_scope="knock",
    )


def _check_knock_ciphertext(value: Any) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= knock_wire.MAX_CIPHERTEXT_CHARS
        or not _CIPHERTEXT_B64.fullmatch(value)
    ):
        raise ValueError("invalid knock ciphertext")
    return value


async def _handle_lookup(
    state: RelayState, client: PeerConnection, frame: dict[str, Any]
) -> None:
    """Route -> key of the one device online under it; "" for none or several."""
    route = frame.get("route")
    if not frame.keys() >= {"type", "route"} or not isinstance(route, str) or not _ROUTE_HEX.fullmatch(route):
        await _send_error(client, "invalid_frame")
        return
    result, key = "unavailable", ""
    try:
        if not await _admit_knock(state, client, "lookup"):
            result = "busy"
        else:
            keys = await state.backend.lookup_contact_route(route)
            if len(keys) == 1 and keys[0] != client.key:
                result, key = "found", keys[0]
    except RelayBackendError:
        result = "busy"
    await _send_json(
        client, {"type": "lookup_result", "route": route, "result": result, "key": key}
    )


async def _handle_knock(
    state: RelayState, client: PeerConnection, frame: dict[str, Any]
) -> None:
    """Ring the device behind `to`, or tell the knocker it is unavailable or busy."""
    knock_id = frame.get("id")
    if not frame.keys() >= {"type", "to", "id", "ticket", "ciphertext"} or not (
        isinstance(knock_id, str) and _HEX_32.fullmatch(knock_id)
    ):
        await _send_error(client, "invalid_frame")
        return
    try:
        ticket = knock_wire.check_ticket(frame["ticket"], state.config.origin)
        if (
            ticket["from"] != client.key
            or ticket["to"] != frame["to"]
            or ticket["id"] != knock_id
        ):
            raise ValueError("the ticket does not bind this knock")
        ciphertext = _check_knock_ciphertext(frame["ciphertext"])
    except ValueError:
        await _send_error(client, "invalid_frame", knock_id)
        return
    result = "unavailable"
    try:
        if not await _admit_knock(state, client, "knock"):
            result = "busy"
        else:
            located = await state.backend.locate(ticket["to"])
            if located is not None:
                recipient, room_hash = located
                route = {
                    "kind": "knock",
                    "room_hash": room_hash,
                    "from": client.key,
                    "session": client.session,
                    "id": knock_id,
                    "ticket": json.dumps(ticket, sort_keys=True, separators=(",", ":")),
                    "ciphertext": ciphertext,
                }
                if await state.forward(recipient, route):
                    state.metrics["relay_knocks_rung_total"] += 1
                    return
    except RelayBackendError:
        result = "busy"
    state.metrics[f"relay_knocks_{result}_total"] += 1
    await _send_json(client, {"type": "knock_result", "id": knock_id, "result": result})


async def _handle_knock_answer(
    state: RelayState, client: PeerConnection, frame: dict[str, Any]
) -> None:
    """Carry the rung device's sealed answer back to the knocker, under its ticket.

    The answering device hears `answered`, or `unavailable` when the knocker
    hung up, so it never binds a peer that will not hear the accept.
    """
    knock_id = frame.get("id")
    if not frame.keys() >= {"type", "id", "ticket", "ciphertext"} or not (
        isinstance(knock_id, str) and _HEX_32.fullmatch(knock_id)
    ):
        await _send_error(client, "invalid_frame")
        return
    try:
        ticket = knock_wire.check_ticket(frame["ticket"], state.config.origin)
        if ticket["to"] != client.key or ticket["id"] != knock_id:
            raise ValueError("the ticket does not bind this answer")
        ciphertext = _check_knock_ciphertext(frame["ciphertext"])
    except ValueError:
        await _send_error(client, "invalid_frame", knock_id)
        return
    result = "unavailable"
    try:
        located = await state.backend.locate(ticket["from"])
        if located is not None:
            knocker, room_hash = located
            delivered = await state.forward(
                knocker,
                {
                    "kind": "knock_answer",
                    "room_hash": room_hash,
                    "from": client.key,
                    "session": client.session,
                    "id": knock_id,
                    "ticket": "",
                    "ciphertext": ciphertext,
                },
            )
            if delivered:
                result = "answered"
    except RelayBackendError:
        result = "busy"
    await _send_json(client, {"type": "knock_result", "id": knock_id, "result": result})


async def _handle_links(
    state: RelayState, client: PeerConnection, frame: dict[str, Any]
) -> None:
    """Replace which other keys this key consents to link with.

    Two devices in different rooms reach each other only while each one's
    declaration names the other, so neither side can create a link alone. The
    session already proved the key; `issued_at` keeps a delayed declaration from
    undoing a later one. The reply says nothing about the other side.
    """
    peers, issued_at = frame.get("peers"), frame.get("issued_at")
    if (
        not frame.keys() >= {"type", "peers", "issued_at"}
        or not isinstance(peers, list)
        or len(peers) > MAX_LINK_PEERS
        or any(not isinstance(peer, str) or not _HEX_64.fullmatch(peer) for peer in peers)
        or peers != sorted(set(peers))
        or client.key in peers
        or type(issued_at) is not int
        or abs(int(time.time()) - issued_at) > ENROLLMENT_TIMESTAMP_SKEW_SECONDS
    ):
        await _send_error(client, "invalid_frame")
        return
    try:
        result, changed = await state.backend.sync_links(
            client.key, peers, issued_at=issued_at, ttl_ms=LINK_TTL_SECONDS * 1000
        )
    except RelayBackendError:
        result, changed = "busy", []
    if changed:
        try:
            await state.links_changed(client.key, changed)
        except RelayBackendError:
            pass  # stored; the next room reconciliation tells the devices
    await _send_json(
        client, {"type": "links_result", "issued_at": issued_at, "result": result}
    )


_FRAME_HANDLERS = {
    "send": _handle_send,
    "push": _handle_push,
    "lookup": _handle_lookup,
    "knock": _handle_knock,
    "knock_answer": _handle_knock_answer,
    "links": _handle_links,
}


async def shutdown_relay(app: web.Application) -> None:
    state: RelayState = app["relay_state"]
    state.shutting_down = True
    clients = list(state.connections)
    state.ready = False
    await _close_websockets(
        clients,
        code=WSCloseCode.GOING_AWAY,
        message=b"relay shutting down",
    )


async def _close_websockets(
    clients: list[PeerConnection], *, code: int, message: bytes
) -> None:
    semaphore = asyncio.Semaphore(64)

    async def close_one(client: PeerConnection) -> None:
        async with semaphore:
            try:
                await asyncio.wait_for(
                    client.websocket.close(code=code, message=message), timeout=1
                )
            except (asyncio.TimeoutError, ConnectionError, RuntimeError, OSError):
                pass

    if not clients:
        return
    try:
        await asyncio.wait_for(
            asyncio.gather(*(close_one(client) for client in clients)), timeout=4
        )
    except asyncio.TimeoutError:
        pass


async def cleanup_relay(app: web.Application) -> None:
    state: RelayState = app["relay_state"]
    watch = app.get("supervisor_watch")
    if watch is not None:
        watch.cancel()
        await asyncio.gather(watch, return_exceptions=True)
    if state.maintenance_task is not None:
        state.maintenance_task.cancel()
        await asyncio.gather(state.maintenance_task, return_exceptions=True)
        state.maintenance_task = None
    for task in state.push_tasks:
        task.cancel()
    await asyncio.gather(*state.push_tasks, return_exceptions=True)
    await state.push_sender.close()
    await state.backend.close()


async def _disconnect_peer(state: RelayState, peer: PeerConnection) -> None:
    await state.release(peer)
    try:
        await asyncio.wait_for(
            peer.websocket.close(code=WSCloseCode.GOING_AWAY), timeout=1
        )
    except (asyncio.TimeoutError, ConnectionError, RuntimeError, OSError):
        pass


async def _send_json(client: PeerConnection, payload: dict[str, Any]) -> bool:
    try:
        async with asyncio.timeout(SEND_DEADLINE_SECONDS):
            async with client.send_lock:
                encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=True)
                if len(encoded.encode("utf-8")) > MAX_FRAME_BYTES:
                    return False
                await client.websocket.send_str(encoded)
                return True
    except (asyncio.TimeoutError, ConnectionError, RuntimeError, OSError):
        return False


async def _send_error(
    client: PeerConnection, code: str, message_id: str | None = None
) -> bool:
    payload: dict[str, str] = {"type": "error", "code": code}
    if message_id is not None:
        payload["id"] = message_id
    return await _send_json(client, payload)


async def _consume_rate_token(
    state: RelayState, client: PeerConnection, frame_bytes: int
) -> bool:
    now = time.monotonic()
    elapsed = max(0.0, now - client.last_refill)
    client.tokens = min(TOKEN_BUCKET_BURST, client.tokens + elapsed * TOKEN_BUCKET_RATE)
    client.last_refill = now
    byte_elapsed = max(0.0, now - client.byte_last_refill)
    client.byte_tokens = min(
        BYTE_BUCKET_BURST,
        client.byte_tokens + byte_elapsed * BYTE_BUCKET_RATE,
    )
    client.byte_last_refill = now

    address_bucket = state.address_rate_buckets.get(client.source_ip)
    if address_bucket is None:
        return False

    address_elapsed = max(0.0, now - address_bucket.last_refill)
    address_capacity = max(1, address_bucket.connections)
    address_bucket.tokens = min(
        TOKEN_BUCKET_BURST * address_capacity,
        address_bucket.tokens
        + address_elapsed * TOKEN_BUCKET_RATE * address_capacity,
    )
    address_bucket.last_refill = now

    byte_cost = max(1, frame_bytes)
    if (
        client.tokens < 1.0
        or client.byte_tokens < byte_cost
        or address_bucket.tokens < 1.0
    ):
        return False

    client.tokens -= 1.0
    client.byte_tokens -= byte_cost
    address_bucket.tokens -= 1.0
    return await state.backend.consume_source_byte_budget(
        client.source_ip,
        byte_cost,
        capacity=BYTE_BUCKET_BURST,
        rate=BYTE_BUCKET_RATE,
    )


def _record_rate_limit_strike(client: PeerConnection) -> bool:
    now = time.monotonic()
    if (
        client.rate_limit_strikes == 0
        or now - client.rate_limit_strike_started > RATE_LIMIT_STRIKE_WINDOW_SECONDS
    ):
        client.rate_limit_strikes = 0
        client.rate_limit_strike_started = now
    client.rate_limit_strikes += 1
    return client.rate_limit_strikes >= RATE_LIMIT_STRIKES


def _strict_json(raw: str) -> dict[str, Any]:
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_FRAME_BYTES:
        raise ValueError("frame exceeds the maximum size")

    def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate JSON object key")
            value[key] = item
        return value

    def reject_constant(value: str) -> None:
        raise ValueError(f"non-finite JSON number: {value}")

    try:
        parsed = json.loads(
            raw,
            object_pairs_hook=unique_pairs,
            parse_constant=reject_constant,
        )
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("invalid JSON frame") from exc
    if not isinstance(parsed, dict):
        raise ValueError("frame must be a JSON object")
    return parsed


def _parse_registration_shape(frame: dict[str, Any]) -> tuple[str, str, str]:
    if not frame.keys() >= {"type", "key", "room", "session", "signature"}:
        raise ValueError("registration has an unexpected shape")
    if frame.get("type") != "register":
        raise ValueError("first client frame must register")
    key = frame.get("key")
    room = frame.get("room")
    session = frame.get("session")
    signature = frame.get("signature")
    if not isinstance(key, str) or not _HEX_64.fullmatch(key):
        raise ValueError("invalid key encoding")
    if not isinstance(room, str) or not _HEX_64.fullmatch(room):
        raise ValueError("invalid room capability encoding")
    if not isinstance(session, str) or not _HEX_32.fullmatch(session):
        raise ValueError("invalid session encoding")
    if not isinstance(signature, str) or not _HEX_128.fullmatch(signature):
        raise ValueError("invalid signature encoding")
    return key, room, session


def _parse_send_shape(frame: dict[str, Any]) -> tuple[str, str, str]:
    if not frame.keys() >= {"type", "to", "id", "ciphertext"}:
        raise ValueError("send frame has an unexpected shape")
    if frame.get("type") != "send":
        raise ValueError("only send frames are supported")
    recipient = frame.get("to")
    message_id = frame.get("id")
    ciphertext = frame.get("ciphertext")
    if not isinstance(recipient, str) or not _HEX_64.fullmatch(recipient):
        raise ValueError("invalid destination key")
    if not isinstance(message_id, str) or not _HEX_32.fullmatch(message_id):
        raise ValueError("invalid message id")
    if (
        not isinstance(ciphertext, str)
        or not ciphertext
        or len(ciphertext) > MAX_CIPHERTEXT_CHARS
        or len(ciphertext) % 4 != 0
    ):
        raise ValueError("ciphertext must be at most 448 KiB of standard base64")
    if not re.fullmatch(r"[A-Za-z0-9+/]*={0,2}", ciphertext):
        raise ValueError("ciphertext must be strict standard base64")
    return recipient, message_id, ciphertext


def _registration_message(
    origin: str, nonce: str, key: str, room: str, session: str
) -> bytes:
    return f"{PROTOCOL}\n{origin}\n{nonce}\n{key}\n{room}\n{session}".encode("utf-8")


def room_digest(room_capability: str) -> str:
    """Hash the decoded 32-byte room capability; never retain the raw invite."""
    if not isinstance(room_capability, str) or not _HEX_64.fullmatch(room_capability):
        raise ValueError("room capability must be 64 lowercase hexadecimal characters")
    return hashlib.sha256(bytes.fromhex(room_capability)).hexdigest()


def _forwarded_ip(request: web.Request) -> str | None:
    """The one literal address in a single X-Real-IP header, else None."""
    forwarded = request.headers.getall("X-Real-IP", [])
    real_ip = forwarded[0] if len(forwarded) == 1 else ""
    if real_ip and "," not in real_ip:
        try:
            return str(ipaddress.ip_address(real_ip.strip()))
        except ValueError:
            pass
    return None


def _source_ip(
    request: web.Request,
    trusted_proxies: frozenset[ipaddress.IPv4Address | ipaddress.IPv6Address],
) -> str | None:
    transport = request.transport
    sock = transport.get_extra_info("socket") if transport is not None else None
    if sock is not None and sock.family == getattr(socket, "AF_UNIX", None):
        # Only a process allowed to open the listener's socket file (the proxy;
        # see bind_unix_socket) gets here, so its X-Real-IP is the client. No
        # header means a misconfigured proxy: refuse rather than share one bucket.
        return _forwarded_ip(request)
    peername = transport.get_extra_info("peername") if transport is not None else None
    if not isinstance(peername, tuple) or not peername:
        return None
    try:
        peer_ip = ipaddress.ip_address(str(peername[0]).split("%", 1)[0])
    except ValueError:
        return None

    if peer_ip in trusted_proxies:
        return _forwarded_ip(request) or str(peer_ip)
    return str(peer_ip)


# listener, the backend pool (at most 130), logs and the resolver
FD_HEADROOM = 256
UNIX_SOCKET_MAX_BYTES = 100


def raise_fd_limit(max_connections: int) -> int:
    """Raise the soft descriptor limit to fit the cap; return the cap that fits.

    Measured: one descriptor per idle connection (3,022 open at 3,000, 22 at
    rest). A shell's default soft limit (256 on macOS, 1024 on Linux) is below
    the default 4,096-connection cap, so accept would fail with EMFILE first.
    A hard limit below the need lowers the cap to fit, as Redis does with
    maxclients; the caller says so, so a small host still starts.
    """
    if os.name == "nt":
        # Windows has no RLIMIT_NOFILE: the per-process descriptor budget is
        # effectively unbounded, and there is no setrlimit to call.
        return max_connections
    need = max_connections + FD_HEADROOM
    if resource is None:  # Windows has no descriptor limit to raise
        return max_connections
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft >= need:
        return max_connections
    target = need if hard == resource.RLIM_INFINITY else min(need, hard)
    if target <= FD_HEADROOM:
        raise RelayConfigError(
            f"the file-descriptor hard limit ({hard}) leaves no room for connections; raise LimitNOFILE (ulimit -n)"
        )
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
    except (ValueError, OSError) as exc:
        raise RelayConfigError(f"cannot raise the file-descriptor limit to {target}: {exc}") from exc
    return max_connections if target == need else target - FD_HEADROOM


def bind_unix_socket(path: str, group: str | None = None) -> socket.socket:
    """Bind the unix socket a same-host proxy reaches the relay on.

    Only this user, and `group` when named, can connect: the socket is made
    0600 and widened to 0660 for the group afterwards, so no other user can
    connect in between. A leftover socket from a crash is replaced; a live
    one, any other file, or a directory its group or others can write to is refused.
    """
    if os.name == "nt":  # no AF_UNIX sockets, uid or grp on Windows
        raise RelayConfigError("--unix-socket needs Linux or macOS")
    if not os.path.isabs(path) or "\0" in path or len(path.encode()) > UNIX_SOCKET_MAX_BYTES:
        raise RelayConfigError(f"unix socket must be an absolute path of at most {UNIX_SOCKET_MAX_BYTES} bytes")
    parent = os.path.dirname(path)
    try:
        info = os.stat(parent)
    except OSError as exc:
        raise RelayConfigError(f"unix socket directory {parent}: {exc.strerror}") from exc
    if info.st_uid not in (0, os.getuid()) or (info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX):
        raise RelayConfigError(
            f"unix socket directory {parent} must belong to this user or root and not be writable by group or others"
        )
    gid = None
    if group is not None:
        import grp  # POSIX-only stdlib; unix sockets have no Windows meaning
        try:
            gid = grp.getgrnam(group).gr_gid
        except KeyError as exc:
            raise RelayConfigError(f"unknown unix socket group {group!r}") from exc
    try:
        leftover = os.lstat(path)
    except FileNotFoundError:
        leftover = None
    if leftover is not None:
        if not stat.S_ISSOCK(leftover.st_mode) or leftover.st_uid != os.getuid():
            raise RelayConfigError(f"{path} exists and is not a socket of this user")
        with contextlib.closing(socket.socket(socket.AF_UNIX)) as probe:
            try:
                probe.connect(path)
            except OSError:
                os.unlink(path)
            else:
                raise RelayConfigError(f"{path} is in use by a running process")
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    umask = os.umask(0o177)
    bound = False
    try:
        sock.bind(path)
        bound = True
        if gid is not None:
            os.chown(path, -1, gid)
            os.chmod(path, 0o660)
    except OSError as exc:
        sock.close()
        if bound:
            with contextlib.suppress(OSError):
                os.unlink(path)
        raise RelayConfigError(
            f"cannot create unix socket {path}"
            + (f" for group {group} (this user must belong to it)" if gid is not None else "")
            + f": {exc.strerror}"
        ) from exc
    finally:
        os.umask(umask)
    return sock


class _EnrollmentHTTPError(Exception):
    def __init__(
        self, status: int, code: str, *, retry_after_seconds: int | None = None
    ):
        self.status = status
        self.code = code
        self.retry_after_seconds = retry_after_seconds


def _enrollment_endpoint(handler):
    async def wrapped(request: web.Request) -> web.Response:
        try:
            state: RelayState = request.app["relay_state"]
            await _consume_enrollment_request_rate(
                request, state, endpoint=handler.__name__
            )
            return await handler(request)
        except _EnrollmentHTTPError as exc:
            headers = (
                {"Retry-After": str(exc.retry_after_seconds)}
                if exc.retry_after_seconds is not None
                else None
            )
            return web.json_response(
                {"error": exc.code}, status=exc.status, headers=headers
            )
        except web.HTTPRequestEntityTooLarge:
            return web.json_response({"error": "request_too_large"}, status=413)
        except RelayBackendError:
            return web.json_response({"error": "backend_unavailable"}, status=503)
        except (ValueError, TypeError, KeyError, UnicodeDecodeError):
            return web.json_response({"error": "invalid_request"}, status=400)

    wrapped.__name__ = handler.__name__
    return wrapped


async def _read_enrollment_frame(
    request: web.Request, schema_name: str
) -> dict[str, Any]:
    if request.query_string or "Origin" in request.headers:
        raise _EnrollmentHTTPError(400, "invalid_request")
    if request.content_type != "application/json":
        raise _EnrollmentHTTPError(400, "invalid_request")
    try:
        raw = await request.read()
        frame = _strict_json(raw.decode("utf-8"))
        _validate_enrollment_schema(schema_name, frame)
    except web.HTTPRequestEntityTooLarge:
        raise
    except (ValueError, TypeError, KeyError, UnicodeDecodeError) as exc:
        raise _EnrollmentHTTPError(400, "invalid_request") from exc
    offer_in_path = request.match_info.get("offer_id")
    if offer_in_path is not None and (
        not _HEX_32.fullmatch(offer_in_path) or frame.get("offer_id") != offer_in_path
    ):
        raise _EnrollmentHTTPError(400, "invalid_request")
    return frame


async def _consume_enrollment_request_rate(
    request: web.Request, state: RelayState, *, endpoint: str
) -> None:
    if state.shutting_down or not state.ready or not await state.backend.owner_valid():
        raise _EnrollmentHTTPError(503, "backend_unavailable")
    source_ip = _source_ip(request, state.config.trusted_proxies)
    if source_ip is None:
        raise _EnrollmentHTTPError(403, "unauthorized")
    address = ipaddress.ip_address(source_ip)
    rate_source = (
        str(ipaddress.ip_network(f"{address}/56", strict=False))
        if address.version == 6
        else str(address)
    )
    source_hash = hashlib.sha256(
        f"{rate_source}\0{endpoint}".encode("ascii")
    ).hexdigest()
    limit = (
        ENROLLMENT_POLL_RATE_LIMIT
        if endpoint
        in {
            "enrollment_issuer_poll_handler",
            "enrollment_reply_poll_handler",
            "enrollment_install_ack_poll_handler",
        }
        else ENROLLMENT_RATE_LIMIT
    )
    if not await state.backend.consume_enrollment_rate(
        source_hash,
        limit=limit,
        window_ms=ENROLLMENT_RATE_WINDOW_MS,
    ):
        raise _EnrollmentHTTPError(
            429,
            "rate_limited",
            retry_after_seconds=max(1, ENROLLMENT_RATE_WINDOW_MS // 1000),
        )


async def _verify_enrollment_request(
    state: RelayState, request: web.Request, frame: dict[str, Any], key_field: str
) -> None:
    issued_at = frame["issued_at"]
    if abs(int(time.time()) - issued_at) > ENROLLMENT_TIMESTAMP_SKEW_SECONDS:
        raise _EnrollmentHTTPError(401, "invalid_contact")
    # Ed25519 verification is CPU-bound (PyNaCl, tens of thousands of cycles
    # per request): run it off the event loop so a burst of enrollment
    # requests cannot stall every other session's traffic on this relay.
    ok = await asyncio.to_thread(
        verify_enrollment_request_signature,
        frame[key_field],
        state.config.origin,
        request.method,
        request.path,
        frame,
    )
    if not ok:
        raise _EnrollmentHTTPError(401, "invalid_contact")


async def _consume_enrollment_nonce(
    state: RelayState, frame: dict[str, Any], key_field: str
) -> None:
    key = frame[key_field]
    nonce = frame["nonce"]
    principal_hash = hashlib.sha256(key.encode("ascii")).hexdigest()
    nonce_hash = hashlib.sha256(f"{key}\0{nonce}".encode("ascii")).hexdigest()
    if not await state.backend.consume_enrollment_nonce(
        principal_hash,
        nonce_hash,
        ttl_ms=ENROLLMENT_NONCE_TTL_MS,
        capacity=ENROLLMENT_MAX_NONCES_PER_PRINCIPAL,
    ):
        raise _EnrollmentHTTPError(409, "replayed")


async def _verify_enrollment_issuer(
    state: RelayState, request: web.Request, frame: dict[str, Any]
) -> None:
    await _verify_enrollment_request(state, request, frame, "issuer_key")
    try:
        room_hash = room_digest(frame["room_capability"])
    except ValueError as exc:
        raise _EnrollmentHTTPError(401, "invalid_contact") from exc
    records, _ = await state.backend.list_room(room_hash)
    if not any(
        record.key == frame["issuer_key"] and record.session == frame["session"]
        for record in records
    ):
        raise _EnrollmentHTTPError(403, "unauthorized")
    await _consume_enrollment_nonce(state, frame, "issuer_key")


def _content_digest(fields: dict[str, Any]) -> str:
    canonical = json.dumps(
        fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _phase_fields(
    offer_id: str, phase: str, round_id: str, destination_key: str, envelope: str
) -> dict[str, str]:
    return {
        "offer_id": offer_id,
        "phase": phase,
        "round_id": round_id,
        "destination_key": destination_key,
        "envelope": envelope,
    }


@_enrollment_endpoint
async def enrollment_offer_handler(request: web.Request) -> web.Response:
    state: RelayState = request.app["relay_state"]
    frame = await _read_enrollment_frame(request, "create_offer")
    await _verify_enrollment_issuer(state, request, frame)
    now = int(time.time())
    expires_at = frame["expires_at"]
    ttl_seconds = expires_at - now
    if not ENROLLMENT_MIN_TTL_SECONDS <= ttl_seconds <= ENROLLMENT_MAX_TTL_SECONDS:
        raise _EnrollmentHTTPError(400, "invalid_request")
    lookup_hash = frame.get("lookup_hash")
    digest_fields = {
        "offer_id": frame["offer_id"],
        "issuer_key": frame["issuer_key"],
        "expires_at": expires_at,
        "code_verifier_hash": frame["code_verifier_hash"],
    }
    fields = {
        "issuer_key": frame["issuer_key"],
        "expires_at": str(expires_at),
        "code_verifier_hash": frame["code_verifier_hash"],
    }
    if lookup_hash is not None:
        digest_fields["lookup_hash"] = lookup_hash
        fields["lookup_hash"] = lookup_hash
    fields["create_digest"] = _content_digest(digest_fields)
    result = await state.backend.create_enrollment_offer(
        frame["offer_id"],
        fields,
        ttl_ms=ttl_seconds * 1000,
        capacity=MAX_ACTIVE_ENROLLMENT_OFFERS,
    )
    if result == "capacity":
        raise _EnrollmentHTTPError(429, "capacity")
    if result == "conflict":
        raise _EnrollmentHTTPError(409, "conflict")
    status = 200 if result == "duplicate" else 201
    return web.json_response(
        {"status": "offered", "offer_id": frame["offer_id"], "expires_at": expires_at},
        status=status,
    )


@_enrollment_endpoint
async def enrollment_lookup_handler(request: web.Request) -> web.Response:
    """Resolve a short code's lookup tag to its offer id.

    The same generic error covers a wrong guess, an expired offer, an
    already-used offer, and a burned one -- a caller cannot tell them apart.
    """
    state: RelayState = request.app["relay_state"]
    frame = await _read_enrollment_frame(request, "lookup_offer")
    await _verify_enrollment_request(state, request, frame, "destination_key")
    await _consume_enrollment_nonce(state, frame, "destination_key")
    lookup_hash = enrollment_lookup_hash(frame["lookup"])
    offer_id = await state.backend.find_enrollment_offer_by_lookup(lookup_hash)
    if offer_id is None:
        raise _EnrollmentHTTPError(404, "unavailable")
    return web.json_response({"offer_id": offer_id})


@_enrollment_endpoint
async def enrollment_request_handler(request: web.Request) -> web.Response:
    state: RelayState = request.app["relay_state"]
    frame = await _read_enrollment_frame(request, "submit_request")
    await _verify_enrollment_request(state, request, frame, "destination_key")
    await _consume_enrollment_nonce(state, frame, "destination_key")
    candidate_hash = enrollment_verifier_hash(frame["offer_id"], frame["code_verifier"])
    device_name = frame.get("device_name", "")
    digest = _content_digest(
        {
            "offer_id": frame["offer_id"],
            "round_id": frame["round_id"],
            "destination_key": frame["destination_key"],
            "candidate_hash": candidate_hash,
            "envelope": frame["envelope"],
            "device_name": device_name,
        }
    )
    result = await state.backend.submit_enrollment_request(
        frame["offer_id"],
        round_id=frame["round_id"],
        destination_key=frame["destination_key"],
        candidate_hash=candidate_hash,
        envelope=frame["envelope"],
        content_digest=digest,
        device_name=device_name,
    )
    if result == "invalid_code":
        raise _EnrollmentHTTPError(401, "invalid_contact")
    if result == "rate_limited":
        raise _EnrollmentHTTPError(429, "rate_limited")
    if result == "bound":
        raise _EnrollmentHTTPError(409, "bound")
    if result == "unavailable":
        raise _EnrollmentHTTPError(404, "unavailable")
    status_code = 200 if result == "duplicate" else 202
    return web.json_response(
        {"status": "pending", "receipt": frame["round_id"]}, status=status_code
    )


@_enrollment_endpoint
async def enrollment_issuer_poll_handler(request: web.Request) -> web.Response:
    state: RelayState = request.app["relay_state"]
    frame = await _read_enrollment_frame(request, "issuer_poll")
    await _verify_enrollment_issuer(state, request, frame)
    result = await state.backend.claim_enrollment_round(
        frame["offer_id"],
        issuer_key=frame["issuer_key"],
        claim_id=frame["claim_id"],
    )
    if result["status"] == "unavailable":
        raise _EnrollmentHTTPError(404, "unavailable")
    if result["status"] == "claimed" and "envelope" not in result:
        raise _EnrollmentHTTPError(409, "claimed")
    return web.json_response(result)


@_enrollment_endpoint
async def enrollment_challenge_handler(request: web.Request) -> web.Response:
    state: RelayState = request.app["relay_state"]
    frame = await _read_enrollment_frame(request, "publish_challenge")
    await _verify_enrollment_issuer(state, request, frame)
    digest = _content_digest(
        _phase_fields(
            frame["offer_id"],
            "challenge",
            frame["round_id"],
            frame["destination_key"],
            frame["envelope"],
        )
    )
    result = await state.backend.publish_enrollment_challenge(
        frame["offer_id"],
        issuer_key=frame["issuer_key"],
        destination_key=frame["destination_key"],
        round_id=frame["round_id"],
        envelope=frame["envelope"],
        content_digest=digest,
    )
    if result == "unavailable":
        raise _EnrollmentHTTPError(404, "unavailable")
    if result == "not_ready":
        raise _EnrollmentHTTPError(409, "not_ready")
    if result == "conflict":
        raise _EnrollmentHTTPError(409, "conflict")
    status = 200 if result == "duplicate" else 202
    return web.json_response(
        {"status": "stored", "receipt": frame["round_id"]}, status=status
    )


@_enrollment_endpoint
async def enrollment_proof_handler(request: web.Request) -> web.Response:
    state: RelayState = request.app["relay_state"]
    frame = await _read_enrollment_frame(request, "submit_proof")
    await _verify_enrollment_request(state, request, frame, "destination_key")
    await _consume_enrollment_nonce(state, frame, "destination_key")
    digest = _content_digest(
        _phase_fields(
            frame["offer_id"],
            "proof",
            frame["round_id"],
            frame["destination_key"],
            frame["envelope"],
        )
    )
    result = await state.backend.submit_enrollment_proof(
        frame["offer_id"],
        round_id=frame["round_id"],
        destination_key=frame["destination_key"],
        envelope=frame["envelope"],
        content_digest=digest,
    )
    if result == "unavailable":
        raise _EnrollmentHTTPError(404, "unavailable")
    if result == "not_ready":
        raise _EnrollmentHTTPError(409, "not_ready")
    if result == "conflict":
        raise _EnrollmentHTTPError(409, "conflict")
    status = 200 if result == "duplicate" else 202
    return web.json_response(
        {"status": "stored", "receipt": frame["round_id"]}, status=status
    )


@_enrollment_endpoint
async def enrollment_decision_handler(request: web.Request) -> web.Response:
    state: RelayState = request.app["relay_state"]
    frame = await _read_enrollment_frame(request, "publish_decision")
    await _verify_enrollment_issuer(state, request, frame)
    digest = _content_digest(
        _phase_fields(
            frame["offer_id"],
            "decision",
            frame["round_id"],
            frame["destination_key"],
            frame["envelope"],
        )
    )
    result = await state.backend.publish_enrollment_decision(
        frame["offer_id"],
        issuer_key=frame["issuer_key"],
        destination_key=frame["destination_key"],
        round_id=frame["round_id"],
        envelope=frame["envelope"],
        content_digest=digest,
    )
    if result == "unavailable":
        raise _EnrollmentHTTPError(404, "unavailable")
    if result == "not_ready":
        raise _EnrollmentHTTPError(409, "not_ready")
    if result == "conflict":
        raise _EnrollmentHTTPError(409, "conflict")
    status = 200 if result == "duplicate" else 202
    return web.json_response(
        {"status": "stored", "receipt": frame["round_id"]}, status=status
    )


@_enrollment_endpoint
async def enrollment_reply_poll_handler(request: web.Request) -> web.Response:
    state: RelayState = request.app["relay_state"]
    frame = await _read_enrollment_frame(request, "reply_poll")
    await _verify_enrollment_request(state, request, frame, "destination_key")
    await _consume_enrollment_nonce(state, frame, "destination_key")
    result = await state.backend.poll_enrollment_reply(
        frame["offer_id"], destination_key=frame["destination_key"]
    )
    if result["status"] == "unavailable":
        raise _EnrollmentHTTPError(404, "unavailable")
    return web.json_response(result)


@_enrollment_endpoint
async def enrollment_install_ack_handler(request: web.Request) -> web.Response:
    state: RelayState = request.app["relay_state"]
    frame = await _read_enrollment_frame(request, "submit_install_ack")
    await _verify_enrollment_request(state, request, frame, "destination_key")
    await _consume_enrollment_nonce(state, frame, "destination_key")
    digest = _content_digest(
        {
            "round_id": frame["round_id"],
            "destination_key": frame["destination_key"],
            "envelope": frame["envelope"],
        }
    )
    result = await state.backend.submit_enrollment_install_ack(
        frame["offer_id"],
        round_id=frame["round_id"],
        destination_key=frame["destination_key"],
        frame=frame,
        content_digest=digest,
    )
    if result == "unavailable":
        raise _EnrollmentHTTPError(404, "unavailable")
    if result == "conflict":
        raise _EnrollmentHTTPError(409, "conflict")
    status = 200 if result == "duplicate" else 202
    return web.json_response(
        {"status": "stored", "receipt": frame["round_id"]}, status=status
    )


@_enrollment_endpoint
async def enrollment_install_ack_poll_handler(
    request: web.Request,
) -> web.Response:
    state: RelayState = request.app["relay_state"]
    frame = await _read_enrollment_frame(request, "poll_install_ack")
    await _verify_enrollment_issuer(state, request, frame)
    result = await state.backend.poll_enrollment_install_ack(
        frame["offer_id"], issuer_key=frame["issuer_key"]
    )
    if result["status"] == "unavailable":
        raise _EnrollmentHTTPError(404, "unavailable")
    if result["status"] == "ready":
        ack = result.get("frame")
        try:
            _validate_enrollment_schema("submit_install_ack", ack)
        except (ValueError, TypeError, KeyError) as exc:
            raise RelayBackendError("enrollment install receipt is malformed") from exc
        if ack.get("offer_id") != frame["offer_id"]:
            raise RelayBackendError("enrollment install receipt belongs to another offer")
        return web.json_response({"status": "ready", "frame": ack})
    if result["status"] != "pending":
        raise RelayBackendError("enrollment install receipt state is invalid")
    return web.json_response({"status": "pending"})


def _parse_trusted_proxy(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    try:
        return ipaddress.ip_address(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "trusted proxy must be a literal IP address"
        ) from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Kollab's account-free, shared-backend ciphertext rendezvous worker."
    )
    parser.add_argument(
        "--bind", default="127.0.0.1", help="literal listener IP (default: loopback)"
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--origin",
        required=True,
        help="canonical external HTTPS origin, without a path",
    )
    parser.add_argument(
        "--node-id",
        help="unique 32-hex worker identity; supervisors should keep it stable across restarts",
    )
    parser.add_argument(
        "--backend-url-env",
        default="KOLLAB_RELAY_BACKEND_URL",
        metavar="ENV_NAME",
        help="environment variable containing the Redis/Valkey URL (never pass secrets in argv)",
    )
    parser.add_argument(
        "--backend-cluster",
        action="store_true",
        help="use Redis/Valkey Cluster with sharded Pub/Sub (requires server support for SSUBSCRIBE)",
    )
    parser.add_argument(
        "--dev-in-memory",
        action="store_true",
        help="explicit single-process development backend; no cross-worker routing",
    )
    parser.add_argument(
        "--max-connections-per-node",
        type=int,
        default=MAX_CONNECTIONS_PER_NODE,
    )
    parser.add_argument(
        "--max-connections-per-room",
        type=int,
        default=MAX_CONNECTIONS_PER_ROOM,
        help="maximum 256 so a complete roster fits in the wire-frame limit",
    )
    parser.add_argument(
        "--max-connections-per-source",
        type=int,
        default=MAX_CONNECTIONS_PER_SOURCE,
    )
    parser.add_argument(
        "--trusted-proxy",
        action="append",
        type=_parse_trusted_proxy,
        default=[],
        metavar="IP",
        help="exact reverse-proxy source IP allowed to supply X-Real-IP (repeatable)",
    )
    parser.add_argument(
        "--unix-socket",
        metavar="PATH",
        help="listen on this unix socket instead of --bind/--port, for a proxy on the same host; "
        "X-Real-IP is trusted on it, and only this user (and --unix-socket-group) can connect",
    )
    parser.add_argument(
        "--unix-socket-group",
        metavar="GROUP",
        help="the proxy's group, allowed to connect to --unix-socket (this user must belong to it)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    unix_socket = None
    try:
        if args.unix_socket_group and not args.unix_socket:
            raise RelayConfigError("--unix-socket-group needs --unix-socket")
        if args.unix_socket and (args.bind != "127.0.0.1" or args.port != 8765 or args.trusted_proxy):
            raise RelayConfigError("--unix-socket replaces --bind, --port and --trusted-proxy")
        limits = RelayLimits(
            max_connections_per_node=args.max_connections_per_node,
            max_connections_per_room=args.max_connections_per_room,
            max_connections_per_source=args.max_connections_per_source,
        )
        usable = raise_fd_limit(limits.max_connections_per_node)
        if usable != limits.max_connections_per_node:
            print(
                f"relay: the file-descriptor hard limit allows {usable} connections, not "
                f"{limits.max_connections_per_node}; raise LimitNOFILE (ulimit -n) for the rest",
                file=sys.stderr,
            )
            limits = replace(limits, max_connections_per_node=usable)
        backend_url = None
        if not args.dev_in_memory:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.backend_url_env):
                raise RelayConfigError(
                    "backend-url-env must name a valid environment variable"
                )
            backend_url = os.environ.get(args.backend_url_env)
            if not backend_url:
                raise RelayConfigError(
                    f"set {args.backend_url_env} or explicitly select --dev-in-memory"
                )
        config = RelayConfig(
            origin=args.origin,
            node_id=args.node_id or secrets.token_hex(16),
            backend_url=backend_url,
            backend_cluster=args.backend_cluster,
            dev_in_memory=args.dev_in_memory,
            bind=args.bind,
            port=args.port,
            trusted_proxies=frozenset(args.trusted_proxy),
            limits=limits,
            push=load_config(os.environ),
        )
        if args.unix_socket:
            unix_socket = bind_unix_socket(args.unix_socket, args.unix_socket_group)
    except (RelayConfigError, ValueError) as exc:
        raise SystemExit(f"relay configuration error: {exc}") from exc
    app = create_app(config)
    # Access logs are disabled so a rejected URL cannot accidentally log a
    # caller-supplied query string. Frames and registration material are never
    # emitted to logs.
    try:
        if unix_socket is not None:
            web.run_app(app, sock=unix_socket, access_log=None, print=None)
        else:
            web.run_app(
                app,
                host=config.bind,
                port=config.port,
                access_log=None,
                print=None,
            )
    finally:
        if unix_socket is not None:
            unix_socket.close()
            with contextlib.suppress(OSError):
                os.unlink(args.unix_socket)
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised by CLI smoke check
    raise SystemExit(main())
