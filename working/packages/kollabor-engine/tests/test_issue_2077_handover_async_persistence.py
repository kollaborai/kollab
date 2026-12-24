"""A WebUI handover presence scan must not block async session creation."""

import asyncio
import os
import threading
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from kollabor_engine.handover import HandoverStore
from kollabor_engine.hub_bridge import HubBridge
from kollabor_engine.routes import sessions
from starlette.requests import Request


@pytest.mark.asyncio
async def test_webui_session_handover_presence_lookup_keeps_loop_responsive(
    monkeypatch, tmp_path
):
    loop = asyncio.get_running_loop()
    canary = asyncio.Event()
    observed = []

    def slow_presence(*_args, **_kwargs):
        canary.clear()
        on_loop = threading.current_thread() is threading.main_thread()
        if on_loop:
            loop.call_soon(canary.set)
        else:
            loop.call_soon_threadsafe(canary.set)
        threading.Event().wait(0.08)
        observed.append((on_loop, canary.is_set()))
        return []

    monkeypatch.setattr(HubBridge, "get_agents", slow_presence)
    store = HandoverStore(38400, path=tmp_path / "handover.json")
    store.acquire()
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/sessions",
            "headers": [(b"x-kollab-session-source", b"webui")],
            "query_string": b"",
        }
    )
    request.scope["app"] = SimpleNamespace(state=SimpleNamespace(handover_store=store))
    registry = {}
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)

    class SpawnedSession:
        def __init__(self, **kwargs):
            self.session_id = kwargs["session_id"]
            self.workspace = os.getcwd()
            self.requested_identity = "worker"
            self.agent = "worker"
            self.profile = None
            self.created_at = datetime.now(timezone.utc)
            self.conversation_id = "conversation"
            self.display_name = "worker"
            self.webui_owned = True
            self.daemon = SimpleNamespace(
                pid=os.getpid(),
                project=os.getcwd(),
                identity="worker",
                agent_name="worker",
                socket_path="socket",
            )

        async def initialize(self, on_spawned=None):
            await on_spawned(self)

        def to_dict(self):
            return {"session_id": self.session_id}

        async def shutdown(self):
            return None

    monkeypatch.setattr(sessions, "EngineSession", SpawnedSession)
    sessions._pending_session_ids.clear()

    await sessions.create_session(
        sessions.CreateSessionRequest(session_id="probe-session"), request
    )

    assert observed and all(
        not on_loop and responsive for on_loop, responsive in observed
    ), "WebUI handover presence lookup blocked event-loop callbacks"
