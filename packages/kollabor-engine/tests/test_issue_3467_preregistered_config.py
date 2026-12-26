"""Registered client settings are protected and bound to the current server."""

import asyncio
import json

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_ai import profile_manager


@pytest.fixture
async def client(monkeypatch, tmp_path):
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
    monkeypatch.setattr(profile_manager, "_keyring_get", lambda key: vault.get(key))
    monkeypatch.setattr(profile_manager, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    app = FastAPI()
    app.include_router(mcp.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as http:
        yield http, vault


def registration(revision, **overrides):
    return {
        "revision": revision,
        "issuer": "https://issuer.example/auth",
        "client_id": "registered-client",
        "client_secret": "fixture-client-secret",
        "token_endpoint_auth_method": "client_secret_basic",
        **overrides,
    }


@pytest.mark.asyncio
async def test_registration_is_stored_protected_and_hidden_from_settings(client, tmp_path):
    http, vault = client
    added = await http.post("/mcp/servers", json={"name": "server", "type": "http", "url": "https://server.example/mcp"})
    assert added.status_code == 201
    revision = (await http.get("/mcp/servers")).json()["servers"]["server"]["connection_revision"]
    saved = await http.put("/mcp/servers/server/client-registration", json=registration(revision))
    assert saved.status_code == 200
    assert saved.headers["cache-control"] == "no-store"
    assert "fixture-client-secret" not in saved.text
    listed = (await http.get("/mcp/servers")).json()["servers"]["server"]
    assert listed["has_client_registration"] is True
    assert "fixture-client-secret" not in json.dumps(listed)
    assert "registered-client" not in json.dumps(listed)
    assert "client_registration_ref" not in listed
    config_text = (tmp_path / "mcp" / "mcp_settings.json").read_text()
    assert "fixture-client-secret" not in config_text
    assert any("fixture-client-secret" in value for value in vault.values())
    changed = await http.put("/mcp/servers/server", json={
        "type": "http", "url": "https://server.example/mcp", "description": "changed",
    })
    assert changed.status_code == 200
    assert changed.json()["config"]["has_client_registration"] is True
    refused = await http.put("/mcp/servers/server", json={"type": "http", "url": "https://other.example/mcp"})
    assert refused.status_code == 409
    assert (await http.get("/mcp/servers")).json()["servers"]["server"]["url"] == "https://server.example/mcp"
    removed = await http.delete("/mcp/servers/server")
    assert removed.status_code == 409
    assert (await http.get("/mcp/servers")).json()["servers"]["server"]["has_client_registration"] is True


@pytest.mark.asyncio
async def test_stale_revision_cannot_attach_credentials_to_changed_server(client, tmp_path):
    http, vault = client
    await http.post("/mcp/servers", json={"name": "server", "type": "http", "url": "https://first.example/mcp"})
    revision = (await http.get("/mcp/servers")).json()["servers"]["server"]["connection_revision"]
    await http.put("/mcp/servers/server", json={"type": "http", "url": "https://second.example/mcp"})
    response = await http.put("/mcp/servers/server/client-registration", json=registration(revision))
    assert response.status_code == 409
    assert "fixture-client-secret" not in response.text
    assert all("fixture-client-secret" not in value for value in vault.values())
    assert "client_registration_ref" not in (tmp_path / "mcp" / "mcp_settings.json").read_text()


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [
    ["fixture-client-secret"],
    {"client_secret": {"unexpected": "fixture-client-secret"}},
    {"client_secret": "fixture-client-secret", "issuer": "http://unsafe.example/auth"},
])
async def test_invalid_registration_never_echoes_its_input(client, payload):
    http, _vault = client
    await http.post("/mcp/servers", json={"name": "server", "type": "http", "url": "https://server.example/mcp"})
    response = await http.put("/mcp/servers/server/client-registration", json=payload)
    assert response.status_code == 400
    assert response.headers["cache-control"] == "no-store"
    assert "fixture-client-secret" not in response.text


@pytest.mark.asyncio
async def test_public_client_needs_no_secret(client):
    http, _vault = client
    await http.post("/mcp/servers", json={"name": "server", "type": "http", "url": "https://server.example/mcp"})
    revision = (await http.get("/mcp/servers")).json()["servers"]["server"]["connection_revision"]
    response = await http.put("/mcp/servers/server/client-registration", json=registration(
        revision, client_secret=None, token_endpoint_auth_method="none",
    ))
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_simultaneous_registration_updates_cannot_both_use_the_same_revision(client):
    http, vault = client
    await http.post("/mcp/servers", json={"name": "server", "type": "http", "url": "https://server.example/mcp"})
    revision = (await http.get("/mcp/servers")).json()["servers"]["server"]["connection_revision"]
    first, second = await asyncio.gather(
        http.put("/mcp/servers/server/client-registration", json=registration(revision)),
        http.put("/mcp/servers/server/client-registration", json=registration(revision, client_secret="other-secret")),
    )
    assert sorted((first.status_code, second.status_code)) == [200, 409]
    saved = [value for key, value in vault.items() if key.endswith("-registration")]
    assert len(saved) == 1


@pytest.mark.asyncio
async def test_changed_hidden_url_query_changes_revision(client):
    http, vault = client
    await http.post("/mcp/servers", json={
        "name": "server", "type": "http", "url": "https://server.example/mcp?access=first-secret",
    })
    first = (await http.get("/mcp/servers")).json()["servers"]["server"]
    await http.put("/mcp/servers/server", json={
        "type": "http", "url": "https://server.example/mcp?access=second-secret",
    })
    second = (await http.get("/mcp/servers")).json()["servers"]["server"]
    assert first["url"] == second["url"]
    assert first["connection_revision"] != second["connection_revision"]
    result = await http.put("/mcp/servers/server/client-registration", json=registration(first["connection_revision"]))
    assert result.status_code == 409
    assert all("fixture-client-secret" not in value for value in vault.values())


@pytest.mark.asyncio
async def test_refused_url_change_does_not_leave_an_untracked_secret(client):
    http, vault = client
    await http.post("/mcp/servers", json={
        "name": "server", "type": "http", "url": "https://server.example/mcp?access=first-secret",
    })
    current = (await http.get("/mcp/servers")).json()["servers"]["server"]
    saved = await http.put("/mcp/servers/server/client-registration", json=registration(current["connection_revision"]))
    assert saved.status_code == 200
    updated = await http.put("/mcp/servers/server", json={
        "type": "http", "url": "https://server.example/mcp?access=second-secret",
    })
    assert updated.status_code == 409
    assert all("second-secret" not in value for value in vault.values())
    kept = await http.put("/mcp/servers/server", json={"type": "http", "url": current["url"], "enabled": False})
    assert kept.status_code == 200
    assert kept.json()["config"]["has_client_registration"] is True
