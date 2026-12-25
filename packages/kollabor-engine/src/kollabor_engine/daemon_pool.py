"""Daemon pool - one headless kollab process per engine session.

The engine used to run its own turn loop (``turn_runner.py``) over the shared
``kollabor_ai`` / ``kollabor_agent`` packages. That was a second implementation
of a loop the terminal client already had, with none of its features: no
plugins, no XML tag pipeline, no vault, no compaction, no conversation log.

Instead each session now owns a real ``kollab --detached`` daemon - the exact
process the terminal client forks - and the engine talks to it the same way an
attach client does:

  * one unix socket carries both directions
  * ``{"action": "rpc_request"}`` frames drive ``state.*`` methods
  * ``{"action": "rpc_reply"}`` frames resolve those calls
  * everything else on the wire is a display event, which the pool fans out to
    SSE subscribers

The daemon publishes structured ``token`` / ``tool_start`` / ``tool_result`` /
``turn_complete`` events alongside its ANSI ``output`` events (see
``kollabor_tui.display_tap.publish_semantic``), so the engine can serve a turn
without parsing escape codes.

One process per session is not a cost we chose - it is the shape the terminal
stack already enforces. Hub presence is keyed to a PID, the terminal state is a
module singleton, and a daemon owns its stdio outright. Sharing one process
across sessions would mean sharing one hub identity between browser tabs.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import random
import re
import signal
import subprocess
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import psutil

from . import sse
from .folders import agents_in_folder
from .hub_bridge import HubBridge
from .session_context import PHONE_STREAM_REVOKED, SessionReadContext


def _pid_start_time(pid: int) -> Optional[float]:
    if pid <= 0:
        return None
    try:
        process = psutil.Process(pid)
        if not process.is_running() or process.status() == psutil.STATUS_ZOMBIE:
            return None
        return float(process.create_time())
    except psutil.Error:
        return None


def _pid_matches_start_time(pid: int, started_at: Optional[float]) -> bool:
    if pid <= 0 or started_at is None:
        return False
    try:
        process = psutil.Process(pid)
        return (
            process.is_running()
            and process.status() != psutil.STATUS_ZOMBIE
            and math.isclose(
                float(process.create_time()), float(started_at), rel_tol=0.0, abs_tol=0.02
            )
        )
    except psutil.Error:
        return False



logger = logging.getLogger(__name__)

# How long to wait for a freshly spawned daemon to publish its hub socket.
# Plugin discovery plus the hub join dominate this; a cold start on a laptop is
# a few seconds, so the ceiling is generous rather than tight.
SPAWN_TIMEOUT_SECONDS = 45.0
# An agent on another device answers over the relay, where its replies wait
# behind the attach stream's frame budget: give its state calls longer (#880).
REMOTE_STATE_TIMEOUT_SECONDS = 60.0


# Events the daemon publishes for terminal windows only. Most are rendered ANSI
# rather than structured data: web clients cannot use them, and forwarding them
# would double every message. ``daemon_restarting`` tells a window a restart in
# place is coming so it waits and attaches again (#968); the pool reattaches by
# itself and its chats say it their own way. The pool drops them at the boundary.
_TERMINAL_ONLY_EVENT_TYPES = frozenset(
    {"output", "active_area", "heartbeat", "clear", "daemon_restarting"}
)

# The start of an ``rpc_reply`` frame as the daemon writes it (RpcResponse.to_wire).
_REPLY_HEAD = re.compile(rb'\{"action":\s*"rpc_reply",\s*"request_id":\s*"([^"\\]+)"')
# The start of a display event: the tap publishes "type" as its first key.
_TYPE_HEAD = re.compile(rb'\{"type":\s*"([^"\\]+)"')
# DisplayTap adds seq last, so an oversized frame's seq is in its tail.
_SEQ_FIELD = re.compile(rb'"seq":\s*(\d+)')


class DaemonEventQueue(asyncio.Queue):
    """One subscriber's bounded event queue and constant-size loss metadata.

    Existing consumers still receive the original event dictionaries in FIFO
    order. A consumer that owns a long-lived handover can inspect the counters
    to avoid mistaking a dropped terminal event for a successful turn.
    """

    def __init__(self, maxsize: int = 1000) -> None:
        super().__init__(maxsize=maxsize)
        self.dropped_count = 0
        self.first_dropped_seq: Optional[int] = None
        self.last_dropped_seq: Optional[int] = None
        self.dropped_terminal = False
        self.dropped_permission = False
        self.revoked = False

    def note_drop(self, event: Any) -> None:
        """Record a lost frame without retaining payloads or changing the queue."""
        self.dropped_count += 1
        if not isinstance(event, dict):
            return
        seq = event.get("seq")
        if isinstance(seq, int):
            if self.first_dropped_seq is None:
                self.first_dropped_seq = seq
            self.last_dropped_seq = seq
        event_type = event.get("type")
        self.dropped_terminal = self.dropped_terminal or event_type in {
            "turn_complete", "daemon_closed"
        }
        self.dropped_permission = self.dropped_permission or event_type in {
            "permission_request", "permission_granted", "permission_denied",
            "permission_cancelled",
        }

    def mark_revoked(self) -> None:
        """Apply the existing privacy purge and make revocation authoritative."""
        self.revoked = True
        while not self.empty():
            self.get_nowait()
        self.put_nowait(PHONE_STREAM_REVOKED)


def _open_brackets(text: str) -> int:
    """Brackets opened minus closed in JSON text, outside its strings."""
    level, i = 0, 0
    while i < len(text):
        c = text[i]
        if c == '"':
            i += 1
            while i < len(text) and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c in "{[":
            level += 1
        elif c in "}]":
            level -= 1
        i += 1
    return level


def _frame_field(head: bytes, tail: bytes, key: str) -> Any:
    """A top-level field of an oversized frame from its head or tail; None when neither holds it whole.

    A tool's input or output can hold a key of the same name (#543). The head
    starts the frame and the tail ends it, so a top-level field has one bracket
    open before it in the head, or one more closed than opened after it in the tail.
    """
    for chunk, at_start in ((head, True), (tail, False)):
        text = chunk.decode(errors="replace")
        for found in re.finditer(f'"{key}":\\s*', text):
            try:  # the JSON value as written: an escaped 'old\"id' stays whole
                value, end = json.JSONDecoder().raw_decode(text, found.end())
            except ValueError:
                continue  # cut off at the 4 KB edge
            if (_open_brackets(text[:found.start()]) == 1 if at_start
                    else _open_brackets(text[end:]) == -1):
                return value
    return None


def _frame_request(head: bytes, tail: bytes) -> Dict[str, Any]:
    """The requests an oversized frame names, as the fields to tag what replaces it with."""
    named: Dict[str, Any] = {}
    request_id = _frame_field(head, tail, "request_id")
    if isinstance(request_id, str) and request_id:
        named["request_id"] = request_id
    request_ids = _frame_field(head, tail, "request_ids")  # a chat turn's (#551)
    if isinstance(request_ids, list) and request_ids:
        named["request_ids"] = request_ids
    return named


def _normalize_event(event: Dict[str, Any]) -> Dict[str, Any]:
    """Reshape a daemon display event into the engine's documented SSE shape.

    The daemon's permission prompt arrives as
    ``{"type": "permission_request", "details": {...}}`` because that is what
    the terminal attach client renders. ``kollabor_engine.sse`` defines the
    flat shape API clients consume, so flatten it here rather than making every
    client learn a second layout.
    """
    if event.get("type") != "permission_request":
        return event

    details = event.get("details")
    if not isinstance(details, dict):
        return event

    tool_type = details.get("tool_type", "unknown")
    # `tool_name` is empty for terminal tools - the command is the useful label.
    tool_name = details.get("tool_name") or ""
    if not tool_name:
        command = details.get("command", "")
        file_path = details.get("file_path", "")
        tool_name = (
            f"{tool_type}: {command}"
            if command
            else f"{tool_type}: {file_path}" if file_path else tool_type
        )

    flat = {
        "type": "permission_request",
        "tool_id": details.get("tool_id", ""),
        "tool_name": tool_name,
        "tool_type": tool_type,
        "input": {
            k: v
            for k, v in details.items()
            if k in ("command", "file_path", "server_name", "content_preview")
        },
        "risk_level": str(details.get("risk_level", "unknown")).lower(),
        "risk_reason": details.get("risk_reason", ""),
        "details": details,
    }
    if isinstance(details.get("permission_id"), str) and details["permission_id"]:
        flat["permission_id"] = details["permission_id"]
    for key in ("ts", "session_id", "request_id", "request_ids", "turn_id", "input_source", "generation"):
        if key in event:
            flat[key] = event[key]
    return flat


class DaemonHandle:
    """One headless kollab daemon, plus the socket the engine drives it over."""

    def __init__(
        self, session_id: str, identity: str, launcher: Optional[subprocess.Popen]
    ):
        self.session_id = session_id
        self.identity = identity
        self.agent_name: str = ""
        # `kollab --detached` double-forks: the process we spawned is only a
        # launcher and exits 0 as soon as the real daemon is detached. The pid
        # that matters comes from hub presence, once the daemon publishes it.
        # None for an agent this pool attached to but did not start
        # (DaemonPool.adopt): closing that handle detaches and never signals it.
        self.launcher = launcher
        # Process-kill authority is independent of the launcher object. A daemon
        # reowned from a WebUI manifest has no Popen launcher, but this engine
        # is now responsible for stopping that same PID on explicit Delete.
        self.owned = launcher is not None
        self.webui_owned = False
        self.pid: int = 0
        # State-call budget; None is RemoteStateService.DEFAULT_TIMEOUT (#880).
        self.state_timeout: Optional[float] = None

        self.process_started_at: Optional[float] = None
        # Folder a spawned daemon runs in (its presence ``project``). Gem names
        # repeat across folders, so finding it by identity alone can return
        # another folder's agent.
        self.project: str = ""
        self.socket_path: str = ""
        self.created_at = time.time()

        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._read_task: Optional[asyncio.Task] = None
        self._subscribers: Set[asyncio.Queue] = set()
        self._terminal_subscribers: Dict[str, Set[asyncio.Queue]] = {}
        self._terminal_history: Dict[str, deque[Dict[str, Any]]] = {}
        self._terminal_history_overflow: Set[str] = set()

        self._subscriber_contexts: Dict[asyncio.Queue, SessionReadContext] = {}
        self._closed = False
        self._transport_closed = False
        self._connecting = False
        self._connected_at: Optional[float] = None
        self._consecutive_short_sessions = 0
        self.startup_error: str = ""
        # The daemon replays its recent events on every attach. After a reattach
        # the ones already passed on are dropped by their seq, or the last turn's
        # turn_complete would end the stream of the turn now running (#541). A
        # daemon image has one tap, so seq only grows while that image lives.
        # /restart execs the daemon in place (same pid, same socket) and the new
        # image counts from 1 again; its attach_ack names it by agent_id, and a
        # different one starts the fence over (#968).
        self._last_seq: Optional[int] = None
        self._daemon_image: Optional[str] = None
        # A cancelled turn's tool may ignore the stop signal and report
        # afterwards. Its late result still flows (the transcript mirror
        # follows it) but carries `cancelled: true`, so no gem reads it as a
        # live turn. Only tools running at the cancel are marked: the next
        # turn, whatever starts it (a client, a hub message, a goal), never is.
        self._running_tools: Set[str] = set()
        self._cancelled_tools: Set[str] = set()

        self.rpc: Any = None
        self.state: Any = None

    # === lifecycle ===

    async def connect(self, socket_path: str, *, timeout: float = 10.0) -> None:
        """Attach to the daemon's socket and start pumping its event stream."""
        from kollabor.state import RemoteStateService
        from kollabor_rpc import RpcClient, open_unix_connection_with_large_buffer

        if self._closed:
            raise RuntimeError("cannot attach a closed daemon handle")
        if self._connecting or (
            self._read_task is not None
            and not self._read_task.done()
            and self._read_task is not asyncio.current_task()
        ):
            raise RuntimeError("daemon handle already has an active attach")

        # An attempt owns its socket until the entire transport is ready. Close
        # and failed/reentrant attaches must never replace that attempt's writer.
        self._connecting = True
        writer = None
        rpc = None
        try:
            if os.name == "nt":
                # An endpoint file naming a loopback port; local_ipc checks it is ours
                # and runs the handshake (#268).
                from kollabor_config import local_ipc
                from kollabor_rpc.transport import LARGE_BUFFER_LIMIT

                try:
                    reader, writer = await local_ipc.connect(
                        socket_path, limit=LARGE_BUFFER_LIMIT
                    )
                except (ConnectionError, TimeoutError, PermissionError) as exc:
                    # The spawn loop retries while the endpoint is starting.
                    raise ConnectionRefusedError(str(exc)) from exc
            else:
                reader, writer = await open_unix_connection_with_large_buffer(
                    socket_path
                )

            request = (
                json.dumps(
                    {
                        "action": "attach",
                        "mode": "interactive",
                        # The daemon keys subscribers by this id: two engines
                        # attached to one agent must not replace each other.
                        "client_id": f"engine-{os.getpid()}-{self.session_id}",
                    }
                )
                + "\n"
            )
            writer.write(request.encode())
            await writer.drain()

            ack_line = await asyncio.wait_for(reader.readline(), timeout=timeout)
            if not ack_line:
                raise RuntimeError(f"daemon {self.identity} closed during attach")
            ack = json.loads(ack_line.decode().strip())
            if ack.get("type") != "attach_ack":
                raise RuntimeError(
                    f"daemon {self.identity} refused attach: {ack.get('msg', ack)}"
                )
            rpc = RpcClient(writer)
            image = ack.get("agent_id")
            state = RemoteStateService(rpc_client=rpc, timeout=self.state_timeout, daemon_image=image)
            if self._closed:
                raise RuntimeError("daemon handle closed during attach")

            if image != self._daemon_image:
                self._last_seq = None  # a new daemon image starts its seq over
                self._daemon_image = image

            # No await between the closed check and transferring ownership to
            # the reader task. It owns cleanup on every terminal exit below.
            self.socket_path = socket_path
            self._reader, self._writer = reader, writer
            self.rpc, self.state = rpc, state
            self._connected_at = time.monotonic()
            self._read_task = asyncio.create_task(
                self._read_loop(), name=f"daemon-read-{self.session_id}"
            )
            writer = None
        finally:
            self._connecting = False
            if writer is not None:
                if rpc is not None:
                    rpc.close()
                await self._close_writer(writer)
        logger.info(
            "engine session %s attached to daemon %s (pid %s)",
            self.session_id,
            self.identity,
            self.pid,
        )

    async def _read_loop(self) -> None:
        """Split the socket into RPC replies and display events."""
        reattached = False
        try:
            reattached = await self._pump_events()
        finally:
            if not reattached:
                self._closed = True
                if self.rpc is not None:
                    self.rpc.close()
                try:
                    await self._close_writer()
                finally:
                    self._transport_closed = True
                    self._fan_out({"type": "daemon_closed", "session_id": self.session_id})
                    self._fan_out_terminal_all(
                        {"type": "daemon_closed", "session_id": self.session_id}
                    )

    async def _pump_events(self) -> bool:
        """Return True only after ownership transfers to a new reader task."""
        assert self._reader is not None
        try:
            while True:
                line = await self._read_line()
                if not line:
                    break
                try:
                    message = json.loads(line.decode().strip())
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue

                if message.get("action") == "rpc_reply":
                    if self.rpc is not None:
                        self.rpc.on_reply(message)
                    continue

                seq = message.get("seq")
                if isinstance(seq, int):
                    if self._last_seq is not None and seq <= self._last_seq:
                        continue  # replayed on a reattach, already passed on
                    self._last_seq = seq

                if message.get("type") in _TERMINAL_ONLY_EVENT_TYPES:
                    continue
                if message.get("type") in {"terminal_output", "terminal_exit"}:
                    link = message.get("link")
                    if isinstance(link, str):
                        self._fan_out_terminal(link, message)
                    continue

                if message.get("type") == "error" and message.get("phase") == "startup":
                    self.startup_error = str(message.get("message") or "ACP startup failed")
                self._fan_out(_normalize_event(message))
        except asyncio.CancelledError:
            raise
        except Exception as e:  # any read failure takes the reattach path below
            logger.info("daemon %s stream closed: %s", self.identity, e)
        else:
            logger.info("daemon %s closed the stream", self.identity)
        if self._connected_at is not None:
            if time.monotonic() - self._connected_at >= 5.0:
                self._consecutive_short_sessions = 0
            else:
                self._consecutive_short_sessions += 1
            self._connected_at = None
        # A live local daemon that dropped us (its hub socket was re-created) takes
        # us back on the same path; without this every later call is a
        # BrokenPipeError until the engine restarts.
        if not self._closed and self.socket_path and self.pid and await self._is_alive():
            if await self._reattach():
                return True
        return False

    async def _read_line(self) -> bytes:
        """The next line from the daemon; ``b""`` once the stream ends.

        A line over the reader's limit (the daemon allows larger ones) is
        skipped and the session stays: reattaching would only meet it again.
        An ``rpc_reply`` among them fails its call now with that reason,
        rather than a timeout with no cause (#541, #544).
        """
        assert self._reader is not None
        while True:
            try:
                return await self._reader.readuntil(b"\n")
            except asyncio.IncompleteReadError as e:
                return e.partial
            except asyncio.LimitOverrunError as e:
                head = await self._reader.readexactly(min(e.consumed, 4096))
                skipped, tail = await self._skip_rest_of_line()
                size = len(head) + skipped
                reply = _REPLY_HEAD.match(head)
                if reply is None or self.rpc is None:
                    kind = _TYPE_HEAD.match(head)
                    etype = kind.group(1).decode(errors="replace") if kind else "unknown"
                    logger.warning(
                        "dropped an oversized %s frame (%d bytes) from daemon %s",
                        etype, size, self.identity,
                    )
                    if self._replayed(tail) or etype in _TERMINAL_ONLY_EVENT_TYPES:
                        continue  # passed on before a reattach, or terminal-only
                    # Say so in the chat (a silently missing tool result reads as
                    # a complete reply), to the request the frame names: an old
                    # turn's frame replayed on reattach must fail no other (#543).
                    named = _frame_request(head, tail)
                    self._fan_out({**sse.error(
                        self.session_id,
                        "frame_too_large",
                        "The agent's turn ended, but its last update was over the engine's frame"
                        " limit and was dropped." if etype == "turn_complete" else
                        "An update from the agent was over the engine's frame limit and was"
                        " dropped; this reply is incomplete.",
                    ), **named})
                    if etype == "turn_complete":
                        # The turn did end: without a completion its chat waits for good.
                        self._fan_out({"type": "turn_complete", "stop_reason": "error", **named})
                    continue
                logger.warning(
                    "dropped an oversized rpc reply (%d bytes) from daemon %s "
                    "for method %s request_id=%s",
                    size,
                    self.identity,
                    self.rpc.method_for_request(reply.group(1).decode(errors="replace"))
                    or "unknown",
                    reply.group(1).decode(errors="replace"),
                )
                self.rpc.on_reply({
                    "action": "rpc_reply",
                    "request_id": reply.group(1).decode(errors="replace"),
                    "error": "reply over the engine's frame limit",
                })

    async def _skip_rest_of_line(self) -> tuple[int, bytes]:
        """Read past the rest of an oversized line: the bytes skipped and their last 4 KB."""
        assert self._reader is not None
        skipped, tail = 0, b""
        while True:
            try:
                chunk = await self._reader.readuntil(b"\n")
            except asyncio.LimitOverrunError as e:
                chunk = await self._reader.readexactly(e.consumed)
                skipped, tail = skipped + len(chunk), (tail + chunk)[-4096:]
                continue
            except asyncio.IncompleteReadError as e:
                chunk = e.partial  # the stream ended inside the frame; the next read sees it
            return skipped + len(chunk), (tail + chunk)[-4096:]

    def _replayed(self, tail: bytes) -> bool:
        """The seq fence for a dropped frame: True if a reattach sent it again (#543)."""
        found = list(_SEQ_FIELD.finditer(tail))
        if not found:
            return False
        seq = int(found[-1].group(1))
        if self._last_seq is not None and seq <= self._last_seq:
            return True
        self._last_seq = seq
        return False

    async def _reattach(
        self, attempts: int = 20, delay: float = 0.5, slow_delay: float = 5.0
    ) -> bool:
        """Attach again to the same socket. True once a new read loop runs.

        A daemon that stays alive is retried for as long as it lives: ``attempts``
        tries before a warning, with a delay capped at ``slow_delay``. Giving up while it
        lived left a handle whose every call failed "client closed" until the
        engine restarted (#541). False only once the handle closes or the
        daemon dies.
        """
        if self.rpc is not None:
            self.rpc.close()  # pending calls fail now instead of hanging
        await self._close_writer()
        tries = 0
        wait = min(delay, slow_delay)
        # Cap before exponentiation: a daemon may drop connections indefinitely.
        # Stop doubling as soon as the cap is reached, regardless of the count.
        remaining = self._consecutive_short_sessions
        while remaining > 0 and wait < slow_delay:
            wait = min(wait * 2, slow_delay)
            remaining -= 1
        while True:
            await asyncio.sleep(random.uniform(wait * 0.8, min(wait * 1.2, slow_delay)))
            tries = min(tries + 1, attempts + 1)
            wait = min(wait * 2, slow_delay)
            if self._closed or not await self._is_alive():
                return False
            try:
                await self.connect(self.socket_path)
            except Exception as e:
                if tries == attempts:
                    logger.warning(
                        "daemon %s (pid %s) is alive but not taking the engine back; "
                        "retrying every %ss: %s",
                        self.identity,
                        self.pid,
                        slow_delay,
                        e,
                    )
                else:
                    logger.debug("daemon %s reattach failed: %s", self.identity, e)
                continue
            logger.info("engine session %s reattached to daemon %s", self.session_id, self.identity)
            return True

    async def _close_writer(self, writer: Optional[asyncio.StreamWriter] = None) -> None:
        """Close the current socket and wait for its transport to release."""
        if writer is None:
            writer = self._writer
        if writer is None:
            return
        try:
            writer.close()
        except Exception:
            return
        wait_closed = getattr(writer, "wait_closed", None)
        if wait_closed is not None:
            try:
                await wait_closed()
            except (ConnectionError, OSError, RuntimeError):
                pass

    def _fan_out(self, event: Dict[str, Any]) -> None:
        event.setdefault("session_id", self.session_id)
        tool_id = event.get("tool_id")
        if tool_id and event.get("type") == "tool_start":
            self._running_tools.add(tool_id)
            self._cancelled_tools.discard(tool_id)  # a new call reusing the id
        elif tool_id and event.get("type") == "tool_result":
            self._running_tools.discard(tool_id)
            if tool_id in self._cancelled_tools:
                self._cancelled_tools.discard(tool_id)
                event = {**event, "cancelled": True}
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                if isinstance(queue, DaemonEventQueue):
                    queue.note_drop(event)
                logger.warning(
                    "dropping event for slow subscriber on session %s", self.session_id
                )

    def mark_cancelled(self) -> None:
        """The turn was cancelled: a result from a tool still running arrives marked."""
        self._cancelled_tools |= self._running_tools
        self._running_tools.clear()

    def fan_out(self, event: Dict[str, Any]) -> None:
        """Engine-generated event to every SSE subscriber of this session."""
        self._fan_out(event)

    def subscribe(self, context: SessionReadContext | None = None) -> asyncio.Queue:
        queue: DaemonEventQueue = DaemonEventQueue(maxsize=1000)
        if context is not None and context.revoked:
            queue.mark_revoked()
            return queue
        self._subscribers.add(queue)
        if context is not None:
            self._subscriber_contexts[queue] = context
        return queue

    def subscribe_terminal(self, link: str, after_seq: int | None = None) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1001)
        self._terminal_subscribers.setdefault(link, set()).add(queue)
        history = getattr(self, "_terminal_history", {}).get(link, ())
        overflowed = link in getattr(self, "_terminal_history_overflow", set())
        first_seq: int | None = None
        for event in history:
            if event.get("type") == "terminal_output":
                for message in event.get("messages", ()):
                    if message.get("type") == "gap":
                        first_seq = message.get("nextSeq")
                        break
                    if message.get("type") == "output":
                        first_seq = message.get("seq")
                        break
                if first_seq is not None:
                    break
            elif event.get("type") == "terminal_exit" and type(event.get("ack")) is int:
                first_seq = event["ack"]
                break
        if (
            overflowed
            and type(first_seq) is int
            and (after_seq is None or after_seq < first_seq)
            and not any(
                message.get("type") == "gap"
                for event in history
                if event.get("type") == "terminal_output"
                for message in event.get("messages", ())
            )
        ):
            queue.put_nowait({
                "type": "terminal_output",
                "link": link,
                "ack": first_seq,
                "messages": [{"type": "gap", "nextSeq": first_seq}],
            })
        for event in history:
            ack = event.get("ack")
            if (
                after_seq is None
                or event.get("type") == "terminal_exit"
                or not isinstance(ack, int)
                or ack > after_seq
            ):
                queue.put_nowait(event)
        return queue

    def unsubscribe_terminal(self, link: str, queue: asyncio.Queue) -> None:
        subscribers = self._terminal_subscribers.get(link)
        if subscribers is None:
            return
        subscribers.discard(queue)
        if not subscribers:
            self._terminal_subscribers.pop(link, None)

    def _fan_out_terminal(self, link: str, event: Dict[str, Any]) -> None:
        history = getattr(self, "_terminal_history", None)
        if history is None:
            history = self._terminal_history = {}
        frames = history.setdefault(link, deque(maxlen=1000))
        if len(frames) == frames.maxlen:
            overflowed = getattr(self, "_terminal_history_overflow", None)
            if overflowed is None:
                overflowed = self._terminal_history_overflow = set()
            overflowed.add(link)
        frames.append(event)
        for queue in tuple(self._terminal_subscribers.get(link, ())):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                while not queue.empty():
                    queue.get_nowait()
                if event.get("type") in {"terminal_output", "terminal_exit"}:
                    next_seq = None
                    for message in event.get("messages", ()):
                        if message.get("type") == "gap" and type(message.get("nextSeq")) is int:
                            next_seq = message["nextSeq"]
                            break
                        if message.get("type") == "output" and type(message.get("seq")) is int:
                            next_seq = message["seq"]
                            break
                    if next_seq is None and type(event.get("ack")) is int:
                        next_seq = event["ack"]
                    if next_seq is not None:
                        queue.put_nowait({
                            "type": "terminal_output",
                            "link": link,
                            "ack": next_seq,
                            "messages": [{"type": "gap", "nextSeq": next_seq}],
                        })
                queue.put_nowait(event)
                logger.warning("terminal event queue overflow for slow subscriber on session %s", self.session_id)

    def discard_terminal_history(self, link: str) -> None:
        getattr(self, "_terminal_history", {}).pop(link, None)
        getattr(self, "_terminal_history_overflow", set()).discard(link)

    def _fan_out_terminal_all(self, event: Dict[str, Any]) -> None:
        links = set(self._terminal_subscribers) | set(getattr(self, "_terminal_history", {}))
        for link in links:
            self._fan_out_terminal(link, event)

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)
        self._subscriber_contexts.pop(queue, None)

    def close_streams_for_context(self, context: SessionReadContext) -> int:
        """Synchronously close and remove every SSE queue owned by a revoked pairing."""
        closed = 0
        for queue, subscribed_context in tuple(self._subscriber_contexts.items()):
            if subscribed_context is not context:
                continue
            self._subscriber_contexts.pop(queue, None)
            self._subscribers.discard(queue)
            if isinstance(queue, DaemonEventQueue):
                queue.mark_revoked()
            else:
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(PHONE_STREAM_REVOKED)
            closed += 1
        return closed

    @property
    def alive(self) -> bool:
        """Liveness of the detached daemon, not of the launcher that spawned it.

        An agent on another computer (adopted through the network) has no pid
        here: it is alive while its connection is.
        """
        if not self.pid:
            return (
                self.launcher is None
                and self._read_task is not None
                and not self._read_task.done()
                and not self._closed
            )
        if self.process_started_at is not None:
            return _pid_matches_start_time(self.pid, self.process_started_at)

        if os.name == "nt":  # os.kill(pid, 0) sends Ctrl+C there (#268)
            from kollabor_config import proc_ctl

            return proc_ctl.pid_alive(self.pid)
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    async def _is_alive(self) -> bool:
        """Check process liveness without blocking the engine event loop."""
        if not self.pid or (self.process_started_at is None and os.name != "nt"):
            # With no PID this is a local transport-state check. On POSIX, the
            # remaining fallback is the non-waiting os.kill(pid, 0) probe. Keep
            # those cheap checks inline; dispatching them through the executor
            # delays reconnects after short daemon sessions.
            return self.alive
        return await asyncio.to_thread(lambda: self.alive)

    async def close(self, timeout: float = 10.0, *, stop_process: bool = True) -> None:
        """Close this transport, optionally stop the owned daemon process.

        A WebUI engine shutdown passes ``stop_process=False`` so its explicitly
        persistent daemon survives. Explicit Delete still uses the default.
        """
        process_handle: Optional[psutil.Process] = None

        if not self._transport_closed:
            self._closed = True
            try:
                # Preserve the detach protocol before the reader's finalizer
                # closes the socket. Failure still cancels and releases below.
                if self._writer is not None:
                    self._writer.write((json.dumps({"type": "detach"}) + "\n").encode())
                    await self._writer.drain()
            except (ConnectionError, OSError):
                pass
            finally:
                try:
                    if self._read_task is not None:
                        self._read_task.cancel()
                        try:
                            await self._read_task
                        except asyncio.CancelledError:
                            # Consume the reader's cancellation, never the caller's.
                            if asyncio.current_task().cancelling():
                                raise
                        except Exception:
                            logger.debug("daemon reader failed during close", exc_info=True)
                finally:
                    # A reader cancelled before it started cannot run its own
                    # finalizer, so close owns that case as well as unattached handles.
                    if not self._transport_closed:
                        if self.rpc is not None:
                            self.rpc.close()
                        try:
                            await self._close_writer()
                        finally:
                            self._transport_closed = True

        if not stop_process or not self.owned:
            logger.info("detached from %s (session %s)", self.identity, self.session_id)
            return

        # A spawn that failed before presence was read has no pid yet. Look it
        # up one last time so a failed create never leaves a live daemon behind.
        # Only in its own folder: never signal another folder's same-named agent.
        if not self.pid and self.project:
            try:
                from .hub_bridge import HubBridge

                agent = await asyncio.to_thread(
                    HubBridge().get_agent_by_identity,
                    self.identity,
                    use_cache=False,
                    project=self.project,
                )
                if agent:
                    self.pid = int(agent.get("pid") or 0)
                    self.process_started_at = await asyncio.to_thread(
                        _pid_start_time, self.pid
                    )
            except Exception as e:
                logger.debug("pid lookup during close failed: %s", e)

        # Never signal a recycled PID. Spawn and manifest-reown paths capture
        # creation time; an owned handle without that identity cannot safely kill.
        if self.owned and self.pid and not await asyncio.to_thread(
            _pid_matches_start_time, self.pid, self.process_started_at
        ):
            logger.warning(
                "not stopping daemon %s: pid %s no longer matches its recorded start time",
                self.identity,
                self.pid,
            )
            return
        if self.owned and self.pid:
            try:
                # psutil's Process handle also checks create time when sending a
                # signal, closing the gap between validation and os.kill(pid).
                process_handle = await asyncio.to_thread(psutil.Process, self.pid)
            except psutil.Error:
                return


        # The launcher is long gone; signal the detached daemon by pid.
        if self.pid and await self._is_alive():
            if process_handle is None:
                return
            if os.name == "nt":
                await self._stop_windows(process_handle, timeout)
                logger.info(
                    "daemon %s stopped (session %s)", self.identity, self.session_id
                )
                return
            try:
                await asyncio.to_thread(process_handle.send_signal, signal.SIGTERM)
            except psutil.NoSuchProcess:
                return
            except psutil.Error as exc:
                raise RuntimeError(
                    f"could not signal daemon {self.identity} (pid {self.pid}): {exc}"
                ) from exc

            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if not await self._is_alive():
                    break
                await asyncio.sleep(0.1)
            else:
                logger.warning(
                    "daemon %s ignored SIGTERM, killing pid %s",
                    self.identity,
                    self.pid,
                )
                try:
                    await asyncio.to_thread(process_handle.send_signal, signal.SIGKILL)
                except psutil.NoSuchProcess:
                    pass
                except psutil.Error as exc:
                    raise RuntimeError(
                        f"could not kill daemon {self.identity} (pid {self.pid}): {exc}"
                    ) from exc
                kill_deadline = time.monotonic() + 2.0
                while time.monotonic() < kill_deadline and await self._is_alive():
                    await asyncio.sleep(0.05)
                if await self._is_alive():
                    raise RuntimeError(
                        f"daemon {self.identity} (pid {self.pid}) remained alive after SIGKILL"
                    )

        logger.info("daemon %s stopped (session %s)", self.identity, self.session_id)

    async def _stop_windows(
        self, process_handle: psutil.Process, timeout: float
    ) -> None:
        """Ask the daemon to shut down, then end it and every process it started.

        On Windows psutil's SIGTERM is TerminateProcess: the daemon gets no cleanup
        and its children, such as stdio MCP servers, would outlive it (#268).
        """
        try:
            children = await asyncio.to_thread(
                process_handle.children, recursive=True
            )
        except psutil.Error:
            children = []
        if self.socket_path:
            from plugins.hub.messenger import AgentMessenger

            try:
                await AgentMessenger.signal_shutdown(
                    self.socket_path, reason="session closed"
                )
            except Exception as exc:
                logger.debug("shutdown request to %s failed: %s", self.identity, exc)
        deadline = time.monotonic() + timeout
        while await self._is_alive() and time.monotonic() < deadline:
            await asyncio.sleep(0.1)
        if await self._is_alive():
            logger.warning(
                "daemon %s did not stop on request, ending pid %s",
                self.identity,
                self.pid,
            )
            try:  # and what it started since the snapshot
                children += await asyncio.to_thread(
                    process_handle.children, recursive=True
                )
            except psutil.Error:
                pass
        for process in (process_handle, *children):
            try:
                await asyncio.to_thread(process.kill)
            except psutil.NoSuchProcess:
                pass
            except psutil.Error as exc:
                logger.warning(
                    "could not end pid %s of daemon %s: %s",
                    process.pid,
                    self.identity,
                    exc,
                )
        kill_deadline = time.monotonic() + 2.0
        while time.monotonic() < kill_deadline and await self._is_alive():
            await asyncio.sleep(0.05)
        if await self._is_alive():
            raise RuntimeError(
                f"daemon {self.identity} (pid {self.pid}) remained alive after it was ended"
            )


