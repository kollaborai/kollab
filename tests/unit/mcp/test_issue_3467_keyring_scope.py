"""Distinct credential-lock domains must not share keyring records."""

import os
import stat
import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

import kollabor_agent.mcp_oauth_storage as storage
from kollabor_ai.providers import security
from kollabor_config import config_utils

pytestmark = pytest.mark.skipif(not hasattr(os, "O_DIRECTORY"), reason="Scoped keyring durability is unavailable")


def test_separate_config_roots_do_not_share_or_delete_signin(tmp_path, monkeypatch):
    roots = [tmp_path / "one", tmp_path / "two"]
    for root in roots:
        (root / "oauth").mkdir(parents=True, mode=0o700)
    selected = [roots[0]]
    keyring = {}
    key = "mcp-oauth-" + "a" * 64 + "-tokens"
    monkeypatch.setattr(storage, "get_config_directory", lambda: selected[0])
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: selected[0])
    monkeypatch.setattr(security, "keyring_enabled", lambda: True)
    monkeypatch.delenv("KOLLAB_KEY_ENCRYPTION_PASSWORD", raising=False)
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(
        get_password=lambda service, name: keyring.get((service, name)),
        set_password=lambda service, name, value: keyring.__setitem__((service, name), value),
        delete_password=lambda service, name: keyring.pop((service, name), None),
    ))
    assert storage._keyring_set(key, "one")
    selected[0] = roots[1]
    assert storage.read_credential_copies_checked(key)[:2] == (True, (None, None))
    assert storage._keyring_set(key, "two")
    selected[0] = roots[0]
    assert storage.delete_credential_checked(key)
    selected[0] = roots[1]
    assert storage.read_credential_copies_checked(key)[:2] == (True, ("two", "two"))


def test_ambiguous_older_keyring_record_is_neither_used_nor_deleted(tmp_path, monkeypatch):
    (tmp_path / "oauth").mkdir(mode=0o700)
    key = "mcp-oauth-" + "b" * 64 + "-tokens"
    legacy = security.APIKeyManager.service_name()
    values = {(legacy, key): "previous-token"}
    monkeypatch.setattr(storage, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(security, "keyring_enabled", lambda: True)
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(
        get_password=lambda service, name: values.get((service, name)),
        delete_password=lambda service, name: values.pop((service, name), None),
    ))
    assert storage.read_credential_copies_checked(key)[0] is False
    assert storage.delete_credential_checked(key) is False
    assert values == {(legacy, key): "previous-token"}


def test_concurrent_scope_creation_and_directory_alias_share_one_service(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "oauth").mkdir(parents=True, mode=0o700)
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    selected = [root]
    monkeypatch.setattr(storage, "get_config_directory", lambda: selected[0])
    with ThreadPoolExecutor(max_workers=4) as pool:
        names = list(pool.map(lambda _value: storage._keyring_service_name(), range(8)))
    assert len(set(names)) == 1
    selected[0] = alias
    assert storage._keyring_service_name() == names[0]


def test_recreated_oauth_directory_gets_a_new_service(tmp_path, monkeypatch):
    directory = tmp_path / "oauth"
    directory.mkdir(mode=0o700)
    monkeypatch.setattr(storage, "get_config_directory", lambda: tmp_path)
    before = storage._keyring_service_name()
    directory.rename(tmp_path / "old-oauth")
    directory.mkdir(mode=0o700)
    assert storage._keyring_service_name() != before


def test_scope_directory_entry_is_synced_before_use(tmp_path, monkeypatch):
    (tmp_path / "oauth").mkdir(mode=0o700)
    monkeypatch.setattr(storage, "get_config_directory", lambda: tmp_path)
    original = os.fsync
    synced_directory = []

    def observe(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            synced_directory.append(True)
        original(fd)

    monkeypatch.setattr(os, "fsync", observe)
    storage._keyring_service_name()
    assert synced_directory
