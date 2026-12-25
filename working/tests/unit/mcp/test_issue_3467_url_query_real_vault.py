"""Query credentials survive through an isolated encrypted vault."""

import json

from kollabor_agent.mcp_manager import MCPManager
from kollabor_agent.mcp_url_secret import resolve_url_query
from kollabor_config import config_utils


def test_query_round_trip_uses_isolated_vault(monkeypatch, tmp_path):
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: tmp_path)
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.delenv("KOLLAB_KEY_ENCRYPTION_PASSWORD", raising=False)
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    url = "https://example.com/mcp?credential=vault-fixture-secret"
    manager.upsert_server("remote", {"type": "http", "url": url})
    config_bytes = manager.config_path.read_bytes()
    vault_bytes = (tmp_path / "vault" / "secrets.enc").read_bytes()
    assert b"vault-fixture-secret" not in config_bytes
    assert b"vault-fixture-secret" not in vault_bytes
    assert resolve_url_query(json.loads(config_bytes)["servers"]["remote"])["url"] == url
