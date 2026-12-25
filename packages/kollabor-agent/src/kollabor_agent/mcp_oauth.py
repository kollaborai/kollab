"""Coordinate an MCP SDK OAuth flow without opening a browser on the daemon."""

import asyncio
import logging
from urllib.parse import urlsplit

from mcp.client.auth import OAuthClientProvider
from mcp.client.auth.oauth2 import TokenStorage
from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata


class _RedactOAuthDiagnostics(logging.Filter):
    """The SDK may include authorization state and URLs in exception logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = "MCP OAuth diagnostic omitted to protect authorization data"
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        return True


_oauth_logger = logging.getLogger("mcp.client.auth.oauth2")
if not any(isinstance(item, _RedactOAuthDiagnostics) for item in _oauth_logger.filters):
    _oauth_logger.addFilter(_RedactOAuthDiagnostics())


def _validate_redirect_uri(uri: str) -> None:
    try:
        parsed = urlsplit(uri)
        _ = parsed.port
        secure = parsed.scheme == "https" or (
            parsed.scheme == "http"
            and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        )
        if (
            not secure
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
        ):
            raise ValueError
    except ValueError:
        raise ValueError(
            "OAuth redirect must use HTTPS or a loopback HTTP address"
        ) from None


class MCPAuthorization:
    """Relay the SDK's browser challenge and callback to the owning client.

    Each instance owns one attempt. The caller is responsible for binding the
    callback URI and forwarding the result over an authenticated channel. The
    SDK validates OAuth state, issuer, PKCE, and token exchange.
    """

    def __init__(self, server_url: str, redirect_uri: str, storage: TokenStorage):
        try:
            _validate_redirect_uri(server_url)
        except ValueError:
            raise ValueError(
                "OAuth server must use HTTPS or a loopback HTTP address"
            ) from None
        _validate_redirect_uri(redirect_uri)
        loop = asyncio.get_running_loop()
        self._challenge: asyncio.Future[str] = loop.create_future()
        self._callback: asyncio.Future[AuthorizationCodeResult] = loop.create_future()
        self.provider = OAuthClientProvider(
            server_url=server_url,
            client_metadata=OAuthClientMetadata(
                client_name="Kollab",
                redirect_uris=[redirect_uri],
                token_endpoint_auth_method="none",
            ),
            storage=storage,
            redirect_handler=self._redirect,
            callback_handler=self._receive_callback,
        )

    async def _redirect(self, url: str) -> None:
        if self._challenge.done():
            raise RuntimeError("OAuth attempt already has a challenge")
        self._challenge.set_result(url)

    async def _receive_callback(self) -> AuthorizationCodeResult:
        return await self._callback

    async def challenge(self, timeout: float = 30) -> str:
        return await asyncio.wait_for(asyncio.shield(self._challenge), timeout)

    def complete(self, *, code: str, state: str, issuer: str | None = None) -> None:
        if (
            not code
            or not state
            or self._callback.done()
            or not self._challenge.done()
            or self._challenge.cancelled()
        ):
            raise ValueError("Invalid or expired OAuth callback")
        self._callback.set_result(
            AuthorizationCodeResult(code=code, state=state, iss=issuer)
        )

    def cancel(self) -> None:
        if not self._challenge.done():
            self._challenge.cancel()
        if not self._callback.done():
            self._callback.cancel()
