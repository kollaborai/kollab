"""Automatic idle cleanup for PhoneLink's HTTP terminal bridge (#1896)."""

from threading import Event
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from kollabor_engine.routes import code


def test_abandoned_link_detaches_after_idle_deadline(monkeypatch):
    clock_values = iter((100.0, 100.0, 161.0))
    calls = []
    detached = Event()

    class Daemon:
        async def code_call(self, op, params):
            calls.append((op, params))
            if op == "terminal.detach":
                detached.set()
            return {"status": 200, "body": {"success": True, "data": {}}}

    session_id = "agent@device"
    daemon = Daemon()
    session = SimpleNamespace(session_id=session_id, alive=True, state=daemon)
    monkeypatch.setattr(code, "get_session_registry", lambda: {session_id: session})
    monkeypatch.setattr(code, "_terminal_links", {})
    monkeypatch.setattr(code, "_terminal_clock", lambda: next(clock_values, 161.0))
    app = FastAPI()
    app.include_router(code.router)

    with TestClient(app) as client:
        response = client.post(f"/sessions/{session_id}/code/terminal/links")
        assert response.status_code == 200
        link = response.json()["data"]["link"]
        assert detached.wait(timeout=10), "an abandoned terminal link was not detached"

    assert link not in code._terminal_links
    assert calls == [("terminal.detach", {"link": link})]
