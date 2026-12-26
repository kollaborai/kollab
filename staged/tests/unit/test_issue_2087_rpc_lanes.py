"""The daemon attach socket reads requests and replies despite slow peers."""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from kollabor_rpc import RpcServer
from kollabor_tui import display_tap as display_tap_module
from kollabor_tui.display_tap import DisplayTap
from plugins.hub import messenger
from plugins.hub.messenger import AgentSocketServer

WAIT_LIMIT = 5


@pytest.fixture
def socket_dir(monkeypatch: pytest.MonkeyPatch):
    directory = Path("/tmp") / f"kollab-2087-{secrets.token_hex(4)}"
    directory.mkdir(mode=0o700)
    monkeypatch.setattr("plugins.hub.messenger.get_socket_dir", lambda: directory)
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)


@asynccontextmanager
async def attached(rpc: RpcServer, tap: DisplayTap, on_input_inject=None):
    server = AgentSocketServer(
        agent_id="rpc-lanes-test",
        on_message=None,
        on_input_inject=on_input_inject,
        socket_name="rpc-lanes-" + secrets.token_hex(4),
    )
    server._display_tap = tap
    server._rpc_server = rpc
    reader, writer = await asyncio.open_unix_connection(await server.start())

    async def send(*frames: dict[str, Any]) -> None:
        for frame in frames:
            writer.write((json.dumps(frame) + "\n").encode())
        await writer.drain()

    try:
        await send({"action": "attach", "mode": "interactive", "client_id": "test"})
        ack = await read_frame(reader)
        assert ack["type"] == "attach_ack"
        yield SimpleNamespace(reader=reader, writer=writer, server=server, send=send)
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        await server.stop()


def request(request_id: str, method: str, **params: Any) -> dict[str, Any]:
    return {
        "action": "rpc_request",
        "request_id": request_id,
        "method": method,
        "params": params,
    }


async def read_frame(reader: asyncio.StreamReader) -> dict[str, Any]:
    line = await asyncio.wait_for(reader.readline(), WAIT_LIMIT)
    assert line, "attach socket closed before the expected frame"
    return json.loads(line)


async def read_rpc(
    reader: asyncio.StreamReader, request_id: str
) -> dict[str, Any]:
    while True:
        frame = await read_frame(reader)
        if frame.get("action") == "rpc_reply" and frame.get("request_id") == request_id:
            return frame


class GatedDrainWriter:
    """Write complete real socket frames but hold one display drain on an event."""

    def __init__(
        self,
        writer: asyncio.StreamWriter,
        started: asyncio.Event,
        release: asyncio.Event,
    ) -> None:
        self._writer = writer
        self._started = started
        self._release = release
        self._held = False
        self._last_frame: dict[str, Any] = {}

    def write(self, data: bytes) -> None:
        self._last_frame = json.loads(data.decode().strip())
        self._writer.write(data)

    async def drain(self) -> None:
        if not self._held and self._last_frame.get("type") == "token":
            self._held = True
            self._started.set()
            await self._release.wait()
        await self._writer.drain()

    def close(self) -> None:
        self._writer.close()


def gate_display_drain(
    server: AgentSocketServer,
    started: asyncio.Event,
    release: asyncio.Event,
) -> None:
    stream = server._stream_to_attacher

    async def gated_stream(reader, writer, client_id, mode, *args, **kwargs):
        await stream(
            reader,
            GatedDrainWriter(writer, started, release),
            client_id,
            mode,
            *args,
            **kwargs,
        )

    server._stream_to_attacher = gated_stream


@pytest.mark.asyncio
async def test_slow_rpc_does_not_hold_processing_state_or_permission(socket_dir):
    started, release = asyncio.Event(), asyncio.Event()

    async def slow(_params):
        started.set()
        await release.wait()
        return True

    rpc = RpcServer()
    rpc.register("state.code_call", slow)
    rpc.register("state.get_processing_state", lambda _: {"processing": True})
    rpc.register("permission.respond_owned", lambda _: {"accepted": True})
    tap = DisplayTap(history_size=10)

    async with attached(rpc, tap) as connection:
        try:
            await connection.send(
                request("slow", "state.code_call"),
                request("state", "state.get_processing_state"),
                request("permission", "permission.respond_owned"),
            )
            await asyncio.wait_for(started.wait(), WAIT_LIMIT)
            state_reply = await read_rpc(connection.reader, "state")
            permission_reply = await read_rpc(connection.reader, "permission")
            assert state_reply["result"] == {"processing": True}
            assert permission_reply["result"] == {"accepted": True}
        finally:
            release.set()


