"""Issuer-scoped OAuth records survive in an isolated encrypted vault."""

import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_config import config_utils


@pytest.mark.asyncio
async def test_issuer_switch_persists_without_exposing_credentials(monkeypatch, tmp_path):
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.delenv("KOLLAB_KEY_ENCRYPTION_PASSWORD", raising=False)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(client_id="first", issuer="https://issuer-a.example"))
        await store.set_tokens(OAuthToken(access_token="vault-first-token"))
        await store.set_client_info(OAuthClientInformationFull(client_id="second", issuer="https://issuer-b.example"))
        assert await store.get_tokens() is None
        await store.set_tokens(OAuthToken(access_token="vault-second-token"))

    restored = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with restored.lease():
        assert (await restored.get_client_info()).client_id == "second"
        assert (await restored.get_tokens()).access_token == "vault-second-token"
        assert len(await restored.credential_keys()) >= 8
    encrypted = (tmp_path / "vault" / "secrets.enc").read_bytes()
    assert b"vault-first-token" not in encrypted
    assert b"vault-second-token" not in encrypted
