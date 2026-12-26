"""Replacing the OAuth directory cannot split active MCP ownership."""

import asyncio
import os
import stat
import sys

import pytest

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_connection_lease import MCPConnectionBusy, MCPConnectionRegistry


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Open-directory replacement needs a Windows-specific fixture")
async def test_replaced_oauth_directory_cannot_start_another_connection(tmp_path):
    oauth = tmp_path / "oauth"
    oauth.mkdir(mode=0o700)
    registry = MCPConnectionRegistry(oauth, "server", "https://fixture.invalid/mcp")
    lease = await registry.acquire()
    try:
        oauth.rename(tmp_path / "old-oauth")
        oauth.mkdir(mode=0o700)
        replacement = MCPConnectionRegistry(oauth, "another-server", "https://fixture.invalid/mcp")
        assert replacement.credentials_may_exist()
        with pytest.raises(RuntimeError, match="ownership"):
            other = await replacement.acquire()
            other.close()
    finally:
        lease.close()
    oauth.rename(tmp_path / "replacement-oauth")
    (tmp_path / "old-oauth").rename(oauth)
    restored = await registry.acquire()
    restored.close()


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Open-directory replacement needs a Windows-specific fixture")
async def test_existing_lease_rejects_reads_after_oauth_directory_replacement(tmp_path, monkeypatch):
    oauth = tmp_path / "oauth"
    oauth.mkdir(mode=0o700)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: oauth)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (None, None), bool(require_keyring)))
    writes = []
    monkeypatch.setattr(storage_module, "_keyring_set", lambda *args: writes.append(args) or True)
    store = storage_module.MCPTokenStorage("server", "https://fixture.invalid/mcp")
    async with store.lease():
        oauth.rename(tmp_path / "old-oauth")
        oauth.mkdir(mode=0o700)
        with pytest.raises(RuntimeError, match="ownership"):
            await store._get(f"{store._prefix}-active")
        with pytest.raises(RuntimeError, match="ownership"):
            await store._set(f"{store._prefix}-tokens", "fixture-token")
    assert not writes


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Open-directory replacement needs a Windows-specific fixture")
async def test_separate_process_remains_fenced_after_directory_replacement(tmp_path):
    oauth = tmp_path / "oauth"
    oauth.mkdir(mode=0o700)
    program = """
import asyncio, sys
from pathlib import Path
from kollabor_agent.mcp_connection_lease import MCPConnectionRegistry
async def main():
    lease = await MCPConnectionRegistry(Path(sys.argv[1]), 'server', 'https://fixture.invalid/mcp').acquire()
    try:
        print('ready', flush=True)
        await asyncio.to_thread(sys.stdin.readline)
    finally:
        lease.close()
asyncio.run(main())
"""
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", program, str(oauth),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
    )
    assert process.stdin is not None and process.stdout is not None
    try:
        assert (await asyncio.wait_for(process.stdout.readline(), timeout=30)).strip() == b"ready"
        oauth.rename(tmp_path / "old-oauth")
        oauth.mkdir(mode=0o700)
        replacement = MCPConnectionRegistry(oauth, "server", "https://fixture.invalid/mcp")
        with pytest.raises(RuntimeError, match="ownership"):
            other = await replacement.acquire()
            other.close()
    finally:
        process.stdin.write(b"stop\n")
        await process.stdin.drain()
        await asyncio.wait_for(process.wait(), timeout=30)
    assert process.returncode == 0


@pytest.mark.asyncio
@pytest.mark.skipif(not hasattr(os, "O_DIRECTORY"), reason="Directory syncing is unavailable")
async def test_new_fence_syncs_its_parent_directories_before_connection(tmp_path, monkeypatch):
    oauth = tmp_path / "oauth"
    oauth.mkdir(mode=0o700)
    original = os.fsync
    directories = set()

    def observe(fd):
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            directories.add((info.st_dev, info.st_ino))
        original(fd)

    monkeypatch.setattr(os, "fsync", observe)
    lease = await MCPConnectionRegistry(oauth, "server", "https://fixture.invalid/mcp").acquire()
    lease.close()
    for directory in (oauth, tmp_path, tmp_path / ".mcp-oauth-ownership"):
        info = directory.stat()
        assert (info.st_dev, info.st_ino) in directories


