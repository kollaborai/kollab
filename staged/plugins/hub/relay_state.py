"""Private, workspace-scoped state for the outbound relay client."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import secrets
import stat
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from kollabor_paths import get_config_directory
from nacl.exceptions import CryptoError
from nacl.signing import SigningKey, VerifyKey

from .device_names import (
    default_device_name,
    validate_device_name,
    validate_network_name,
    validate_peer_trust,
    validate_trust,
)
from .dns.discovery import normalize_target

KEY = re.compile(r"[0-9a-f]{64}\Z")
ID = re.compile(r"[0-9a-f]{32}\Z")
MAX_APPROVALS = 256
MAX_VOUCHERS = 8  # members remembered per vouched device
MAX_REVOKED = 64  # revocations remembered
MAX_ANNOUNCED = 128  # pending join requests and knocks the human was told about
MAX_STAMP = 2**53 - 1  # the largest integer strict_json carries
MAX_GUESTS = 20  # Let In Once guests at once (#3073)
GUEST_SECONDS = 60 * 60  # Let In Once: one hour, fixed in code (#3073)
# The shape relay_conversations.AGENT_NAME checks; that module imports this one.
_GUEST_AGENT = re.compile(r"[a-z][a-z0-9-]{0,63}\Z")
INVITE_PREFIX = "kollab-invite-v1:"


class RelayError(ValueError):
    """A safe, operator-visible relay failure.

    `code` is set when a caller reports the failure to a screen by code
    (`capacity`, `name_taken`, ...) instead of by text.
    """

    def __init__(self, message: str = "", code: str | None = None):
        super().__init__(message)
        if code is not None:
            self.code = code


class RelayFrameShapeError(RelayError):
    """Decoded wire text that is valid JSON but not an object.

    The receive loop counts and drops these without reconnecting: the
    socket delivered a healthy text frame, so the transport is fine.
    """


class SendGuardRevoked(Exception):
    """A guarded send lost its authorization or peer binding; do not retry it."""


# Errors whose message is a fixed string this transport wrote; any other type logs its name only.
_FIXED_MESSAGE_ERRORS = frozenset({"RelayError", "PeerRouteError", "SecureSessionError"})


def failure_text(exc: BaseException) -> str:
    """What a log line may say about a failure: the class, plus the message only when fixed."""
    name = type(exc).__name__
    return f"{name}: {exc}" if name in _FIXED_MESSAGE_ERRORS else name


def strict_json(
    raw: str | bytes, *, limit: int = 65536, allow_floats: bool = False
) -> dict:
    if len(raw) > limit:
        raise RelayError("JSON size limit exceeded")

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise RelayError("duplicate JSON key")
            result[key] = value
        return result

    def constant(_):
        raise RelayError("non-finite JSON number")

    def validate(value, depth=0):
        if depth > 12:
            raise RelayError("JSON nesting limit exceeded")
        if isinstance(value, float) and (
            not allow_floats or not math.isfinite(value)
        ):
            raise RelayError("floating-point JSON values are unsupported")
        if type(value) is int and not 0 <= value <= 2**53 - 1:
            raise RelayError("JSON integer outside supported range")
        if isinstance(value, (dict, list)):
            for item in value.values() if isinstance(value, dict) else value:
                validate(item, depth + 1)

    try:
        result = json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)
        if not isinstance(result, dict):
            raise RelayFrameShapeError("JSON object required")
        validate(result)
        json.dumps(result, ensure_ascii=False).encode("utf-8")
        return result
    except (UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, RelayError):
            raise
        raise RelayError("invalid JSON") from exc


def canonical_origin(value: str) -> str:
    try:
        normalized = normalize_target(value, document=False)
        if normalized.origin != value or normalized.url != value:
            raise ValueError("origin is not canonical")
        return normalized.origin
    except (ValueError, TypeError) as exc:
        raise RelayError("canonical HTTPS relay origin required") from exc


def validate_key(value: str) -> str:
    if not isinstance(value, str) or not KEY.fullmatch(value):
        raise RelayError("expected a 64-character lowercase Ed25519 public key")
    return value


def validate_public_key(value: str) -> str:
    validate_key(value)
    try:
        VerifyKey(bytes.fromhex(value)).to_curve25519_public_key()
    except CryptoError as exc:
        raise RelayError("peer key cannot be used for authenticated encryption") from exc
    return value


def valid_login_group(group: Any) -> bool:
    """The shape of ``RelayState.login_group``: empty, or who shares the login."""
    if group == {}:
        return True
    if not isinstance(group, dict) or set(group) != {"identity", "devices", "mine", "proven", "version"}:
        return False
    devices, mine = group["devices"], group["mine"]
    return (
        isinstance(group["identity"], str)
        and 0 < len(group["identity"]) <= 512
        and isinstance(devices, dict)
        and len(devices) <= MAX_APPROVALS
        and all(KEY.fullmatch(key) and state in ("new", "sent", "holds", "gone") for key, state in devices.items())
        and isinstance(mine, list)
        and all(isinstance(key, str) and KEY.fullmatch(key) for key in mine)
        and type(group["proven"]) is bool
        and isinstance(group["version"], str)
    )


def parse_invite(token: str) -> dict:
    """Inspect an invitation without writing state or connecting anywhere."""
    if not isinstance(token, str) or len(token) > 4096 or not token.startswith(INVITE_PREFIX):
        raise RelayError("invalid relay invitation")
    encoded = token[len(INVITE_PREFIX) :]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", encoded):
        raise RelayError("invalid invitation encoding")
    try:
        raw = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
        if base64.urlsafe_b64encode(raw).decode().rstrip("=") != encoded:
            raise RelayError("noncanonical invitation encoding")
        payload = strict_json(raw, limit=2048)
    except (ValueError, UnicodeError) as exc:
        raise RelayError("invalid relay invitation") from exc
    if not payload.keys() >= {"v", "origin", "room", "inviter"} or type(payload["v"]) is not int or payload["v"] != 1:
        raise RelayError("unsupported invitation")
    return {
        "origin": canonical_origin(payload["origin"]),
        "room": validate_key(payload["room"]),
        "key": validate_public_key(payload["inviter"]),
    }


@dataclass
class RelayState:
    origin: str = ""
    enabled: bool = False
    room: str = field(default_factory=lambda: secrets.token_hex(32), repr=False)
    workspace_id: str = field(default_factory=lambda: secrets.token_hex(16))
    approvals: list[str] = field(default_factory=list)
    inviter: str = ""
    device_name: str = ""
    network_name: str = ""  # `<first device>-net`, set by the first device or taken at join
    trust: str = "open"
    peer_devices: dict[str, str] = field(default_factory=dict)
    peer_trust: dict[str, str] = field(default_factory=dict)
    # Devices this one accepted with a join code: the only peers that receive
    # the sealed config (a knock-accepted stranger never does).
    config_recipients: list[str] = field(default_factory=list)
    # Accepted strangers: devices in their own room, reached through the
    # directory only while both sides consent to the link.
    links: list[str] = field(default_factory=list)
    # Members approved because a member this device already approved vouched
    # for them (key -> the members that did). A device accepted first-hand, by
    # join code or as the inviter, has no entry. plugins/hub/network_members.py.
    vouched_by: dict[str, list[str]] = field(default_factory=dict)
    # Devices revoked on this network, by this device or announced by a member:
    # a vouch for one of them counts for nothing until a member accepts it anew.
    revoked: list[str] = field(default_factory=list)
    # Per member that has sent a dated list (`"v": 2`): the highest `issued_at`
    # taken from it. A list not above it is a replay; an entry at all means that
    # member's undated v1 lists are refused. plugins/hub/network_members.py.
    members_seen: dict[str, int] = field(default_factory=dict)
    # The last `issued_at` this device stamped on a list: the next is above it
    # even if the clock stepped back.
    members_issued_at: int = 0
    # Ids (`join:<id>`) of the join requests the human was already told about
    # in the main pane, pruned to what is still pending, so a restart announces
    # only what is new. Knocks live in plugins/hub/knocks.py.
    announced: list[str] = field(default_factory=list)
    # What the sealed-config sync last told the human in the main pane, so a
    # restart repeats nothing: a digest of the skipped MCP server names ("" for
    # none) and whether the "settings sync is off here" refusal was said.
    config_told_skipped: str = ""
    config_told_refused: bool = False
    # Who shares this device's ChatGPT login (plugins/hub/login_sync_service.py):
    # `identity`, `devices` (key -> new|holds|gone), `mine` (picked by a person
    # here), `proven`, `version`. Empty when nothing is shared. No token.
    login_group: dict[str, Any] = field(default_factory=dict, repr=False)
    # Marks of the login lines the human was already told, so a restart repeats none.
    login_told: list[str] = field(default_factory=list)
    # Let In Once guests (#3073): device key -> {"agent", "expires"}, epoch seconds.
    guests: dict[str, dict] = field(default_factory=dict)

    def is_alone(self) -> bool:
        """True when no other device is on this network: none approved, no inviter, no
        peer binding, nobody accepted by a code or linked. Every kollab 0.10.7 launch
        left a network of one; a join may replace that, never a bigger network."""
        return not (
            self.approvals
            or self.inviter
            or self.peer_devices
            or self.config_recipients
            or self.links
        )


def _resolved_state_path(path: Path) -> Path:
    """Resolve aliases, allowing new tails but never ignoring access/loop errors."""
    resolved = path.resolve()
    ancestor = resolved
    missing = []
    while True:
        try:
            physical = ancestor.resolve(strict=True)
        except FileNotFoundError:
            if ancestor.parent == ancestor:
                raise
            missing.append(ancestor.name)
            ancestor = ancestor.parent
        else:
            return physical.joinpath(*reversed(missing))


def is_machine_network_state_dir(state_dir: Path, root: Path | None = None) -> bool:
    """Whether state belongs to this machine's v1 or v2 network layout.

    Resolve every managed layout location, including workspace/network links,
    so both aliases and physical targets retain their owner. Failure to inspect
    a layout is an error, never permission to treat its state as isolated.
    """
    try:
        base = _resolved_state_path(root if root is not None else get_config_directory())
        state_dir = _resolved_state_path(Path(state_dir))
        if state_dir.parent == _resolved_state_path(base / "network"):
            return True
        workspaces = _resolved_state_path(base / "workspaces")
        if state_dir.parent.name == "networks" and state_dir.parent.parent.parent == workspaces:
            return True
        try:
            entries = list(workspaces.iterdir())
        except FileNotFoundError:
            return False
        for workspace in entries:
            try:
                if not stat.S_ISDIR(workspace.stat().st_mode):
                    continue
            except FileNotFoundError:
                pass  # A dangling workspace alias still owns its future target.
            if state_dir.parent == _resolved_state_path(workspace / "networks"):
                return True
    except (OSError, RuntimeError) as exc:
        raise RelayError("cannot establish relay state ownership", "state_ownership") from exc
    return False


def default_workspace_state_dir(workspace: Path) -> Path:
    """Where a workspace's primary network state lives when a caller does not
    pin one: the v2 device/workspace layout once it exists, else the v1
    ``~/.kollab/network/<digest>`` (created on first use as before)."""
    from .device_record import migrate_legacy_network_state, workspace_dir

    try:
        migrate_legacy_network_state(workspace)
    except RelayError:
        pass  # unreadable legacy state: leave v1 alone, surface later
    base = workspace_dir(workspace)
    networks = base / "networks"
    if networks.is_dir():
        slugs = sorted(
            entry.name
            for entry in networks.iterdir()
            if entry.is_dir() and entry.name != "unjoined"
        )
        if slugs:
            record = _load_device_primary(networks)
            target = record if record in slugs else slugs[0]
            return networks / target
        if (base / "networks" / "unjoined").is_dir():
            return base / "networks" / "unjoined"
    digest = hashlib.sha256(str(workspace.resolve()).encode()).hexdigest()
    return get_config_directory() / "network" / digest


def _load_device_primary(networks: Path) -> str:
    """The slug this machine's device record names primary, if any."""
    try:
        from .device_record import DeviceRecord

        record = DeviceRecord()
        primary = record.primary
        return primary if primary else ""
    except Exception:
        return ""


