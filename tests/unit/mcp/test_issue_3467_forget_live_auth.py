"""A second SDK client observes credential removal through the shared lease."""

import asyncio

import httpx2
import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.mark.asyncio
async def test_second_client_drops_token_after_forget_waits_for_inflight_request(monkeypatch, tmp_path):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: vault.__setitem__(key, value) or True)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(client_id="a", issuer="https://issuer.example"))
        await store.set_tokens(OAuthToken(access_token="fixture-token"))
    started, release, blocked = asyncio.Event(), asyncio.Event(), asyncio.Event()
    headers = []

    async def endpoint(request):
        headers.append(request.headers.get("authorization"))
        if len(headers) == 1:
            started.set()
            await release.wait()
        return JSONResponse({"ok": True})

    def delete(key):
        vault.pop(key, None)
        return True

    app = Starlette(routes=[Route("/mcp", endpoint)])
    second_store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    auth = MCPAuthorization(
        "https://resource.example/mcp", "http://127.0.0.1:12345/callback", second_store, interactive=False
    )
    try_lock = token_storage.try_lock

    def observed_lock(fd):
        result = try_lock(fd)
        if not result:
            blocked.set()
        return result

    monkeypatch.setattr(token_storage, "try_lock", observed_lock)
    try:
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), auth=auth.provider) as client:
            request = asyncio.create_task(client.get("https://resource.example/mcp"))
            await asyncio.wait_for(started.wait(), 30)
            forgetting = asyncio.create_task(store.forget(delete))
            try:
                await asyncio.wait_for(blocked.wait(), 30)
                assert not forgetting.done()
                release.set()
                assert (await request).status_code == 200
                await asyncio.wait_for(forgetting, 30)
                assert (await client.get("https://resource.example/mcp")).status_code == 200
                assert headers == ["Bearer fixture-token", None]
            finally:
                release.set()
                await asyncio.gather(request, forgetting, return_exceptions=True)
    finally:
        auth.cancel()
