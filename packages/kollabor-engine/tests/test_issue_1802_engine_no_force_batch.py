"""Issue #1802: the assistant route ignores the retired force_next_turn fields.

No client sends those fields any more, so the route must not treat them as
Send Now. The request model drops unknown body fields: a body that still
carries them is admitted like any other add-message, with no batch RPC.
"""

from unittest.mock import ANY, AsyncMock

import pytest
from kollabor_engine.routes import messages
from test_assistant_route import _FakeRegistry, _FakeSession, _install_fake_assistant_stream


@pytest.mark.asyncio
async def test_issue_1802_retired_force_fields_are_ignored(monkeypatch):
    body = messages.AssistantRequest.model_validate(
        {
            "commands": [
                {"type": "add-message", "message": {"parts": [{"type": "text", "text": "hello"}]}}
            ],
            "state": {"client": "test"},
            "force_next_turn": True,
            "force_after_request_ids": ["active-a"],
        }
    )
    session = _FakeSession([{"type": "turn_complete", "input_tokens": 2}])
    session.send_message_batch = AsyncMock(name="send_message_batch")
    monkeypatch.setattr(messages, "get_session_registry", lambda: _FakeRegistry(session))
    captured, _, _ = _install_fake_assistant_stream(monkeypatch)

    response = await messages.assistant_transport(session.session_id, body)
    async for _chunk in response.stream:
        pass

    session.send_message_batch.assert_not_awaited()
    session.send_message.assert_awaited_once_with("hello", request_id=ANY)
    assert captured["controller"].errors == []
    assert "force_next_turn" not in body.model_dump()
