"""Interactive responses require engine authorization and remain available to paired phones."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from kollabor_engine import auth
from kollabor_engine.phone_link import PhoneLink
from kollabor_engine.routes import sessions
from kollabor_engine.server import create_app


@pytest.mark.asyncio
async def test_interaction_routes_require_engine_token(monkeypatch, tmp_path):
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("KOLLAB_ENGINE_BYPASS_AUTH", raising=False)
    monkeypatch.setattr(auth, "_current_token", "unit-engine-token")
    state = SimpleNamespace(get_mcp_elicitations=AsyncMock(return_value=[]),
                            respond_mcp_elicitation=AsyncMock(return_value=True))
    registry = {"session": SimpleNamespace(state=state)}
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    app = create_app()
    path = "/sessions/session/mcp/docs/interactions/" + "a" * 32
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/sessions/session/mcp/interactions")).status_code == 401
        assert (await client.post(path, json={"action": "accept", "content": {"name": "Ada"}})).status_code == 401
        assert (await client.get("/sessions/session/mcp/interactions",
                                 headers={"Authorization": "Bearer wrong"})).status_code == 401
        headers = {"Authorization": "Bearer unit-engine-token"}
        response = await client.post(path, headers=headers, json={"action": "accept", "content": {"name": "Ada"}})
        assert response.status_code == 200 and "Ada" not in response.text
        assert response.headers["cache-control"] == "no-store"
        assert (await client.get("/sessions/session/mcp/interactions", headers=headers)).status_code == 200
    state.respond_mcp_elicitation.assert_awaited_once_with("docs", "a" * 32, "accept", {"name": "Ada"})


def test_phone_route_policy_accepts_session_interactions():
    path = "/sessions/session/mcp/docs/interactions/" + "a" * 32
    assert PhoneLink._validate_http_request("POST", path, [["content-type", "application/json"]], 20)[0] == path
