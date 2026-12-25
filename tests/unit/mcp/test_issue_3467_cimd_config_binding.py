"""Changing a client metadata identifier cannot reuse another client's token."""

import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage


@pytest.mark.asyncio
async def test_client_metadata_change_isolates_old_records_without_deleting_them(monkeypatch, tmp_path):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "_keyring_get", lambda key: vault.get(key))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    endpoint = "https://resource.example/mcp"
    issuer = "https://issuer.example"
    original = storage_module.MCPTokenStorage("server", endpoint)
    async with original.lease():
        await original.set_client_info(OAuthClientInformationFull(client_id="dynamic", issuer=issuer))
        await original.set_tokens(OAuthToken(access_token="old-token"))
    url = "https://client.example/metadata.json?version=public"
    changed = storage_module.MCPTokenStorage("server", endpoint, client_metadata_url=url)
    async with changed.lease():
        assert await changed.get_client_info() is None
        assert await changed.get_tokens() is None
        await changed.set_client_info(OAuthClientInformationFull(client_id=url, issuer=issuer))
        await changed.set_tokens(OAuthToken(access_token="new-token"))
    restarted = storage_module.MCPTokenStorage("server", endpoint, client_metadata_url=url)
    async with restarted.lease():
        assert (await restarted.get_tokens()).access_token == "new-token"
        assert (await restarted.get_client_info()).client_id == url
        keys = await restarted.credential_keys()
    async with original.lease():
        assert await original.get_tokens() is None
        assert await original.get_client_info() is None
    other = storage_module.MCPTokenStorage("server", endpoint, client_metadata_url="https://other.example/client.json")
    async with other.lease():
        assert await other.get_tokens() is None
    assert any("old-token" in value for value in vault.values())
    assert all(key in keys for key, value in vault.items() if "old-token" in value or "new-token" in value)
