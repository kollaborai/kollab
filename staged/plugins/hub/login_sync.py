"""Pure rules for the shared ChatGPT login (spec section 9, "The shared login").

No I/O and no clock of its own: what a token says about itself, which of two
logins wins, and the shape of the messages. ``login_sync_service`` acts on them.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from kollabor_ai.oauth.openai_oauth import token_identity, token_times

MAX_CLOCK_SKEW = 600  # device clocks agree within 10 minutes
MAX_LIFETIME = 30 * 86400
MAX_DEVICES = 32  # devices one login is shared with; keeps a record under 8 KiB
MAX_IDENTITY = 512

# What this device knows about another one the login was shared with.
# SENT: a record went out and no answer came back, so it may hold the login.
NEW, SENT, HOLDS, GONE = "new", "sent", "holds", "gone"
STATES = frozenset({NEW, SENT, HOLDS, GONE})

_KEY = re.compile(r"[0-9a-f]{64}\Z")


@dataclass(frozen=True)
class LoginVersion:
    """Who a login is and how new it is, read from its access token."""

    identity: str
    iat: int
    exp: int
    digest: str

    @property
    def version(self) -> tuple[int, str]:
        return self.iat, self.digest

    @property
    def window(self) -> float:
        """W: the last tenth of the token's life, the only time it is refreshed."""
        return (self.exp - self.iat) / 10

    def time_left(self, now: float) -> float:
        return self.exp - now


def _part(text: str) -> Any:
    return json.loads(base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True))


def inspect_token(token: Any, *, now: float) -> LoginVersion | None:
    """The login an access token names, or None for a token no device may take."""
    if not isinstance(token, str):
        return None
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        return None
    try:
        header, claims = _part(parts[0]), _part(parts[1])
    except ValueError:
        return None
    if not isinstance(header, dict) or not isinstance(claims, dict):
        return None
    identity, times = token_identity(token), token_times(token)
    if not identity or len(identity) > MAX_IDENTITY or times is None:
        return None
    iat, exp = times
    if iat > now + MAX_CLOCK_SKEW or exp <= iat or exp - iat > MAX_LIFETIME:
        return None
    return LoginVersion(identity, iat, exp, hashlib.sha256(token.encode()).hexdigest())


def is_key(value: Any) -> bool:
    return isinstance(value, str) and _KEY.match(value) is not None


def parse_version(value: Any) -> tuple[int, str] | None:
    """A version off the wire: ``[iat, sha256 of the access token]``."""
    if not isinstance(value, list) or len(value) != 2 or type(value[0]) is not int or not is_key(value[1]):
        return None
    return value[0], value[1]


def list_digest(devices: Iterable[str]) -> str:
    """One word for "we list the same devices", so equal lists are not resent."""
    return hashlib.sha256("\n".join(sorted(devices)).encode()).hexdigest()


def judge(
    current: LoginVersion | None,
    incoming: LoginVersion,
    *,
    from_primary: bool,
    from_network: bool,
    shares_with_sender: bool,
    shares_with_anyone: bool,
) -> str:
    """What a device that holds ``current`` does with ``incoming``: "ok" takes it.

    ``from_network``: the current login itself arrived from the network, so the
    primary may move this device to another account. ``shares_with_*``: this
    device already shares the current login; then only a device on that list may
    replace it, or anyone on the network could slip onto the list.
    """
    if current is None:
        return "ok"
    if current.identity != incoming.identity:
        return "ok" if from_primary and from_network else "own_account"
    if incoming.version == current.version:
        return "same"
    if shares_with_anyone and not shares_with_sender:
        return "not_shared"
    if incoming.version > current.version:
        return "ok"
    return "older" if shares_with_sender or from_network else "own_login"
