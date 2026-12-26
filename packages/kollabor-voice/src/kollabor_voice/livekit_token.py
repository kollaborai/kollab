"""The signed token that LiveKit takes from whoever has its key and secret."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any


def _part(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _json(value: dict[str, Any]) -> str:
    return _part(json.dumps(value, separators=(",", ":")).encode())


def sign(key: str, secret: str, claims: dict[str, Any]) -> str:
    text = f"{_json({'alg': 'HS256', 'typ': 'JWT'})}.{_json({'iss': key, **claims})}"
    return f"{text}.{_part(hmac.new(secret.encode(), text.encode(), hashlib.sha256).digest())}"