@pytest.mark.asyncio
async def test_turn_mutations_stay_fifo_while_read_queries_overtake(socket_dir):
    send_started, release_send, cancel_started = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )
    order: list[str] = []

    async def send_message(_params):
        order.append("send-start")
        send_started.set()
        await release_send.wait()
        order.append("send-finish")
        return {"accepted": True}

    async def cancel(_params):
        order.append("cancel")
        cancel_started.set()
        return {"cancelled": True}

    rpc = RpcServer()
    rpc.register("state.send_message", send_message)
    rpc.register("state.cancel_current_request", cancel)
    rpc.register("state.get_processing_state", lambda _: {"processing": True})

    async with attached(rpc, DisplayTap(history_size=10)) as connection:
        try:
            await connection.send(request("send", "state.send_message"))
            await asyncio.wait_for(send_started.wait(), WAIT_LIMIT)
            await connection.send(
                request("cancel", "state.cancel_current_request"),
                request("state", "state.get_processing_state"),
            )
            state_reply = await read_rpc(connection.reader, "state")
            assert state_reply["result"] == {"processing": True}
            assert not cancel_started.is_set()
            release_send.set()
            send_reply = await read_rpc(connection.reader, "send")
            cancel_reply = await read_rpc(connection.reader, "cancel")
            assert send_reply["result"] == {"accepted": True}
            assert cancel_reply["result"] == {"cancelled": True}
            assert order == ["send-start", "send-finish", "cancel"]
        finally:
            release_send.set()


@pytest.mark.asyncio
async def test_interactive_input_stays_in_turn_fifo_with_cancel(socket_dir):
    input_started, release_input, cancel_started = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )
    order: list[str] = []

    async def inject(_text, request_id=None):
        order.append(f"input-start:{request_id}")
        input_started.set()
        await release_input.wait()
        order.append(f"input-finish:{request_id}")

    async def cancel(_params):
        order.append("cancel")
        cancel_started.set()
        return {"cancelled": True}

    rpc = RpcServer()
    rpc.register("state.cancel_current_request", cancel)
    rpc.register("state.get_processing_state", lambda _: {"processing": True})

    async with attached(
        rpc, DisplayTap(history_size=10), on_input_inject=inject
    ) as connection:
        try:
            await connection.send(
                {"type": "input", "request_id": "input-1", "text": "hello"},
                request("cancel", "state.cancel_current_request"),
                request("state", "state.get_processing_state"),
            )
            await asyncio.wait_for(input_started.wait(), WAIT_LIMIT)
            state_reply = await read_rpc(connection.reader, "state")
            assert state_reply["result"] == {"processing": True}
            assert not cancel_started.is_set()
            release_input.set()
            cancel_reply = await read_rpc(connection.reader, "cancel")
            assert cancel_reply["result"] == {"cancelled": True}
            assert order == ["input-start:input-1", "input-finish:input-1", "cancel"]
        finally:
            release_input.set()


