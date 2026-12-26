"""Local authorization removal preserves recovery and unrelated credentials."""

import asyncio
import threading

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_connection_lease import MCPConnectionBusy, MCPConnectionRegistry


@pytest.fixture
async def context(monkeypatch, tmp_path):
    vault = {}
    blocked = set()
    monkeypatch.setenv("KOLLAB_MCP_FORGET_EXPERIMENTAL", "1")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path / "mcp")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp" / "mcp_settings.json")
    monkeypatch.setattr(mcp, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: vault.__setitem__(key, value) or True)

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
    assert result.headers["cache-control"] == "no-store"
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
    assert busy.headers["cache-control"] == "no-store"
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


@pytest.mark.asyncio
async def test_credential_lease_timeout_does_not_delete_anything(context, monkeypatch):
    http, vault, _blocked, _root = context
    _endpoint, revision = await create_registered(http)
    before = dict(vault)

    class HeldLease:
        async def __aenter__(self):
            raise TimeoutError

        async def __aexit__(self, *_args):
            pytest.fail("A lease that was never acquired must not be released")

    monkeypatch.setattr(storage_module.MCPTokenStorage, "lease", lambda _self: HeldLease())
    result = await http.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert result.status_code == 409
    assert vault == before


@pytest.mark.asyncio
async def test_removal_is_disabled_by_default(context, monkeypatch):
    http, vault, _blocked, _root = context
    _endpoint, revision = await create_registered(http)
    before = dict(vault)
    monkeypatch.delenv("KOLLAB_MCP_FORGET_EXPERIMENTAL")
    result = await http.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert result.status_code == 404
    assert result.headers["cache-control"] == "no-store"
    assert vault == before


@pytest.mark.asyncio
async def test_failed_config_save_is_retryable(context, monkeypatch):
    http, vault, _blocked, _root = context
    _endpoint, revision = await create_registered(http)
    save = mcp._save_mcp_config

    def fail_save(_config):
        raise OSError("fixture storage failure")

    monkeypatch.setattr(mcp, "_save_mcp_config", fail_save)
    failed = await http.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert failed.status_code == 503
    assert (await http.get("/mcp/servers")).json()["servers"]["fixture"]["has_client_registration"] is True
    assert not vault
    monkeypatch.setattr(mcp, "_save_mcp_config", save)
    retried = await http.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert retried.status_code == 200
    assert retried.json()["config"]["has_client_registration"] is False


@pytest.mark.asyncio
async def test_removal_holds_guard_until_config_save_finishes(context, monkeypatch):
    http, _vault, _blocked, root = context
    endpoint, revision = await create_registered(http)
    entered, release = threading.Event(), threading.Event()
    save = mcp._save_mcp_config

    def blocked_save(config):
        entered.set()
        if not release.wait(timeout=30):
            raise TimeoutError("fixture save was not released")
        save(config)

    monkeypatch.setattr(mcp, "_save_mcp_config", blocked_save)
    task = asyncio.create_task(http.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision}))
    try:
        assert await asyncio.wait_for(asyncio.to_thread(entered.wait), timeout=30)
        registry = MCPConnectionRegistry(root / "oauth", "fixture", endpoint)
        with pytest.raises(MCPConnectionBusy):
            async with registry.connection():
                pass
    finally:
        release.set()
    assert (await task).status_code == 200
