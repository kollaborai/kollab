"""Credential removal must not discard an inventory it could not read."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_ai.providers import security
from kollabor_config import config_utils


@pytest.mark.asyncio
async def test_transient_inventory_read_failure_keeps_all_credentials(tmp_path, monkeypatch):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    store = storage_module.MCPTokenStorage("server", "https://example.invalid/mcp")
    prefix = store._issuer_prefix("https://example.invalid/auth", "a" * 32)
    manifest = f"{store._prefix}-manifest"
    values = {manifest: json.dumps([prefix]), f"{prefix}-tokens": "fixture-token"}
    original = dict(values)
    failed = False

    def keyring_get(_service, key):
        nonlocal failed
        if key == manifest and not failed:
            failed = True
            raise RuntimeError("fixture keyring unavailable")
        return values.get(key)

    monkeypatch.setattr(storage_module, "_vault_op",
                        lambda _key, **kwargs: ("" if kwargs.get("delete") else None, False))
    monkeypatch.setattr(security, "keyring_enabled", lambda: True)
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(
        get_password=keyring_get, delete_password=lambda _service, key: values.pop(key, None),
    ))
    with pytest.raises(RuntimeError):
        await store.forget(storage_module.delete_credential_checked)
    assert values == original


def test_checked_read_refuses_divergent_store_copies(monkeypatch):
    key = "mcp-oauth-" + "b" * 64 + "-manifest"
    monkeypatch.setattr(storage_module, "_read_vault_checked", lambda _key: (True, '["vault"]'))
    monkeypatch.setattr(security, "keyring_enabled", lambda: True)
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=lambda _service, _key: '["keyring"]'))
    assert storage_module.read_credential_checked(key) == (False, None)


def test_checked_read_does_not_treat_a_vault_stat_error_as_empty(tmp_path, monkeypatch):
    key = "mcp-oauth-" + "b" * 64 + "-manifest"
    value = '["fixture"]'
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.delenv("KOLLAB_KEY_ENCRYPTION_PASSWORD", raising=False)
    assert storage_module._vault_op(key, value) == (value, False)
    vault_file = tmp_path / "vault" / "secrets.enc"
    original_exists = Path.exists
    missed = False

    def transient_miss(path):
        nonlocal missed
        if path == vault_file and not missed:
            missed = True
            return False
        return original_exists(path)

    monkeypatch.setattr(Path, "exists", transient_miss)
    monkeypatch.setattr(security, "keyring_enabled", lambda: True)
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=lambda _service, _key: None))
    assert storage_module.read_credential_checked(key) == (True, value)


def test_checked_delete_never_acknowledges_a_hidden_vault_copy(tmp_path, monkeypatch):
    key = "mcp-oauth-" + "b" * 64 + "-tokens"
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.delenv("KOLLAB_KEY_ENCRYPTION_PASSWORD", raising=False)
    assert storage_module._vault_op(key, "fixture-token") == ("fixture-token", False)
    vault_file = tmp_path / "vault" / "secrets.enc"
    original_exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda path: False if path == vault_file else original_exists(path))
    monkeypatch.setattr(security, "keyring_enabled", lambda: True)
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(
        get_password=lambda _service, _key: None, delete_password=lambda _service, _key: None,
    ))
    assert storage_module.delete_credential_checked(key) is False
    assert storage_module._read_vault_checked(key) == (True, "fixture-token")


def test_inaccessible_vault_blocks_inventory_reads_and_deletion(tmp_path, monkeypatch):
    key = "mcp-oauth-" + "b" * 64 + "-manifest"
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.delenv("KOLLAB_KEY_ENCRYPTION_PASSWORD", raising=False)
    assert storage_module._vault_op(key, "[]") == ("[]", False)
    vault_file = tmp_path / "vault" / "secrets.enc"
    original_lstat = Path.lstat

    def blocked_stat(path):
        if path == vault_file:
            raise PermissionError("fixture denied")
        return original_lstat(path)

    monkeypatch.setattr(Path, "lstat", blocked_stat)
    monkeypatch.setattr(security, "keyring_enabled", lambda: True)
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=lambda _service, _key: None))
    assert storage_module.read_credential_copies_checked(key) == (False, (None, None), False)
    assert storage_module.delete_credential_checked(key) is False


@pytest.mark.parametrize("kind", ["inventory", "secret"])
def test_write_preserves_unrelated_vault_entries_on_stat_miss(tmp_path, monkeypatch, kind):
    key = "mcp-oauth-" + "b" * 64 + ("-manifest" if kind == "inventory" else "-tokens")
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.delenv("KOLLAB_KEY_ENCRYPTION_PASSWORD", raising=False)
    monkeypatch.setattr(security, "keyring_enabled", lambda: False)
    assert storage_module._vault_op("unrelated", "keep") == ("keep", False)
    vault_file = tmp_path / "vault" / "secrets.enc"
    original_exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda path: False if path == vault_file else original_exists(path))
    if kind == "inventory":
        assert storage_module.write_inventory_checked(key, "[]", use_keyring=False)
    else:
        assert storage_module._keyring_set(key, "fixture-token")
    assert storage_module._read_vault_checked("unrelated") == (True, "keep")
