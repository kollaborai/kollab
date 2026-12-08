"""Regression coverage for RPC deadlines and encoded server replies (#2093)."""

from __future__ import annotations

import asyncio
import json

import pytest

from kollabor_rpc.client import RpcClient
from kollabor_rpc.errors import RpcError, RpcTimeoutError
from kollabor_rpc.server import RpcServer


class FakeWriter:
    def __init__(self) -> None:
        self.writes: list[bytes] = []
        self.drain_started = asyncio.Event()
        self.release_drain = asyncio.Event()

    def write(self, data: bytes) -> None:
        self.writes.append(data)

    async def drain(self) -> None:
        self.drain_started.set()
        await self.release_drain.wait()


@pytest.mark.asyncio
async def test_drain_timeout_covers_write_and_closes_dirty_connection() -> None:
    writer = FakeWriter()
    client = RpcClient(writer)

    with pytest.raises(RpcTimeoutError, match="stalled"):
        await asyncio.wait_for(client.call("stalled", timeout=0.01), timeout=0.1)

    assert writer.drain_started.is_set()
    assert not client._lock.locked()
    assert client._pending_methods == {}
    with pytest.raises(RpcError, match="closed"):
        await client.call("after_timeout")


@pytest.mark.asyncio
async def test_reconnect_while_waiting_for_lock_does_not_write_to_new_writer() -> None:
    old_writer = FakeWriter()
    new_writer = FakeWriter()
    client = RpcClient(old_writer)
    await client._lock.acquire()
    call = asyncio.create_task(client.call("waiting", timeout=1.0))
    started = asyncio.Event()
    asyncio.get_running_loop().call_soon(started.set)
    await started.wait()

    client.reconnect(new_writer)
    assert client._pending_methods == {}
    client._lock.release()

    with pytest.raises(RpcError, match="closed"):
        await call
    assert old_writer.writes == []
    assert new_writer.writes == []


@pytest.mark.asyncio
async def test_malformed_wire_request_returns_structured_error() -> None:
    response = await RpcServer().handle_wire({})

    assert response["action"] == "rpc_reply"
    assert response["error_kind"] == "handler"
    assert "request_id" in response


@pytest.mark.asyncio
async def test_encoded_reply_serializes_once() -> None:
    server = RpcServer()

    async def handler(params: dict) -> dict:
        return {"snapshot": params["snapshot"]}

    server.register("snapshot", handler)
    original_dumps = json.dumps
    calls = 0

    def counted_dumps(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original_dumps(*args, **kwargs)

    json.dumps = counted_dumps
    try:
        line = await server.handle_wire_line(
            {
                "action": "rpc_request",
                "request_id": "large",
                "method": "snapshot",
                "params": {"snapshot": "x" * 2_000_000},
            }
        )
    finally:
        json.dumps = original_dumps

    assert line.endswith("\n")
    assert calls == 1
    assert json.loads(line)["result"]["snapshot"] == "x" * 2_000_000
