"""Stored client and token records cannot cross authorization issuers."""

import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage


@pytest.mark.asyncio
async def test_changing_issuer_does_not_reuse_prior_tokens(monkeypatch, tmp_path):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "_keyring_get", lambda key: vault.get(key))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    issuer_a = OAuthClientInformationFull(client_id="client-a", issuer="https://issuer-a.example")
    issuer_b = OAuthClientInformationFull(client_id="client-b", issuer="https://issuer-b.example")

    async with store.lease():
        await store.set_client_info(issuer_a)
        await store.set_tokens(OAuthToken(access_token="token-a"))
        await store.set_client_info(issuer_b)
        assert await store.get_tokens() is None
        await store.set_tokens(OAuthToken(access_token="token-b"))

    restored = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with restored.lease():
        assert (await restored.get_client_info()).client_id == "client-b"
        assert (await restored.get_tokens()).access_token == "token-b"
    assert any("token-a" in value for value in vault.values())
    assert any("token-b" in value for value in vault.values())
    assert all("issuer-a.example" not in key and "issuer-b.example" not in key for key in vault)
