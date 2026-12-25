"""Apps previews indicate the presence of a protected endpoint query."""

from kollabor.apps.service import _mcp_preview
from kollabor_agent.mcp_manager import MCPManager
from kollabor_ai import profile_manager


def test_saved_server_preview_keeps_query_mask(monkeypatch, tmp_path):
    secrets = {}
    monkeypatch.setattr(profile_manager, "_keyring_set", lambda key, value: secrets.__setitem__(key, value) or True)
    monkeypatch.setattr(profile_manager, "_keyring_get", secrets.get)
    manager = MCPManager(mcp_dir=tmp_path)
    manager.upsert_server("remote", {"type": "http", "url": "https://example.com/mcp?key=secret"})
    entry = manager.load_config()["servers"]["remote"]
    assert _mcp_preview(entry) == "https://example.com/mcp?••••••••"
