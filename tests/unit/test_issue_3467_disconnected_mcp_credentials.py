"""Disconnected OAuth credentials remain bound to their server definition."""

import json

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp

import kollabor_agent.mcp_manager as manager_module
import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_connection_lease import MCPConnectionRegistry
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


@pytest.mark.asyncio
async def test_new_credential_write_invalidates_clean_state(monkeypatch, tmp_path):
    prior_oauth(tmp_path)
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", ENDPOINT)
    registry.mark_credentials_clean()
    assert not registry.credentials_may_exist()
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    vault = {}
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    storage = MCPTokenStorage("fixture", ENDPOINT)
    async with storage.lease():
        await storage._set("fixture-entry", "fixture-token")
    assert registry.credentials_may_exist()
    assert vault == {"fixture-entry": "fixture-token"}


@pytest.mark.asyncio
async def test_failed_dirty_marker_never_writes_a_credential(monkeypatch, tmp_path):
    prior_oauth(tmp_path)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    writes = []
    monkeypatch.setattr(storage_module, "_keyring_set", lambda *_args: writes.append(True))
    storage = MCPTokenStorage("fixture", ENDPOINT)

    def fail_marker():
        raise OSError("fixture marker failure")

    monkeypatch.setattr(storage._registry, "mark_credentials_dirty", fail_marker)
    with pytest.raises(OSError):
        await storage._set("fixture-entry", "fixture-token")
    assert writes == []


def test_missing_or_invalid_marker_keeps_legacy_credential_ownership(tmp_path):
    prior_oauth(tmp_path)
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", ENDPOINT)
    assert registry.credentials_may_exist()
    registry.mark_credentials_clean()
    assert not registry.credentials_may_exist()
    (registry._directory / "credentials.state").write_text("incomplete")
    assert registry.credentials_may_exist()


def test_dirty_marker_blocks_changes_even_if_lock_file_is_missing(tmp_path):
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", ENDPOINT)
    registry.mark_credentials_dirty()
    assert registry.credentials_may_exist()
