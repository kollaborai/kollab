"""Every MCP configuration writer must preserve protected client ownership."""

import json

import pytest

from kollabor_agent.mcp_manager import MCPManager
from kollabor_ai import profile_manager


@pytest.fixture
def manager(tmp_path):
    result = MCPManager(mcp_dir=tmp_path / "mcp")
    result.mcp_dir.mkdir()
    result.config_path.write_text(json.dumps({"servers": {
        "fixture": {"type": "http", "url": "https://server.example/mcp", "enabled": True,
                    "client_registration_ref": "fixture-protected-reference"},
    }}))
    return result


def test_upsert_preserves_registration_without_returning_reference(manager):
    shown = manager.upsert_server("fixture", {
        "type": "http", "url": "https://server.example/mcp", "enabled": False,
    })
    assert "client_registration_ref" not in shown
    assert manager.load_config()["servers"]["fixture"]["client_registration_ref"] == "fixture-protected-reference"


def test_registered_query_is_preserved_and_refused_change_writes_no_secret(manager, monkeypatch):
    vault = {"mcp-url-query-" + "a" * 32: "token=fixture-secret"}
    monkeypatch.setattr(profile_manager, "_keyring_get", vault.get)
    monkeypatch.setattr(profile_manager, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    config = manager.load_config()
    config["servers"]["fixture"]["url_query_secret"] = next(iter(vault))
    manager.config_path.write_text(json.dumps(config))
    shown = manager.upsert_server("fixture", {
        "type": "http", "url": "https://server.example/mcp?••••••••", "enabled": False,
    })
    assert shown["has_client_registration"] is True
    manager.upsert_server("fixture", {**shown, "description": "updated"})
    current = manager.load_config()["servers"]["fixture"]
    assert current["client_registration_ref"] == "fixture-protected-reference"
    assert current["url_query_secret"] == next(iter(vault))
    assert "has_client_registration" not in current
    with pytest.raises(ValueError):
        manager.upsert_server("fixture", {"type": "http", "url": "https://server.example/mcp?token=other-secret"})
    assert list(vault.values()) == ["token=fixture-secret"]


def test_unchanged_bulk_save_does_not_open_credential_storage(manager, monkeypatch):
    config = manager.load_config()
    config["servers"]["fixture"]["url_query_secret"] = "mcp-url-query-" + "a" * 32
    manager.config_path.write_text(json.dumps(config))

    def forbidden_read(_key):
        raise AssertionError("unchanged settings must not open credential storage")

    monkeypatch.setattr(profile_manager, "_keyring_get", forbidden_read)
    manager.save_config(manager.load_config())
    assert manager.load_config() == config


def test_upsert_rejects_target_change_or_forged_registration(manager):
    with pytest.raises(ValueError):
        manager.upsert_server("fixture", {"type": "http", "url": "https://other.example/mcp"})
    with pytest.raises(ValueError):
        manager.upsert_server("fixture", {"type": "stdio", "command": "server"})
    assert manager.load_config()["servers"]["fixture"]["client_registration_ref"] == "fixture-protected-reference"
    shown = manager.upsert_server("new", {
        "type": "http", "url": "https://other.example/mcp", "client_registration_ref": "forged",
    })
    assert "client_registration_ref" not in shown
    assert "client_registration_ref" not in manager.load_config()["servers"]["new"]
    manager.insert_server_if_absent("setup", {
        "type": "http", "url": "https://setup.example/mcp", "client_registration_ref": "forged",
    })
    assert "client_registration_ref" not in manager.load_config()["servers"]["setup"]


def test_remove_and_bulk_replace_cannot_lose_registration(manager):
    with pytest.raises(ValueError):
        manager.remove_server("fixture")
    with pytest.raises(ValueError):
        manager.save_config({"servers": {}})
    with pytest.raises(ValueError):
        manager.save_config({"other": {}})
    with pytest.raises(ValueError):
        manager.save_config({"servers": {"fixture": {"type": "http", "url": "https://other.example/mcp"}}})
    assert manager.load_config()["servers"]["fixture"]["client_registration_ref"] == "fixture-protected-reference"
    config = manager.load_config()
    config["servers"]["fixture"].pop("client_registration_ref")
    config["servers"]["fixture"]["enabled"] = False
    manager.save_config(config)
    assert manager.load_config()["servers"]["fixture"]["client_registration_ref"] == "fixture-protected-reference"
