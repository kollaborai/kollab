"""A locked URL query is visible in the session status response."""

from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions

from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
async def test_query_store_error_reaches_session_response(monkeypatch):
    integration = SimpleNamespace(
        mcp_servers={}, session_servers={}, server_connections={}, tool_registry={},
        server_errors={"remote": "secure_url_query_unavailable"},
    )
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session": SimpleNamespace(state=state)})
    server = (await sessions.get_session_mcp("session"))["servers"]["remote"]
    assert server["status"] == "disconnected"
    assert server["error_code"] == "secure_url_query_unavailable"