@pytest.mark.asyncio
async def test_cancel_is_read_when_independent_rpc_task_limit_is_full(
    socket_dir, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(messenger, "MAX_ATTACHED_RPC_TASKS", 2, raising=False)
    starts: asyncio.Queue[str] = asyncio.Queue()
    release = asyncio.Event()

    async def slow(params):
        await starts.put(params["key"])
        await release.wait()
        return {"key": params["key"]}

    rpc = RpcServer()
    rpc.register("state.slow", slow)
    rpc.register("state.cancel_current_request", lambda _: {"cancelled": True})

    async with attached(rpc, DisplayTap(history_size=10)) as connection:
        try:
            await connection.send(
                request("slow-1", "state.slow", key="one"),
                request("slow-2", "state.slow", key="two"),
                request("over-1", "state.slow", key="three"),
                request("over-2", "state.slow", key="four"),
            )
            assert {await asyncio.wait_for(starts.get(), WAIT_LIMIT) for _ in range(2)} == {
                "one",
                "two",
            }
            await connection.send(request("cancel", "state.cancel_current_request"))
            replies = {
                request_id: await read_rpc(connection.reader, request_id)
                for request_id in ("over-1", "over-2", "cancel")
            }
            assert replies["over-1"]["error_kind"] == "handler"
            assert "limit" in replies["over-1"]["error"].lower()
            assert replies["over-2"]["error_kind"] == "handler"
            assert replies["cancel"]["result"] == {"cancelled": True}
        finally:
            release.set()
        slow_replies = [
            await read_rpc(connection.reader, "slow-1"),
            await read_rpc(connection.reader, "slow-2"),
        ]
        assert {frame["result"]["key"] for frame in slow_replies} == {"one", "two"}


@pytest.mark.asyncio
async def test_disconnect_cancels_and_joins_inflight_rpc_tasks(socket_dir):
    started, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def slow(_params):
        started.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return {"ok": True}

    rpc = RpcServer()
    rpc.register("state.slow", slow)

    async with attached(rpc, DisplayTap(history_size=10)) as connection:
        await connection.send(request("slow", "state.slow"))
        await asyncio.wait_for(started.wait(), WAIT_LIMIT)
        connection.writer.close()
        with contextlib.suppress(Exception):
            await connection.writer.wait_closed()
        await asyncio.wait_for(cancelled.wait(), WAIT_LIMIT)
        assert await asyncio.wait_for(connection.reader.read(), WAIT_LIMIT) == b""
        await connection.server.stop()
        assert not connection.server._connection_tasks
        assert not [
            task
            for task in asyncio.all_tasks()
            if task is not asyncio.current_task()
            and task.get_name().startswith("attached-rpc:")
        ]
        release.set()


@pytest.mark.asyncio
async def test_rpc_reply_runs_before_queued_display_after_one_stalled_frame(socket_dir):
    drain_started, release_drain, reply_ready = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )

    async def fast(_params):
        reply_ready.set()
        return {"ok": True}

    rpc = RpcServer()
    rpc.register("state.fast", fast)
    tap = DisplayTap(history_size=10)
    server = AgentSocketServer("rpc-lanes-live-display", on_message=None)
    server._display_tap = tap
    server._rpc_server = rpc
    gate_display_drain(server, drain_started, release_drain)
    # The attach helper starts the server itself, so use this server directly.
    reader, writer = await asyncio.open_unix_connection(await server.start())

    async def send(*frames):
        for frame in frames:
            writer.write((json.dumps(frame) + "\n").encode())
        await writer.drain()

    try:
        await send({"action": "attach", "mode": "interactive", "client_id": "test"})
        assert (await read_frame(reader))["type"] == "attach_ack"
        tap.publish({"type": "token", "text": "first"})
        await asyncio.wait_for(drain_started.wait(), WAIT_LIMIT)
        tap.publish({"type": "token", "text": "second"})
        await send(request("fast", "state.fast"))
        await asyncio.wait_for(reply_ready.wait(), WAIT_LIMIT)
        first = await read_frame(reader)
        reply = await read_frame(reader)
        assert first["text"] == "first"
        assert reply["action"] == "rpc_reply"
        assert reply["request_id"] == "fast"
        assert not release_drain.is_set()
        release_drain.set()
        assert (await read_frame(reader))["text"] == "second"
    finally:
        release_drain.set()
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        await server.stop()


@pytest.mark.asyncio
async def test_attach_reads_requests_while_initial_snapshot_drain_is_stalled(socket_dir):
    drain_started, release_drain, reply_ready = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )

    async def fast(_params):
        reply_ready.set()
        return {"ok": True}

    rpc = RpcServer()
    rpc.register("state.fast", fast)
    tap = DisplayTap(history_size=10)
    tap.publish({"type": "token", "text": "snapshot-first"})
    tap.publish({"type": "token", "text": "snapshot-second"})
    server = AgentSocketServer("rpc-lanes-snapshot", on_message=None)
    server._display_tap = tap
    server._rpc_server = rpc
    gate_display_drain(server, drain_started, release_drain)
    reader, writer = await asyncio.open_unix_connection(await server.start())

    try:
        writer.write(
            (json.dumps({"action": "attach", "mode": "interactive", "client_id": "test"}) + "\n").encode()
        )
        await writer.drain()
        assert (await read_frame(reader))["type"] == "attach_ack"
        await asyncio.wait_for(drain_started.wait(), WAIT_LIMIT)
        writer.write((json.dumps(request("fast", "state.fast")) + "\n").encode())
        await writer.drain()
        await asyncio.wait_for(reply_ready.wait(), WAIT_LIMIT)
        first = await read_frame(reader)
        reply = await read_frame(reader)
        assert first["text"] == "snapshot-first"
        assert reply["action"] == "rpc_reply"
        assert reply["request_id"] == "fast"
        assert not release_drain.is_set()
        release_drain.set()

        assert (await read_frame(reader))["text"] == "snapshot-second"
    finally:
        release_drain.set()
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        await server.stop()


