"""Regression coverage for #2080 SSE subscriber cleanup."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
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


class _ConnectedRequest(Request):
    async def is_disconnected(self) -> bool:
        return False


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


@pytest.mark.asyncio
async def test_unstarted_stream_response_unsubscribes_on_asgi_teardown(monkeypatch) -> None:
    session = _TrackedSession()
    monkeypatch.setattr(stream, "_get_rpc", lambda _session_id: (session, None))
    monkeypatch.setattr(stream, "_read_events", _empty_events)
    request = _request()
    response = await stream.chat_stream("s1", request)

    async def receive():
        return {"type": "http.disconnect"}

    async def send(_message):
        return None

    request._receive = receive
    await response(request.scope, receive, send)

    assert session.subscribers == set()


async def _empty_events(*_args, **_kwargs):
    return []


@pytest.mark.asyncio
async def test_rpc_failure_during_stream_replay_ends_sse_cleanly(monkeypatch) -> None:
    session = _TrackedSession()
    request = _ConnectedRequest(_request().scope)
    calls = 0

    async def read_events(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return [
                {
                    "seq": 0,
                    "conversation_uid": "conv-1",
                    "generation": "daemon-1",
                    "type": "snapshot",
                    "data": {"rows": [], "next_seq": 1},
                }
            ]
        raise HTTPException(status_code=503, detail="daemon unavailable")

    monkeypatch.setattr(stream, "_get_rpc", lambda _session_id: (session, None))
    monkeypatch.setattr(stream, "_read_events", read_events)
    response = await stream.chat_stream("s1", request)
    iterator = response.body_iterator

    first = await anext(iterator)
    assert '"type":"snapshot"' in first["data"]
    queue = next(iter(session.subscribers))
    queue.put_nowait(
        {
            "type": "chat_stream",
            "event": {
                "seq": 2,
                "conversation_uid": "conv-1",
                "generation": "daemon-1",
                "type": "row.append",
                "data": {"id": "row-1", "part": 0, "text": "x"},
            },
        }
    )

    with pytest.raises(StopAsyncIteration):
        await anext(iterator)

    assert session.subscribers == set()


@pytest.mark.asyncio
async def test_row_append_delta_does_not_deepcopy_streamed_event(monkeypatch) -> None:
    session = _TrackedSession()
    request = _ConnectedRequest(_request().scope)
    monkeypatch.setattr(stream, "_get_rpc", lambda _session_id: (session, None))
    monkeypatch.setattr(stream, "_read_events", _empty_events)

    def forbidden_deepcopy(_event):
        raise AssertionError("a streamed row.append delta was deep-copied")

    monkeypatch.setattr(stream.copy, "deepcopy", forbidden_deepcopy)
    response = await stream.chat_stream(
        "s1",
        request,
        after=0,
        conversation_uid="conv-1",
        generation="daemon-1",
    )
    event = {
        "seq": 1,
        "conversation_uid": "conv-1",
        "generation": "daemon-1",
        "type": "row.append",
        "data": {"id": "row-1", "part": 0, "text": "token"},
    }
    next(iter(session.subscribers)).put_nowait(
        {"type": "chat_stream", "event": event}
    )

    frame = await anext(response.body_iterator)
    assert '"type":"row.append"' in frame["data"]
    await response.body_iterator.aclose()
    assert session.subscribers == set()
