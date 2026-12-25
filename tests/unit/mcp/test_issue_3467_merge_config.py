"""A session reconnect applies the current remote definition safely."""

import json
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.mcp_url_secret import MCPQueryStorageUnavailable
from kollabor_ai import profile_manager


@pytest.mark.asyncio
async def test_invalid_remote_client_metadata_does_not_start(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.configured_server = lambda _name: None
    integration.mcp_servers["remote"] = {
        "type": "http", "url": "https://example.com/mcp", "client_metadata_url": "http://invalid.example/client.json",
    }
    integration._connect_and_list_tools_unlocked = AsyncMock()
    await integration.connect_mcp_server("remote")
    integration._connect_and_list_tools_unlocked.assert_not_awaited()
    assert "metadata" in integration.start_errors["remote"].lower()


@pytest.mark.asyncio
async def test_locked_query_does_not_reconnect_an_old_definition(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    monkeypatch.setattr(profile_manager, "_keyring_get", lambda _key: None)
    (tmp_path / "mcp_settings.json").write_text(json.dumps({"servers": {
        "remote": {"type": "http", "url": "https://example.com/mcp",
                   "url_query_secret": "mcp-url-query-" + "1" * 32},
    }}))
    integration = MCPIntegration(workspace=tmp_path)
    integration.global_mcp_dirs = [tmp_path]
    integration.local_mcp_dirs = []
    integration.mcp_servers["remote"] = {"type": "http", "url": "https://old.example/mcp"}
    integration._connect_and_list_tools_unlocked = AsyncMock()
    with pytest.raises(MCPQueryStorageUnavailable):
        await integration.connect_mcp_server("remote")
    integration._connect_and_list_tools_unlocked.assert_not_awaited()
    assert integration.server_errors["remote"] == "secure_url_query_unavailable"
