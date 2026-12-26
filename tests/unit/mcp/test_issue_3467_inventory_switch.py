"""Inventory writes preserve entries across secret-store errors and switches."""

import json
import sys
from types import SimpleNamespace

import pytest
from mcp.shared.auth import OAuthClientInformationFull

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_ai.providers import security
from kollabor_config import config_utils


@pytest.mark.asyncio
async def test_failed_keyring_inventory_read_preserves_it_while_saving_to_vault(tmp_path, monkeypatch):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: tmp_path)
    store = storage_module.MCPTokenStorage("server", "https://example.invalid/mcp")
    old = store._issuer_prefix("https://example.invalid/old", "a" * 32)
    manifest = f"{store._prefix}-manifest"
    values = {manifest: json.dumps([old]), f"{old}-tokens": "old-token"}
    original = dict(values)
    failed = False

    def keyring_get(_service, key):
        nonlocal failed
        if key == manifest and not failed:
            failed = True
            raise RuntimeError("fixture keyring unavailable")
        return values.get(key)

    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: values.__setitem__(key, value) or True)
    monkeypatch.setattr(security, "keyring_enabled", lambda: True)
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=keyring_get))
    async with store.lease():
        created = await store.save_registration(
            OAuthClientInformationFull(client_id="new", issuer="https://example.invalid/new")
        )
        combined = await store._credential_prefixes()
    assert all(values[key] == value for key, value in original.items())
    assert set(combined) == {old, created}


@pytest.mark.asyncio
async def test_inventory_preserves_all_generations_when_keyring_is_disabled_then_restored(tmp_path, monkeypatch):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    vault, keyring, enabled = {}, {}, [True]
    monkeypatch.setattr(storage_module, "_read_vault_checked", lambda key: (True, vault.get(key)))
    def save_inventory(key, value, *, use_keyring):
        (keyring if use_keyring and enabled[0] else vault)[key] = value
        return True

    monkeypatch.setattr(storage_module, "write_inventory_checked", save_inventory)
    monkeypatch.setattr(security, "keyring_enabled", lambda: enabled[0])
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=lambda _service, key: keyring.get(key)))

    def save(key, value):
        if enabled[0]:
            keyring[key] = value
            vault.pop(key, None)
        else:
            vault[key] = value
        return True

    monkeypatch.setattr(storage_module, "_keyring_set", save)
    store = storage_module.MCPTokenStorage("server", "https://example.invalid/mcp")
    async with store.lease():
        first = await store.save_registration(OAuthClientInformationFull(client_id="a", issuer="https://example.invalid/a"))
        enabled[0] = False
        second = await store.save_registration(OAuthClientInformationFull(client_id="b", issuer="https://example.invalid/b"))
        enabled[0] = True
        third = await store.save_registration(OAuthClientInformationFull(client_id="c", issuer="https://example.invalid/c"))
        combined = await store._credential_prefixes()
    assert set(combined) == {first, second, third}
    assert all(f"{prefix}-registration" in vault or f"{prefix}-registration" in keyring
               for prefix in (first, second, third))


@pytest.mark.asyncio
async def test_keyring_becoming_enabled_during_write_cannot_erase_its_old_inventory(tmp_path, monkeypatch):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    store = storage_module.MCPTokenStorage("server", "https://example.invalid/mcp")
    old = store._issuer_prefix("https://example.invalid/old", "a" * 32)
    manifest = f"{store._prefix}-manifest"
    vault, keyring, enabled = {}, {manifest: json.dumps([old])}, [False]
    monkeypatch.setattr(storage_module, "_read_vault_checked", lambda key: (True, vault.get(key)))
    monkeypatch.setattr(security, "keyring_enabled", lambda: enabled[0])
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=lambda _service, key: keyring.get(key)))

    def save(key, value):
        (keyring if enabled[0] else vault)[key] = value
        return True

    monkeypatch.setattr(storage_module, "_keyring_set", save)
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: vault.__setitem__(key, value) or True, raising=False)
    read = storage_module.read_credential_copies_checked

    def switch_after_read(key, *, require_keyring=False):
        result = read(key, require_keyring=require_keyring)
        if key == manifest:
            enabled[0] = True
        return result

    monkeypatch.setattr(storage_module, "read_credential_copies_checked", switch_after_read)
    async with store.lease():
        created = await store.save_registration(
            OAuthClientInformationFull(client_id="new", issuer="https://example.invalid/new")
        )
        combined = await store._credential_prefixes()
    assert set(combined) == {old, created}
    assert json.loads(keyring[manifest]) == [old]


def test_inventory_write_keeps_a_local_copy_when_keyring_is_available(tmp_path, monkeypatch):
    key = "mcp-oauth-" + "a" * 64 + "-manifest"
    keyring = {}
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(security, "keyring_enabled", lambda: True)
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(
        get_password=lambda _service, name: keyring.get(name),
        set_password=lambda _service, name, value: keyring.__setitem__(name, value),
    ))
    assert storage_module.write_inventory_checked(key, "[]", use_keyring=True)
    assert storage_module._read_vault_checked(key) == (True, keyring[key]) == (True, "[]")


@pytest.mark.asyncio
async def test_conflicting_active_records_are_not_silently_selected(tmp_path, monkeypatch):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    store = storage_module.MCPTokenStorage("server", "https://example.invalid/mcp")
    active = f"{store._prefix}-active"
    monkeypatch.setattr(storage_module, "_read_vault_checked", lambda _key: (True, "vault-active"))
    monkeypatch.setattr(security, "keyring_enabled", lambda: True)
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=lambda _service, _key: "other-active"))
    with pytest.raises(RuntimeError):
        await store._get(active)
