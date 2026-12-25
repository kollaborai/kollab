"""Registered-client secrets use the server's protected credential inventory."""

import pytest
from mcp.shared.auth import OAuthClientInformationFull

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_config import config_utils


def registration():
    return OAuthClientInformationFull(
        client_id="registered-client", issuer="https://issuer.example/auth",
        token_endpoint_auth_method="client_secret_basic", client_secret="fixture-registration-secret",
    )


@pytest.mark.asyncio
async def test_registration_is_private_to_server_and_in_forget_inventory(monkeypatch, tmp_path):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "_keyring_get", lambda key: vault.get(key))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    other = storage_module.MCPTokenStorage("other", "https://resource.example/mcp")
    async with store.lease():
        ref = await store.save_registration(registration())
        loaded = await store.get_registration(ref)
        keys = await store.credential_keys()
    assert loaded.client_secret == "fixture-registration-secret"
    assert "fixture-registration-secret" not in ref
    assert f"{ref}-registration" in keys
    assert "fixture-registration-secret" not in vault[f"{store._prefix}-manifest"]
    async with other.lease():
        with pytest.raises(RuntimeError, match="registration"):
            await other.get_registration(ref)
    await store.forget(lambda key: vault.pop(key, None) is not False)
    assert all("fixture-registration-secret" not in value for value in vault.values())


@pytest.mark.asyncio
async def test_interrupted_registration_write_keeps_its_inventory(monkeypatch, tmp_path):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "_keyring_get", lambda key: vault.get(key))

    def save(key, value):
        if key.endswith("-registration"):
            raise RuntimeError("write failed")
        vault[key] = value
        return True

    monkeypatch.setattr(storage_module, "_keyring_set", save)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        with pytest.raises(RuntimeError):
            await store.save_registration(registration())
        assert any(key.endswith("-registration") for key in await store.credential_keys())


@pytest.mark.asyncio
async def test_registration_is_encrypted_in_the_isolated_vault(monkeypatch, tmp_path):
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.delenv("KOLLAB_KEY_ENCRYPTION_PASSWORD", raising=False)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        ref = await store.save_registration(registration())
        assert (await store.get_registration(ref)).client_secret == "fixture-registration-secret"
    assert b"fixture-registration-secret" not in (tmp_path / "vault" / "secrets.enc").read_bytes()
