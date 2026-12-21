from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from kollabor_engine import server
from kollabor_engine.routes import sidebar, stream

from kollabor_rpc import RpcMethodNotFound


class _LegacyRpc:
    def __init__(self):
        self.calls = []

    async def call(self, method, params, *, timeout=None):
        self.calls.append((method, params))
        if method == "state.chat_stream.add_input":
            raise RpcMethodNotFound(f"method not found: {method}")
        raise AssertionError(f"unexpected daemon method: {method}")


class _Session:
    def __init__(self):
        self.rpc = _LegacyRpc()
        self.daemon = SimpleNamespace(rpc=self.rpc)
        self.messages = []

    async def send_message(self, content, **kwargs):
        self.messages.append((content, kwargs))
        return {"accepted": True, "request_id": kwargs.get("request_id")}


def test_legacy_daemon_accepts_plain_text_input_via_send_message(monkeypatch):
    session = _Session()
    registry = {"s1": session}
    monkeypatch.setattr(server, "get_session_registry", lambda: registry)
    monkeypatch.setattr(sidebar, "get_session_registry", lambda: registry)
    monkeypatch.setattr(stream, "get_session_registry", lambda: registry)
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    client = TestClient(server.create_app())

    response = client.post(
        "/sessions/s1/inputs",
        json={"id": "web-a1", "text": "/quit", "attachments": []},
    )

    assert response.status_code == 202
    assert response.json() == {"id": "web-a1", "state": "started"}
    assert session.rpc.calls == [
        ("state.chat_stream.add_input", {"id": "web-a1", "text": "/quit", "attachments": []})
    ]
    assert session.messages == [("/quit", {"request_id": "web-a1"})]


@pytest.mark.parametrize(
    "extra_input",
    [
        {
            "attachments": [
                {
                    "name": "note.txt",
                    "content_type": "text/plain",
                    "data_url": "data:text/plain;base64,aGk=",
                }
            ]
        },
        {"goal_reply_id": "goal-0123456789abcdef0123456789abcdef"},
    ],
    ids=["attachments", "private-goal-reply"],
)
def test_legacy_daemon_does_not_drop_input_metadata(monkeypatch, extra_input):
    session = _Session()
    registry = {"s1": session}
    monkeypatch.setattr(server, "get_session_registry", lambda: registry)
    monkeypatch.setattr(sidebar, "get_session_registry", lambda: registry)
    monkeypatch.setattr(stream, "get_session_registry", lambda: registry)
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    client = TestClient(server.create_app())

    response = client.post(
        "/sessions/s1/inputs",
        json={"id": "web-a1", "text": "hello", "attachments": [], **extra_input},
    )

    assert response.status_code == 426
    assert response.json()["detail"] == stream.AGENT_NEEDS_RESTART
    assert session.messages == []
