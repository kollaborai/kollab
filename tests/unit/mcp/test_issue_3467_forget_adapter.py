"""Credential removal checks both supported secret stores."""

import os
import sys
from types import SimpleNamespace

import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_ai.providers import security
from kollabor_config import config_utils


@pytest.mark.parametrize("failure", ["disabled", "keyring_read", "vault_locked", "keyring_delete", None])
@pytest.mark.skipif(not hasattr(os, "O_DIRECTORY"), reason="Scoped keyring durability is unavailable")
def test_checked_deletion_preserves_failure_and_retries(monkeypatch, failure):
    name = "mcp-oauth-" + "a" * 64 + "-tokens"
    vault, keyring = {name: "fixture-secret"}, {name: "fixture-secret"}
    failure_mode = [failure]

    def vault_op(key, value=None, *, delete=False):
        assert value is None
        if failure_mode[0] == "vault_locked":
            return None, True
        if delete:
            return vault.pop(key, ""), False
        return vault.get(key), False

    def get_password(service, key):
        if failure_mode[0] == "keyring_read":
            raise RuntimeError("keyring unavailable")
        if service == security.APIKeyManager.service_name():
            return None
        return keyring.get(key)

    def delete_password(_service, key):
        if failure_mode[0] == "keyring_delete":
            raise RuntimeError("keyring unavailable")
        keyring.pop(key, None)

    monkeypatch.setattr(storage_module, "_vault_op", vault_op, raising=False)
    monkeypatch.setattr(storage_module, "_read_vault_checked",
                        lambda key: (False, None) if failure_mode[0] == "vault_locked" else (True, vault.get(key)))
    monkeypatch.setattr(security, "keyring_enabled", lambda: failure_mode[0] != "disabled")
    monkeypatch.setitem(
        sys.modules, "keyring", SimpleNamespace(get_password=get_password, delete_password=delete_password)
    )
    assert storage_module.delete_credential_checked(name) is (failure is None)
    if failure in {"disabled", "keyring_read", "vault_locked"}:
        assert vault == {name: "fixture-secret"} and keyring == {name: "fixture-secret"}
    if failure:
        failure_mode[0] = None
        assert storage_module.delete_credential_checked(name) is True
    assert not vault and not keyring
    assert storage_module.delete_credential_checked(name) is True


def test_checked_deletion_rejects_keys_outside_mcp_namespace(monkeypatch):
    called = []
    monkeypatch.setattr(storage_module, "_vault_op", lambda *_a, **_kw: called.append(True), raising=False)
    assert storage_module.delete_credential_checked("unrelated-secret") is False
    assert not called


@pytest.mark.asyncio
@pytest.mark.skipif(not hasattr(os, "O_DIRECTORY"), reason="Scoped keyring durability is unavailable")
async def test_forget_removes_only_owned_entries_from_real_vault(monkeypatch, tmp_path):
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.delenv("KOLLAB_KEY_ENCRYPTION_PASSWORD", raising=False)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(client_id="a", issuer="https://issuer.example"))
        await store.set_tokens(OAuthToken(access_token="fixture-token"))
        owned = await store.credential_keys()
    storage_module._vault_op("unrelated", "keep")
    keyring = {next(key for key in owned if key.endswith("-tokens")): "older-copy"}
    monkeypatch.setattr(security, "keyring_enabled", lambda: True)
    monkeypatch.setitem(
        sys.modules,
        "keyring",
        SimpleNamespace(
            get_password=lambda service, key: (
                None if service == security.APIKeyManager.service_name() else keyring.get(key)
            ),
            delete_password=lambda _service, key: keyring.pop(key, None),
        ),
    )
    await store.forget(storage_module.delete_credential_checked)
    assert not keyring
    assert all(storage_module._vault_op(key)[0] is None for key in owned)
    assert storage_module._vault_op("unrelated")[0] == "keep"
