"""Code routes open sessions discovered after the engine started (#2088)."""

from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from kollabor_engine import server
from kollabor_engine.routes import code
from starlette.requests import Request


@pytest.mark.asyncio
async def test_code_route_opens_a_discovered_session(monkeypatch):
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    session_id = "discovered-agent"
    calls = []

    async def code_call(op, params):
        calls.append((op, params))
        return {"status": 200, "body": {"success": True, "data": {"opened": True}}}

    session = SimpleNamespace(session_id=session_id, alive=True, state=SimpleNamespace(code_call=code_call))
    registry = {}
    monkeypatch.setattr(code, "get_session_registry", lambda: registry)

    async def open_discovered(request: Request):
        registry[request.path_params["session_id"]] = session

    monkeypatch.setattr(server, "open_named_session", open_discovered)
    app = server.create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(f"/sessions/{session_id}/code/settings")

    assert response.status_code == 200
    assert response.json() == {"success": True, "data": {"opened": True}}
    assert calls == [("settings", {})]
