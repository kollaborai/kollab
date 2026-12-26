"""The Apps MCP writer returns safe values and preserves masked edits."""

import json

import pytest

from kollabor_agent.mcp_manager import MCPManager
from kollabor_agent.mcp_url_secret import resolve_url_query
from kollabor_ai import profile_manager


def test_manager_masks_and_preserves_endpoint_query_and_environment(tmp_path, monkeypatch):
    secrets = {}
    monkeypatch.setattr(profile_manager, "_keyring_set", lambda key, value: secrets.__setitem__(key, value) or True)
    monkeypatch.setattr(profile_manager, "_keyring_get", secrets.get)
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    url = "https://example.com/mcp?token=fixture-query-secret"
    saved = manager.upsert_server(
        "remote", {"type": "http", "url": url, "env": {"KEY": "fixture-env-secret"}}
    )
    assert "fixture-query-secret" not in json.dumps(saved)
    assert "fixture-env-secret" not in json.dumps(saved)
    assert saved["url"] == "https://example.com/mcp?••••••••"
    manager.upsert_server("remote", {**saved, "description": "updated"})
    actual = json.loads(manager.config_path.read_text())["servers"]["remote"]
    assert resolve_url_query(actual)["url"] == url
    assert "fixture-query-secret" not in manager.config_path.read_text()
    assert actual["env"]["KEY"] == "fixture-env-secret"
    with pytest.raises(ValueError, match="Re-enter the query"):
        manager.upsert_server("remote", {**saved, "url": "https://other.example/mcp?••••••••"})
    assert resolve_url_query(json.loads(manager.config_path.read_text())["servers"]["remote"])["url"] == url
