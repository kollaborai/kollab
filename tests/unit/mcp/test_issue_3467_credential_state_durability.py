"""Credential ownership must survive a crash before secrets are persisted."""

import os

import pytest

import kollabor_agent.mcp_connection_lease as lease_module
import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage

pytestmark = pytest.mark.skipif(not hasattr(os, "O_DIRECTORY"), reason="Directory sync is unavailable")


@pytest.mark.asyncio
async def test_dirty_marker_directories_are_synced_before_secret_write(monkeypatch, tmp_path):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    store = storage_module.MCPTokenStorage("fixture", "https://fixture.invalid/mcp")
    registry = store._registry
    marker = registry._directory / "credentials.state"
    observed = []
    sync = lease_module._sync_directory

    def track(directory):
        if marker.exists() and marker.read_bytes() == b"dirty-v1":
            observed.append(directory)
        sync(directory)

    def write_secret(_key, _value):
        assert registry._directory in observed
        assert registry._root in observed
        assert observed.index(registry._directory) < observed.index(registry._root)
        return True

    monkeypatch.setattr(lease_module, "_sync_directory", track)
    monkeypatch.setattr(storage_module, "_keyring_set", write_secret)
    async with store.lease():
        await store._set(f"{store._prefix}-tokens", "fixture-token")


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["identity", "oauth"])
async def test_failed_marker_directory_sync_prevents_secret_write(monkeypatch, tmp_path, which):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    store = storage_module.MCPTokenStorage("fixture", "https://fixture.invalid/mcp")
    sync = lease_module._sync_directory
    writes = []
    fail = True
    marker = store._registry._directory / "credentials.state"
    target = store._registry._directory if which == "identity" else store._registry._root

    def fail_marker_sync(directory):
        if fail and directory == target and marker.exists() and marker.read_bytes() == b"dirty-v1":
            raise OSError("fixture directory sync failed")
        sync(directory)

    monkeypatch.setattr(lease_module, "_sync_directory", fail_marker_sync)
    monkeypatch.setattr(storage_module, "_keyring_set", lambda *_args: writes.append(True) or True)
    async with store.lease():
        with pytest.raises(OSError, match="fixture directory sync failed"):
            await store._set(f"{store._prefix}-tokens", "fixture-token")
        assert not writes
        fail = False
        await store._set(f"{store._prefix}-tokens", "fixture-token")
    assert writes == [True]
