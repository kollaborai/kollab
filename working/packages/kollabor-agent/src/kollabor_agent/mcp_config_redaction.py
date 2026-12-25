"""Redact MCP URL credentials at configuration response boundaries."""

from urllib.parse import urlsplit, urlunsplit

MASKED_QUERY = "••••••••"


def redact_url(url: str) -> tuple[str, bool]:
    try:
        parsed = urlsplit(url)
        has_userinfo = "@" in parsed.netloc
        host = parsed.netloc.rsplit("@", 1)[-1]
        safe = urlunsplit(
            (parsed.scheme, host, parsed.path, MASKED_QUERY if parsed.query or has_userinfo else "", "")
        )
        return safe, has_userinfo
    except ValueError:
        return "", False


def restore_masked_query(target: str, previous_url: str | None) -> str:
    current = urlsplit(target)
    if current.query != MASKED_QUERY:
        return target
    if not isinstance(previous_url, str):
        raise ValueError("Enter the server URL query")
    try:
        previous = urlsplit(previous_url)
    except ValueError:
        raise ValueError("Enter a valid server URL") from None
    if "@" in previous.netloc:
        raise ValueError("Re-enter the URL without embedded credentials")
    if not previous.query or current._replace(query="") != previous._replace(query=""):
        raise ValueError("Re-enter the query when changing the server URL")
    return previous_url
