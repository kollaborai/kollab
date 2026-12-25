"""The Apps MCP writer returns safe values and preserves masked edits."""

import json

import pytest

from kollabor_agent.mcp_manager import MCPManager


def test_manager_masks_and_preserves_endpoint_query_and_environment(tmp_path):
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
    assert actual["url"] == url
    assert actual["env"]["KEY"] == "fixture-env-secret"
    with pytest.raises(ValueError, match="Re-enter the query"):
        manager.upsert_server("remote", {**saved, "url": "https://other.example/mcp?••••••••"})
    assert json.loads(manager.config_path.read_text())["servers"]["remote"]["url"] == url
