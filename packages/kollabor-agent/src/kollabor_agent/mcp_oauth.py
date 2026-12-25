"""Coordinate an MCP SDK OAuth flow without opening a browser on the daemon."""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from urllib.parse import urlsplit

import httpx2
from mcp.client.auth import OAuthClientProvider
from mcp.client.auth.oauth2 import TokenStorage
from mcp.client.auth.utils import (
    build_oauth_authorization_server_metadata_discovery_urls,
    build_protected_resource_metadata_discovery_urls,
    create_oauth_metadata_request,
    handle_auth_metadata_response,
    handle_protected_resource_response,
    issuers_match,
    validate_metadata_issuer,
)
from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata

from .mcp_oauth_storage import MCPTokenStorage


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


def _validate_auth_url(url: str, server_url: str) -> None:
    _validate_redirect_uri(url)
    if urlsplit(url).scheme == "http" and urlsplit(server_url).scheme != "http":
        raise ValueError(
            "An HTTPS MCP server cannot use an HTTP authorization endpoint"
        )


class _StoredOAuthClientProvider(OAuthClientProvider):
    """Serialize refresh and rediscover a stored issuer before using its token."""

    def __init__(self, *args, storage: MCPTokenStorage, **kwargs):
        self._stored = storage
        super().__init__(*args, storage=storage, **kwargs)

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        lease = self._stored.lease()
        await asyncio.wait_for(lease.__aenter__(), timeout=30)
        try:
            # A different process may have rotated this token since our last call.
            self._initialized = False
            expiry = await self._stored.get_expiry()
            self.context.token_expiry_time = expiry
            tokens = await self._stored.get_tokens()
            client = await self._stored.get_client_info()
            if (
                expiry is not None
                and expiry <= time.time()
                and tokens
                and tokens.refresh_token
            ):
                if not client or not client.issuer:
                    raise RuntimeError("Stored MCP authorization needs a new sign-in")
                resource_metadata = None
                for url in build_protected_resource_metadata_discovery_urls(
                    None, self.context.server_url
                ):
                    _validate_auth_url(url, self.context.server_url)
                    response = yield create_oauth_metadata_request(url)
                    if response.status_code >= 500 or response.status_code == 429:
                        raise RuntimeError("MCP authorization metadata is unavailable")
                    resource_metadata = await handle_protected_resource_response(
                        response
                    )
                    if resource_metadata:
                        break
                if resource_metadata:
                    await self._validate_resource_match(resource_metadata)
                    issuer = str(resource_metadata.authorization_servers[0])
                    if not issuers_match(issuer, client.issuer):
                        raise RuntimeError(
                            "MCP authorization issuer changed; sign in again"
                        )
                else:
                    origin = urlsplit(self.context.server_url)
                    issuer = f"{origin.scheme}://{origin.netloc}"
                    if not issuers_match(issuer, client.issuer):
                        raise RuntimeError("MCP authorization metadata is unavailable")
                _validate_auth_url(issuer, self.context.server_url)
                metadata = None
                for url in build_oauth_authorization_server_metadata_discovery_urls(
                    issuer, self.context.server_url
                ):
                    _validate_auth_url(url, self.context.server_url)
                    response = yield create_oauth_metadata_request(url)
                    ok, metadata = await handle_auth_metadata_response(response)
                    if not ok:
                        break
                    if metadata:
                        validate_metadata_issuer(metadata, issuer)
                        break
                if not metadata or not metadata.token_endpoint:
                    raise RuntimeError("MCP authorization metadata is unavailable")
                _validate_auth_url(
                    str(metadata.token_endpoint), self.context.server_url
                )
                self.context.oauth_metadata = metadata
                self.context.protected_resource_metadata = resource_metadata
                self.context.auth_server_url = issuer

            inner = super().async_auth_flow(request)
            try:
                try:
                    outgoing = await inner.__anext__()
                    while True:
                        _validate_auth_url(str(outgoing.url), self.context.server_url)
                        response = yield outgoing
                        outgoing = await inner.asend(response)
                except StopAsyncIteration:
                    pass
            finally:
                await inner.aclose()
        finally:
            await lease.__aexit__(None, None, None)


class MCPAuthorization:
    """Relay the SDK's browser challenge and callback to the owning client.

    Each instance owns one attempt. The caller is responsible for binding the
    callback URI and forwarding the result over an authenticated channel. The
    SDK validates OAuth state, issuer, PKCE, and token exchange.
    """

    def __init__(self, server_url: str, redirect_uri: str, storage: TokenStorage, *, interactive: bool = True):
        try:
            _validate_redirect_uri(server_url)
        except ValueError:
            raise ValueError(
                "OAuth server must use HTTPS or a loopback HTTP address"
            ) from None
        _validate_redirect_uri(redirect_uri)
        self._server_url = server_url
        self._interactive = interactive
        loop = asyncio.get_running_loop()
        self._challenge: asyncio.Future[str] = loop.create_future()
        self._callback: asyncio.Future[AuthorizationCodeResult] = loop.create_future()
        provider_class = (
            _StoredOAuthClientProvider
            if isinstance(storage, MCPTokenStorage)
            else OAuthClientProvider
        )
        self.provider = provider_class(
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
        _validate_auth_url(url, self._server_url)
        if not self._interactive:
            raise ValueError("MCP sign-in is required")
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
