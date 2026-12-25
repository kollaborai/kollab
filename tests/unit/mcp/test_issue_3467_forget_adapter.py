"""Credential removal checks both supported secret stores."""

import sys
from types import SimpleNamespace

import pytest

import kollabor_agent.mcp_oauth_storage as storage_module
from kollabor_ai.providers import security


@pytest.mark.parametrize("failure", ["disabled", "keyring_read", "vault_locked", "keyring_delete", None])
def test_checked_deletion_preserves_failure_and_retries(monkeypatch, failure):
    vault, keyring = {"entry": "fixture-secret"}, {"entry": "fixture-secret"}
    failure_mode = [failure]

    def vault_op(key, value=None, *, delete=False):
        assert value is None
        if failure_mode[0] == "vault_locked":
            return None, True
        if delete:
            return vault.pop(key, ""), False
        return vault.get(key), False

    def get_password(_service, key):
        if failure_mode[0] == "keyring_read":
            raise RuntimeError("keyring unavailable")
        return keyring.get(key)

    def delete_password(_service, key):
        if failure_mode[0] == "keyring_delete":
            raise RuntimeError("keyring unavailable")
        keyring.pop(key, None)

    monkeypatch.setattr(storage_module, "_vault_op", vault_op, raising=False)
    monkeypatch.setattr(security, "keyring_enabled", lambda: failure_mode[0] != "disabled")
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=get_password, delete_password=delete_password))
    assert storage_module.delete_credential_checked("entry") is (failure is None)
    if failure in {"disabled", "keyring_read", "vault_locked"}:
        assert vault == {"entry": "fixture-secret"} and keyring == {"entry": "fixture-secret"}
    if failure:
        failure_mode[0] = None
        assert storage_module.delete_credential_checked("entry") is True
    assert not vault and not keyring
    assert storage_module.delete_credential_checked("entry") is True
