"""Keep HTTP MCP URL queries in the existing protected credential store."""

import re
import secrets
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from kollabor_ai import profile_manager

from .mcp_config_redaction import MASKED_QUERY, restore_masked_query

_QUERY_REF = "url_query_secret"
_REF_PATTERN = re.compile(r"mcp-url-query-[0-9a-f]{32}\Z")


class MCPQueryStorageUnavailable(ValueError):
    """The query cannot be stored or retrieved without exposing it."""


def protect_url_query(target: str, previous: dict[str, Any] | None = None) -> tuple[str, str | None]:
    previous = previous or {}
    current = urlsplit(target)
    old_url = previous.get("url")
    old_ref = previous.get(_QUERY_REF)
    if current.query == MASKED_QUERY and old_ref:
        if not isinstance(old_ref, str) or not _REF_PATTERN.fullmatch(old_ref):
            raise MCPQueryStorageUnavailable("The secure MCP URL query is unavailable")
        if not isinstance(old_url, str) or current._replace(query="") != urlsplit(old_url):
            raise ValueError("Re-enter the query when changing the server URL")
        return old_url, old_ref
    target = restore_masked_query(target, old_url)
    current = urlsplit(target)
    if not current.query:
        return target, None
    # Re-entering an unchanged query should not leave another unreferenced
    # credential behind. Reuse is safe only for the exact same endpoint and
    # after checking the value in protected storage.
    if isinstance(old_ref, str) and _REF_PATTERN.fullmatch(old_ref) and isinstance(old_url, str):
        try:
            if current._replace(query="") == urlsplit(old_url):
                if profile_manager._keyring_get(old_ref) == current.query:
                    return old_url, old_ref
        except Exception:
            # An explicitly entered query can restore a missing credential.
            pass
    ref = f"mcp-url-query-{secrets.token_hex(16)}"
    try:
        saved = profile_manager._keyring_set(ref, current.query)
    except Exception:
        saved = False
    if not saved:
        raise MCPQueryStorageUnavailable("Could not securely store the MCP URL query")
    return urlunsplit(current._replace(query="")), ref


def resolve_url_query(entry: dict[str, Any]) -> dict[str, Any]:
    ref = entry.get(_QUERY_REF)
    if ref is None:
        return entry
    if not isinstance(ref, str) or not _REF_PATTERN.fullmatch(ref):
        raise MCPQueryStorageUnavailable("The secure MCP URL query is unavailable")
    url = entry.get("url")
    if not isinstance(url, str):
        raise MCPQueryStorageUnavailable("The secure MCP URL query is unavailable")
    try:
        parsed = urlsplit(url)
    except ValueError:
        raise MCPQueryStorageUnavailable("The secure MCP URL query is unavailable") from None
    if parsed.query:
        raise MCPQueryStorageUnavailable("The secure MCP URL query is unavailable")
    try:
        query = profile_manager._keyring_get(ref)
    except Exception:
        query = None
    if not isinstance(query, str) or not query:
        raise MCPQueryStorageUnavailable("The secure MCP URL query is unavailable")
    return {**entry, "url": urlunsplit(parsed._replace(query=query))}


def redact_stored_query(entry: dict[str, Any]) -> dict[str, Any]:
    result = dict(entry)
    ref = result.pop(_QUERY_REF, None)
    url = result.get("url")
    if ref is not None and isinstance(url, str):
        try:
            parsed = urlsplit(url)
            result["url"] = urlunsplit(parsed._replace(query=MASKED_QUERY))
        except ValueError:
            result["url"] = ""
    return result
