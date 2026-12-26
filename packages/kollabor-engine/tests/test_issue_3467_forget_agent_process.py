"""An engine cannot remove sign-in while another agent process is connected."""

import asyncio
import sys

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage


@pytest.mark.asyncio
async def test_engine_removal_waits_for_separate_agent_process(monkeypatch, tmp_path):
    vault = {}
    monkeypatch.setenv("KOLLAB_MCP_FORGET_EXPERIMENTAL", "1")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path / "mcp")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp" / "mcp_settings.json")
    monkeypatch.setattr(mcp, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: vault.__setitem__(key, value) or True)
    monkeypatch.setattr(storage_module, "delete_credential_checked", lambda key: vault.pop(key, None) is not False)
    app = FastAPI()
    app.include_router(mcp.router)
    endpoint = "http://localhost/mcp"
    script = """
import asyncio, sys
from pathlib import Path
import httpx2
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
import kollabor_agent.mcp_integration as module
from kollabor_agent.mcp_http import MCPHttpConnection
async def main():
    root = Path(sys.argv[1])
    module.get_config_directory = lambda: root
    module.MCPIntegration._load_mcp_config = lambda self: None
    manager = StreamableHTTPSessionManager(app=Server('fixture', version='1'), stateless=True, json_response=True)
    module.MCPHttpConnection = lambda name, url: MCPHttpConnection(
        name, url, http_transport=httpx2.ASGITransport(app=manager.handle_request))
    integration = module.MCPIntegration(workspace=root)
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': 'http://localhost/mcp', 'enabled': True}
    async with manager.run():
        try:
            await integration._connect_and_list_tools('fixture', 'http://localhost/mcp')
            assert integration.server_connections['fixture'].initialized
            print('ready', flush=True)
            await asyncio.to_thread(sys.stdin.readline)
        finally:
            await integration.shutdown()
asyncio.run(main())
"""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as client:
        added = await client.post("/mcp/servers", json={"name": "fixture", "type": "http", "url": endpoint})
        assert added.status_code == 201
        revision = (await client.get("/mcp/servers")).json()["servers"]["fixture"]["connection_revision"]
        saved = await client.put("/mcp/servers/fixture/client-registration", json={
            "revision": revision, "issuer": "http://localhost/auth", "client_id": "client",
            "client_secret": "fixture-secret", "token_endpoint_auth_method": "client_secret_basic",
        })
        assert saved.status_code == 200
        revision = saved.json()["config"]["connection_revision"]
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-c", script, str(tmp_path),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        )
        assert process.stdin is not None and process.stdout is not None
        try:
            assert (await asyncio.wait_for(process.stdout.readline(), timeout=30)).strip() == b"ready"
            refused = await client.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
            assert refused.status_code == 409
            assert any("fixture-secret" in value for value in vault.values())
        finally:
            process.stdin.write(b"\n")
            await process.stdin.drain()
            process.stdin.close()
            assert await asyncio.wait_for(process.wait(), timeout=30) == 0
        removed = await client.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
        assert removed.status_code == 200
        assert not vault
