"""Local credential removal remains retryable and confined to one server."""

import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage


@pytest.mark.asyncio
async def test_interrupted_forget_preserves_inventory_and_retry_removes_only_owned_keys(monkeypatch, tmp_path):
    vault = {"unrelated-secret": "keep"}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "_keyring_get", lambda key: vault.get(key))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(client_id="a", issuer="https://issuer-a.example"))
        await store.set_tokens(OAuthToken(access_token="token-a"))
        await store.set_client_info(OAuthClientInformationFull(client_id="b", issuer="https://issuer-b.example"))
        await store.set_tokens(OAuthToken(access_token="token-b"))
        keys = await store.credential_keys()
    fail_key = next(key for key in keys if key.endswith("-tokens") and vault.get(key) and "token-a" in vault[key])
    failing = True

    def delete(key):
        if failing and key == fail_key:
            return False
        vault.pop(key, None)
        return True

    monkeypatch.setattr(storage_module, "_delete_checked", delete, raising=False)
    with pytest.raises(RuntimeError):
        await store.forget()
    assert any(key.endswith("-manifest") for key in vault)
    failing = False
    await store.forget()
    assert vault == {"unrelated-secret": "keep"}
    await store.forget()
    assert vault == {"unrelated-secret": "keep"}
