"""Session creation must resolve workspace agents without blocking the engine loop."""

import asyncio
import threading

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import sessions
from starlette.requests import Request


@pytest.mark.asyncio
async def test_create_session_agent_lookup_keeps_event_loop_responsive(monkeypatch):
    loop = asyncio.get_running_loop()
    canary = threading.Event()
    observed = []

    def slow_lookup(*_args, **_kwargs):
        threading.Event().wait(0.08)
        observed.append(canary.is_set())
        return None

    monkeypatch.setattr(sessions, "_resolve_agent", slow_lookup)
    loop.call_later(0.01, canary.set)
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/sessions",
            "headers": [],
            "query_string": b"",
            "server": ("test", 80),
            "client": ("test", 80),
            "scheme": "http",
            "root_path": "",
        }
    )

    with pytest.raises(HTTPException) as error:
        await sessions.create_session(
            sessions.CreateSessionRequest(agent="slow-agent"), request
        )

    assert error.value.status_code == 404
    assert observed and all(observed), "session agent lookup blocked event-loop callbacks"
