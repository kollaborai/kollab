"""Registration writes cannot race local credential removal."""

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_connection_lease import MCPConnectionRegistry


@pytest.mark.asyncio
async def test_registration_write_is_blocked_during_removal(monkeypatch, tmp_path):
    vault = {}
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path / "mcp")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp" / "mcp_settings.json")
    monkeypatch.setattr(mcp, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    endpoint = "https://server.example/mcp"
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", endpoint)
    app = FastAPI()
    app.include_router(mcp.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as client:
        added = await client.post("/mcp/servers", json={"name": "fixture", "type": "http", "url": endpoint})
        assert added.status_code == 201
        revision = (await client.get("/mcp/servers")).json()["servers"]["fixture"]["connection_revision"]
        async with registry.forget_guard():
            result = await client.put("/mcp/servers/fixture/client-registration", json={
                "revision": revision, "issuer": "https://server.example/auth", "client_id": "client",
                "client_secret": "fixture-secret", "token_endpoint_auth_method": "client_secret_basic",
            })
        assert result.status_code == 409
        assert "fixture-secret" not in result.text
        assert not vault
