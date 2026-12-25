"""Disconnected OAuth credentials remain bound to their server definition."""

import json

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp

import kollabor_agent.mcp_manager as manager_module
from kollabor_agent.mcp_manager import MCPManager
from kollabor_agent.mcp_oauth_storage import MCPTokenStorage
from kollabor_config.managed_config import ManagedConfig
from plugins.hub import config_sync as cs


ENDPOINT = "https://server.example/mcp"


def prior_oauth(root):
    directory = root / "oauth"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{MCPTokenStorage._identity('fixture', ENDPOINT)}.lock").touch()


@pytest.mark.asyncio
async def test_engine_refuses_retargeting_prior_oauth(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path / "mcp")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp" / "mcp_settings.json")
    monkeypatch.setattr(mcp, "get_config_directory", lambda: tmp_path)
    app = FastAPI()
    app.include_router(mcp.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as client:
        await client.post("/mcp/servers", json={"name": "fixture", "type": "http", "url": ENDPOINT})
        prior_oauth(tmp_path)
        changed = await client.put("/mcp/servers/fixture", json={"type": "http", "url": "https://other.example/mcp"})
        removed = await client.delete("/mcp/servers/fixture")
        assert changed.status_code == removed.status_code == 409
        assert (await client.get("/mcp/servers")).json()["servers"]["fixture"]["url"] == ENDPOINT


def test_command_writers_refuse_retargeting_prior_oauth(monkeypatch, tmp_path):
    monkeypatch.setattr(manager_module, "get_config_directory", lambda: tmp_path)
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    manager.upsert_server("fixture", {"type": "http", "url": ENDPOINT})
    prior_oauth(tmp_path)
    with pytest.raises(ValueError):
        manager.upsert_server("fixture", {"type": "http", "url": "https://other.example/mcp"})
    with pytest.raises(ValueError):
        manager.remove_server("fixture")
    with pytest.raises(ValueError):
        manager.save_config({"servers": {}})
    assert manager.load_config()["servers"]["fixture"]["url"] == ENDPOINT


def test_sync_preserves_definition_with_prior_oauth(tmp_path):
    root = tmp_path / "device"
    (root / "mcp").mkdir(parents=True)
    (root / "config.json").write_text("{}")
    original = {"type": "http", "url": ENDPOINT}
    settings = root / "mcp" / "mcp_settings.json"
    settings.write_text(json.dumps({"servers": {"fixture": original}}))
    prior_oauth(root)
    record = ManagedConfig(primary_key="a" * 64, primary_name="primary", mcp_servers=("fixture",))
    receiver = cs.Receiver(None, root=root)
    result = receiver._apply_core({"config": {}, "mcp": {}, "keep": []}, record,
                                  "a" * 64, "primary", 1, "b" * 64)
    assert json.loads(settings.read_text())["servers"]["fixture"] == original
    assert result.local_credentials_mcp == ("fixture",)
