"""Shared redaction rules for plugin metadata and diagnostics."""

import re
from collections.abc import Iterable

_SECRET_ASSIGNMENT = re.compile(
    r"(?<![A-Za-z0-9])(?P<key>api[_-]?key|(?:private|signing|encryption|ssh|secret|access|master|client)[ _-]?key|"
    r"access[_-]?token|refresh[_-]?token|token|secret|password|credential|authorization|bearer)(?![A-Za-z0-9_])\s*[:=]\s*"
    r"(?P<value>(?!(?:bearer|basic)\s)[^\s,;]+)",
    re.IGNORECASE,
)
_AUTH_SCHEME = re.compile(r"(?i)\b(bearer|basic)\s+([^\s,;]+)")
_AUTH_SCHEME_ASSIGNMENT = re.compile(
    r"(?i)(?P<key>\b(?:proxy-authorization|authorization|token)\b\s*[:=]\s*)"
    r"(?P<scheme>bearer|basic)\s+[^\s,;]+"
)
_COOKIE_HEADER = re.compile(
    r"(?i)(?:^|[^A-Za-z0-9])(?:set-cookie|cookie)(?![A-Za-z0-9_])\s*:\s*[^\r\n]*"
)
_SECRET_VALUES = (
    re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9_-]{16,}\b", re.IGNORECASE),
    re.compile(r"\bsecret[-_]token[-_][A-Za-z0-9_-]{3,}\b", re.IGNORECASE),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b", re.IGNORECASE),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{20,}\b", re.IGNORECASE),
    re.compile(r"\bxapp-[A-Za-z0-9-]{20,}\b", re.IGNORECASE),
    re.compile(
        r"\b[Gg][Hh][PpOoUuSsRr]_(?:[A-Za-z0-9_-]{20,}|"
        r"(?!([A-Za-z0-9_-])\1{18}\b)[A-Za-z0-9_-]{19})\b"
    ),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_-]{20,}\b", re.IGNORECASE),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b", re.IGNORECASE),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_-]{34,35}\b"),
    re.compile(r"\bnpm_[A-Za-z0-9_-]{20,}\b", re.IGNORECASE),
    re.compile(r"\bhf_[A-Za-z0-9_-]{20,}\b", re.IGNORECASE),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{7,}\.[A-Za-z0-9_-]{8,}\b"),
)
_URL = re.compile(r"(?:https?|ssh)://[^\s'\"<>]+", re.IGNORECASE)
_PATH = re.compile(
    r"(?P<quote>['\"])(?:~|/(?!/)|[A-Za-z]:\\)[^'\"]*(?P=quote)"
    r"|(?<![A-Za-z0-9._~:-])(?:~|/(?!/)|[A-Za-z]:\\)[^\s'\"]*"
)
_SAFE_TEXT_VALUES = {"budget", "length", "required", "status"}


def _is_auth_credential(value: str) -> bool:
    return len(value) >= 24 or (len(value) >= 6 and any(char.isdigit() for char in value))


def contains_sensitive_text(text: str, *, allow_safe_values: bool = False) -> bool:
    """Return whether text contains a credential or a credential-shaped value."""
    if (
        any(pattern.search(text) for pattern in _SECRET_VALUES)
        or _AUTH_SCHEME_ASSIGNMENT.search(text)
        or _COOKIE_HEADER.search(text)
    ):
        return True
    for match in _AUTH_SCHEME.finditer(text):
        if _is_auth_credential(match.group(2)):
            return True
    for match in _SECRET_ASSIGNMENT.finditer(text):
        value = match.group("value").rstrip(".!?").lower()
        if allow_safe_values and value in _SAFE_TEXT_VALUES:
            continue
        return True
    return False


def redact_sensitive_text(
    text: str,
    secret_values: Iterable[str] = (),
    *,
    replacement: str = "[redacted]",
    url_replacement: str | None = None,
    redact_paths: bool = True,
) -> str:
    """Remove declared credentials, common token forms, URLs, and absolute paths."""
    for value in sorted((value for value in secret_values if value), key=len, reverse=True):
        text = text.replace(value, replacement)
    text = _URL.sub(url_replacement or replacement, text)
    text = _AUTH_SCHEME_ASSIGNMENT.sub(
        lambda match: f"{match.group('key')}{match.group('scheme')} {replacement}", text
    )
    text = _AUTH_SCHEME.sub(
        lambda match: f"{match.group(1)} {replacement}"
        if _is_auth_credential(match.group(2))
        else match.group(0),
        text,
    )
    text = _SECRET_ASSIGNMENT.sub(
        lambda match: f"{match.group('key')}: {replacement}", text
    )
    for pattern in _SECRET_VALUES:
        text = pattern.sub(replacement, text)
    return _PATH.sub("[path]", text) if redact_paths else text
