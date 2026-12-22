import pytest
from kollabor_engine.phone_link import PhoneLink, PhoneLinkError


@pytest.mark.asyncio
async def test_phone_mux_rejects_terminal_message_over_256_kib_utf8(tmp_path, monkeypatch):
    async def app(scope, receive, send):
        await send({"type": "websocket.accept"})
        await receive()
        await receive()
        await receive()

    monkeypatch.setattr("kollabor_engine.phone_link.get_token", lambda: "token")
    manager = PhoneLink(app, tmp_path)
    stream = "f" * 32
    await manager._websocket("phone", object(), {"op": "WS_OPEN", "id": stream, "path": "/sessions/s/code/terminal"})
    payload = "🙂" * 65537
    assert len(payload) < 256 * 1024
    assert len(payload.encode("utf-8")) > 256 * 1024
    with pytest.raises(PhoneLinkError, match="WebSocket message exceeds its limit"):
        await manager._websocket("phone", object(), {"op": "WS_MSG", "id": stream, "data": payload})
    await manager._websocket("phone", object(), {"op": "WS_CLOSE", "id": stream})
