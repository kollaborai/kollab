"""Every MCP configuration writer must preserve protected client ownership."""

import json

import pytest

from kollabor_agent.mcp_manager import MCPManager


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


def test_remove_and_bulk_replace_cannot_lose_registration(manager):
    with pytest.raises(ValueError):
        manager.remove_server("fixture")
    with pytest.raises(ValueError):
        manager.save_config({"servers": {}})
    with pytest.raises(ValueError):
        manager.save_config({"other": {}})
    assert manager.load_config()["servers"]["fixture"]["client_registration_ref"] == "fixture-protected-reference"
    config = manager.load_config()
    config["servers"]["fixture"].pop("client_registration_ref")
    config["servers"]["fixture"]["enabled"] = False
    manager.save_config(config)
    assert manager.load_config()["servers"]["fixture"]["client_registration_ref"] == "fixture-protected-reference"
