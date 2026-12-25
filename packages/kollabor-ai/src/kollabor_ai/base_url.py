"""The one rule for a provider's base URL: https, or plain http on this computer.

What counts is the host the value names, never its text: "not a URL localhost" and
http://example.com/localhost only mention localhost.
"""

import re
from typing import Optional
from unicodedata import category
from urllib.parse import urlsplit


def base_url_host(value: str) -> Optional[str]:
    """Return the lowercase host of an http or https URL, if structurally valid."""
    import httpx  # here, because it is slow to load

    value = value.strip()
    if any(category(c) == "Cc" for c in value) or re.search(r"%(?![0-9A-Fa-f]{2})", value):
        return None
    try:
        httpx.URL(value)  # raises for what the client that sends the requests cannot read
        parts = urlsplit(value)
        parts.port  # raises for a port that is not one
        host = parts.hostname or ""
        host.encode("idna")  # raises for a name with an empty or overlong part
    except (ValueError, httpx.InvalidURL):
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc or "\\" in parts.netloc:
        return None
    if parts.netloc.count("@") > 1 or any(c.isspace() for c in parts.netloc):
        return None
    return host.removesuffix(".") or None


def is_local_base_url(value: str) -> bool:
    """Whether the value is an http or https URL on this computer."""
    host = base_url_host(value) or ""
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def https_or_local_base_url(
    value: Optional[str], name: str, hint: str
) -> Optional[str]:
    """Return the value without spaces around it; raise ValueError when the rule refuses it."""
    if value is None:
        return None
    value = value.strip()
    if not value.startswith(("http://", "https://")):
        raise ValueError(f"{name} must start with http:// or https://.")
    if base_url_host(value) is None:
        raise ValueError(f"{name} must be a valid http or https URL.")
    if not value.startswith("https://") and not is_local_base_url(value):
        raise ValueError(f"{name} must use HTTPS. {hint}")
    return value
