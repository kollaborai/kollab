"""A reconnect cannot register or begin consent without user intent."""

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
async def test_changed_client_id_reconnect_stops_at_anonymous_challenge(monkeypatch, tmp_path):
    vault, requests = {}, []
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    url = "https://resource.example/mcp"
    old = storage_module.MCPTokenStorage("server", url)
    async with old.lease():
        await old.set_client_info(OAuthClientInformationFull(client_id="old", issuer="https://issuer.example"))
        await old.set_tokens(OAuthToken(access_token="old-token"))
    metadata_url = "https://client.example/client.json"
    store = storage_module.MCPTokenStorage("server", url, client_metadata_url=metadata_url)
    auth = MCPAuthorization(
        url, "http://127.0.0.1:12345/callback", store, interactive=False, client_metadata_url=metadata_url
    )

    async def challenge(request):
        requests.append((request.url.path, request.headers.get("authorization")))
        return JSONResponse({"error": "unauthorized"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})

    async def other(request):
        requests.append((request.url.path, request.headers.get("authorization")))
        return JSONResponse({}, status_code=404)

    app = Starlette(routes=[Route("/mcp", challenge), Route("/{path:path}", other)])
    try:
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), auth=auth.provider) as client:
            result = await client.get(url)
        assert result.status_code == 401
        assert requests == [("/mcp", None)]
    finally:
        auth.cancel()


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "header"), [(401, "Bearer"), (403, 'Bearer error="insufficient_scope"')])
async def test_noninteractive_reconnect_does_not_register_after_a_challenge(monkeypatch, tmp_path, status, header):
    vault, requests = {}, []
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    url = "https://resource.example/mcp"
    store = storage_module.MCPTokenStorage("server", url)
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(client_id="client", issuer="https://issuer.example"))
        await store.set_tokens(OAuthToken(access_token="fixture-token"))
    auth = MCPAuthorization(url, "http://127.0.0.1:12345/callback", store, interactive=False)

    async def respond(request):
        requests.append((request.url.path, request.headers.get("authorization")))
        return JSONResponse({"error": "unauthorized"}, status_code=status, headers={"WWW-Authenticate": header})

    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=Starlette(routes=[Route("/mcp", respond)])), auth=auth.provider
        ) as client:
            result = await client.get(url)
        assert result.status_code == status
        assert requests == [("/mcp", "Bearer fixture-token")]
    finally:
        auth.cancel()
