"""Local credential removal remains retryable and confined to one server."""

import asyncio
import threading

import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage


@pytest.mark.asyncio
async def test_interrupted_forget_preserves_inventory_and_retry_removes_only_owned_keys(monkeypatch, tmp_path):
    vault = {"unrelated-secret": "keep"}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: vault.__setitem__(key, value) or True)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(client_id="a", issuer="https://issuer-a.example"))
        await store.set_tokens(OAuthToken(access_token="token-a"))
        await store.set_client_info(OAuthClientInformationFull(client_id="b", issuer="https://issuer-b.example"))
        await store.set_tokens(OAuthToken(access_token="token-b"))
        keys = await store.credential_keys()
    fail_key = next(key for key in keys if key.endswith("-tokens") and vault.get(key) and "token-b" in vault[key])
    failing = True

    def delete(key):
        if failing and key == fail_key:
            return False
        vault.pop(key, None)
        return True

    with pytest.raises(RuntimeError):
        await store.forget(delete)
    assert any(key.endswith("-manifest") for key in vault)
    failing = False
    await store.forget(delete)
    assert vault == {"unrelated-secret": "keep"}
    await store.forget(delete)
    assert vault == {"unrelated-secret": "keep"}


@pytest.mark.asyncio
async def test_cancelled_forget_holds_lease_until_store_call_finishes(monkeypatch, tmp_path):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: vault.__setitem__(key, value) or True)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(client_id="a", issuer="https://issuer.example"))
        await store.set_tokens(OAuthToken(access_token="token-a"))
    started, acquired, blocked = asyncio.Event(), asyncio.Event(), asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()

    def delete(key):
        loop.call_soon_threadsafe(started.set)
        release.wait()
        vault.pop(key, None)
        return True

    async def acquire():
        async with store.lease():
            acquired.set()

    task = asyncio.create_task(store.forget(delete))
    waiter = None
    try:
        await asyncio.wait_for(started.wait(), 30)
        task.cancel()
        try_lock = token_storage.try_lock

        def observed_lock(fd):
            result = try_lock(fd)
            if not result:
                blocked.set()
            return result

        monkeypatch.setattr(token_storage, "try_lock", observed_lock)
        waiter = asyncio.create_task(acquire())
        await asyncio.wait_for(blocked.wait(), 30)
        assert not acquired.is_set()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(waiter, 30)
        assert any(key.endswith("-manifest") for key in vault)
    finally:
        release.set()
        await asyncio.gather(task, *([waiter] if waiter is not None else []), return_exceptions=True)
