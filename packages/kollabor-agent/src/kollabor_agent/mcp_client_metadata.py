"""Validate client metadata before using its URL as an OAuth client ID."""

import json
from urllib.parse import SplitResult, urlsplit


def _redirect(uri: str) -> SplitResult:
    if not isinstance(uri, str) or not uri or len(uri) > 2048:
        raise ValueError
    parsed = urlsplit(uri)
    port = parsed.port
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or "@" in parsed.netloc
        or port == 0
        or "#" in uri
        or "\\" in uri
        or any(ord(char) <= 32 or ord(char) == 127 for char in uri)
    ):
        raise ValueError
    if parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "::1", "localhost"):
        raise ValueError
    return parsed


def _covers_callback(registered: str, callback: str) -> bool:
    candidate, requested = _redirect(registered), _redirect(callback)
    if registered == callback:
        return True
    # RFC 8252 requires arbitrary ports for native loopback IP redirects.
    # Do not equate hostnames, IP versions, paths, or query strings.
    return (
        candidate.scheme == requested.scheme == "http"
        and registered.split(":", 1)[0] == callback.split(":", 1)[0]
        and candidate.hostname == requested.hostname
        and candidate.hostname in ("127.0.0.1", "::1")
        and candidate.path == requested.path
        and candidate.query == requested.query
    )


def validate_client_metadata_document(client_id: str, raw: bytes, callback: str) -> None:
    """Validate a bounded JSON document without exposing it in errors."""

    def unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    def invalid_constant(_value: str) -> None:
        raise ValueError

    try:
        if not isinstance(raw, bytes) or not raw or len(raw) > 65536:
            raise ValueError
        data = json.loads(raw, object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
        if not isinstance(data, dict) or data.get("client_id") != client_id:
            raise ValueError
        name, uris = data.get("client_name"), data.get("redirect_uris")
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 512
            or any(ord(char) < 32 or ord(char) == 127 for char in name)
            or not isinstance(uris, list)
            or not uris
            or len(uris) > 128
        ):
            raise ValueError
        if (
            "client_secret" in data
            or "client_secret_expires_at" in data
            or data.get("token_endpoint_auth_method", "none") != "none"
        ):
            raise ValueError
        grants, responses = data.get("grant_types"), data.get("response_types")
        if (
            grants is not None
            and (not isinstance(grants, list) or "authorization_code" not in grants)
            or responses is not None
            and (not isinstance(responses, list) or "code" not in responses)
        ):
            raise ValueError
        matches = [_covers_callback(uri, callback) for uri in uris]
        if not any(matches):
            raise ValueError
    except ValueError, TypeError, UnicodeError, RecursionError:
        raise ValueError("MCP client metadata is invalid or does not cover the callback") from None