@pytest.mark.asyncio
async def test_display_queue_overflow_detaches_instead_of_dropping_output(
    socket_dir, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(messenger, "MAX_ATTACHED_DISPLAY_QUEUE", 1)
    queue_filled = asyncio.Event()
    base_queue = asyncio.Queue

    class ObservedQueue(base_queue):
        def __init__(self, maxsize=0):
            super().__init__(maxsize=maxsize)
            self.observe_full = maxsize == 1

        def put_nowait(self, item):
            super().put_nowait(item)
            if self.observe_full and self.full():
                queue_filled.set()

    monkeypatch.setattr(asyncio, "Queue", ObservedQueue)
    drain_started, release_drain = asyncio.Event(), asyncio.Event()
    rpc = RpcServer()
    tap = DisplayTap(history_size=10)
    server = AgentSocketServer("rpc-lanes-overflow", on_message=None)
    server._display_tap = tap
    server._rpc_server = rpc
    gate_display_drain(server, drain_started, release_drain)
    reader, writer = await asyncio.open_unix_connection(await server.start())

    try:
        writer.write(
            (json.dumps({"action": "attach", "mode": "interactive", "client_id": "test"}) + "\n").encode()
        )
        await writer.drain()
        assert (await read_frame(reader))["type"] == "attach_ack"
        tap.publish({"type": "token", "text": "writing"})
        await asyncio.wait_for(drain_started.wait(), WAIT_LIMIT)
        tap.publish({"type": "token", "text": "queued"})
        await asyncio.wait_for(queue_filled.wait(), WAIT_LIMIT)
        tap.publish({"type": "token", "text": "overflow"})

        frames = []
        while True:
            line = await asyncio.wait_for(reader.readline(), WAIT_LIMIT)
            if not line:
                break
            frames.append(json.loads(line))
        assert any(frame.get("text") == "writing" for frame in frames)
        assert "overflow" not in [frame.get("text") for frame in frames]
    finally:
        release_drain.set()
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        await server.stop()


def test_display_tap_attach_overflow_marks_subscriber_for_resync(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(display_tap_module, "DISPLAY_SUBSCRIBER_QUEUE_SIZE", 1)
    tap = DisplayTap(history_size=10)
    subscriber = tap.subscribe("slow-attach", detach_on_overflow=True)

    tap.publish({"type": "token", "text": "first"})
    tap.publish({"type": "token", "text": "second"})

    assert subscriber.overflowed
    assert tap.subscriber_count == 0


@pytest.mark.asyncio
async def test_a_message_sent_right_before_leaving_is_still_admitted(socket_dir):
    """Closing the page after Send must not take the message back."""
    started, release, admitted = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def send_message(_params):
        started.set()
        await release.wait()
        admitted.set()
        return {"accepted": True}

    rpc = RpcServer()
    rpc.register("state.send_message", send_message)
    async with attached(rpc, DisplayTap(history_size=10)) as connection:
        await connection.send(request("send", "state.send_message"), {"type": "detach"})
        await asyncio.wait_for(started.wait(), WAIT_LIMIT)
        for _ in range(20):  # let the reader see the detach
            await asyncio.sleep(0)
        release.set()
        await asyncio.wait_for(admitted.wait(), WAIT_LIMIT)


@pytest.mark.asyncio
async def test_a_cancelled_turn_request_does_not_end_the_lane(socket_dir):
    """The next Send still runs and answers when the one before it was cancelled."""

    async def cancelled(_params):
        raise asyncio.CancelledError

    rpc = RpcServer()
    rpc.register("state.cancel_current_request", cancelled)
    rpc.register("state.send_message", lambda _: {"accepted": True})
    async with attached(rpc, DisplayTap(history_size=10)) as connection:
        await connection.send(
            request("cancel", "state.cancel_current_request"),
            request("send", "state.send_message"),
        )
        reply = await read_rpc(connection.reader, "send")
        assert reply["result"] == {"accepted": True}
