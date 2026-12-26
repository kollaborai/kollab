"""A disabled server still reports a failed stop over the engine API."""

from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions

from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
async def test_disabled_server_stop_failure_reaches_engine_response(monkeypatch):
    config = {"one": {"type": "http", "url": "https://one.invalid/mcp", "enabled": False}}
    integration = SimpleNamespace(
        mcp_servers=config,
        session_servers=config,
        server_connections={},
        server_errors={"one": "server_stop_failed"},
        tool_registry={},
    )
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session": SimpleNamespace(state=state)})
    response = await sessions.get_session_mcp("session")
    assert response["servers"]["one"]["status"] == "disconnected"
    assert response["servers"]["one"]["error_code"] == "server_stop_failed"