class RelayStateStore:
    """No state, seed or invitation is written inside the workspace."""

    def __init__(self, workspace: Path, state_dir: Path | None):
        self.path = state_dir or default_workspace_state_dir(workspace)
        if self.path.is_symlink():
            raise RelayError("relay state directory must not be a symbolic link")
        if os.name == "nt":  # no mode bits there: private_fs makes the folder private (#268)
            from kollabor_config import private_fs

            private_fs.ensure_private_dir(self.path)
        else:
            self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(self.path, 0o700)
        key_path = self.path / "device.key"
        try:
            descriptor = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            seed = self._read_private(key_path, 128).strip()
        else:
            seed = secrets.token_hex(32)
            with os.fdopen(descriptor, "w") as stream:
                stream.write(seed + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        if not KEY.fullmatch(seed):
            raise RelayError("invalid relay device key file")
        self.key = SigningKey(bytes.fromhex(seed))
        self.state_path = self.path / "state.json"
        if self.state_path.exists() or self.state_path.is_symlink():
            payload = strict_json(self._read_private(self.state_path, 65536))
            # A subset check, not equality: an older state file predating
            # device_name/trust/peer_devices/peer_trust is missing those
            # keys, and the dataclass defaults fill them in. Any key outside
            # the dataclass is still rejected.
            # Knocks became calls: a knock no longer leaves state behind. Who may
            # open agents follows trust now, not a list (attach_allowed).
            for gone in ("knocks", "knock_requests", "attach_allowed"):
                payload.pop(gone, None)
            if set(payload) - set(RelayState.__dataclass_fields__):
                raise RelayError("unsupported relay state fields")
            self.state = RelayState(**payload)
            self._validate()
        else:
            self.state = RelayState()
        if not self.state.device_name:
            # Pin the name once, so two checkouts of one repo are not both
            # <host>-<folder>. A joined device keeps the name its network knows.
            # ponytail: no lock across workspaces; two created in the same
            # instant can still match, and one network still refuses the second.
            taken = () if self.state.origin else self._names_in_use()
            self.state.device_name = default_device_name(workspace, taken)
            self.save()

    def _names_in_use(self) -> set[str]:
        """Device names the other workspaces on this computer have pinned."""
        names = set()
        for other in self.path.parent.glob("*/state.json"):
            if other.parent == self.path:
                continue
            try:
                names.add(json.loads(self._read_private(other, 65536)).get("device_name") or "")
            except (OSError, ValueError, AttributeError, RelayError):
                continue  # unreadable or not ours: it pins no name
        return names - {""}

    @staticmethod
    def _read_private(path: Path, limit: int) -> str:
        if os.name == "nt":  # no O_NOFOLLOW, O_NONBLOCK or uid there: private_fs refuses a link or junction (#268)
            from kollabor_config import private_fs

            descriptor = private_fs.open_nofollow(path, os.O_RDONLY)
        else:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor) as stream:
            info = os.fstat(stream.fileno())
            if os.name == "nt":  # owner and access list, where POSIX checks the uid and mode below
                if not stat.S_ISREG(info.st_mode) or not private_fs.owned_private(path, info):
                    raise RelayError("relay state files must be private to this user")
            elif not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise RelayError("relay state files must be owned by this user with mode 0600")
            raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise RelayError("relay state file too large")
            return raw

    def _validate(self):
        value = self.state
        if type(value.enabled) is not bool:
            raise RelayError("invalid relay enabled state")
        if not isinstance(value.origin, str) or not isinstance(value.inviter, str):
            raise RelayError("invalid relay origin or inviter")
        validate_key(value.room)
        if not isinstance(value.workspace_id, str) or not ID.fullmatch(value.workspace_id):
            raise RelayError("invalid workspace identity")
        if value.origin:
            canonical_origin(value.origin)
        elif value.enabled:
            raise RelayError("enabled relay requires an origin")
        if (
            not isinstance(value.approvals, list)
            or len(value.approvals) > MAX_APPROVALS
            or any(not isinstance(key, str) for key in value.approvals)
            or len(set(value.approvals)) != len(value.approvals)
        ):
            raise RelayError("invalid relay approvals")
        for key in value.approvals:
            validate_public_key(key)
        if value.inviter:
            validate_public_key(value.inviter)
        if not isinstance(value.peer_devices, dict) or len(value.peer_devices) > MAX_APPROVALS:
            raise RelayError("invalid peer device names")
        for key in value.peer_devices:
            validate_public_key(key)
        if (
            not isinstance(value.config_recipients, list)
            or len(value.config_recipients) > MAX_APPROVALS
            or len(set(value.config_recipients)) != len(value.config_recipients)
        ):
            raise RelayError("invalid config recipients")
        for key in value.config_recipients:
            validate_public_key(key)
        if not isinstance(value.peer_trust, dict) or len(value.peer_trust) > MAX_APPROVALS:
            raise RelayError("invalid peer trust levels")
        for key in value.peer_trust:
            validate_public_key(key)
        if (
            not isinstance(value.links, list)
            or len(value.links) > MAX_APPROVALS
            or len(set(value.links)) != len(value.links)
        ):
            raise RelayError("invalid stranger links")
        for key in value.links:
            validate_public_key(key)
        if (
            not isinstance(value.vouched_by, dict)
            or len(value.vouched_by) > MAX_APPROVALS
            or not isinstance(value.revoked, list)
            or len(value.revoked) > MAX_REVOKED
            or len(set(value.revoked)) != len(value.revoked)
        ):
            raise RelayError("invalid network membership")
        for key, vouchers in value.vouched_by.items():
            validate_public_key(key)
            if (
                not isinstance(vouchers, list)
                or not vouchers
                or len(vouchers) > MAX_VOUCHERS
                or len(set(vouchers)) != len(vouchers)
            ):
                raise RelayError("invalid network membership")
            for voucher in vouchers:
                validate_public_key(voucher)
        for key in value.revoked:
            validate_public_key(key)
        if (
            not isinstance(value.members_seen, dict)
            or len(value.members_seen) > MAX_APPROVALS
            or any(type(mark) is not int or not 0 < mark <= MAX_STAMP for mark in value.members_seen.values())
            or type(value.members_issued_at) is not int
            or not 0 <= value.members_issued_at <= MAX_STAMP
        ):
            raise RelayError("invalid member list stamps")
        for key in value.members_seen:
            validate_public_key(key)
        if (
            not isinstance(value.announced, list)
            or len(value.announced) > MAX_ANNOUNCED
            or any(not isinstance(item, str) or not 0 < len(item) <= 96 for item in value.announced)
        ):
            raise RelayError("invalid announced requests")
        if (
            not isinstance(value.config_told_skipped, str)
            or len(value.config_told_skipped) > 64
            or type(value.config_told_refused) is not bool
        ):
            raise RelayError("invalid config sync notices")
        if not valid_login_group(value.login_group):
            raise RelayError("invalid login sharing list")
        if not isinstance(value.login_told, list) or not all(isinstance(mark, str) for mark in value.login_told):
            raise RelayError("invalid login notices")
        if (
            not isinstance(value.guests, dict)
            or len(value.guests) > MAX_GUESTS
        ):
            raise RelayError("invalid guests")
        for key, row in value.guests.items():
            validate_public_key(key)
            if (
                not isinstance(row, dict)
                or set(row) != {"agent", "expires"}
                or not isinstance(row["agent"], str)
                or not _GUEST_AGENT.fullmatch(row["agent"])
                or type(row["expires"]) is not int
                or not 0 <= row["expires"] <= MAX_STAMP
            ):
                raise RelayError("invalid guests")
        try:
            if value.device_name:
                validate_device_name(value.device_name)
            if value.network_name:
                validate_network_name(value.network_name)
            validate_trust(value.trust)
            for name in value.peer_devices.values():
                validate_device_name(name)
            for level in value.peer_trust.values():
                validate_peer_trust(level)
        except ValueError as exc:
            # device_names raises plain ValueError; every failure out of this
            # store must be the operator-visible RelayError, like every other
            # field checked above.
            raise RelayError(str(exc)) from exc

    def save(self):
        self._validate()
        descriptor, temporary = tempfile.mkstemp(prefix=".state-", dir=self.path)
        try:
            with os.fdopen(descriptor, "w") as stream:
                json.dump(asdict(self.state), stream, sort_keys=True, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.state_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def invite(self) -> str:
        if not self.state.origin:
            raise RelayError("connect to a verified relay before creating an invitation")
        payload = {
            "v": 1,
            "origin": self.state.origin,
            "room": self.state.room,
            "inviter": self.key.verify_key.encode().hex(),
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return INVITE_PREFIX + base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def join(self, token: str) -> str:
        payload = parse_invite(token)
        origin, room, inviter = payload["origin"], payload["room"], payload["key"]
        if inviter == self.key.verify_key.encode().hex():
            raise RelayError("cannot join your own invitation")
        # Joining authorizes only this inviter's network ping/presence. The
        # origin is merely staged here; the caller must verify discovery.
        self.state.origin = origin
        self.state.enabled = False
        self.state.room = room
        self.state.inviter = inviter
        self.state.approvals = [inviter]
        self.save()
        return origin
