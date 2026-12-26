"""A fresh challenge must not reuse credentials for a differently spelled issuer."""

import httpx2
import pytest
from mcp.client.auth import OAuthFlowError
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", [False, True])
async def test_challenge_checks_stored_original_issuer_before_rediscovery(monkeypatch, tmp_path, changed):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    original, normalized = "https://ISSUER.example:443/auth", "https://issuer.example/auth"
    store.set_issuer_resolver(lambda _issuer: original)
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(client_id="a", issuer=normalized))
        await store.set_tokens(OAuthToken(access_token="fixture-token"))
    auth = MCPAuthorization("https://resource.example/mcp", "http://127.0.0.1:12345/callback", store)
    flow = auth.provider.async_auth_flow(httpx2.Request("POST", "https://resource.example/mcp"))
    try:
        request = await flow.__anext__()
        assert request.headers.get("authorization") == "Bearer fixture-token"
        discovery = await flow.asend(httpx2.Response(401, request=request, headers={"WWW-Authenticate": "Bearer"}))
        response = httpx2.Response(
            200,
            request=discovery,
            json={
                "resource": "https://resource.example/mcp",
                "authorization_servers": [normalized if changed else original],
            },
        )
        if changed:
            with pytest.raises(OAuthFlowError, match="issuer"):
                await flow.asend(response)
        else:
            next_request = await flow.asend(response)
            assert next_request.method == "GET" and next_request.url.path.startswith("/.well-known/")
    finally:
        await flow.aclose()
        auth.cancel()
