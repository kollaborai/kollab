"""A changed credential directory must produce an actionable MCP state."""

import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import kollabor_agent.mcp_integration as integration_module
from kollabor_agent.mcp_connection_lease import MCPConnectionRegistry


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Needs an open-directory replacement fixture")
async def test_connect_reports_changed_storage_without_starting_the_server(monkeypatch, tmp_path):
    endpoint = "https://fixture.invalid/mcp"
    oauth = tmp_path / "oauth"
    oauth.mkdir(mode=0o700)
    registry = MCPConnectionRegistry(oauth, "fixture", endpoint)
    lease = await registry.acquire()
    lease.close()
    oauth.rename(tmp_path / "old-oauth")
    oauth.mkdir(mode=0o700)
    monkeypatch.setattr(integration_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": endpoint, "enabled": True}
    try:
        assert await integration._connect_and_list_tools("fixture", endpoint) == []
        assert integration.server_errors["fixture"] == "connection_guard_changed"
        assert "restore" in integration.start_errors["fixture"].lower()
        assert "fixture" not in integration.server_connections
        with pytest.raises(RuntimeError, match="ownership"):
            await integration.begin_mcp_authorization("fixture", "http://127.0.0.1:1234/callback")
        assert integration.server_errors["fixture"] == "connection_guard_changed"
        assert not integration._oauth_attempts
        receiver = SimpleNamespace(start=AsyncMock(return_value="http://127.0.0.1:1234/callback"), close=AsyncMock())
        monkeypatch.setattr(integration_module, "MCPLoopbackCallback", lambda _callback: receiver)
        with pytest.raises(RuntimeError, match="ownership"):
            await integration.begin_local_mcp_authorization("fixture")
        receiver.close.assert_awaited_once()
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_retry_clears_stale_ownership_warning_before_a_new_failure(monkeypatch, tmp_path):
    endpoint = "https://fixture.invalid/mcp"
    monkeypatch.setattr(integration_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": endpoint, "enabled": True}
    integration.server_errors["fixture"] = "connection_guard_changed"
    integration.start_errors["fixture"] = integration_module.MCP_OWNERSHIP_CHANGED_MESSAGE
    integration._mcp_authorization_inputs = AsyncMock(side_effect=ValueError("different failure"))
    try:
        with pytest.raises(ValueError, match="different failure"):
            await integration.begin_mcp_authorization("fixture", "http://127.0.0.1:1234/callback")
        assert integration.server_errors.get("fixture") != "connection_guard_changed"
        assert integration.start_errors.get("fixture") != integration_module.MCP_OWNERSHIP_CHANGED_MESSAGE
        registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", endpoint)
        async with registry.forget_guard():
            pass
    finally:
        await integration.shutdown()
