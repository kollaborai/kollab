"""Cached authorization metadata retains its original issuer binding."""

import httpx2
import pytest
from mcp.client.auth import OAuthFlowError
from mcp.shared.auth import OAuthMetadata

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_oauth import MCPAuthorization


def metadata():
    return OAuthMetadata(
        issuer="https://issuer.example/auth",
        authorization_endpoint="https://issuer.example/authorize",
        token_endpoint="https://issuer.example/token",
        authorization_response_iss_parameter_supported=True,
    )


@pytest.mark.asyncio
async def test_reauthentication_retains_original_issuer_for_cached_metadata(monkeypatch, tmp_path):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (None, None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    store = storage_module.MCPTokenStorage("fixture", "https://server.example/mcp")
    auth = MCPAuthorization("https://server.example/mcp", "http://127.0.0.1:54321/callback", store)
    auth.provider.context.oauth_metadata = metadata()
    auth.provider.raw_metadata_issuer = "https://ISSUER.example:443/auth"
    flow = auth.provider.async_auth_flow(httpx2.Request("POST", "https://server.example/mcp"))
    try:
        request = await flow.__anext__()
        response = httpx2.Response(401, request=request, headers={"WWW-Authenticate": "Bearer"})
        await flow.asend(response)
        assert auth.provider.raw_metadata_issuer == "https://ISSUER.example:443/auth"
    finally:
        await flow.aclose()
        auth.cancel()


@pytest.mark.asyncio
@pytest.mark.parametrize("raw,advertised", [
    (None, None),
    ("https://issuer.example/auth", "https://ISSUER.example:443/auth"),
])
async def test_cached_metadata_without_matching_raw_issuer_cannot_redirect(raw, advertised):
    store = storage_module.MCPTokenStorage("fixture", "https://server.example/mcp")
    auth = MCPAuthorization("https://server.example/mcp", "http://127.0.0.1:54321/callback", store)
    auth.provider.context.oauth_metadata = metadata()
    auth.provider.raw_metadata_issuer = raw
    auth.provider.raw_advertised_issuer = advertised
    with pytest.raises(OAuthFlowError):
        await auth._redirect("https://issuer.example/authorize")
    assert not auth._challenge.done()
    auth.cancel()
