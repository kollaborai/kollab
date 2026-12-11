"""Session creation must not repeat workspace checks on the engine loop."""

import asyncio
import threading

import pytest
from kollabor_engine import session as session_module
from kollabor_engine.routes import sessions
from starlette.requests import Request


@pytest.mark.asyncio
async def test_create_session_offloads_constructor_workspace_checks(monkeypatch, tmp_path):
    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    canary = threading.Event()
    observed = []
    original_exists = session_module.Path.exists

    def slow_exists(path):
        if path == tmp_path:
            threading.Event().wait(0.08)
            observed.append((canary.is_set(), threading.get_ident() != loop_thread))
        return original_exists(path)

    async def initialize(_self, **_kwargs):
        return None

    monkeypatch.setattr(session_module.Path, "exists", slow_exists)
    monkeypatch.setattr(session_module.EngineSession, "initialize", initialize)
    monkeypatch.setattr(sessions, "remember_workspace", lambda _path: None)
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
    loop.call_later(0.01, canary.set)

    await sessions.create_session(
        sessions.CreateSessionRequest(
            workspace=str(tmp_path),
            credentials=sessions.Credentials(provider="openai", model="probe", api_key="key"),
        ),
        request,
    )

    assert observed and all(callback_ran and worker_thread for callback_ran, worker_thread in observed), (
        f"session constructor workspace check blocked event loop: {observed}"
    )
