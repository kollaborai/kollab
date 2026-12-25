"""The UI must know when resource content cannot be monitored."""

from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions

from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
async def test_resource_monitor_unavailable_reaches_session_response(monkeypatch):
    config = {"one": {"type": "http", "url": "https://one.invalid/mcp", "enabled": True}}
    connection = SimpleNamespace(initialized=True, capabilities=["resources"], resource_notifications_available=False)
    integration = SimpleNamespace(mcp_servers=config, session_servers=config, server_connections={"one": connection},
                                  server_errors={}, tool_registry={})
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session": SimpleNamespace(state=state)})
    server = (await sessions.get_session_mcp("session"))["servers"]["one"]
    assert server["resource_notifications_available"] is False
