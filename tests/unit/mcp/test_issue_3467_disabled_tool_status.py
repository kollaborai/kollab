"""Disabled MCP tools must not be presented as available."""

from types import SimpleNamespace

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_manager import MCPManager


@pytest.mark.asyncio
async def test_disabled_tools_are_excluded_from_session_and_manager_status(tmp_path, monkeypatch):
    config = {"one": {"type": "http", "url": "https://one.invalid/mcp", "enabled": True}}
    integration = SimpleNamespace(
        mcp_servers=config,
        session_servers=config,
        server_connections={"one": SimpleNamespace(initialized=True, capabilities=["tools"])},
        server_errors={"one": "scope_revoke_pending"},
        tool_registry={
            "enabled": {"server": "one", "remote_name": "enabled", "enabled": True},
            "disabled": {"server": "one", "remote_name": "disabled", "enabled": False},
        },
    )
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    snapshot = await state.get_mcp_state()
    assert snapshot.total_tools == 1
    assert snapshot.servers[0].tool_count == 1
    details = (await state.get_mcp_server_details())["one"]
    assert [tool["name"] for tool in details["tool_details"]] == ["enabled"]
    manager = MCPManager(mcp_dir=tmp_path)
    monkeypatch.setattr(manager, "load_config", lambda: {"servers": config})
    assert manager.get_server_status("one", integration)["tool_count"] == 1
    all_status = manager.list_servers(integration)
    assert all_status["total_tools"] == 1
    assert all_status["servers"]["one"]["tools"] == ["enabled"]
