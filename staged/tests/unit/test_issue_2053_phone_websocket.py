import asyncio
import json

import pytest
from kollabor_engine import phone_link
from kollabor_engine.phone_link import PhoneLink


@pytest.mark.asyncio
async def test_phone_mux_bridges_two_authenticated_terminal_websockets(tmp_path, monkeypatch):
    auth_tokens = []

    async def app(scope, receive, send):
        await send({"type": "websocket.accept"})
        assert (await receive())["type"] == "websocket.connect"
        auth = json.loads((await receive())["text"])
        auth_tokens.append((scope["headers"], auth))
        while True:
            event = await receive()
            if event["type"] == "websocket.disconnect":
                return
            message = json.loads(event["text"])
            kind = message["type"]
            if kind == "open":
                await send({"type": "websocket.send", "text": json.dumps({"type": "ready"})})
            elif kind in {"input", "resize"}:
                await send({"type": "websocket.send", "text": json.dumps({"type": kind, "data": message})})
            elif kind == "close":
                await send({"type": "websocket.send", "text": json.dumps({"type": "exit", "code": 0})})
                await send({"type": "websocket.close", "code": 1000})
                return

    monkeypatch.setattr(phone_link, "get_token", lambda: "private-loopback-token")
    manager = PhoneLink(app, tmp_path)
    url = "/sessions/session-1/code/terminal"
    ids = ["a" * 32, "b" * 32]
    opened = await asyncio.gather(*(
        manager._websocket("phone", object(), {"op": "WS_OPEN", "id": mux_id, "path": url})
        for mux_id in ids
    ))
    assert opened == [{"opened": True}, {"opened": True}]
    assert len(manager.websockets) == 2
    assert await asyncio.gather(*(
        manager._websocket("phone", object(), {"op": "WS_MSG", "id": mux_id, "data": '{"type":"open"}'})
        for mux_id in ids
    )) == [{"sent": True}, {"sent": True}]
    ready = await asyncio.gather(*(
        manager._websocket("phone", object(), {"op": "WS_MSG", "id": mux_id})
        for mux_id in ids
    ))
    assert ready == [{"event": "message", "data": '{"type": "ready"}'}] * 2
    for kind in ("input", "resize"):
        result = await manager._websocket(
            "phone", object(), {"op": "WS_MSG", "id": ids[0], "data": json.dumps({"type": kind})}
        )
        assert result == {"sent": True}
        event = await manager._websocket("phone", object(), {"op": "WS_MSG", "id": ids[0]})
        assert json.loads(event["data"])["type"] == kind
    await manager._websocket("phone", object(), {"op": "WS_MSG", "id": ids[0], "data": '{"type":"close"}'})
    exit_event = await manager._websocket("phone", object(), {"op": "WS_MSG", "id": ids[0]})
    assert json.loads(exit_event["data"]) == {"type": "exit", "code": 0}
    await asyncio.gather(*(
        manager._websocket("phone", object(), {"op": "WS_CLOSE", "id": mux_id})
        for mux_id in ids
    ))
    assert not manager.websockets
    assert len(auth_tokens) == 2
    assert all(auth["token"] == "private-loopback-token" for _, auth in auth_tokens)
    assert all((b"authorization", b"Bearer private-loopback-token") in headers for headers, _ in auth_tokens)


@pytest.mark.asyncio
async def test_phone_disconnect_cancels_active_terminal_websocket(tmp_path, monkeypatch):
    cancelled = asyncio.Event()

    async def app(scope, receive, send):
        await send({"type": "websocket.accept"})
        await receive()
        await receive()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    monkeypatch.setattr(phone_link, "get_token", lambda: "private-loopback-token")
    manager = PhoneLink(app, tmp_path)
    mux_id = "c" * 32
    key = ("phone", mux_id)
    await manager._websocket(
        "phone",
        object(),
        {"op": "WS_OPEN", "id": mux_id, "path": "/sessions/session-1/code/terminal"},
    )
    task = manager.websockets[key].task

    manager._invalidate("phone", cause="disconnect")
    await cancelled.wait()
    await asyncio.gather(task, return_exceptions=True)

    assert task.cancelled()
    assert key not in manager.websockets


@pytest.mark.asyncio
async def test_phone_mux_preserves_terminal_output_burst(tmp_path, monkeypatch):
    sent = asyncio.Event()

    async def app(scope, receive, send):
        await send({"type": "websocket.accept"})
        await receive()
        await receive()
        for index in range(40):
            await send({"type": "websocket.send", "text": f"chunk-{index}"})
        sent.set()
        await asyncio.Future()

    monkeypatch.setattr(phone_link, "get_token", lambda: "private-loopback-token")
    manager = PhoneLink(app, tmp_path)
    mux_id = "d" * 32
    await manager._websocket(
        "phone",
        object(),
        {"op": "WS_OPEN", "id": mux_id, "path": "/sessions/session-1/code/terminal"},
    )
    websocket = manager.websockets[("phone", mux_id)]
    received = []
    try:
        while not sent.is_set() or not websocket.outgoing.empty():
            event = await manager._websocket("phone", object(), {"op": "WS_MSG", "id": mux_id})
            if event.get("event") == "message":
                received.append(event["data"])
        assert received == [f"chunk-{index}" for index in range(40)]
    finally:
        await manager._websocket("phone", object(), {"op": "WS_CLOSE", "id": mux_id})
