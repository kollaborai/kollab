"""Pure rules for the shared ChatGPT login."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass


@dataclass(frozen=True)
class LoginVersion:
    identity: str
    iat: int
    exp: int
    digest: str

    @property
    def version(self) -> tuple[int, str]:
        return self.iat, self.digest

    @property
    def window(self) -> float:
        return (self.exp - self.iat) / 10

    def time_left(self, now: float) -> float:
        return self.exp - now


def inspect_token(token: str, *, now: float) -> LoginVersion | None:
    try:
        if not isinstance(token, str):
            return None
        parts = token.split(".")
        if len(parts) != 3 or not all(parts):
            return None

        def decode(part):
            return json.loads(base64.b64decode(part + "=" * (-len(part) % 4), altchars=b"-_", validate=True))

        if not isinstance(decode(parts[0]), dict):
            return None
        claims = decode(parts[1])
        identity = claims["https://api.openai.com/auth"]["chatgpt_account_user_id"]
        iat, exp = claims["iat"], claims["exp"]
        if (
            not isinstance(identity, str)
            or not identity
            or type(iat) is not int
            or type(exp) is not int
            or iat > now + 600
            or exp <= iat
            or exp - iat > 30 * 86400
        ):
            return None
        return LoginVersion(identity, iat, exp, hashlib.sha256(token.encode()).hexdigest())
    except ValueError, TypeError, KeyError, UnicodeError, AttributeError:
        return None


def accepts(current, incoming, *, sender: str, primary: str, from_network: bool) -> bool:
    if current is None:
        return True
    if current.identity == incoming.identity:
        return incoming.version > current.version
    return bool(primary and sender == primary and from_network)
