"""Regression coverage for #2080 SSE subscriber cleanup."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import messages, stream
from starlette.requests import Request


def _request() -> Request:
    return Request(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [],
            "client": ("test", 1),
            "server": ("test", 80),
        }
    )


class _TrackedSession:
    def __init__(self) -> None:
        self.subscribers: set[asyncio.Queue] = set()
        self.daemon = SimpleNamespace(rpc=object())
        self.alive = True

    def subscribe(self, **_kwargs) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self.subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self.subscribers.discard(queue)


@pytest.mark.asyncio
async def test_cancelled_stream_setup_unsubscribes_queue(monkeypatch) -> None:
    session = _TrackedSession()
    entered_rpc = asyncio.Event()

    async def blocked_read(*_args, **_kwargs):
        entered_rpc.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(stream, "_get_rpc", lambda _session_id: (session, None))
    monkeypatch.setattr(stream, "_read_events", blocked_read)
    task = asyncio.create_task(stream.chat_stream("s1", _request()))

    await entered_rpc.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert session.subscribers == set()


@pytest.mark.asyncio
async def test_cancelled_message_setup_unsubscribes_queue(monkeypatch) -> None:
    session = _TrackedSession()
    entered_send = asyncio.Event()

    async def blocked_send(*_args, **_kwargs):
        entered_send.set()
        await asyncio.Event().wait()

    session.send_message = blocked_send
    monkeypatch.setattr(messages, "get_session_registry", lambda: {"s1": session})
    task = asyncio.create_task(
        messages.send_message("s1", messages.MessageRequest(content="hello"))
    )

    await entered_send.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert session.subscribers == set()