class DaemonPool:
    """Spawns and tracks one daemon per engine session."""

    def __init__(self) -> None:
        self._daemons: Dict[str, DaemonHandle] = {}
        # (identity, folder) of the daemons still starting, by session id.
        self._starting: Dict[str, tuple] = {}
        self._session_operations: Dict[str, tuple[asyncio.Lock, int]] = {}
        self._bridge = HubBridge()
        self._spawn_lock = asyncio.Lock()

    @asynccontextmanager
    async def _session_operation(self, session_id: str):
        """Serialize lifecycle changes for one session without blocking others."""
        async with self._spawn_lock:
            entry = self._session_operations.get(session_id)
            if entry is None:
                lock = asyncio.Lock()
                users = 0
            else:
                lock, users = entry
            self._session_operations[session_id] = (lock, users + 1)
        try:
            async with lock:
                yield
        finally:
            async with self._spawn_lock:
                lock, users = self._session_operations[session_id]
                if users == 1:
                    self._session_operations.pop(session_id)
                else:
                    self._session_operations[session_id] = (lock, users - 1)

    def get(self, session_id: str) -> Optional[DaemonHandle]:
        return self._daemons.get(session_id)

    def owns(self, row: Dict[str, Any]) -> bool:
        """Whether a discovered agent is one of this pool's daemons.

        A daemon publishes presence before the engine attaches to it and before
        its session is registered; until then discovery would list it as an
        agent started elsewhere, a second row a click would open twice.
        """
        pid = int(row.get("daemon_pid") or 0)
        if pid and any(handle.pid == pid for handle in self._daemons.values()):
            return True
        folder = os.path.realpath(str(row.get("workspace") or ""))
        return (str(row.get("identity") or ""), folder) in self._starting.values()

    def all(self) -> List[DaemonHandle]:
        return list(self._daemons.values())


    def close_streams_for_context(self, context: SessionReadContext) -> int:
        """Close a revoked PhoneLink pairing's queues across active session daemons."""
        return sum(
            handle.close_streams_for_context(context) for handle in self.all()
        )

    def starting_folders(self) -> List[str]:
        """Folders with an agent being launched by this engine."""
        return [folder for _identity, folder in self._starting.values()]

    def _assign_identity(
        self,
        preferred: Optional[str] = None,
        folder: Optional[str] = None,
        starting: Optional[tuple] = None,
        handles: Optional[tuple] = None,
    ) -> str:
        """Choose a live hub identity using the same pool as the CLI.

        Web sessions used to pin themselves to ``web-<session id>``. That
        bypassed the normal hub roster and made the sidebar show an identity
        that could never be used for agent-to-agent work. Keep allocation in
        the daemon pool, where concurrent browser session creation is already
        serialized, and delegate the actual pool ordering to the hub's
        ``IdentityAssigner``.
        """
        # `roster/name` names a persona; the hub name is the part after the slash.
        requested = (preferred or "").strip().rpartition("/")[2]
        # Every folder has its own hub, a koordinator and every gem each: only
        # an agent in this folder's hub holds a name here.
        here = os.path.realpath(folder or os.getcwd())
        taken = {
            str(agent.get("identity") or "")
            for agent in agents_in_folder(self._bridge.get_agents(use_cache=False), here)
            if agent.get("identity")
        }
        # A stalled agent may miss heartbeat freshness while its process and
        # socket still exist. It still owns its name in this folder.
        from plugins.hub.presence import live_agents_on_machine

        taken.update(
            str(row["identity"])
            for row in agents_in_folder(
                (row for _hub, row in live_agents_on_machine()), here
            )
            if row.get("identity")
        )
        # Presence can be late or temporarily stale. The pool already knows
        # which live processes it owns or has adopted in this hub.
        owned_rows = (
            {"identity": handle.identity, "project": handle.project}
            for handle in (handles if handles is not None else tuple(self._daemons.values()))
            if getattr(handle, "identity", "")
            and getattr(handle, "pid", 0)
            and getattr(handle, "alive", False)
        )
        taken.update(row["identity"] for row in agents_in_folder(owned_rows, here))
        taken.update(
            identity
            for identity, starting_folder in (
                starting if starting is not None else tuple(self._starting.values())
            )
            if os.path.realpath(starting_folder) == here
        )

        if requested and requested in taken:
            raise ValueError(
                f"hub identity '{requested}' is already in use in {here}; "
                "open it from the sidebar or choose another agent"
            )

        try:
            from plugins.hub.coordinator import IdentityAssigner

            return IdentityAssigner(folder=folder).assign(sorted(taken), requested)
        except Exception as exc:
            logger.warning("hub pool identity assignment failed: %s", exc)

        # Keep a deterministic, pool-shaped fallback for minimal installs
        # where the hub plugin is unavailable. Never recreate the old web-
        # session convention here.
        fallback_names = [
            "lapis",
            "sapphire",
            "aquamarine",
            "zircon",
            "peridot",
            "jasper",
        ]
        for name in fallback_names:
            if name not in taken:
                return name
        for number in range(2, 100):
            for name in fallback_names:
                candidate = f"{name}-{number}"
                if candidate not in taken:
                    return candidate
        return f"agent-{os.getpid()}"

    async def spawn(
        self,
        session_id: str,
        *,
        profile: Optional[str] = None,
        agent: Optional[str] = None,
        identity: Optional[str] = None,
        workspace: Optional[str] = None,
        system_prompt: Optional[str] = None,
        launch_brief: Optional[str] = None,
        user_token: Optional[str] = None,
        solo: bool = False,
        profile_env: Optional[Dict[str, str]] = None,
        stop_on_owner_exit: bool = False,
        webui_owned: bool = False,
        resume_conversation_id: Optional[str] = None,
        model: Optional[str] = None,
        effort: Optional[str] = None,
        harness_pick: bool = False,
        clear_effort: bool = False,
        base_env: Optional[Dict[str, str]] = None,
    ) -> DaemonHandle:
        """Start a daemon while serializing lifecycle changes for its session."""
        async with self._session_operation(session_id):
            return await self._spawn(
                session_id,
                profile=profile,
                agent=agent,
                identity=identity,
                workspace=workspace,
                system_prompt=system_prompt,
                launch_brief=launch_brief,
                user_token=user_token,
                solo=solo,
                profile_env=profile_env,
                stop_on_owner_exit=stop_on_owner_exit,
                webui_owned=webui_owned,
                resume_conversation_id=resume_conversation_id,
                model=model,
                effort=effort,
                harness_pick=harness_pick,
                clear_effort=clear_effort,
                base_env=base_env,
            )

    async def _spawn(
        self,
        session_id: str,
        *,
        profile: Optional[str] = None,
        agent: Optional[str] = None,
        identity: Optional[str] = None,
        workspace: Optional[str] = None,
        system_prompt: Optional[str] = None,
        launch_brief: Optional[str] = None,
        user_token: Optional[str] = None,
        solo: bool = False,
        profile_env: Optional[Dict[str, str]] = None,
        stop_on_owner_exit: bool = False,
        webui_owned: bool = False,
        resume_conversation_id: Optional[str] = None,
        model: Optional[str] = None,
        effort: Optional[str] = None,
        harness_pick: bool = False,
        clear_effort: bool = False,
        base_env: Optional[Dict[str, str]] = None,
    ) -> DaemonHandle:
        """Start a daemon and reserve its identity only while startup is pending."""
        existing = await self._live_handle(session_id)
        if existing is not None:
            return existing

        cwd = workspace or os.getcwd()
        if not await asyncio.to_thread(Path(cwd).is_dir):
            raise ValueError(f"workspace does not exist: {cwd}")
        folder = await asyncio.to_thread(os.path.realpath, cwd)
        async with self._spawn_lock:
            if session_id in self._starting:
                raise RuntimeError(f"daemon session {session_id} is already starting")
        identity_name = await asyncio.to_thread(
            self._assign_identity,
            identity,
            workspace,
            tuple(self._starting.values()),
            tuple(self._daemons.values()),
        )
        # Keep `roster/name` so the daemon picks that roster's persona.
        as_arg = identity if identity and identity.endswith("/" + identity_name) else identity_name
        from kollabor.binary import kollab_argv

        argv = [*kollab_argv(), "--detached", "--as", as_arg]
        if agent:
            argv += ["--agent", agent]
        if profile:
            argv += ["--llm", profile]
        # A saved pick goes on the command line, so the agent's first turn already runs on it (#2312).
        # A harness refuses --model/--effort, so its pick goes in the environment (below).
        if model and not harness_pick:
            argv += ["--model", model]
        if effort and not harness_pick:
            argv += ["--effort", effort]

        # Plugin agent runs can supply a deliberately filtered environment.
        env = dict(os.environ if base_env is None else base_env)
        if system_prompt:
            env["KOLLAB_SYSTEM_PROMPT"] = system_prompt
        # Never inherit another agent's brief from the engine's environment.
        env.pop("KOLLAB_LAUNCH_BRIEF", None)
        if launch_brief:
            env["KOLLAB_LAUNCH_BRIEF"] = launch_brief
        # The daemon's MCP layer forwards these to MCP subprocesses (see
        # MCPIntegration's ambient-env fallback); the session id routes UI
        # effects back to this session. Never inherit another identity's token.
        # Never inherit another agent's pick from the engine's own env.
        env.pop("KOLLAB_ACP_LAUNCH_PICK", None)
        env.pop("KOLLAB_LAUNCH_CLEAR_EFFORT", None)
        if clear_effort and not harness_pick:
            env["KOLLAB_LAUNCH_CLEAR_EFFORT"] = "1"
        if harness_pick and (model or effort):
            env["KOLLAB_ACP_LAUNCH_PICK"] = json.dumps(
                {"profile": profile or "", "model": model or "", "effort": effort or ""}
            )
        env["MENTIKO_SESSION_ID"] = session_id
        if user_token:
            env["MENTIKO_SESSION_TOKEN"] = user_token
        else:
            env.pop("MENTIKO_SESSION_TOKEN", None)
        # Solo: keep presence and socket for this pool, off the mesh
        # (kollabor.hub_env.hub_solo_by_env).
        if solo:
            env["KOLLAB_HUB_SOLO"] = "1"
        else:
            env.pop("KOLLAB_HUB_SOLO", None)
        # An inline profile (request credentials) exists only in these vars.
        env.update(profile_env or {})
        if resume_conversation_id:
            from kollabor.daemon import restart_env

            env = restart_env(resume_conversation_id, environ=env)
        if stop_on_owner_exit:
            # ACP's stdio process owns this daemon even when a client drops the
            # process before its finally block can run. Web sessions stay
            # independent.
            env["KOLLAB_PARENT_PID"] = str(os.getpid())
            env["KOLLAB_PARENT_CREATE_TIME"] = str(
                await asyncio.to_thread(lambda: psutil.Process(os.getpid()).create_time())
            )

        # Identity discovery may do git, filesystem, and psutil work. Resolve it
        # outside the lock, then make the in-memory reservation atomic.
        while True:
            async with self._spawn_lock:
                if session_id in self._starting:
                    raise RuntimeError(f"daemon session {session_id} is already starting")
                handles = tuple(self._daemons.items())
            candidates = tuple(
                (key, handle)
                for key, handle in handles
                if getattr(handle, "identity", "")
                and getattr(handle, "project", "")
            )
            alive = await asyncio.gather(
                *(
                    asyncio.to_thread(
                        lambda handle=handle: bool(getattr(handle, "alive", True))
                    )
                    for _key, handle in candidates
                )
            )
            async with self._spawn_lock:
                if session_id in self._starting:
                    raise RuntimeError(f"daemon session {session_id} is already starting")
                if len(handles) != len(self._daemons) or any(
                    self._daemons.get(key) is not handle for key, handle in handles
                ):
                    continue
                starting = tuple(self._starting.values())
                active = tuple(
                    (handle.identity, handle.project)
                    for (_key, handle), is_alive in zip(candidates, alive)
                    if is_alive
                )
                reservations = starting + active

            # Adopted handles can carry a non-canonical project path. Resolve
            # reservation folders away from the event loop before checking the
            # in-memory snapshot again under the lock.
            reserved_folders = await asyncio.gather(
                *(
                    asyncio.to_thread(os.path.realpath, reserved_folder)
                    for _reserved_identity, reserved_folder in reservations
                )
            )

            async with self._spawn_lock:
                if session_id in self._starting:
                    raise RuntimeError(f"daemon session {session_id} is already starting")
                if (
                    len(handles) != len(self._daemons)
                    or any(self._daemons.get(key) is not handle for key, handle in handles)
                    or tuple(self._starting.values()) != starting
                ):
                    continue
                collision = any(
                    reserved_identity == identity_name and reserved_folder == folder
                    for (reserved_identity, _), reserved_folder in zip(
                        reservations, reserved_folders
                    )
                )
                if not collision:
                    self._starting[session_id] = (identity_name, folder)
                    break
            if identity:
                raise ValueError(f"hub identity '{identity_name}' is already in use in {folder}")
            identity_name = await asyncio.to_thread(
                self._assign_identity,
                None,
                workspace,
                reservations,
                handles,
            )
            as_arg = identity_name
            argv[argv.index("--as") + 1] = as_arg

        try:
            from kollabor_config import proc_ctl

            logger.info("spawning daemon %s for session %s", identity_name, session_id)
            deadline = time.monotonic() + SPAWN_TIMEOUT_SECONDS
            # Its own session on POSIX; on Windows its own process group, outside
            # the engine's job, so it outlives the engine as a setsid'd daemon does.
            process = proc_ctl.start_child(
                argv,
                detached=True,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            handle = DaemonHandle(session_id, identity_name, process)
            handle.webui_owned = webui_owned
            handle.project = folder
            try:
                while True:
                    socket_path = await self._await_socket(handle, deadline=deadline)
                    try:
                        remaining = max(0.0, deadline - time.monotonic())
                        try:
                            await asyncio.wait_for(
                                handle.connect(socket_path, timeout=remaining),
                                timeout=remaining,
                            )
                        except TimeoutError as exc:
                            raise TimeoutError(
                                f"daemon {identity_name} did not answer attach before the startup deadline"
                            ) from exc
                        await self._reap_launcher(handle)
                        break
                    except (ConnectionRefusedError, FileNotFoundError):
                        if time.monotonic() >= deadline:
                            raise
                        await asyncio.sleep(0.25)
            except BaseException:
                try:
                    await handle.close()
                except BaseException as cleanup_error:
                    logger.warning("failed daemon startup cleanup (%s)", type(cleanup_error).__name__)
                try:
                    await self._reap_launcher(handle)
                except BaseException as cleanup_error:
                    logger.warning("failed launcher reap (%s)", type(cleanup_error).__name__)
                raise

            async with self._spawn_lock:
                self._daemons[session_id] = handle
                self._starting.pop(session_id, None)
            return handle
        finally:
            async with self._spawn_lock:
                self._starting.pop(session_id, None)

    async def adopt(
        self,
        session_id: str,
        found: Dict[str, Any],
        *,
        owned: bool = False,
        webui_owned: bool = False,
    ) -> tuple[DaemonHandle, bool]:
        """Attach to an existing daemon, optionally reowning a saved WebUI PID.

        Ordinary discovery defaults to unowned/detach-only. A validated
        WebUI-manifest reown explicitly sets process-kill authority so Delete
        can stop the same PID after the engine restarts.
        """
        async with self._session_operation(session_id):
            return await self._adopt_handle(
                session_id, found, owned=owned, webui_owned=webui_owned
            )

    async def _adopt_handle(
        self,
        session_id: str,
        found: Dict[str, Any],
        *,
        owned: bool = False,
        webui_owned: bool = False,
    ) -> tuple[DaemonHandle, bool]:
        """Attach to an existing daemon, optionally reowning a saved WebUI PID."""
        existing = await self._live_handle(session_id)
        if existing is not None:
            if owned:
                expected_pid = int(found.get("daemon_pid") or found.get("pid") or 0)
                stored_start_time = found.get("daemon_started_at")
                if not expected_pid or (existing.pid and existing.pid != expected_pid):
                    raise RuntimeError(
                        f"cannot reown session {session_id}: daemon PID does not match manifest"
                    )
                expected_start = (
                    float(stored_start_time)
                    if isinstance(stored_start_time, (int, float))
                    else existing.process_started_at
                    or await asyncio.to_thread(_pid_start_time, expected_pid)
                )
                matches = await asyncio.to_thread(
                    _pid_matches_start_time, expected_pid, expected_start
                )
                if not matches:
                    raise RuntimeError(
                        f"cannot reown session {session_id}: daemon process identity changed"
                    )
                existing.pid = expected_pid
                existing.process_started_at = expected_start
                existing.owned = True
                existing.webui_owned = webui_owned
            return existing, True

        handle = DaemonHandle(session_id, str(found.get("identity") or ""), None)
        handle.owned = owned
        handle.webui_owned = webui_owned
        handle.pid = int(found.get("daemon_pid") or found.get("pid") or 0)
        stored_start_time = found.get("daemon_started_at")
        handle.process_started_at = (
            float(stored_start_time)
            if isinstance(stored_start_time, (int, float))
            else await asyncio.to_thread(_pid_start_time, handle.pid)
        )
        handle.project = str(found.get("workspace") or found.get("project") or "")
        handle.agent_name = str(found.get("agent") or found.get("name") or "")
        if found.get("device"):
            handle.state_timeout = REMOTE_STATE_TIMEOUT_SECONDS
        try:
            await handle.connect(str(found.get("socket_path") or ""))
        except BaseException:
            try:
                await handle.close(stop_process=False)
            except BaseException as cleanup_error:
                logger.warning("failed daemon attach cleanup (%s)", type(cleanup_error).__name__)
            raise
        async with self._spawn_lock:
            existing = self._daemons.get(session_id)
            if existing is None:
                self._daemons[session_id] = handle
                return handle, False
        await handle.close(stop_process=False)
        return existing, True

    async def _live_handle(self, session_id: str) -> Optional[DaemonHandle]:
        """The session's handle if its daemon is alive; a dead one is closed."""
        existing = self._daemons.get(session_id)
        if existing is None:
            return existing
        if (
            not getattr(existing, "_closed", False)
            and not getattr(existing, "_transport_closed", False)
            and await asyncio.to_thread(lambda: existing.alive)
        ):
            return existing

        # A daemon can die outside this pool (for example after a Hub stop or
        # a crashed detached process). Do not overwrite a dead handle while its
        # reader/socket resources are still attached; close it before claiming
        # the session again.
        self._daemons.pop(session_id, None)
        try:
            await existing.close()
        except Exception as e:
            logger.debug("stale daemon handle cleanup failed for %s: %s", session_id, e)
        return None

    async def _reap_launcher(self, handle: DaemonHandle) -> None:
        """Wait for the detached launcher so its exited process is reaped."""
        launcher = getattr(handle, "launcher", None)
        wait = getattr(launcher, "wait", None)
        if wait is None:
            return
        # The Popen is ours, unlike a discovered daemon PID. A launcher that
        # never exits must not hold the pool lock or an executor thread forever,
        # including when startup itself failed before publishing a daemon PID.
        try:
            await asyncio.to_thread(wait, timeout=SPAWN_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            logger.warning("daemon %s launcher did not exit; terminating it", handle.identity)
            launcher.terminate()
            try:
                await asyncio.to_thread(wait, timeout=2.0)
            except subprocess.TimeoutExpired:
                launcher.kill()
                await asyncio.to_thread(wait, timeout=2.0)
        handle.launcher = None

    async def _await_socket(
        self, handle: DaemonHandle, *, deadline: Optional[float] = None
    ) -> str:
        """Poll hub presence until the daemon publishes a live socket.

        Also records the real daemon pid: `kollab --detached` forks and the
        launcher exits 0 immediately, so a zero exit is success, not failure.
        Only a non-zero exit means the spawn actually failed.
        """
        if deadline is None:
            deadline = time.monotonic() + SPAWN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            code = handle.launcher.poll()
            if code is not None and code != 0:
                raise RuntimeError(
                    f"daemon {handle.identity} failed to launch (exit code {code})"
                )

            # use_cache=False is essential: we are polling for an agent that
            # starts *after* the cached presence snapshot was taken, so a
            # cached lookup can never see it.
            agent = await asyncio.to_thread(
                self._bridge.get_agent_by_identity,
                handle.identity,
                use_cache=False,
                project=handle.project,
            )
            if agent:
                # Record the pid the moment presence reports it, before the
                # socket check - otherwise a failure between here and connect()
                # leaves close() with no pid and the daemon orphaned.
                handle.pid = int(agent.get("pid") or 0) or handle.pid

                handle.process_started_at = await asyncio.to_thread(
                    _pid_start_time, handle.pid
                )
                handle.agent_name = str(
                    agent.get("agent_name") or agent.get("name") or ""
                )
                socket_path = self._bridge._socket_path_for_agent(agent)
                if socket_path and await asyncio.to_thread(Path(socket_path).exists):
                    return str(socket_path)

            await asyncio.sleep(0.25)

        raise TimeoutError(
            f"daemon {handle.identity} did not publish a socket within "
            f"{SPAWN_TIMEOUT_SECONDS}s"
        )

    async def detach(self, session_id: str) -> bool:
        """Close this engine's transport without signaling or killing the PID."""
        async with self._session_operation(session_id):
            async with self._spawn_lock:
                handle = self._daemons.pop(session_id, None)
                if handle is None:
                    return False
            try:
                await handle.close(stop_process=False)
            except BaseException:
                async with self._spawn_lock:
                    self._daemons.setdefault(session_id, handle)
                raise
            return True


    async def stop(self, session_id: str) -> bool:
        async with self._session_operation(session_id):
            async with self._spawn_lock:
                handle = self._daemons.pop(session_id, None)
                if handle is None:
                    return False
            try:
                await handle.close()
            except BaseException:
                async with self._spawn_lock:
                    self._daemons.setdefault(session_id, handle)
                raise
            return True

    async def stop_all(self) -> None:
        async def stop_one(session_id: str) -> None:
            try:
                await self.stop(session_id)
            except Exception as e:
                logger.warning("error stopping daemon for %s: %s", session_id, e)

        await asyncio.gather(*(stop_one(session_id) for session_id in list(self._daemons)))


_pool: Optional[DaemonPool] = None


def get_daemon_pool() -> DaemonPool:
    """Return the process-wide pool (created on first use)."""
    global _pool
    if _pool is None:
        _pool = DaemonPool()
    return _pool
