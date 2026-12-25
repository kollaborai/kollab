"""Clearing a saved server must not restart its previous definition."""

from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_empty_current_definition_does_not_reuse_previous_server(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.configured_server = lambda _name: {}
    integration.mcp_servers["server"] = {"type": "http", "url": "https://old.example/mcp"}
    integration.session_servers["server"] = {"enabled": True}
    integration._connect_and_list_tools_unlocked = AsyncMock()
    await integration.connect_mcp_server("server")
    integration._connect_and_list_tools_unlocked.assert_not_awaited()
    assert "program" in integration.start_errors["server"].lower()
