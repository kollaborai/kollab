"""A missing saved client never falls back to anonymous connection."""

from unittest.mock import Mock

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
@pytest.mark.parametrize("reference", [None, "", "not-an-owned-registration"])
async def test_unavailable_registration_blocks_connection(monkeypatch, tmp_path, reference):
    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    monkeypatch.setattr(mcp_integration.MCPTokenStorage, "has_prior_attempt", lambda *_args: False)
    connection = Mock()
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.configured_server = lambda _name: None
    integration.mcp_servers["remote"] = {
        "type": "http", "url": "https://resource.example/mcp", "client_registration_ref": reference,
    }
    await integration.connect_mcp_server("remote")
    connection.assert_not_called()
    assert integration.server_errors["remote"] == "registration_unavailable"
