"""Keep third-party transport diagnostics from exposing MCP request data."""

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

_protected = ContextVar("kollab_mcp_protected_diagnostics", default=False)


class _MCPDiagnosticFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if _protected.get():
            # URLs, session IDs, authorization data, and tool payloads can
            # occur in library logs and exception text at any logging level.
            record.msg = "MCP transport diagnostic omitted"
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


for _name in (
    "httpx2",
    "httpcore2.connection",
    "httpcore2.http11",
    "httpcore2.http2",
    "httpcore2.proxy",
    "httpcore2.socks",
    "client",
    "mcp.client.auth.oauth2",
    "mcp.client.caching",
    "mcp.client.client",
    "mcp.client.session",
    "mcp.client.streamable_http",
    "mcp.shared.direct_dispatcher",
    "mcp.shared.dispatcher",
    "mcp.shared.jsonrpc_dispatcher",
):
    _logger = logging.getLogger(_name)
    if not any(isinstance(item, _MCPDiagnosticFilter) for item in _logger.filters):
        _logger.addFilter(_MCPDiagnosticFilter())


@contextmanager
def protected_mcp_diagnostics() -> Iterator[None]:
    token = _protected.set(True)
    try:
        yield
    finally:
        _protected.reset(token)
