"""Local authorization removal preserves recovery and unrelated credentials."""

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_connection_lease import MCPConnectionRegistry


@pytest.fixture
async def context(monkeypatch, tmp_path):
    vault = {}
    blocked = set()
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path / "mcp")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp" / "mcp_settings.json")
    monkeypatch.setattr(mcp, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setattr(storage_module, "_keyring_get", lambda key: vault.get(key))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)

    def delete_checked(key):
        if key in blocked:
            return False
        vault.pop(key, None)
        return True

    monkeypatch.setattr(storage_module, "delete_credential_checked", delete_checked)
    app = FastAPI()
    app.include_router(mcp.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as http:
        yield http, vault, blocked, tmp_path


async def create_registered(http):
    endpoint = "https://server.example/mcp"
    added = await http.post("/mcp/servers", json={"name": "fixture", "type": "http", "url": endpoint})
    assert added.status_code == 201
    revision = (await http.get("/mcp/servers")).json()["servers"]["fixture"]["connection_revision"]
    saved = await http.put("/mcp/servers/fixture/client-registration", json={
        "revision": revision, "issuer": "https://server.example/auth", "client_id": "client",
        "client_secret": "fixture-secret", "token_endpoint_auth_method": "client_secret_basic",
    })
    assert saved.status_code == 200
    return endpoint, saved.json()["config"]["connection_revision"]


@pytest.mark.asyncio
async def test_forget_removes_only_owned_credentials_and_allows_edit(context):
    http, vault, _blocked, _root = context
    endpoint, revision = await create_registered(http)
    vault["unrelated"] = "keep"
    result = await http.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert result.status_code == 200
    assert "fixture-secret" not in result.text
    assert vault == {"unrelated": "keep"}
    current = (await http.get("/mcp/servers")).json()["servers"]["fixture"]
    assert current["has_client_registration"] is False
    changed = await http.put("/mcp/servers/fixture", json={"type": "http", "url": endpoint + "/new"})
    assert changed.status_code == 200


@pytest.mark.asyncio
async def test_busy_stale_or_failed_removal_keeps_recoverable_configuration(context):
    http, vault, blocked, root = context
    endpoint, revision = await create_registered(http)
    registry = MCPConnectionRegistry(root / "oauth", "fixture", endpoint)
    async with registry.connection():
        busy = await http.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert busy.status_code == 409
    stale = await http.post("/mcp/servers/fixture/forget-authorization", json={"revision": "0" * 64})
    assert stale.status_code == 409
    registration_key = next(key for key in vault if key.endswith("-registration"))
    blocked.add(registration_key)
    failed = await http.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert failed.status_code == 503
    assert (await http.get("/mcp/servers")).json()["servers"]["fixture"]["has_client_registration"] is True
    assert any(key.endswith("-manifest") for key in vault)
    blocked.clear()
    retried = await http.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert retried.status_code == 200
    assert not vault
