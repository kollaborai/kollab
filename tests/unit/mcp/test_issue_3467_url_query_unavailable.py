"""A locked query must not silently fall back to an older server definition."""

import json

from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_ai import profile_manager


def test_missing_protected_query_removes_prior_definition(monkeypatch, tmp_path):
    monkeypatch.setattr(profile_manager, "_keyring_get", lambda _key: None)
    (tmp_path / "mcp_settings.json").write_text(json.dumps({"servers": {
        "remote": {"type": "http", "url": "https://example.com/mcp",
                   "url_query_secret": "mcp-url-query-" + "1" * 32}
    }}))
    integration = MCPIntegration.__new__(MCPIntegration)
    integration.mcp_servers = {"remote": {"type": "http", "url": "https://old.example/mcp"}}
    integration.server_errors = {}
    integration._load_config_from_dir(tmp_path, "local")
    assert "remote" not in integration.mcp_servers
    assert integration.server_errors["remote"] == "secure_url_query_unavailable"
