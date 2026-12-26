"""Attached sessions expose monitoring status without changing old snapshots."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.routes import sessions

from kollabor.state.snapshots import McpServerInfo, McpSnapshot


@pytest.mark.asyncio
async def test_resource_monitor_status_uses_matching_optional_details(monkeypatch):
    server = McpServerInfo(name="one", enabled=True, connected=True, tools=["probe"])
    snapshot = McpSnapshot(servers=[McpServerInfo(**server.to_dict())])
    details = {"one": {"connected": True, "tool_ids": ["probe"], "resource_notifications_available": False}}
    state = SimpleNamespace(get_mcp_state=AsyncMock(return_value=snapshot),
                            get_mcp_server_details=AsyncMock(return_value=details))
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session": SimpleNamespace(state=state)})
    result = await sessions.get_session_mcp("session")
    assert result["servers"]["one"]["resource_notifications_available"] is False
