"""Saved OAuth clients cannot attach to an invalid legacy endpoint."""

import json

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_manager import MCPManager


@pytest.mark.asyncio
@pytest.mark.parametrize("endpoint", [
    "https://fixture-user:fixture-password@server.example/mcp",
    "https://@server.example/mcp",
    "https://server.example/mcp#fixture-fragment",
])
async def test_registration_refuses_invalid_stored_endpoint(monkeypatch, tmp_path, endpoint):
    vault = {}
    mcp_dir = tmp_path / "mcp"
    mcp_dir.mkdir()
    (mcp_dir / "mcp_settings.json").write_text(json.dumps({"servers": {
        "fixture": {"type": "http", "url": endpoint, "enabled": True},
    }}))
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", mcp_dir)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", mcp_dir / "mcp_settings.json")
    monkeypatch.setattr(mcp, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    app = FastAPI()
    app.include_router(mcp.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as client:
        revision = (await client.get("/mcp/servers")).json()["servers"]["fixture"]["connection_revision"]
        result = await client.put("/mcp/servers/fixture/client-registration", json={
            "revision": revision, "issuer": "https://server.example/auth", "client_id": "client",
            "client_secret": "fixture-client-secret", "token_endpoint_auth_method": "client_secret_basic",
        })
    assert result.status_code == 400
    assert "fixture-password" not in result.text
    assert "fixture-client-secret" not in result.text
    assert not vault


@pytest.mark.asyncio
@pytest.mark.parametrize("endpoint,shown", [
    ("https://fixture-user:fixture-password@server.example/mcp", "https://server.example/mcp?••••••••"),
    ("https://server.example/mcp#fixture-fragment", "https://server.example/mcp"),
])
async def test_registered_invalid_legacy_url_is_not_silently_preserved_on_edit(monkeypatch, tmp_path, endpoint, shown):
    mcp_dir = tmp_path / "mcp"
    mcp_dir.mkdir()
    entry = {"type": "http", "url": endpoint, "client_registration_ref": "fixture-reference"}
    settings = mcp_dir / "mcp_settings.json"
    settings.write_text(json.dumps({"servers": {"fixture": entry}}))
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", mcp_dir)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", settings)
    monkeypatch.setattr(mcp, "get_config_directory", lambda: tmp_path)
    app = FastAPI()
    app.include_router(mcp.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as client:
        result = await client.put("/mcp/servers/fixture", json={
            "type": "http", "url": shown, "enabled": False,
        })
    assert result.status_code in (400, 409)
    assert "fixture-password" not in result.text
    assert json.loads(settings.read_text())["servers"]["fixture"] == entry
    manager = MCPManager(mcp_dir=mcp_dir)
    with pytest.raises(ValueError):
        manager.upsert_server("fixture", {"type": "http", "url": shown})
    assert json.loads(settings.read_text())["servers"]["fixture"] == entry
