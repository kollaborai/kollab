"""Network boundary for MCP HTTP and discovered authorization endpoints."""

import asyncio
import ipaddress
import socket
import urllib.request
from typing import AsyncIterator

import httpx2


def _origin(url: httpx2.URL) -> tuple[str, str, int]:
    return url.scheme, url.raw_host.decode("ascii"), url.port or (443 if url.scheme == "https" else 80)


def _public_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        address.is_global
        and not address.is_multicast
        and not address.is_unspecified
        and not address.is_reserved
        and not (isinstance(address, ipaddress.IPv6Address) and address.is_site_local)
    )


class _ObservedStream(httpx2.AsyncByteStream):
    """Mark a request as started before yielding any bytes to the transport."""

    def __init__(self, stream: httpx2.AsyncByteStream):
        self.stream = stream
        self.started = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self.started = True
        async for chunk in self.stream:
            yield chunk


class _BoundedResponseStream(httpx2.AsyncByteStream):
    def __init__(self, stream: httpx2.AsyncByteStream, limit: int):
        self._stream = stream
        self._limit = limit

    async def __aiter__(self) -> AsyncIterator[bytes]:
        total = 0
        async for chunk in self._stream:
            total += len(chunk)
            if total > self._limit:
                raise httpx2.StreamError("MCP response exceeded the receive limit")
            yield chunk

    async def aclose(self) -> None:
        await self._stream.aclose()


class MCPBoundedTransport(httpx2.AsyncBaseTransport):
    """Bound non-SSE bodies before buffering; the SDK bounds each SSE event."""

    def __init__(self, transport: httpx2.AsyncBaseTransport, limit: int):
        self._transport = transport
        self._limit = limit

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await self._transport.handle_async_request(request)
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if encoding not in ("", "identity"):
            await response.aclose()
            raise httpx2.DecodingError("Compressed MCP responses are not supported", request=request)
        content_type = response.headers.get("content-type", "").partition(";")[0].strip().lower()
        if content_type != "text/event-stream":
            response.stream = _BoundedResponseStream(response.stream, self._limit)
        return response

    async def aclose(self) -> None:
        await self._transport.aclose()


class MCPNetworkTransport(httpx2.AsyncBaseTransport):
    """Pin resolved addresses, preserving the original Host and TLS hostname.

    The selected server origin is an explicit user choice and may be private.
    Other origins discovered through it may only resolve to public addresses.
    A trusted configured proxy receives the selected numeric address in CONNECT.
    """

    def __init__(self, server_url: str):
        self._server_origin = _origin(httpx2.URL(server_url))
        self._addresses: dict[tuple[str, str, int], list[str]] = {}
        self._pools: dict[tuple[str, str, int, str], httpx2.AsyncHTTPTransport] = {}
        self._lock = asyncio.Lock()

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.scheme not in ("http", "https") or not request.url.host:
            raise httpx2.ConnectError("Unsupported MCP network address", request=request)
        origin = _origin(request.url)
        async with self._lock:
            addresses = self._addresses.get(origin)
            if addresses is None:
                if len(self._addresses) >= 128:
                    raise httpx2.ConnectError("Too many MCP network destinations", request=request)
                try:
                    timeouts = request.extensions.get("timeout")
                    connect_timeout = timeouts.get("connect", 30) if isinstance(timeouts, dict) else 30
                    async with asyncio.timeout(connect_timeout):
                        records = await asyncio.get_running_loop().getaddrinfo(
                            origin[1], origin[2], type=socket.SOCK_STREAM
                        )
                    resolved = [ipaddress.ip_address(record[4][0]) for record in records[:128]]
                except TimeoutError:
                    raise httpx2.ConnectTimeout("MCP network lookup timed out", request=request) from None
                except (OSError, ValueError):
                    raise httpx2.ConnectError("MCP network address could not be resolved", request=request) from None
                addresses = list(dict.fromkeys(
                    str(address) for address in resolved
                    if origin == self._server_origin or _public_address(address)
                ))[:16]
                if not addresses:
                    raise httpx2.ConnectError("MCP authorization destination is not permitted", request=request)
                self._addresses[origin] = addresses

        last_error: httpx2.ConnectError | None = None
        for address in addresses:
            key = (*origin, address)
            async with self._lock:
                transport = self._pools.get(key)
                if transport is None:
                    if len(self._pools) >= 256:
                        raise httpx2.ConnectError("Too many MCP network connections", request=request)
                    proxies = urllib.request.getproxies()
                    host = request.url.raw_host.decode("ascii")
                    authority = f"[{host}]:{origin[2]}" if ":" in host else f"{host}:{origin[2]}"
                    proxy = None if urllib.request.proxy_bypass(authority) else (
                        proxies.get(origin[0]) or proxies.get("all")
                    )
                    transport = httpx2.AsyncHTTPTransport(proxy=proxy, retries=0)
                    self._pools[key] = transport
            observed = _ObservedStream(request.stream)
            pinned = httpx2.Request(
                request.method,
                request.url.copy_with(host=address),
                headers=request.headers.copy(),
                stream=observed,
                extensions={**request.extensions, "sni_hostname": origin[1]},
            )
            try:
                return await transport.handle_async_request(pinned)
            except httpx2.ConnectError as error:
                if observed.started:
                    raise
                last_error = error
        assert last_error is not None
        raise last_error

    async def aclose(self) -> None:
        await asyncio.gather(*(pool.aclose() for pool in self._pools.values()))
