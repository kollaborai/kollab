"""Credential workers must finish before a cancelled writer releases its lease."""

import asyncio
import threading

import pytest

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["secret", "inventory"])
async def test_cancelled_write_holds_lease_until_worker_finishes(monkeypatch, tmp_path, kind):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    monkeypatch.setattr(store._registry, "mark_credentials_dirty", lambda: None)
    started, observed = asyncio.Event(), asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    saved = {}

    def write(key, value, **_kwargs):
        loop.call_soon_threadsafe(started.set)
        release.wait()
        saved[key] = value
        return True

    monkeypatch.setattr(storage_module, "_keyring_set", write)
    monkeypatch.setattr(storage_module, "write_inventory_checked", write)

    async def writer():
        async with store.lease():
            if kind == "secret":
                await store._set("key", "value")
            else:
                await store._set_inventory("key", "value", use_keyring=False)

    async def acquire():
        async with store.lease():
            pass

    task = asyncio.create_task(writer())
    waiter = None
    try:
        await asyncio.wait_for(started.wait(), 30)
        task.cancel()
        try_lock = token_storage.try_lock
        results = []

        def observed_lock(fd):
            result = try_lock(fd)
            results.append(result)
            observed.set()
            return result

        monkeypatch.setattr(token_storage, "try_lock", observed_lock)
        waiter = asyncio.create_task(acquire())
        await asyncio.wait_for(observed.wait(), 30)
        assert results[0] is False
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(waiter, 30)
        assert saved == {"key": "value"}
    finally:
        release.set()
        await asyncio.gather(task, *([waiter] if waiter is not None else []), return_exceptions=True)
