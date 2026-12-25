"""MCP SDK client over owned, bounded stdio streams."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from mcp import types as mcp_types
from mcp.client.session import ElicitationFnT
from mcp.shared.exceptions import MCPError

from .mcp_bounded_client import MCPBoundedClient as Client
from .mcp_change_notifier import MCPToolChangeNotifier
from .mcp_command import split_command
from .mcp_log_redaction import protected_mcp_diagnostics
from .mcp_stdio_transport import WRITE_STATE, MCPStdioTransport, MCPWriteState

logger = logging.getLogger(__name__)

_PART_OF = {"node": "Node.js", "npm": "Node.js", "npx": "Node.js", "bunx": "Bun", "uvx": "uv"}
_NO_PROGRAM = "Its settings do not name a program that Kollab can start."


def _contains_mcp_error(error: BaseException) -> bool:
    if isinstance(error, MCPError):
        # The SDK uses -32000 when the transport closes without a reply.
        return error.code != -32000
    if isinstance(error, BaseExceptionGroup):
        return any(_contains_mcp_error(item) for item in error.exceptions)
    return False


class MCPServerConnection(MCPToolChangeNotifier):
    """Connect one local process without forced termination or request replay."""

    DEFAULT_REQUEST_TIMEOUT = 300.0
    DEFAULT_STARTUP_TIMEOUT = 15.0
    MAX_MESSAGE_BYTES = 16 * 1024 * 1024

    def __init__(
        self,
        server_name: str,
        command: str,
        cwd: Path | None = None,
        extra_env: dict[str, str] | None = None,
        request_timeout: float = DEFAULT_REQUEST_TIMEOUT,
        startup_timeout: float = DEFAULT_STARTUP_TIMEOUT,
        elicitation_callback: ElicitationFnT | None = None,
    ):
        super().__init__()
        self.server_name = server_name
        self.command = command
        self.cwd = cwd
        self.extra_env = extra_env if extra_env is not None else {}
        self.request_timeout = request_timeout
        self.startup_timeout = startup_timeout
        self._elicitation_callback = elicitation_callback
        self.initialized = False
        self.capabilities: list[str] = []
        self.protocol_version: str | None = None
        self.error_kind: str | None = None
        self.start_error = ""
        self._program = ""
        self._client: Client | None = None
        self._transport: MCPStdioTransport | None = None
        self._task: asyncio.Task | None = None
        self._started: asyncio.Future | None = None
        self._ready: asyncio.Future | None = None
        self._stop = asyncio.Event()
        self._close_lock = asyncio.Lock()
        self._closing = False
        self._timeout_factory = asyncio.timeout
        self._pending_requests: set[asyncio.Task] = set()

    @property
    def process(self):
        return self._transport.process if self._transport else None

    async def connect(self) -> bool:
        if self._task is not None or self._closing:
            return False
        try:
            command = split_command(self.command)
        except ValueError:
            self.start_error = "Its command is cut off: a quote is not closed, or it ends with a backslash."
            return False
        if not command or not command[0].strip():
            self.start_error = _NO_PROGRAM
            return False
        self._program = command[0]
        self._transport = MCPStdioTransport(
            command, cwd=self.cwd, env={**os.environ, **self.extra_env}, max_message_bytes=self.MAX_MESSAGE_BYTES
        )
        loop = asyncio.get_running_loop()
        self._started, self._ready = loop.create_future(), loop.create_future()
        self._task = asyncio.create_task(self._run(), name=f"mcp_stdio:{self.server_name}")
        try:
            return await asyncio.wait_for(asyncio.shield(self._started), self.startup_timeout)
        except TimeoutError:
            self.error_kind = "startup_timeout"
            self.start_error = (
                f"It gave no answer when it started. Kollab waits up to {self.startup_timeout:g} seconds."
            )
            await self.close()
            return False
        except asyncio.CancelledError:
            await self.close()
            raise

    @asynccontextmanager
    async def _streams(self) -> AsyncIterator[tuple[Any, Any]]:
        assert self._transport and self._started
        try:
            async with self._transport.streams() as streams:
                if not self._started.done():
                    self._started.set_result(True)
                yield streams
        except Exception as error:
            if not self._started.done():
                self.start_error = self._start_failure(error)
            raise

    def _start_failure(self, error: Exception) -> str:
        if not isinstance(error, OSError):
            return "Its program could not be started."
        if self.cwd and error.filename == str(self.cwd):
            return "The folder it starts in is missing or cannot be opened."
        name = Path(self._program).name or self._program
        if isinstance(error, FileNotFoundError):
            part_of = f" {name} is part of {_PART_OF[name]}." if name in _PART_OF else ""
            return f"This computer is missing {name} or a program that it needs.{part_of}"
        if isinstance(error, PermissionError):
            return f"This computer does not let Kollab run the program {name}."
        return f"Its program could not be started: {(error.strerror or type(error).__name__).rstrip('.')}."

    async def _run(self) -> None:
        with protected_mcp_diagnostics():
            await self._run_protected()

    async def _run_protected(self) -> None:
        assert self._started and self._ready
        try:
            async with Client(
                self._streams(), raise_exceptions=True, cache=None, message_handler=self._mcp_message_handler,
                elicitation_callback=self._elicitation_callback,
            ) as client:
                self._client = client
                capabilities = client.session.server_capabilities
                self.capabilities = [
                    name for name in ("tools", "resources", "prompts")
                    if capabilities is not None and getattr(capabilities, name, None) is not None
                ]
                self.protocol_version = client.session.protocol_version
                await self._start_tools_subscription(client, self.startup_timeout)
                self.initialized = True
                self.error_kind = None
                if not self._ready.done():
                    self._ready.set_result(True)
                assert self._transport is not None
                stop = asyncio.create_task(self._stop.wait())
                ended = asyncio.create_task(self._transport.wait_output_closed())
                try:
                    await asyncio.wait((stop, ended), return_when=asyncio.FIRST_COMPLETED)
                finally:
                    stop.cancel()
                    ended.cancel()
                    await asyncio.gather(stop, ended, return_exceptions=True)
                    await self._close_resource_subscriptions()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            # Server messages and process diagnostics can contain secrets.
            self.error_kind = "connection_failed"
            if not self.start_error:
                process = self.process
                code = process.poll() if process else None
                if _contains_mcp_error(error):
                    self.start_error = "It answered the start with an error."
                elif code is not None:
                    self.start_error = f"It stopped while it was starting (exit code {code})."
                    if code == 127:
                        self.start_error += " Mostly that means that a program it needs is missing."
                else:
                    self.start_error = "It gave an answer that Kollab cannot read."
            logger.warning("MCP stdio connection failed")
        finally:
            self.initialized = False
            self._client = None
            if not self._started.done():
                self._started.set_result(False)
            if not self._ready.done():
                self._ready.set_result(False)

    async def initialize(self) -> bool:
        if self._ready is None:
            return False
        try:
            initialized = await asyncio.wait_for(asyncio.shield(self._ready), self.startup_timeout)
            if not initialized:
                await self.close()
            return initialized
        except TimeoutError:
            self.error_kind = "initialization_timeout"
            self.start_error = (
                f"It gave no answer when it started. Kollab waits up to {self.startup_timeout:g} seconds."
            )
            await self.close()
            return False
        except asyncio.CancelledError:
            await self.close()
            raise

    async def _list(self, method: str, field: str) -> list[dict[str, Any]]:
        with protected_mcp_diagnostics():
            return await self._list_protected(method, field)

    async def _list_protected(self, method: str, field: str) -> list[dict[str, Any]]:
        if self._client is None or not self.initialized:
            return []
        task = asyncio.current_task()
        if task is not None:
            self._pending_requests.add(task)
        try:
            values: list[dict[str, Any]] = []
            seen: set[str] = set()
            cursor = None
            while True:
                try:
                    async with asyncio.timeout(self.startup_timeout):
                        result = await getattr(self._client, method)(cursor=cursor)
                except MCPError as error:
                    if method == "list_tools" and error.error.code == -32601:
                        return []
                    raise
                values.extend(item.model_dump(by_alias=True, exclude_none=True) for item in getattr(result, field))
                if len(values) > 10000:
                    raise ValueError("MCP server returned too many entries")
                cursor = result.next_cursor
                if cursor is None:
                    return values
                if cursor in seen or len(seen) >= 1000:
                    raise ValueError("MCP server returned invalid pagination")
                seen.add(cursor)
        finally:
            if task is not None:
                self._pending_requests.discard(task)

    async def list_tools(self) -> list[dict[str, Any]]:
        if "tools" not in self.capabilities:
            return []
        return await self._list("list_tools", "tools")

    async def list_resources(self) -> list[dict[str, Any]]:
        return await self._list("list_resources", "resources")

    async def list_resource_templates(self) -> list[dict[str, Any]]:
        return await self._list("list_resource_templates", "resource_templates")

    async def list_prompts(self) -> list[dict[str, Any]]:
        return await self._list("list_prompts", "prompts")

    async def _get_primitive(self, method: str, *args: Any) -> dict[str, Any]:
        with protected_mcp_diagnostics():
            return await self._get_primitive_protected(method, *args)

    async def _get_primitive_protected(self, method: str, *args: Any) -> dict[str, Any]:
        if not self._client or not self.initialized:
            raise RuntimeError("MCP server is not connected")
        client = self._client
        task = asyncio.current_task()
        if task is not None:
            self._pending_requests.add(task)
        try:
            with self._elicitation_operation():
                async with self._interaction_timeout(self.request_timeout):
                    if method == "read_resource":
                        await self._subscribe_resource_changes(client, args[0], min(self.startup_timeout, 10))
                        if self._tools_changed_closed or self._client is not client or not self.initialized:
                            raise RuntimeError("MCP server is not connected")
                    try:
                        result = await getattr(client, method)(*args)
                    except MCPError as error:
                        if error.code == mcp_types.URL_ELICITATION_REQUIRED and self.protocol_version != "2026-07-28":
                            return await self._offer_required_url_interactions(error)
                        raise
            return result.model_dump(by_alias=True, exclude_none=True)
        except TimeoutError:
            try:
                await self.close()
            except RuntimeError:
                raise TimeoutError("MCP request timed out; the server process is still running") from None
            raise TimeoutError("MCP request timed out") from None
        except asyncio.CancelledError:
            try:
                await self.close()
            except RuntimeError:
                logger.warning("MCP server did not stop after cancellation")
            raise
        finally:
            if task is not None:
                self._pending_requests.discard(task)

    async def read_resource(self, uri: str) -> dict[str, Any]:
        return await self._get_primitive("read_resource", uri)

    async def get_prompt(self, name: str, arguments: dict[str, str]) -> dict[str, Any]:
        return await self._get_primitive("get_prompt", name, arguments)

    async def call_tool(self, name: str, arguments: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        with protected_mcp_diagnostics():
            return await self._call_tool_protected(name, arguments, timeout)

    async def _call_tool_protected(self, name: str, arguments: dict[str, Any], timeout: float | None) -> dict[str, Any]:
        if not self._client or not self.initialized:
            return {"error": "Server not initialized"}
        task = asyncio.current_task()
        if task is not None:
            self._pending_requests.add(task)
        state = MCPWriteState()
        token = WRITE_STATE.set(state)
        try:
            with self._elicitation_operation():
                async with self._interaction_timeout(self.request_timeout if timeout is None else timeout):
                    try:
                        result = await self._client.call_tool(name, arguments)
                    except MCPError as error:
                        if error.code == mcp_types.URL_ELICITATION_REQUIRED and self.protocol_version != "2026-07-28":
                            return await self._offer_required_url_interactions(error)
                        raise
            return result.model_dump(by_alias=True, exclude_none=True, exclude_unset=True)
        except TimeoutError:
            shutdown_failed = False
            try:
                await self.close()
            except RuntimeError:
                shutdown_failed = True
            detail = "the outcome may be unknown" if state.started.is_set() else "the request was not written"
            suffix = "; the server process is still running" if shutdown_failed else ""
            return {"error": f"MCP request timed out; {detail}{suffix}"}
        except asyncio.CancelledError:
            try:
                await self.close()
            except RuntimeError:
                logger.warning("MCP server did not stop after cancellation")
            raise
        except Exception:
            if self._closing or (self._transport and self._transport.output_closed.is_set()):
                shutdown_failed = False
                try:
                    await self.close()
                except RuntimeError:
                    shutdown_failed = True
                detail = "the outcome may be unknown" if state.started.is_set() else "the request was not written"
                suffix = "; the server process is still running" if shutdown_failed else ""
                return {"error": f"MCP request interrupted; {detail}{suffix}"}
            return {"error": "MCP tool call failed"}
        finally:
            WRITE_STATE.reset(token)
            if task is not None:
                self._pending_requests.discard(task)

    async def close(self) -> None:
        self._stop_tools_changed()
        async with self._close_lock:
            task = self._task
            if task is None:
                if (
                    self._transport and self._transport.shutdown_incomplete
                    and self.process and self.process.poll() is None
                ):
                    raise RuntimeError("MCP server did not stop; its process is still running")
                return
            self._closing = True
            self._stop.set()
            if not self.initialized:
                task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                caller = asyncio.current_task()
                if not task.cancelled() or (caller is not None and caller.cancelling()):
                    raise
            finally:
                self._task = None
            if (
                self._transport and self._transport.shutdown_incomplete
                and self.process and self.process.poll() is None
            ):
                raise RuntimeError("MCP server did not stop; its process is still running")
