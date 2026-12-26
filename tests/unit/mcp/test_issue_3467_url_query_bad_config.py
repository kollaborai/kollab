"""Malformed saved query references do not hide unrelated servers."""

import json

import pytest
from kollabor_engine.routes import mcp

from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_malformed_url_with_query_reference_does_not_break_other_servers(monkeypatch, tmp_path):
    config = {"servers": {
        "bad": {"type": "http", "url": "https://[", "url_query_secret": "mcp-url-query-" + "1" * 32},
        "good": {"type": "http", "url": "https://example.com/mcp"},
    }}
    path = tmp_path / "mcp_settings.json"
    path.write_text(json.dumps(config))
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", path)
    listed = await mcp.list_servers()
    assert "good" in listed["servers"]
    assert "url_query_secret" not in listed["servers"]["bad"]
    integration = MCPIntegration.__new__(MCPIntegration)
    integration.mcp_servers = {}
    integration.server_errors = {}
    integration._load_config_from_dir(tmp_path, "global")
    assert "good" in integration.mcp_servers
    assert "bad" not in integration.mcp_servers
