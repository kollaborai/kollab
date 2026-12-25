"""Coordinate an MCP SDK OAuth flow without opening a browser on the daemon."""

import asyncio
import ipaddress
import json
import re
import secrets
import time
from collections.abc import AsyncGenerator
from urllib.parse import parse_qs, unquote_to_bytes, urlsplit, urlunsplit

import httpx2
from mcp.client.auth import OAuthClientProvider, OAuthFlowError
from mcp.client.auth.oauth2 import TokenStorage
from mcp.client.auth.utils import (
    build_oauth_authorization_server_metadata_discovery_urls,
    build_protected_resource_metadata_discovery_urls,
    create_oauth_metadata_request,
    extract_field_from_www_auth,
    extract_resource_metadata_from_www_auth,
    handle_auth_metadata_response,
    handle_protected_resource_response,
    issuers_match,
    validate_authorization_response_iss,
    validate_metadata_issuer,
)
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthMetadata,
    OAuthToken,
    ProtectedResourceMetadata,
)
from pydantic import AnyUrl, ValidationError

from .mcp_client_metadata import _covers_callback, validate_client_metadata_document
from .mcp_network import _BoundedResponseStream
from .mcp_oauth_storage import MCPTokenStorage


class InvalidRemoteMCPCallback(ValueError):
    """A callback was rejected before its active authorization attempt was consumed."""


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


def validate_remote_callback_uri(uri: str) -> str:
    """Accept only an explicitly configured, credential-free HTTPS callback."""
    try:
        if (not isinstance(uri, str) or not uri or len(uri) > 2048
                or any(ord(char) <= 32 or ord(char) >= 127 for char in uri)
                or any(char in uri for char in "?#\\")):
            raise ValueError
        parsed = urlsplit(uri)
        port = parsed.port
        host = parsed.hostname
        authority = parsed.netloc
        if (parsed.scheme != "https" or not host or "@" in authority or "%" in authority
                or (parsed.path and not parsed.path.startswith("/")) or port == 0):
            raise ValueError
        if authority.startswith("["):
            end = authority.find("]")
            suffix = authority[end + 1:]
            if end < 0 or (suffix and (not suffix.startswith(":") or not suffix[1:].isdigit())):
                raise ValueError
            ipaddress.IPv6Address(host)
        else:
            if ":" in authority and not authority.rsplit(":", 1)[1].isdigit():
                raise ValueError
            dns_name = host.removesuffix(".")
            labels = dns_name.split(".")
            if (len(dns_name) > 253 or not all(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels
            )):
                raise ValueError
        metadata = OAuthClientMetadata(client_name="Kollab", redirect_uris=[uri], token_endpoint_auth_method="none")
        if not metadata.redirect_uris:
            raise ValueError
        return str(metadata.redirect_uris[0])
    except ValueError:
        raise ValueError("Remote MCP callback configuration is invalid") from None


