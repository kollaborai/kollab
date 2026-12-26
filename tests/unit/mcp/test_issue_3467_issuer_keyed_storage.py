"""Stored client and token records cannot cross authorization issuers."""

import json

import pytest
from mcp.client.auth import OAuthFlowError
from mcp.shared.auth import OAuthClientInformationFull, OAuthMetadata, OAuthToken

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.mark.asyncio
async def test_changing_issuer_does_not_reuse_prior_tokens(monkeypatch, tmp_path):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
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


@pytest.mark.asyncio
@pytest.mark.parametrize("issuer", ["https://issuer-a.example", None])
async def test_legacy_records_are_preserved_and_only_bound_records_are_read(monkeypatch, tmp_path, issuer):
    prefix = storage_module.MCPTokenStorage._identity("server", "https://resource.example/mcp")
    client = OAuthClientInformationFull(client_id="old-client", issuer=issuer)
    vault = {
        f"{prefix}-client": client.model_dump_json(),
        f"{prefix}-tokens": json.dumps({"tokens": {"access_token": "old-token", "token_type": "Bearer"}}),
    }
    original = dict(vault)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")

    async with store.lease():
        token = await store.get_tokens()
        info = await store.get_client_info()
    if issuer:
        assert token is not None and token.access_token == "old-token"
        assert info is not None and info.issuer == issuer
        assert len(vault) > len(original)
    else:
        assert token is None and info is None
    assert all(vault[key] == value for key, value in original.items())


@pytest.mark.asyncio
async def test_failed_issuer_switch_keeps_previous_credentials_available(monkeypatch, tmp_path):
    vault = {}
    fail_active = False

    def save(key, value):
        if fail_active and key.endswith("-active"):
            return False
        vault[key] = value
        return True

    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", save)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(client_id="a", issuer="https://issuer-a.example"))
        await store.set_tokens(OAuthToken(access_token="token-a"))
        fail_active = True
        with pytest.raises(RuntimeError):
            await store.set_client_info(OAuthClientInformationFull(client_id="b", issuer="https://issuer-b.example"))
        assert (await store.get_client_info()).client_id == "a"
        assert (await store.get_tokens()).access_token == "token-a"


@pytest.mark.asyncio
async def test_interrupted_legacy_copy_preserves_original_and_can_retry(monkeypatch, tmp_path):
    prefix = storage_module.MCPTokenStorage._identity("server", "https://resource.example/mcp")
    client = OAuthClientInformationFull(client_id="old", issuer="https://issuer.example")
    vault = {
        f"{prefix}-client": client.model_dump_json(),
        f"{prefix}-tokens": json.dumps({"tokens": {"access_token": "old-token", "token_type": "Bearer"}}),
    }
    original = dict(vault)
    fail_copy = True

    def save(key, value):
        if fail_copy and "-issuer-" in key and key.endswith("-tokens"):
            return False
        vault[key] = value
        return True

    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", save)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        with pytest.raises(RuntimeError):
            await store.get_tokens()
        assert f"{prefix}-active" not in vault
        assert all(vault[key] == value for key, value in original.items())
        fail_copy = False
        assert (await store.get_tokens()).access_token == "old-token"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "advertised,client_issuer",
    [
        ("https://other.example/auth", "https://issuer.example/auth"),
        ("https://issuer.example/auth", "https://other.example/auth"),
        (None, "https://issuer.example/auth"),
    ],
)
async def test_new_record_requires_matching_validated_original_issuer(monkeypatch, tmp_path, advertised, client_issuer):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    authorization = MCPAuthorization("https://resource.example/mcp", "http://127.0.0.1:12345/callback", store)
    authorization.provider.context.oauth_metadata = OAuthMetadata(
        issuer="https://issuer.example/auth",
        authorization_endpoint="https://issuer.example/authorize",
        token_endpoint="https://issuer.example/token",
    )
    authorization.provider.raw_advertised_issuer = advertised
    authorization.provider.raw_metadata_issuer = "https://issuer.example/auth" if advertised else None
    try:
        async with store.lease():
            with pytest.raises(OAuthFlowError):
                await store.set_client_info(OAuthClientInformationFull(client_id="client", issuer=client_issuer))
        assert not vault
    finally:
        authorization.cancel()


@pytest.mark.asyncio
async def test_credential_inventory_includes_prior_and_interrupted_generations(monkeypatch, tmp_path):
    vault = {}
    fail_active = False

    def save(key, value):
        if fail_active and key.endswith("-active"):
            return False
        vault[key] = value
        return True

    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", save)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(client_id="a", issuer="https://issuer-a.example"))
        await store.set_tokens(OAuthToken(access_token="token-a"))
        await store.set_client_info(OAuthClientInformationFull(client_id="b", issuer="https://issuer-b.example"))
        await store.set_tokens(OAuthToken(access_token="token-b"))
        fail_active = True
        with pytest.raises(RuntimeError):
            await store.set_client_info(OAuthClientInformationFull(client_id="c", issuer="https://issuer-c.example"))
        inventory = set(await store.credential_keys())
    recorded = {key for key in vault if key.endswith(("-client", "-tokens"))}
    assert recorded <= inventory
    assert len(recorded) == 5


@pytest.mark.asyncio
async def test_invalid_inventory_cannot_name_another_credential(monkeypatch, tmp_path):
    prefix = storage_module.MCPTokenStorage._identity("server", "https://resource.example/mcp")
    vault = {f"{prefix}-manifest": json.dumps(["another-service-credential"])}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        with pytest.raises(RuntimeError):
            await store.credential_keys()
        with pytest.raises(RuntimeError):
            await store.set_client_info(OAuthClientInformationFull(client_id="x", issuer="https://issuer.example"))
    assert len(vault) == 1
