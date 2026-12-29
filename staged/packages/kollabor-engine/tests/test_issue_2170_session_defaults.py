"""Session creation keeps the computer's configured approval mode (#2170)."""

from __future__ import annotations

import pytest
from kollabor_engine.routes import sessions
from starlette.requests import Request


def _request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/sessions",
            "headers": [],
            "query_string": b"",
        }
    )


def _body(**values) -> sessions.CreateSessionRequest:
    return sessions.CreateSessionRequest(
        profile="default",
        credentials=sessions.Credentials(
            provider="custom",
            api_key="test-key",
            model="test-model",
            base_url="http://127.0.0.1:9/v1",
        ),
        session_id="session-2170",
        **values,
    )


async def _create_with_captured_mode(
    monkeypatch, body: sessions.CreateSessionRequest
) -> str:
    captured: dict[str, str] = {}
    registry: dict[str, object] = {}
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)

    class CapturedSession:
        def __init__(self, **kwargs):
            captured["approval_mode"] = kwargs["approval_mode"]
            self.session_id = kwargs["session_id"]
            self.workspace = kwargs["workspace"]

        async def initialize(self) -> None:
            pass

        def to_dict(self) -> dict[str, str]:
            return {"session_id": self.session_id}

    monkeypatch.setattr(sessions, "EngineSession", CapturedSession)
    await sessions.create_session(body, _request())
    return captured["approval_mode"]


@pytest.mark.asyncio
async def test_omitted_approval_mode_leaves_the_computers_configured_default(
    monkeypatch, tmp_path_is_home
):
    assert await _create_with_captured_mode(monkeypatch, _body()) == ""


@pytest.mark.asyncio
async def test_explicit_approval_mode_is_still_applied(monkeypatch, tmp_path_is_home):
    assert (
        await _create_with_captured_mode(
            monkeypatch, _body(approval_mode="confirm_all")
        )
        == "confirm_all"
    )
