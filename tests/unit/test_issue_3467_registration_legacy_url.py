"""Saved OAuth clients cannot attach to an invalid legacy endpoint."""

import json

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage


@pytest.mark.asyncio
@pytest.mark.parametrize("endpoint", [
    "https://fixture-user:fixture-password@server.example/mcp",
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
    monkeypatch.setattr(storage_module, "_keyring_get", lambda key: vault.get(key))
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
