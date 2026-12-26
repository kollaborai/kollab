"""MCP writers must not replace an invalid server collection with empty data."""

import json

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp

from kollabor_agent.mcp_manager import MCPManager
from plugins.hub import config_sync as cs


@pytest.mark.parametrize("servers", [["fixture-data"], {"fixture": "fixture-data"}])
def test_bulk_writer_refuses_invalid_existing_server_collection(tmp_path, servers):
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    manager.mcp_dir.mkdir()
    original = {"servers": servers, "other": "keep"}
    manager.config_path.write_text(json.dumps(original))
    with pytest.raises(ValueError):
        manager.save_config({"servers": {}})
    assert json.loads(manager.config_path.read_text()) == original


@pytest.mark.parametrize("servers", [["fixture-data"], {"fixture": "fixture-data"}])
def test_sync_refuses_invalid_existing_server_collection(tmp_path, servers):
    root = tmp_path / "device"
    (root / "mcp").mkdir(parents=True)
    (root / "config.json").write_text("{}")
    original = {"servers": servers, "other": "keep"}
    settings = root / "mcp" / "mcp_settings.json"
    settings.write_text(json.dumps(original))
    receiver = cs.Receiver(None, root=root)
    incoming = {"fixture": {"type": "http", "url": "https://server.example/mcp"}}
    with pytest.raises(cs.ConfigSyncError):
        receiver._apply_core({"config": {}, "mcp": incoming, "keep": []}, None,
                             "a" * 64, "primary", 1, "b" * 64)
    assert json.loads(settings.read_text()) == original


@pytest.mark.parametrize("servers", [["fixture-data"], {"fixture": "fixture-data"}])
def test_sync_refuses_invalid_primary_server_collection(tmp_path, servers):
    root = tmp_path / "primary"
    (root / "mcp").mkdir(parents=True)
    (root / "config.json").write_text("{}")
    (root / "mcp" / "mcp_settings.json").write_text(json.dumps({"servers": servers}))
    with pytest.raises(cs.ConfigSyncError):
        cs.SnapshotBuilder(keyring_get=lambda _key: None, root=root).build()


@pytest.mark.asyncio
@pytest.mark.parametrize("servers", [["fixture-data"], {"fixture": "fixture-data"}])
async def test_engine_refuses_to_change_invalid_server_settings(tmp_path, monkeypatch, servers):
    directory = tmp_path / "mcp"
    directory.mkdir()
    settings = directory / "mcp_settings.json"
    original = {"servers": servers}
    settings.write_text(json.dumps(original))
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", directory)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", settings)
    app = FastAPI()
    app.include_router(mcp.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as client:
        result = await client.delete("/mcp/servers/fixture")
    assert result.status_code == 500
    assert json.loads(settings.read_text()) == original
