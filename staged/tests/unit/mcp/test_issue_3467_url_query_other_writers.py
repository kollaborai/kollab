"""Other manager writes cannot persist newly supplied URL query secrets."""

import json

from kollabor_agent.mcp_manager import MCPManager
from kollabor_agent.mcp_url_secret import resolve_url_query
from kollabor_ai import profile_manager


def test_bulk_and_setup_writers_protect_new_query(monkeypatch, tmp_path):
    values = {}
    monkeypatch.setattr(profile_manager, "_keyring_set", lambda key, value: values.__setitem__(key, value) or True)
    monkeypatch.setattr(profile_manager, "_keyring_get", values.get)
    manager = MCPManager(mcp_dir=tmp_path)
    first = {"type": "http", "url": "https://example.com/mcp?key=first-secret"}
    manager.save_config({"servers": {"first": first}})
    assert "first-secret" not in manager.config_path.read_text()
    second = {"type": "http", "url": "https://example.com/mcp?key=second-secret"}
    manager.insert_server_if_absent("second", second)
    assert "second-secret" not in manager.config_path.read_text()
    servers = json.loads(manager.config_path.read_text())["servers"]
    assert resolve_url_query(servers["first"])["url"] == first["url"]
    assert resolve_url_query(servers["second"])["url"] == second["url"]
    previous = manager.load_config()
    manager.save_config({**previous, "other": True}, expected=previous)
    assert resolve_url_query(json.loads(manager.config_path.read_text())["servers"]["first"])["url"] == first["url"]
