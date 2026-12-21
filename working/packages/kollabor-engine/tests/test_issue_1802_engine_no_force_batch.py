"""Issue #1802: daemon-backed assistant Send Now batches are admitted."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.routes import messages
from kollabor_engine.session import EngineSession
from test_assistant_route import _FakeRegistry, _FakeSession, _install_fake_assistant_stream

from kollabor.state.handlers import register_state_handlers
from kollabor.state.remote import RemoteStateService


@pytest.mark.asyncio
async def test_issue_1802_remote_session_forwards_batch_to_daemon_handler():
    result = {
        "accepted": True,
        "complete": True,
        "accepted_count": 2,
        "reason": None,
        "results": [
            {"accepted": True, "request_id": "queued-b"},
            {"accepted": True, "request_id": "queued-c"},
        ],
    }
    local_state = SimpleNamespace(send_message_batch=AsyncMock(return_value=result))

    class Server:
        def __init__(self):
            self.handlers = {}
            self.timeout = None

        def register(self, name, handler):
            self.handlers[name] = handler

    server = Server()
    register_state_handlers(server, local_state)

    class Rpc:
        async def call(self, name, params, *, timeout):
            server.timeout = timeout
            return await server.handlers[name](params)

    remote = RemoteStateService(Rpc())
    session = SimpleNamespace(alive=True, state=remote)
    assert not hasattr(session, "daemon")
    batch = [
        {"content": "B", "request_id": "queued-b"},
        {"content": "C", "request_id": "queued-c"},
    ]

    accepted = await EngineSession.send_message_batch(
        session, batch, expected_active_request_ids=("active-a",)
    )

    assert accepted == result
    local_state.send_message_batch.assert_awaited_once_with(
        batch,
        expected_active_request_ids=("active-a",),
        on_attempt=None,
        on_admission=None,
    )
    assert server.timeout >= 45.0


@pytest.mark.asyncio
async def test_issue_1802_assistant_route_submits_ordered_send_now_batch(monkeypatch):
    session = _FakeSession(
        [
            {"type": "token", "text": "B", "request_id": "queued-b"},
            {"type": "token", "text": "C", "request_id": "queued-c"},
            {"type": "turn_complete", "request_ids": ["queued-b", "queued-c"]},
        ]
    )
    results = [
        {"accepted": True, "request_id": "queued-b"},
        {"accepted": True, "request_id": "queued-c"},
    ]

    async def admit_batch(items, *, expected_active_request_ids, on_attempt, on_admission):
        assert expected_active_request_ids == ("active-a",)
        assert [item["content"] for item in items] == ["B", "C"]
        for index, result in enumerate(results):
            on_attempt(index)
            on_admission(index, result)
        return {
            "accepted": True,
            "complete": True,
            "accepted_count": 2,
            "reason": None,
            "results": results,
        }

    session.send_message_batch = AsyncMock(side_effect=admit_batch)
    monkeypatch.setattr(messages, "get_session_registry", lambda: _FakeRegistry(session))
    captured, _, _ = _install_fake_assistant_stream(monkeypatch)

    response = await messages.assistant_transport(
        session.session_id,
        messages.AssistantRequest(
            commands=[
                {"type": "add-message", "message": {"id": "queued-b", "parts": [{"type": "text", "text": "B"}]}},
                {"type": "add-message", "message": {"id": "queued-c", "parts": [{"type": "text", "text": "C"}]}},
            ],
            state={"messages": []},
            force_next_turn=True,
            force_after_request_ids=["active-a"],
        ),
    )
    async for _chunk in response.stream:
        pass

    session.send_message_batch.assert_awaited_once()
    assert not session.send_message.await_count
    user_messages = [
        message
        for message in captured["controller"].state["messages"]
        if message.get("role") == "user"
    ]
    assert [message["content"] for message in user_messages] == ["B", "C"]
    assert captured["controller"].errors == []


@pytest.mark.asyncio
async def test_issue_1802_rpc_timeout_reports_batch_members_as_uncertain(monkeypatch):
    monkeypatch.setattr(messages, "EVENT_IDLE_TIMEOUT_SECONDS", 0.01)
    session = _FakeSession([{"type": "turn_complete", "request_ids": ["queued-b"]}])

    async def timeout_batch(items, *, expected_active_request_ids, on_attempt, on_admission):
        assert expected_active_request_ids == ("active-a",)
        on_attempt(0)
        on_attempt(1)
        raise TimeoutError("daemon admission response timed out")

    session.send_message_batch = AsyncMock(side_effect=timeout_batch)
    monkeypatch.setattr(messages, "get_session_registry", lambda: _FakeRegistry(session))
    captured, _, _ = _install_fake_assistant_stream(monkeypatch)
    body = messages.AssistantRequest(
        commands=[
            {"type": "add-message", "message": {"id": "queued-b", "parts": [{"type": "text", "text": "B"}]}},
            {"type": "add-message", "message": {"id": "queued-c", "parts": [{"type": "text", "text": "C"}]}},
        ],
        state={"messages": []},
        force_next_turn=True,
        force_after_request_ids=["active-a"],
    )

    response = await messages.assistant_transport(session.session_id, body)
    async for _chunk in response.stream:
        pass

    assert "Possibly accepted despite the admission error: queued-b." in captured[
        "controller"
    ].errors[0]
    assert "Not submitted: queued-c." in captured["controller"].errors[0]
