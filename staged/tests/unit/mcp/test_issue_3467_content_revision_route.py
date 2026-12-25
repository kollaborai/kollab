"""The web UI receives the connected server's content revision."""

from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions

from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
async def test_content_revision_reaches_session_response(monkeypatch):
    config = {"one": {"type": "http", "url": "https://one.invalid/mcp", "enabled": True}}
    connection = SimpleNamespace(initialized=True, capabilities=["resources"], content_revision="epoch:1")
    integration = SimpleNamespace(mcp_servers=config, session_servers=config, server_connections={"one": connection},
                                  server_errors={}, tool_registry={})
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session": SimpleNamespace(state=state)})
    response = await sessions.get_session_mcp("session")
    assert response["servers"]["one"]["content_revision"] == "epoch:1"
