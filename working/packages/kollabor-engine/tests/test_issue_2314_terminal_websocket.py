"""The engine's terminal WebSocket accepts its handshake through app wiring (#2314)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from kollabor_engine import auth, server
from kollabor_engine.server import create_app
from starlette.websockets import WebSocketDisconnect


def test_terminal_websocket_reaches_authentication_through_the_real_app(
    monkeypatch, tmp_path
):
    session = SimpleNamespace(
        session_id="session", webui_owned=True, shutdown=AsyncMock()
    )
    monkeypatch.setattr(server, "_sessions", {"session": session})
    monkeypatch.setattr(auth, "_current_token", "")
    monkeypatch.setattr(auth, "_token_file", lambda: tmp_path / "missing-token")

    with TestClient(create_app()) as client:
        with pytest.raises(WebSocketDisconnect) as closed:
            with client.websocket_connect("/sessions/session/code/terminal") as ws:
                ws.send_json({"type": "auth", "token": ""})
                ws.receive_text()

    assert closed.value.code == 4401
