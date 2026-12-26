"""Live MCP connections and pending authorization hold a removal lease."""

import asyncio
import sys

import httpx2
import pytest
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

import kollabor_agent.mcp_integration as integration_module
from kollabor_agent.mcp_connection_lease import MCPConnectionBusy, MCPConnectionRegistry
from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_two_live_agent_connections_block_forget_until_both_stop(monkeypatch, tmp_path):
    endpoint = "http://localhost/mcp"
    monkeypatch.setattr(integration_module, "get_config_directory", lambda: tmp_path, raising=False)
    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda self: None)
    manager = StreamableHTTPSessionManager(app=Server("fixture", version="1"), stateless=True, json_response=True)
    monkeypatch.setattr(integration_module, "MCPHttpConnection", lambda name, url: MCPHttpConnection(
        name, url, http_transport=httpx2.ASGITransport(app=manager.handle_request),
    ))
    first = integration_module.MCPIntegration(workspace=tmp_path)
    second = integration_module.MCPIntegration(workspace=tmp_path)
    for integration in (first, second):
        integration.mcp_servers["fixture"] = {"type": "http", "url": endpoint, "enabled": True}
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", endpoint)
    async with manager.run():
        try:
            await first._connect_and_list_tools("fixture", endpoint)
            await second._connect_and_list_tools("fixture", endpoint)
            assert first.server_connections["fixture"].initialized
            assert second.server_connections["fixture"].initialized
            with pytest.raises(MCPConnectionBusy):
                async with registry.forget_guard():
                    pass
            await first.shutdown()
            with pytest.raises(MCPConnectionBusy):
                async with registry.forget_guard():
                    pass
        finally:
            await first.shutdown()
            await second.shutdown()
    async with registry.forget_guard():
        pass


@pytest.mark.asyncio
async def test_pending_authorization_holds_lease_before_reading_credentials(monkeypatch, tmp_path):
    endpoint = "https://fixture.test/mcp"
    entered = asyncio.Event()
    monkeypatch.setattr(integration_module, "get_config_directory", lambda: tmp_path, raising=False)
    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": endpoint, "enabled": True}

    async def blocked_inputs(*_args):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(integration, "_mcp_authorization_inputs", blocked_inputs)
    task = asyncio.create_task(integration.begin_mcp_authorization("fixture", "http://127.0.0.1:1234/callback"))
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", endpoint)
    try:
        await asyncio.wait_for(entered.wait(), timeout=30)
        with pytest.raises(MCPConnectionBusy):
            async with registry.forget_guard():
                pass
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await integration.shutdown()
    async with registry.forget_guard():
        pass


@pytest.mark.asyncio
async def test_failed_disconnect_keeps_lease_until_cleanup_succeeds(monkeypatch, tmp_path):
    endpoint = "https://fixture.test/mcp"
    allowed = False

    class Connection:
        initialized = False

        def __init__(self, name, _url):
            self.server_name = name

        async def connect(self):
            return True

        async def initialize(self):
            self.initialized = True
            return True

        async def list_tools(self):
            return []

        async def close(self):
            if not allowed:
                raise RuntimeError("fixture close failed")
            self.initialized = False

    monkeypatch.setattr(integration_module, "get_config_directory", lambda: tmp_path, raising=False)
    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda self: None)
    monkeypatch.setattr(integration_module, "MCPHttpConnection", Connection)
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": endpoint, "enabled": True}
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", endpoint)
    try:
        await integration._connect_and_list_tools("fixture", endpoint)
        with pytest.raises(ValueError, match="MCP server did not stop"):
            await integration.disconnect_mcp_server("fixture")
        with pytest.raises(MCPConnectionBusy):
            async with registry.forget_guard():
                pass
        allowed = True
        assert await integration._reconcile_mcp_cleanup("fixture")
        async with registry.forget_guard():
            pass
    finally:
        allowed = True
        await integration.shutdown()


@pytest.mark.asyncio
async def test_separate_agent_process_holds_lease_for_live_connection(tmp_path):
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
    endpoint = 'http://localhost/mcp'
    module.get_config_directory = lambda: root
    module.MCPIntegration._load_mcp_config = lambda self: None
    manager = StreamableHTTPSessionManager(app=Server('fixture', version='1'), stateless=True, json_response=True)
    module.MCPHttpConnection = lambda name, url: MCPHttpConnection(
        name, url, http_transport=httpx2.ASGITransport(app=manager.handle_request))
    integration = module.MCPIntegration(workspace=root)
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': endpoint, 'enabled': True}
    async with manager.run():
        try:
            await integration._connect_and_list_tools('fixture', endpoint)
            assert integration.server_connections['fixture'].initialized
            print('ready', flush=True)
            await asyncio.to_thread(sys.stdin.readline)
        finally:
            await integration.shutdown()
asyncio.run(main())
"""
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", script, str(tmp_path),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
    )
    assert process.stdin is not None and process.stdout is not None
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", "http://localhost/mcp")
    try:
        assert (await asyncio.wait_for(process.stdout.readline(), timeout=30)).strip() == b"ready"
        with pytest.raises(MCPConnectionBusy):
            async with registry.forget_guard():
                pass
    finally:
        process.stdin.write(b"\n")
        await process.stdin.drain()
        process.stdin.close()
        assert await asyncio.wait_for(process.wait(), timeout=30) == 0
    async with registry.forget_guard():
        pass
