"""MCP writers must not replace an invalid server collection with empty data."""

import json

import pytest

from kollabor_agent.mcp_manager import MCPManager
from plugins.hub import config_sync as cs


def test_bulk_writer_refuses_invalid_existing_server_collection(tmp_path):
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    manager.mcp_dir.mkdir()
    original = {"servers": ["fixture-data"], "other": "keep"}
    manager.config_path.write_text(json.dumps(original))
    with pytest.raises(ValueError):
        manager.save_config({"servers": {}})
    assert json.loads(manager.config_path.read_text()) == original


def test_sync_refuses_invalid_existing_server_collection(tmp_path):
    root = tmp_path / "device"
    (root / "mcp").mkdir(parents=True)
    (root / "config.json").write_text("{}")
    original = {"servers": ["fixture-data"], "other": "keep"}
    settings = root / "mcp" / "mcp_settings.json"
    settings.write_text(json.dumps(original))
    receiver = cs.Receiver(None, root=root)
    incoming = {"fixture": {"type": "http", "url": "https://server.example/mcp"}}
    with pytest.raises(cs.ConfigSyncError):
        receiver._apply_core({"config": {}, "mcp": incoming, "keep": []}, None,
                             "a" * 64, "primary", 1, "b" * 64)
    assert json.loads(settings.read_text()) == original


def test_sync_refuses_invalid_primary_server_collection(tmp_path):
    root = tmp_path / "primary"
    (root / "mcp").mkdir(parents=True)
    (root / "config.json").write_text("{}")
    (root / "mcp" / "mcp_settings.json").write_text(json.dumps({"servers": ["fixture-data"]}))
    with pytest.raises(cs.ConfigSyncError):
        cs.SnapshotBuilder(keyring_get=lambda _key: None, root=root).build()