@pytest.mark.asyncio
@pytest.mark.skipif(not hasattr(os, "O_DIRECTORY"), reason="Directory syncing is unavailable")
async def test_retry_syncs_the_fence_after_an_interrupted_sync(tmp_path, monkeypatch):
    oauth = tmp_path / "oauth"
    oauth.mkdir(mode=0o700)
    anchor_dir = tmp_path / ".mcp-oauth-ownership"
    original = os.fsync
    fail = [True]
    synced = []

    def interrupt(fd):
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode) and anchor_dir.exists() and info.st_ino == anchor_dir.stat().st_ino:
            if fail[0]:
                fail[0] = False
                raise OSError("fixture interrupted sync")
            synced.append(True)
        original(fd)

    monkeypatch.setattr(os, "fsync", interrupt)
    registry = MCPConnectionRegistry(oauth, "server", "https://fixture.invalid/mcp")
    with pytest.raises(RuntimeError, match="ownership"):
        await registry.acquire()
    lease = await registry.acquire()
    lease.close()
    assert synced


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Open-directory replacement needs a Windows-specific fixture")
async def test_empty_existing_fence_cannot_be_rebound_to_a_replacement(tmp_path):
    oauth = tmp_path / "oauth"
    oauth.mkdir(mode=0o700)
    registry = MCPConnectionRegistry(oauth, "server", "https://fixture.invalid/mcp")
    lease = await registry.acquire()
    try:
        anchor = next(path for path in (tmp_path / ".mcp-oauth-ownership").iterdir() if len(path.name) == 64)
        anchor.write_text("")
        oauth.rename(tmp_path / "old-oauth")
        oauth.mkdir(mode=0o700)
        replacement = MCPConnectionRegistry(oauth, "server", "https://fixture.invalid/mcp")
        assert replacement.credentials_may_exist()
        with pytest.raises(RuntimeError, match="ownership"):
            other = await replacement.acquire()
            other.close()
    finally:
        lease.close()


@pytest.mark.asyncio
async def test_invalid_text_in_ownership_record_keeps_credentials_protected(tmp_path):
    local_store = tmp_path / "local-store"
    local_store.mkdir(mode=0o700)
    registry = MCPConnectionRegistry(local_store, "server", "https://fixture.invalid/mcp")
    lease = await registry.acquire()
    lease.close()
    anchor = next(path for path in (tmp_path / ".mcp-oauth-ownership").iterdir() if len(path.name) == 64)
    anchor.write_bytes(b"\xff")
    assert registry.credentials_may_exist()
    with pytest.raises(RuntimeError, match="ownership"):
        await registry.acquire()


@pytest.mark.asyncio
async def test_missing_ownership_record_does_not_rebind_existing_marker(tmp_path):
    local_store = tmp_path / "local-store"
    local_store.mkdir(mode=0o700)
    registry = MCPConnectionRegistry(local_store, "server", "https://fixture.invalid/mcp")
    lease = await registry.acquire()
    lease.close()
    anchor = next(path for path in (tmp_path / ".mcp-oauth-ownership").iterdir() if len(path.name) == 64)
    anchor.rename(tmp_path / "displaced-record")
    assert registry.credentials_may_exist()
    with pytest.raises(RuntimeError, match="ownership"):
        await registry.acquire()


@pytest.mark.asyncio
async def test_concurrent_initializers_share_a_complete_fence(tmp_path):
    oauth = tmp_path / "oauth"
    oauth.mkdir(mode=0o700)
    registries = [MCPConnectionRegistry(oauth, f"server-{number}", "https://fixture.invalid/mcp")
                  for number in range(8)]
    await asyncio.gather(*(asyncio.to_thread(registry.ensure_ownership) for registry in registries))
    records = [path for path in (tmp_path / ".mcp-oauth-ownership").iterdir() if len(path.name) == 64]
    assert len(records) == 1
    assert records[0].read_text()


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Uses POSIX permission bits")
async def test_untrusted_config_parent_cannot_host_an_ownership_record(tmp_path):
    root = tmp_path / "config"
    root.mkdir(mode=0o700)
    root.chmod(0o777)
    registry = MCPConnectionRegistry(root / "oauth", "server", "https://fixture.invalid/mcp")
    with pytest.raises((PermissionError, RuntimeError)):
        lease = await registry.acquire()
        lease.close()
    assert not (root / ".mcp-oauth-ownership").exists()


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Uses a POSIX symbolic link")
async def test_config_directory_alias_shares_the_same_connection_guard(tmp_path):
    root = tmp_path / "config"
    (root / "oauth").mkdir(parents=True, mode=0o700)
    root.chmod(0o755)
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    first = MCPConnectionRegistry(root / "oauth", "server", "https://fixture.invalid/mcp")
    second = MCPConnectionRegistry(alias / "oauth", "server", "https://fixture.invalid/mcp")
    async with first.connection():
        with pytest.raises(MCPConnectionBusy):
            async with second.forget_guard():
                pass
