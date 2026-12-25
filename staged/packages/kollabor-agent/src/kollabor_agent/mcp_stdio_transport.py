"""Bounded owned-process streams for the MCP SDK's stdio transport."""

import asyncio
import contextvars
import json
import os
import queue
import subprocess
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

import anyio
import mcp.types as types
from mcp.shared.message import SessionMessage

_STALLED: set[subprocess.Popen] = set()
_STALLED_LOCK = threading.Lock()
_MAX_STALLED = 32
_EOF = object()


def _valid_envelope(message: Any) -> bool:
    """Validate the envelope before the SDK's permissive union parser."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return False
    if "id" in message and not (isinstance(message["id"], str) or type(message["id"]) is int):
        return False
    if "method" in message:
        return (
            isinstance(message["method"], str)
            and ("params" not in message or isinstance(message["params"], (dict, list)))
            and "result" not in message and "error" not in message
        )
    if "id" not in message or ("result" in message) == ("error" in message):
        return False
    if "error" in message:
        error = message["error"]
        return (
            isinstance(error, dict) and type(error.get("code")) is int
            and isinstance(error.get("message"), str)
        )
    return True


def _invalid_constant(_value: str) -> None:
    raise ValueError("Invalid JSON constant")


class MCPWriteState:
    def __init__(self):
        self.started = threading.Event()
        self.cancelled = threading.Event()


WRITE_STATE: contextvars.ContextVar[MCPWriteState | None] = contextvars.ContextVar(
    "mcp_stdio_write_state", default=None
)


def _finish_future(future: asyncio.Future, error: Exception | None) -> None:
    if not future.done():
        if error is None:
            future.set_result(None)
        else:
            future.set_exception(error)


class _WriteStream(anyio.abc.ObjectSendStream[SessionMessage]):
    def __init__(self, transport: "MCPStdioTransport"):
        self._transport = transport
        self._lock = asyncio.Lock()
        self._closed = False

    async def send(self, envelope: SessionMessage) -> None:
        async with self._lock:
            if self._closed or self._transport._stopping.is_set():
                raise anyio.ClosedResourceError
            data = (envelope.message.model_dump_json(by_alias=True, exclude_unset=True) + "\n").encode()
            if len(data) > self._transport.max_message_bytes:
                raise ValueError("MCP client message exceeded the size limit")
            future = self._transport._loop.create_future()
            message = envelope.message
            state = (
                WRITE_STATE.get()
                if isinstance(message, types.JSONRPCRequest) and message.method == "tools/call"
                else None
            ) or MCPWriteState()
            self._transport._writes.put_nowait((data, future, state))
            try:
                await future
            except asyncio.CancelledError:
                state.cancelled.set()
                raise

    async def aclose(self) -> None:
        self._closed = True


class MCPStdioTransport:
    """Own one subprocess without escalating to forced termination.

    Blocking pipe and reaping operations run in daemon threads, so a child that
    ignores shutdown cannot prevent the application from exiting. Every frame
    and both inter-thread queues are bounded. Unresponsive children stay in a
    registry until their reaper observes an exit; new starts are refused once
    that registry reaches its limit.
    """

    def __init__(
        self,
        command: list[str],
        *,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        shutdown_timeout: float = 5,
        max_message_bytes: int = 16 * 1024 * 1024,
    ):
        self.command = command
        self.cwd = cwd
        self.env = env
        self.shutdown_timeout = shutdown_timeout
        self.max_message_bytes = max_message_bytes
        self.process: subprocess.Popen | None = None
        self.shutdown_incomplete = False
        self.diagnostic_bytes = 0
        self.output_closed = threading.Event()
        self._stopping = threading.Event()
        self._read_permit = threading.Semaphore(1)
        self._writes: queue.Queue = queue.Queue(maxsize=1)
        self._threads: list[threading.Thread] = []

    def _post(self, callback: Any, *args: Any) -> None:
        try:
            self._loop.call_soon_threadsafe(callback, *args)
        except RuntimeError:
            # A retained child can outlive the event loop that launched it.
            pass

    def _publish(self, value: Any) -> bool:
        self._read_permit.acquire()
        if self._stopping.is_set():
            return False
        self._post(self._incoming.put_nowait, value)
        return True

    def _mark_output_closed(self) -> None:
        self.output_closed.set()
        self._post(self._output_ended.set)

    async def wait_output_closed(self) -> None:
        await self._output_ended.wait()

    def _read(self) -> None:
        assert self.process and self.process.stdout
        try:
            while not self._stopping.is_set():
                line = self.process.stdout.readline(self.max_message_bytes + 1)
                if not line:
                    self._mark_output_closed()
                    self._publish(_EOF)
                    return
                if len(line) > self.max_message_bytes:
                    self._mark_output_closed()
                    self._publish(ValueError("MCP server message exceeded the size limit"))
                    return
                if not line.endswith(b"\n"):
                    self._mark_output_closed()
                    self._publish(ValueError("MCP server sent a truncated message"))
                    return
                try:
                    envelope = json.loads(line, parse_constant=_invalid_constant)
                    if not _valid_envelope(envelope):
                        raise ValueError("Invalid JSON-RPC envelope")
                    message = SessionMessage(types.jsonrpc_message_adapter.validate_json(line))
                except Exception:
                    message = ValueError("MCP server sent an invalid message")
                if not self._publish(message):
                    return
        except (OSError, ValueError):
            self._mark_output_closed()
            if not self._stopping.is_set():
                self._publish(ConnectionError("MCP server output closed"))
        finally:
            self._mark_output_closed()
            try:
                self.process.stdout.close()
            except OSError:
                pass

    def _write(self) -> None:
        assert self.process and self.process.stdin
        try:
            while True:
                item = self._writes.get()
                if item is None:
                    return
                data, future, state = item
                if self._stopping.is_set() or state.cancelled.is_set():
                    self._post(_finish_future, future, ConnectionError("MCP server input is closing"))
                    continue
                try:
                    # Mark before the OS write; a concurrent cancellation then
                    # conservatively reports an unknown outcome.
                    state.started.set()
                    if state.cancelled.is_set():
                        self._post(_finish_future, future, ConnectionError("MCP server input is closing"))
                        continue
                    self.process.stdin.write(data)
                    self.process.stdin.flush()
                except (OSError, ValueError):
                    self._post(_finish_future, future, ConnectionError("MCP server input closed"))
                    return
                self._post(_finish_future, future, None)
        finally:
            try:
                self.process.stdin.close()
            except (OSError, ValueError):
                pass

    def _drain(self) -> None:
        assert self.process and self.process.stderr
        try:
            while data := self.process.stderr.read(8192):
                self.diagnostic_bytes += len(data)
        except (OSError, ValueError):
            pass
        finally:
            try:
                self.process.stderr.close()
            except OSError:
                pass

    def _reap(self) -> None:
        assert self.process
        self.process.wait()
        with _STALLED_LOCK:
            _STALLED.discard(self.process)
        self._post(_finish_future, self._done, None)

    def _poll_after_start_failure(self) -> None:
        """Reap a child if the reaper thread itself could not be started."""
        assert self.process
        if self.process.poll() is None:
            self._loop.call_later(0.25, self._poll_after_start_failure)
            return
        with _STALLED_LOCK:
            _STALLED.discard(self.process)
        _finish_future(self._done, None)

    def _start(self) -> None:
        with _STALLED_LOCK:
            if len(_STALLED) >= _MAX_STALLED:
                raise RuntimeError("Too many MCP server processes did not stop")
        self._loop = asyncio.get_running_loop()
        self._incoming: asyncio.Queue = asyncio.Queue(maxsize=1)
        self._done = self._loop.create_future()
        self._output_ended = asyncio.Event()
        self.process = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(self.cwd) if self.cwd else None,
            env=self.env,
        )
        started: set[str] = set()
        try:
            for target in (self._reap, self._read, self._write, self._drain):
                thread = threading.Thread(target=target, daemon=True)
                thread.start()
                self._threads.append(thread)
                started.add(target.__name__)
        except BaseException:
            # No requests have been submitted. Close stdin and request only an
            # ordinary POSIX termination; never escalate on resource exhaustion.
            self._stopping.set()
            self._read_permit.release()
            if "_write" in started:
                self._writes.put_nowait(None)
            elif self.process.stdin:
                try:
                    self.process.stdin.close()
                except OSError:
                    pass
            if os.name == "posix" and self.process.poll() is None:
                try:
                    self.process.terminate()
                except OSError:
                    pass
            with _STALLED_LOCK:
                if self.process.poll() is None:
                    _STALLED.add(self.process)
            if "_read" not in started and self.process.stdout:
                self.process.stdout.close()
            if "_drain" not in started and self.process.stderr:
                self.process.stderr.close()
            if "_reap" not in started:
                self._loop.call_soon(self._poll_after_start_failure)
            raise

    async def _shutdown(self, reader: asyncio.Task, outgoing: _WriteStream, incoming: Any) -> None:
        assert self.process
        await outgoing.aclose()
        self._stopping.set()
        self._read_permit.release()
        try:
            pending = self._writes.get_nowait()
        except queue.Empty:
            pending = None
        if pending is not None:
            _finish_future(pending[1], ConnectionError("MCP server input is closing"))
        self._writes.put_nowait(None)
        try:
            await asyncio.wait_for(asyncio.shield(self._done), timeout=self.shutdown_timeout)
        except TimeoutError:
            # On Windows terminate() uses a forced OS operation; do not use it.
            if os.name == "posix" and self.process.poll() is None:
                try:
                    self.process.terminate()
                except OSError:
                    pass
            try:
                await asyncio.wait_for(asyncio.shield(self._done), timeout=self.shutdown_timeout)
            except TimeoutError:
                with _STALLED_LOCK:
                    if self.process.poll() is None:
                        _STALLED.add(self.process)
                        self.shutdown_incomplete = True
        reader.cancel()
        await asyncio.gather(reader, return_exceptions=True)
        await incoming.aclose()

    @asynccontextmanager
    async def streams(self) -> AsyncIterator[tuple[Any, Any]]:
        self._start()
        incoming_send, incoming_recv = anyio.create_memory_object_stream(0)
        outgoing_send = _WriteStream(self)

        async def read() -> None:
            async with incoming_send:
                while True:
                    value = await self._incoming.get()
                    try:
                        if value is _EOF:
                            return
                        await incoming_send.send(value)
                    finally:
                        self._read_permit.release()

        reader = asyncio.create_task(read())
        try:
            yield incoming_recv, outgoing_send
        finally:
            cleanup = asyncio.create_task(self._shutdown(reader, outgoing_send, incoming_recv))
            interrupted = False
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    interrupted = True
            await cleanup
            if interrupted:
                raise asyncio.CancelledError
