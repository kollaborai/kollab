"""Explicit, bounded engine client for a separately trusted callback mailbox."""

import asyncio
import hashlib
import hmac
import json
import re
import secrets
from typing import Any
from urllib.parse import urlsplit

import httpx2

from kollabor_agent.mcp_log_redaction import protected_mcp_diagnostics
from kollabor_agent.mcp_network import MCPNetworkTransport, _BoundedResponseStream
from kollabor_agent.mcp_oauth import validate_remote_callback_uri

from .mcp_callback_mailbox import _opaque, _unique_pairs


class CallbackMailboxError(RuntimeError):
    """The configured callback service did not complete a safe operation."""


class _MailboxTransport(httpx2.AsyncBaseTransport):
    """Bound every response, including one mislabeled as an event stream."""

    def __init__(self, transport: httpx2.AsyncBaseTransport):
        self._transport = transport

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await self._transport.handle_async_request(request)
        if not isinstance(response.stream, httpx2.AsyncByteStream):
            raise httpx2.StreamError("Invalid callback response stream")
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if encoding not in ("", "identity"):
            await response.aclose()
            raise httpx2.DecodingError("Compressed callback responses are not supported", request=request)
        response.stream = _BoundedResponseStream(response.stream, 32768)
        return response

    async def aclose(self) -> None:
        await self._transport.aclose()


class CallbackMailboxClient:
    """Keep the service credential and retrieval secret out of URLs and logs."""

    def __init__(
        self,
        callback_uri: str,
        service_secret: str,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
    ):
        callback = validate_remote_callback_uri(callback_uri)
        if urlsplit(callback).path != "/callback" or not _opaque(service_secret):
            raise ValueError("Callback mailbox configuration is invalid")
        self._callback = httpx2.URL(callback)
        self._service_secret = service_secret
        self._generation: str | None = None
        self._generation_lock = asyncio.Lock()
        self._http = httpx2.AsyncClient(
            transport=_MailboxTransport(transport or MCPNetworkTransport(callback)),
            headers={"Authorization": f"Bearer {service_secret}", "Accept-Encoding": "identity"},
            follow_redirects=False,
            trust_env=False,
            timeout=httpx2.Timeout(10, connect=5),
        )

    async def __aenter__(self) -> "CallbackMailboxClient":
        await self._http.__aenter__()
        return self

    async def __aexit__(self, _type: Any, _value: Any, _traceback: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        with protected_mcp_diagnostics():
            await self._http.aclose()

    async def service_generation(self) -> str:
        """Pin this client to one service lifetime; never silently follow a restart."""
        async with self._generation_lock:
            if self._generation is not None:
                return self._generation
            try:
                with protected_mcp_diagnostics():
                    response = await self._http.post(self._callback.copy_with(path="/v1/generation"), json={})
                    content_type = response.headers.get("content-type", "").partition(";")[0].strip().lower()
                    value = json.loads(response.content, object_pairs_hook=_unique_pairs)
                    if (response.status_code != 200 or content_type != "application/json"
                            or not isinstance(value, dict) or set(value) != {"generation"}
                            or not _opaque(value["generation"])
                            or response.headers.get_list("x-kollab-mailbox-generation") != [value["generation"]]):
                        raise ValueError
                    self._generation = value["generation"]
                    return self._generation
            except Exception:
                raise CallbackMailboxError("Callback mailbox is unavailable") from None

    async def service_identity(self) -> str:
        """Bind recovery to the callback origin, credential and service lifetime."""
        generation = await self.service_generation()
        callback = str(self._callback).encode("ascii")
        message = b"kollab-mcp-callback\0" + len(callback).to_bytes(4, "big") + callback + generation.encode("ascii")
        return hmac.new(self._service_secret.encode("ascii"), message, hashlib.sha256).hexdigest()

    async def _request_json(self, operation: str, body: dict[str, str]) -> tuple[int, dict[str, Any]]:
        try:
            generation = await self.service_generation()
            with protected_mcp_diagnostics():
                response = await self._http.post(
                    self._callback.copy_with(path=f"/v1/{operation}"), json=body,
                    headers={"X-Kollab-Mailbox-Generation": generation},
                )
                content_type = response.headers.get("content-type", "").partition(";")[0].strip().lower()
                if (content_type != "application/json"
                        or response.headers.get_list("x-kollab-mailbox-generation") != [generation]):
                    raise ValueError
                value = json.loads(response.content, object_pairs_hook=_unique_pairs)
                if not isinstance(value, dict):
                    raise ValueError
                return response.status_code, value
        except Exception:
            raise CallbackMailboxError("Callback mailbox is unavailable") from None

    async def _post(self, operation: str, state: str, secret: str) -> tuple[int, dict[str, Any]]:
        if (
            operation not in {"arm", "poll", "cancel"}
            or not _opaque(state)
            or not _opaque(secret)
            or secrets.compare_digest(state, secret)
            or secrets.compare_digest(self._service_secret, secret)
            or secrets.compare_digest(self._service_secret, state)
        ):
            raise ValueError("Callback mailbox request is invalid")
        status, value = await self._request_json(operation, {"state": state, "secret": secret})
        if status == 404 and operation == "cancel":
            if value != {"error": "Callback mailbox request unavailable"}:
                raise CallbackMailboxError("Callback mailbox is unavailable")
            return 404, {}
        return status, value

    async def arm(self, state: str, secret: str) -> None:
        status, result = await self._post("arm", state, secret)
        if status != 201 or result != {"status": "armed"}:
            raise CallbackMailboxError("Callback mailbox is unavailable")

    async def poll(self, state: str, secret: str) -> dict[str, str | None] | None:
        status, result = await self._post("poll", state, secret)
        if status == 200 and result == {"status": "pending"}:
            return None
        try:
            if (
                status != 200
                or set(result) != {"status", "state", "code", "issuer", "error"}
                or result["status"] != "complete"
                or not isinstance(result["state"], str)
                or not secrets.compare_digest(result["state"], state)
            ):
                raise ValueError
            code, error, issuer = result["code"], result["error"], result["issuer"]
            if (code is None) == (error is None):
                raise ValueError
            selected = code if code is not None else error
            if (
                not isinstance(selected, str)
                or not selected
                or len(selected) > (8192 if code is not None else 256)
                or any(not 32 <= ord(char) <= 126 for char in selected)
            ):
                raise ValueError
            if issuer is not None and (
                not isinstance(issuer, str)
                or not issuer
                or len(issuer) > 8192
                or any(ord(char) < 32 or ord(char) == 127 for char in issuer)
            ):
                raise ValueError
            return {"state": state, "code": code, "issuer": issuer, "error": error}
        except TypeError, ValueError:
            raise CallbackMailboxError("Callback mailbox is unavailable") from None

    async def cancel(self, state: str, secret: str) -> None:
        status, result = await self._post("cancel", state, secret)
        if status == 404:
            await self.abandon_digest(hashlib.sha256(state.encode("ascii")).hexdigest())
        elif status != 200 or result != {"status": "cancelled"}:
            raise CallbackMailboxError("Callback mailbox is unavailable")

    async def abandon_digest(self, state_digest: str) -> None:
        """Close an attempt without retrieving its response or retaining its secret."""
        if not isinstance(state_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", state_digest):
            raise ValueError("Callback mailbox request is invalid")
        status, result = await self._request_json("abandon", {"state_digest": state_digest})
        if status != 200 or result != {"status": "abandoned"}:
            raise CallbackMailboxError("Callback mailbox is unavailable")
