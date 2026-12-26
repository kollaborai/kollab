"""Streamable HTTP MCP connection built on the official MCP client."""

import asyncio
import logging
from typing import Any

import httpx2
from mcp import types as mcp_types
from mcp.client.session import ElicitationFnT
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError

from .mcp_bounded_client import MCPBoundedClient as Client
from .mcp_change_notifier import MCPToolChangeNotifier
from .mcp_connection_lease import MCPConnectionOwnershipChanged
from .mcp_log_redaction import protected_mcp_diagnostics
from .mcp_network import MCPBoundedTransport, MCPNetworkTransport

logger = logging.getLogger(__name__)


class MCPHttpConnection(MCPToolChangeNotifier):
    """Keep an SDK client alive in the task that owns its async context.

    The SDK's transport uses an AnyIO task group, so entering and exiting it
    from different tasks is invalid. A dedicated task owns the whole lifetime;
    callers can still issue concurrent requests through the client.
    """

    DEFAULT_REQUEST_TIMEOUT = 300.0
    MAX_HTTP_BODY_BYTES = 16 * 1024 * 1024

    def __init__(
        self,
        server_name: str,
        url: str,
        *,
        auth: Any = None,
        http_transport: httpx2.AsyncBaseTransport | None = None,
        startup_timeout: float = 30,
        elicitation_callback: ElicitationFnT | None = None,
    ):
        super().__init__()
        # The SDK can stop retrying an older GET event stream without exposing
        # its liveness to the client. Keep status conservative for that case.
        self._legacy_resource_stream_observable = False
        self.server_name = server_name
        self.url = url
        self.auth = auth
        self._http_transport = http_transport
        self._elicitation_callback = elicitation_callback
        self._startup_timeout = startup_timeout
        self._request_timeout = self.DEFAULT_REQUEST_TIMEOUT
        self._timeout_factory = asyncio.timeout
        self.initialized = False
        self.capabilities: list[str] = []
        self.protocol_version: str | None = None
        self.error_kind: str | None = None
        self._pending_requests: set[asyncio.Task[Any]] = set()
        self._client: Client | None = None
        self._task: asyncio.Task[None] | None = None
        self._ready: asyncio.Future[bool] | None = None
        self._stop = asyncio.Event()
        self._close_lock = asyncio.Lock()

    async def connect(self) -> bool:
        if self._task is not None:
            return self.initialized
        self._ready = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(
            self._run(), name=f"mcp_http:{self.server_name}"
        )
        try:
            return await asyncio.wait_for(
                asyncio.shield(self._ready), timeout=self._startup_timeout
            )
        except TimeoutError:
            await self.close()
            return False
        except asyncio.CancelledError:
            await self.close()
            raise

    async def initialize(self) -> bool:
        # Client.__aenter__ completes MCP negotiation before marking ready.
        return self.initialized

    async def _run(self) -> None:
        with protected_mcp_diagnostics():
            await self._run_protected()

    async def _run_protected(self) -> None:
        assert self._ready is not None

        async def observe(response: httpx2.Response) -> None:
            if response.request.url != httpx2.URL(self.url):
                return
            if response.status_code == 401 or (
                response.status_code == 403
                and "insufficient_scope" in response.headers.get("www-authenticate", "")
            ):
                self.error_kind = "auth_required"
            elif response.status_code < 400:
                self.error_kind = None

        try:
            async with httpx2.AsyncClient(
                auth=self.auth,
                follow_redirects=False,
                transport=MCPBoundedTransport(
                    self._http_transport or MCPNetworkTransport(self.url), self.MAX_HTTP_BODY_BYTES
                ),
                headers={"Accept-Encoding": "identity"},
                timeout=httpx2.Timeout(300, connect=30),
                event_hooks={"response": [observe]},
            ) as http:
                transport = streamable_http_client(self.url, http_client=http)
                async with Client(
                    transport, raise_exceptions=True, cache=None, message_handler=self._mcp_message_handler,
                    elicitation_callback=self._elicitation_callback,
                ) as client:
                    self._client = client
                    capabilities = client.session.server_capabilities
                    self.capabilities = [
                        name for name in ("tools", "resources", "prompts")
                        if capabilities is not None and getattr(capabilities, name, None) is not None
                    ]
                    self.protocol_version = client.session.protocol_version
                    await self._start_tools_subscription(client, self._startup_timeout)
                    self.initialized = True
                    if not self._ready.done():
                        self._ready.set_result(True)
                    try:
                        await self._stop.wait()
                    finally:
                        await self._close_resource_subscriptions()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if isinstance(exc, MCPConnectionOwnershipChanged) or (
                isinstance(exc, BaseExceptionGroup) and exc.subgroup(MCPConnectionOwnershipChanged) is not None
            ):
                self.error_kind = "connection_guard_changed"
            # Endpoint URLs, headers, and OAuth errors may contain credentials.
            logger.warning("Remote MCP connection failed")
            if not self._ready.done():
                self._ready.set_result(False)
        finally:
            self.initialized = False
            self._client = None
            if not self._ready.done():
                self._ready.set_result(False)

    async def list_tools(self) -> list[dict[str, Any]]:
        with protected_mcp_diagnostics():
            return await self._list_tools_protected()

    async def _list_tools_protected(self) -> list[dict[str, Any]]:
        if self._client is None or not self.initialized:
            return []
        capabilities = self._client.session.server_capabilities
        if capabilities is not None and capabilities.tools is None:
            return []
        task = asyncio.current_task()
        if task is not None:
            self._pending_requests.add(task)
        try:
            async with self._timeout_factory(self._request_timeout):
                tools: list[dict[str, Any]] = []
                cursor: str | None = None
                seen: set[str] = set()
                while True:
                    result = await self._client.list_tools(cursor=cursor)
                    tools.extend(
                        t.model_dump(by_alias=True, exclude_none=True) for t in result.tools
                    )
                    if len(tools) > 10000:
                        raise ValueError("Remote MCP server returned too many tools")
                    cursor = result.next_cursor
                    if cursor is None:
                        return tools
                    if cursor in seen or len(seen) >= 1000:
                        raise ValueError(
                            "Remote MCP server returned invalid tool pagination"
                        )
                    seen.add(cursor)
        finally:
            if task is not None:
                self._pending_requests.discard(task)

    async def call_tool(
        self, tool_name: str, arguments: dict[str, Any], timeout: float | None = None
    ) -> dict[str, Any]:
        with protected_mcp_diagnostics():
            return await self._call_tool_protected(tool_name, arguments, timeout)

    async def _call_tool_protected(
        self, tool_name: str, arguments: dict[str, Any], timeout: float | None
    ) -> dict[str, Any]:
        if self._client is None or not self.initialized:
            return {"error": "Server not initialized"}
        task = asyncio.current_task()
        if task is not None:
            self._pending_requests.add(task)
        try:
            with self._elicitation_operation():
                async with self._interaction_timeout(self._request_timeout if timeout is None else timeout):
                    sdk_timeout = timeout
                    if (timeout is not None and self._elicitation_callback is not None
                            and self.protocol_version != "2026-07-28"):
                        sdk_timeout = timeout + 120
                    try:
                        result = await self._client.call_tool(
                            tool_name, arguments, read_timeout_seconds=sdk_timeout
                        )
                    except MCPError as error:
                        if error.code == mcp_types.URL_ELICITATION_REQUIRED and self.protocol_version != "2026-07-28":
                            return await self._offer_required_url_interactions(error)
                        raise
            return result.model_dump(by_alias=True, exclude_none=True, exclude_unset=True)
        finally:
            if task is not None:
                self._pending_requests.discard(task)

    async def _list_primitives(self, method: str, result_field: str) -> list[dict[str, Any]]:
        """List all pages while bounding server-controlled cursors and results."""
        with protected_mcp_diagnostics():
            if self._client is None or not self.initialized:
                raise RuntimeError("MCP server is not connected")
            task = asyncio.current_task()
            if task is not None:
                self._pending_requests.add(task)
            try:
                async with self._timeout_factory(self._request_timeout):
                    items: list[dict[str, Any]] = []
                    cursor: str | None = None
                    seen: set[str] = set()
                    while True:
                        result = await getattr(self._client, method)(cursor=cursor)
                        items.extend(
                            item.model_dump(by_alias=True, exclude_none=True)
                            for item in getattr(result, result_field)
                        )
                        if len(items) > 10000:
                            raise ValueError("Remote MCP server returned too many entries")
                        cursor = result.next_cursor
                        if cursor is None:
                            return items
                        if cursor in seen or len(seen) >= 1000:
                            raise ValueError("Remote MCP server returned invalid pagination")
                        seen.add(cursor)
            finally:
                if task is not None:
                    self._pending_requests.discard(task)

    async def list_resources(self) -> list[dict[str, Any]]:
        return await self._list_primitives("list_resources", "resources")

    async def list_resource_templates(self) -> list[dict[str, Any]]:
        return await self._list_primitives("list_resource_templates", "resource_templates")

    async def list_prompts(self) -> list[dict[str, Any]]:
        return await self._list_primitives("list_prompts", "prompts")

    async def _get_primitive(self, method: str, *args: Any) -> dict[str, Any]:
        with protected_mcp_diagnostics():
            if self._client is None or not self.initialized:
                raise RuntimeError("MCP server is not connected")
            client = self._client
            task = asyncio.current_task()
            if task is not None:
                self._pending_requests.add(task)
            try:
                with self._elicitation_operation():
                    async with self._interaction_timeout(self._request_timeout):
                        if method == "read_resource":
                            await self._subscribe_resource_changes(client, args[0], min(self._startup_timeout, 10))
                            if self._tools_changed_closed or self._client is not client or not self.initialized:
                                raise RuntimeError("MCP server is not connected")
                        try:
                            result = await getattr(client, method)(*args)
                        except MCPError as error:
                            if (error.code == mcp_types.URL_ELICITATION_REQUIRED
                                    and self.protocol_version != "2026-07-28"):
                                return await self._offer_required_url_interactions(error)
                            raise
                return result.model_dump(by_alias=True, exclude_none=True)
            finally:
                if task is not None:
                    self._pending_requests.discard(task)

    async def read_resource(self, uri: str) -> dict[str, Any]:
        return await self._get_primitive("read_resource", uri)

    async def get_prompt(self, name: str, arguments: dict[str, str]) -> dict[str, Any]:
        return await self._get_primitive("get_prompt", name, arguments)

    async def close(self) -> None:
        self._stop_tools_changed()
        async with self._close_lock:
            task = self._task
            if task is None:
                return
            self._stop.set()
            if not self.initialized:
                task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                # Suppress cancellation of the owned task, not of this caller.
                caller = asyncio.current_task()
                if not task.cancelled() or (caller is not None and caller.cancelling()):
                    raise
            finally:
                self._task = None
