"""Connected MCP servers expose their actionable recovery state over the engine API."""

from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions

from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
@pytest.mark.parametrize("error", ["scope_revoke_pending", "change_notifications_recovering"])
async def test_connected_server_error_reaches_engine_response(monkeypatch, error):
    config = {"one": {"type": "http", "url": "https://one.invalid/mcp", "enabled": True}}
    integration = SimpleNamespace(
        mcp_servers=config,
        session_servers=config,
        server_connections={"one": SimpleNamespace(initialized=True, capabilities=["tools"])},
        server_errors={"one": error},
        tool_registry={},
    )
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session": SimpleNamespace(state=state)})
    response = await sessions.get_session_mcp("session")
    assert response["servers"]["one"]["status"] == "connected"
    assert response["servers"]["one"]["error_code"] == error
