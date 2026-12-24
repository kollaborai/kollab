"""POST /sessions/{id}/code/fs/resolve passes the names on to the session's daemon (#3304)."""

import asyncio
import json
from types import SimpleNamespace

from fastapi import FastAPI  # type: ignore[import-not-found]
from fastapi.testclient import TestClient  # type: ignore[import-not-found]
from kollabor_engine.routes import code  # type: ignore[import-not-found]


def test_the_names_go_to_the_daemon_and_its_answer_comes_back(monkeypatch):
    calls = []
    body = {"success": True, "data": {"root": "/ws", "files": {"plan.md": "/ws/plan.md"}}}

    async def code_call(op, params):
        await asyncio.sleep(0)
        calls.append((op, params))
        return {"status": 200, "body": body}

    session = SimpleNamespace(session_id="s1", alive=True, state=SimpleNamespace(code_call=code_call))
    monkeypatch.setattr(code, "get_session_registry", lambda: {"s1": session})
    app = FastAPI()
    app.include_router(code.router)

    with TestClient(app) as client:
        response = client.post("/sessions/s1/code/fs/resolve", content=json.dumps({"names": ["plan.md"]}))

    assert response.status_code == 200
    assert response.json() == body
    assert response.headers["cache-control"] == "no-store"
    assert calls == [("fs.resolve", {"names": ["plan.md"]})]
