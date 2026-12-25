"""Content status survives the optional attached-session details RPC."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.routes import sessions

from kollabor.state.snapshots import McpServerInfo, McpSnapshot


@pytest.mark.asyncio
@pytest.mark.parametrize("matching", [True, False])
async def test_attached_content_details_require_matching_snapshot(monkeypatch, matching):
    wire = McpServerInfo(name="one", enabled=True, connected=True, tool_count=1, tools=["tool"])
    snapshot = McpSnapshot(servers=[McpServerInfo(**wire.to_dict())])
    details = {"one": {"connected": True, "tool_ids": ["tool" if matching else "other"],
                       "content_revision": "epoch:2", "content_notifications_available": False}}
    state = SimpleNamespace(get_mcp_state=AsyncMock(return_value=snapshot),
                            get_mcp_server_details=AsyncMock(return_value=details))
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session": SimpleNamespace(state=state)})
    response = (await sessions.get_session_mcp("session"))["servers"]["one"]
    if matching:
        assert response["content_revision"] == "epoch:2"
        assert response["content_notifications_available"] is False
    else:
        assert "content_revision" not in response
        assert "content_notifications_available" not in response