def validate_client_metadata_url(url: str) -> None:
    """Validate a public URL client ID without normalizing its spelling."""
    try:
        parsed = urlsplit(url)
        if (len(url) > 2048 or any(ord(char) <= 32 or ord(char) >= 127 for char in url)
                or "#" in url or "\\" in url or re.search(r"%(?![0-9A-Fa-f]{2})", url)
                or parsed.path in ("", "/")
                or any(segment in (b".", b"..") for segment in unquote_to_bytes(parsed.path).split(b"/"))):
            raise ValueError
        validate_remote_callback_uri(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", "")))
    except (TypeError, ValueError):
        raise ValueError("MCP client metadata URL is invalid") from None


def _validate_auth_url(url: str, server_url: str) -> None:
    _validate_redirect_uri(url)
    if urlsplit(url).scheme == "http" and urlsplit(server_url).scheme != "http":
        raise ValueError(
            "An HTTPS MCP server cannot use an HTTP authorization endpoint"
        )


class _StoredOAuthClientProvider(OAuthClientProvider):
    """Serialize refresh and rediscover a stored issuer before using its token."""

    def __init__(self, *args, storage: MCPTokenStorage, interactive: bool = True,
                 client_registration: OAuthClientInformationFull | None = None, **kwargs):
        self._stored = storage
        self._interactive = interactive
        self._client_registration = client_registration
        self.raw_advertised_issuer: str | None = None
        self.raw_metadata_issuer: str | None = None
        super().__init__(*args, storage=storage, **kwargs)
        storage.set_issuer_resolver(self._stored_issuer)

    def _stored_issuer(self, client_issuer: str) -> str:
        metadata = self.context.oauth_metadata
        raw = self.raw_metadata_issuer
        try:
            normalized_raw = str(AnyUrl(raw)) if raw is not None else None
        except ValueError:
            raise OAuthFlowError("Original authorization issuer is unavailable") from None
        if (
            metadata is None
            or raw is None
            or not issuers_match(normalized_raw or "", str(metadata.issuer))
            or (self.raw_advertised_issuer is not None and raw != self.raw_advertised_issuer)
            or not issuers_match(str(metadata.issuer), client_issuer)
        ):
            raise OAuthFlowError("Original authorization issuer is unavailable")
        return raw

    def _client_metadata_request(self) -> httpx2.Request:
        if not self.context.client_metadata_url:
            raise OAuthFlowError("MCP client metadata is unavailable")
        return httpx2.Request(
            "GET", self.context.client_metadata_url,
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
        )

    async def _check_client_document(self, response: httpx2.Response) -> None:
        try:
            content_type = response.headers.get("content-type", "").partition(";")[0].strip().lower()
            encoding = response.headers.get("content-encoding", "identity").strip().lower()
            if (response.status_code != 200 or encoding not in ("", "identity")
                    or not (content_type == "application/json"
                            or content_type.startswith("application/") and content_type.endswith("+json"))):
                raise ValueError
            response.stream = _BoundedResponseStream(response.stream, 65536)
            raw = await response.aread()
            callbacks = self.context.client_metadata.redirect_uris
            if not callbacks or not self.context.client_metadata_url:
                raise ValueError
            validate_client_metadata_document(self.context.client_metadata_url, raw, str(callbacks[0]))
        except (ValueError, httpx2.StreamError):
            raise OAuthFlowError("MCP client metadata is invalid or unavailable") from None

    async def _capture_issuer(self, response: httpx2.Response, *, resource: bool) -> None:
        """Retain validated metadata's original issuer spelling before SDK normalization."""
        if response.status_code != 200:
            return
        try:
            raw = json.loads(await response.aread())
            if not isinstance(raw, dict):
                return
            if resource:
                ProtectedResourceMetadata.model_validate(raw)
                issuers = raw.get("authorization_servers")
                if isinstance(issuers, list) and issuers and isinstance(issuers[0], str):
                    self.raw_advertised_issuer = issuers[0]
            else:
                OAuthMetadata.model_validate(raw)
                issuer = raw.get("issuer")
                if not isinstance(issuer, str):
                    return
                if self.raw_advertised_issuer is not None and issuer != self.raw_advertised_issuer:
                    raise OAuthFlowError("Authorization server metadata issuer mismatch")
                self.raw_metadata_issuer = issuer
        except (json.JSONDecodeError, UnicodeDecodeError, ValidationError):
            # The SDK owns discovery fallback and error handling for malformed metadata.
            return

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        lease = self._stored.lease()
        await asyncio.wait_for(lease.__aenter__(), timeout=30)
        try:
            if (self._client_registration is not None
                    and self._client_registration.client_secret_expires_at not in (None, 0)
                    and self._client_registration.client_secret_expires_at <= time.time()):
                raise RuntimeError("MCP client registration expired")
            # A different process may have rotated this token since our last call.
            self._initialized = False
            expiry = await self._stored.get_expiry()
            self.context.token_expiry_time = expiry
            tokens = await self._stored.get_tokens()
            client = await self._stored.get_client_info()
            if self._client_registration is not None and client is not None:
                expected_client = self._client_registration
                if (client.client_id != expected_client.client_id
                        or client.client_secret != expected_client.client_secret
                        or client.token_endpoint_auth_method != expected_client.token_endpoint_auth_method
                        or client.issuer != expected_client.issuer
                        or await self._stored.bound_issuer() != expected_client.issuer):
                    raise RuntimeError("MCP client registration changed; sign in again")
            if (
                expiry is not None
                and expiry <= time.time()
                and tokens
                and tokens.refresh_token
            ):
                self.raw_advertised_issuer = None
                self.raw_metadata_issuer = None
                if not client or not client.issuer:
                    raise RuntimeError("Stored MCP authorization needs a new sign-in")
                bound_issuer = await self._stored.bound_issuer()
                if not bound_issuer:
                    raise RuntimeError("Stored MCP authorization needs a new sign-in")
                resource_metadata = None
                for url in build_protected_resource_metadata_discovery_urls(
                    None, self.context.server_url
                ):
                    _validate_auth_url(url, self.context.server_url)
                    response = yield create_oauth_metadata_request(url)
                    await self._capture_issuer(response, resource=True)
                    if response.status_code >= 500 or response.status_code == 429:
                        raise RuntimeError("MCP authorization metadata is unavailable")
                    resource_metadata = await handle_protected_resource_response(
                        response
                    )
                    if resource_metadata:
                        break
                if resource_metadata:
                    await self._validate_resource_match(resource_metadata)
                    if self.raw_advertised_issuer != bound_issuer:
                        raise RuntimeError("MCP authorization issuer changed; sign in again")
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
                    await self._capture_issuer(response, resource=False)
                    ok, metadata = await handle_auth_metadata_response(response)
                    if not ok:
                        break
                    if metadata:
                        validate_metadata_issuer(metadata, issuer)
                        break
                if not metadata or not metadata.token_endpoint:
                    raise RuntimeError("MCP authorization metadata is unavailable")
                if self.raw_metadata_issuer != bound_issuer:
                    raise RuntimeError("MCP authorization issuer changed; sign in again")
                _validate_auth_url(
                    str(metadata.token_endpoint), self.context.server_url
                )
                self.context.oauth_metadata = metadata
                self.context.protected_resource_metadata = resource_metadata
                self.context.auth_server_url = issuer

            inner = super().async_auth_flow(request)
            resource_urls: set[httpx2.URL] = set()
            try:
                try:
                    outgoing = await inner.__anext__()
                    while True:
                        _validate_auth_url(str(outgoing.url), self.context.server_url)
                        if (self._client_registration is not None and self.context.client_info is None
                                and outgoing.method == "POST" and outgoing is not request):
                            raise OAuthFlowError("MCP registered client issuer metadata is unavailable")
                        response = yield outgoing
                        if (self._client_registration is not None and outgoing.method == "POST"
                                and outgoing is not request):
                            if response.status_code in (200, 201):
                                try:
                                    response.stream = _BoundedResponseStream(response.stream, 65536)
                                    OAuthToken.model_validate_json(await response.aread())
                                except (ValueError, httpx2.StreamError):
                                    raise OAuthFlowError("MCP authorization token response is invalid") from None
                            else:
                                await response.aclose()
                                response = httpx2.Response(
                                    response.status_code, request=outgoing,
                                    headers={"content-type": "application/json"},
                                    content=b'{"error":"authorization_failed"}',
                                )
                        if (not self._interactive and outgoing.url == httpx2.URL(self.context.server_url)
                                and (response.status_code == 401 or (
                                    response.status_code == 403
                                    and extract_field_from_www_auth(response, "error") == "insufficient_scope"
                                ))):
                            return
                        cached_metadata = self.context.oauth_metadata
                        cached_client = self.context.client_info
                        if (outgoing.url == httpx2.URL(self.context.server_url) and response.status_code == 403
                                and extract_field_from_www_auth(response, "error") == "insufficient_scope"
                                and cached_metadata is not None
                                and cached_metadata.client_id_metadata_document_supported
                                and self._client_registration is None
                                and self.context.client_metadata_url and cached_client is not None
                                and cached_client.client_id == self.context.client_metadata_url):
                            document_response = yield self._client_metadata_request()
                            await self._check_client_document(document_response)
                        needs_discovery = response.status_code == 401 or (
                            response.status_code == 403
                            and extract_field_from_www_auth(response, "error") == "insufficient_scope"
                            and self.context.oauth_metadata is None
                        )
                        if needs_discovery and outgoing.url == httpx2.URL(self.context.server_url):
                            self.raw_advertised_issuer = None
                            if self.context.oauth_metadata is None:
                                self.raw_metadata_issuer = None
                            challenge_url = extract_resource_metadata_from_www_auth(response)
                            resource_urls = {
                                httpx2.URL(url) for url in build_protected_resource_metadata_discovery_urls(
                                    challenge_url, self.context.server_url
                                )
                            }
                        if outgoing.url in resource_urls:
                            await self._capture_issuer(response, resource=True)
                            if self.context.client_info is not None and self.raw_advertised_issuer is not None:
                                if await self._stored.bound_issuer() != self.raw_advertised_issuer:
                                    raise OAuthFlowError("MCP authorization issuer changed; sign in again")
                        auth_urls = {
                            httpx2.URL(url) for url in build_oauth_authorization_server_metadata_discovery_urls(
                                self.context.auth_server_url, self.context.server_url
                            )
                        }
                        if outgoing.url in auth_urls:
                            await self._capture_issuer(response, resource=False)
                            if self.context.client_info is not None and self.raw_metadata_issuer is not None:
                                if await self._stored.bound_issuer() != self.raw_metadata_issuer:
                                    raise OAuthFlowError("MCP authorization issuer changed; sign in again")
                            metadata_url = self.context.client_metadata_url
                            client = self.context.client_info
                            if (response.status_code == 200
                                    and (client is None or metadata_url and client.client_id == metadata_url)):
                                try:
                                    metadata = OAuthMetadata.model_validate_json(await response.aread())
                                    expected = self._expected_issuer()
                                    if (self.context.auth_server_url is None
                                            and issuers_match(str(metadata.issuer), expected)):
                                        expected = str(metadata.issuer)
                                    validate_metadata_issuer(metadata, expected)
                                except (ValueError, OAuthFlowError):
                                    raise OAuthFlowError("MCP authorization metadata is invalid") from None
                                if self._client_registration is not None and client is None:
                                    registered_issuer = self._client_registration.issuer
                                    if (self.raw_metadata_issuer != registered_issuer
                                            or (self.raw_advertised_issuer is not None
                                                and self.raw_advertised_issuer != registered_issuer)):
                                        raise OAuthFlowError("MCP registered client issuer changed")
                                    self.context.oauth_metadata = metadata
                                    self.context.client_info = self._client_registration.model_copy(deep=True)
                                    await self._stored.set_client_info(self.context.client_info)
                                    client = self.context.client_info
                                use_document = bool(
                                    self._client_registration is None
                                    and metadata_url and metadata.client_id_metadata_document_supported
                                    and (client is None or client.client_id == metadata_url)
                                )
                                if client is None and not use_document and not metadata.registration_endpoint:
                                    raise OAuthFlowError("MCP client registration information is required")
                                if use_document:
                                    document_response = yield self._client_metadata_request()
                                    await self._check_client_document(document_response)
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

    def __init__(
        self, server_url: str, redirect_uri: str, storage: TokenStorage, *, interactive: bool = True,
        client_metadata_url: str | None = None, client_registration: OAuthClientInformationFull | None = None,
        registration_key: str | None = None,
    ):
        try:
            _validate_redirect_uri(server_url)
        except ValueError:
            raise ValueError(
                "OAuth server must use HTTPS or a loopback HTTP address"
            ) from None
        _validate_redirect_uri(redirect_uri)
        if client_metadata_url is not None:
            if not isinstance(storage, MCPTokenStorage):
                raise ValueError("MCP client metadata requires protected storage")
            validate_client_metadata_url(client_metadata_url)
        if isinstance(storage, MCPTokenStorage) and storage.client_metadata_url != client_metadata_url:
            raise ValueError("MCP client metadata does not match protected storage")
        if (client_registration is None) != (registration_key is None):
            raise ValueError("MCP client registration is invalid")
        if client_registration is not None:
            if (not isinstance(storage, MCPTokenStorage) or storage.registration_key != registration_key
                    or not isinstance(registration_key, str) or not registration_key or len(registration_key) > 256
                    or not isinstance(client_registration, OAuthClientInformationFull)
                    or not client_registration.client_id or len(client_registration.client_id) > 2048
                    or any(ord(char) < 32 or ord(char) == 127 for char in client_registration.client_id)
                    or not isinstance(client_registration.issuer, str)
                    or not client_registration.issuer or len(client_registration.issuer) > 2048
                    or any(ord(char) <= 32 or ord(char) >= 127 for char in client_registration.issuer)
                    or client_registration.token_endpoint_auth_method not in (
                        "none", "client_secret_basic", "client_secret_post"
                    )
                    or (client_registration.token_endpoint_auth_method == "none" and client_registration.client_secret)
                    or (client_registration.token_endpoint_auth_method != "none"
                        and not client_registration.client_secret)
                    or (client_registration.client_secret is not None and len(client_registration.client_secret) > 8192)
                    or (client_registration.client_secret_expires_at not in (None, 0)
                        and client_registration.client_secret_expires_at <= time.time())):
                raise ValueError("MCP client registration is invalid")
            try:
                issuer = urlsplit(client_registration.issuer)
                if issuer.query or issuer.fragment:
                    raise ValueError
                _validate_auth_url(client_registration.issuer, server_url)
                registered_redirects = client_registration.redirect_uris
                if registered_redirects is not None:
                    if not registered_redirects or len(registered_redirects) > 128:
                        raise ValueError
                    matches = [_covers_callback(str(uri), redirect_uri) for uri in registered_redirects]
                    if not any(matches):
                        raise ValueError
            except ValueError:
                raise ValueError("MCP client registration is invalid") from None
        elif isinstance(storage, MCPTokenStorage) and storage.registration_key is not None:
            raise ValueError("MCP client registration does not match protected storage")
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
        provider_options = {"interactive": interactive} if provider_class is _StoredOAuthClientProvider else {}
        if client_registration is not None:
            provider_options["client_registration"] = client_registration.model_copy(deep=True)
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
            client_metadata_url=client_metadata_url,
            **provider_options,
        )

    async def _redirect(self, url: str) -> None:
        _validate_auth_url(url, self._server_url)
        self._validated_raw_issuer()
        if not self._interactive:
            raise ValueError("MCP sign-in is required")
        if self._challenge.done():
            raise RuntimeError("OAuth attempt already has a challenge")
        self._challenge.set_result(url)

    async def _receive_callback(self) -> AuthorizationCodeResult:
        result = await self._callback
        self.validate_response_issuer(result.iss)
        raw_issuer = self._validated_raw_issuer()
        metadata = self.provider.context.oauth_metadata
        if result.iss is not None and raw_issuer is not None and metadata is not None:
            # The SDK compares its normalized metadata object. The raw comparison
            # above is authoritative; adapt only the already-validated result.
            result = result.model_copy(update={"iss": str(metadata.issuer)})
        return result

    async def challenge(self, timeout: float = 30) -> str:
        return await asyncio.wait_for(asyncio.shield(self._challenge), timeout)

    def validate_remote_challenge(self, callback_uri: str, delivered_url: str | None = None) -> str:
        """Bind the issued challenge to its configured callback and one state."""
        try:
            if self._callback.done() or not self._challenge.done() or self._challenge.cancelled():
                raise ValueError
            challenge = self._challenge.result()
            if delivered_url is not None and delivered_url != challenge:
                raise ValueError
            parsed = urlsplit(challenge)
            values = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=128)
            states, redirects = values.get("state", []), values.get("redirect_uri", [])
            if (parsed.fragment or len(states) != 1 or not states[0] or not states[0].isascii()
                    or len(states[0]) > 8192 or redirects != [callback_uri]):
                raise ValueError
            return states[0]
        except Exception:
            raise ValueError("Invalid or expired OAuth callback") from None

    def validate_remote_response(self, state: str, issuer: str | None) -> None:
        """Validate state and issuer before a remote success or denial is consumed."""
        try:
            if not isinstance(state, str) or not state or not state.isascii() or len(state) > 8192:
                raise ValueError
            callbacks = self.provider.context.client_metadata.redirect_uris
            if not callbacks:
                raise ValueError
            expected_state = self.validate_remote_challenge(str(callbacks[0]))
            if not secrets.compare_digest(state, expected_state):
                raise ValueError
            self.validate_response_issuer(issuer)
        except Exception:
            raise ValueError("Invalid or expired OAuth callback") from None

    def _validated_raw_issuer(self) -> str | None:
        metadata = self.provider.context.oauth_metadata
        if metadata is None or not isinstance(self.provider, _StoredOAuthClientProvider):
            return None
        raw_issuer = self.provider.raw_metadata_issuer
        if raw_issuer is None:
            raise OAuthFlowError("Original authorization issuer is unavailable")
        advertised = self.provider.raw_advertised_issuer
        if advertised is not None and raw_issuer != advertised:
            raise OAuthFlowError("Authorization server metadata issuer mismatch")
        return raw_issuer

    def validate_response_issuer(self, issuer: str | None) -> None:
        """Apply the SDK's issuer rule to success and error callbacks alike."""
        raw_issuer = self._validated_raw_issuer()
        if raw_issuer is not None and issuer is not None:
            if issuer != raw_issuer:
                raise OAuthFlowError("Authorization response issuer mismatch")
            return
        validate_authorization_response_iss(issuer, self.provider.context.oauth_metadata)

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
