"""A separate process sees removal through the real vault and lock."""

import asyncio
import os
import sys
from types import SimpleNamespace

import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_ai.providers import security


@pytest.mark.asyncio
async def test_forget_waits_for_another_process_and_clears_its_next_read(monkeypatch, tmp_path):
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.delenv("KOLLAB_KEY_ENCRYPTION_PASSWORD", raising=False)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(client_id="a", issuer="https://issuer.example"))
        await store.set_tokens(OAuthToken(access_token="fixture-token"))
    child_code = """
import asyncio, sys
from kollabor_agent.mcp_oauth_storage import MCPTokenStorage
async def main():
    store = MCPTokenStorage("server", "https://resource.example/mcp")
    async with store.lease():
        token = await store.get_tokens()
        print("locked" if token and token.access_token == "fixture-token" else "unexpected", flush=True)
        await asyncio.to_thread(sys.stdin.readline)
    print("released", flush=True)
    await asyncio.to_thread(sys.stdin.readline)
    async with store.lease():
        print("empty" if await store.get_tokens() is None else "unexpected", flush=True)
asyncio.run(main())
"""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
        "KOLLAB_CONFIG_DIR": str(tmp_path),
        "KOLLAB_NO_KEYRING": "1",
    }
    for name in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
        if name in os.environ:
            env[name] = os.environ[name]
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        child_code,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    blocked = asyncio.Event()
    try_lock = token_storage.try_lock

    def observed_lock(fd):
        result = try_lock(fd)
        if not result:
            blocked.set()
        return result

    monkeypatch.setattr(token_storage, "try_lock", observed_lock)
    monkeypatch.setattr(security, "keyring_enabled", lambda: True)
    monkeypatch.setitem(
        sys.modules,
        "keyring",
        SimpleNamespace(
            get_password=lambda _service, _key: None,
            delete_password=lambda _service, _key: None,
        ),
    )
    forgetting = None
    try:
        assert await asyncio.wait_for(process.stdout.readline(), 30) == b"locked\n"
        forgetting = asyncio.create_task(store.forget(storage_module.delete_credential_checked))
        await asyncio.wait_for(blocked.wait(), 30)
        assert not forgetting.done()
        process.stdin.write(b"release\n")
        await process.stdin.drain()
        assert await asyncio.wait_for(process.stdout.readline(), 30) == b"released\n"
        await asyncio.wait_for(forgetting, 30)
        process.stdin.write(b"check\n")
        await process.stdin.drain()
        assert await asyncio.wait_for(process.stdout.readline(), 30) == b"empty\n"
        assert await asyncio.wait_for(process.wait(), 30) == 0
    finally:
        if process.returncode is None:
            process.stdin.write(b"release\ncheck\n")
            await process.stdin.drain()
            await asyncio.wait_for(process.wait(), 30)
        if forgetting is not None:
            await asyncio.gather(forgetting, return_exceptions=True)
