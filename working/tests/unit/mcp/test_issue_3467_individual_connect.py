"""A session can connect one MCP server without reloading its siblings."""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import sessions

import kollabor_agent.mcp_integration as integration_module
from kollabor.state.remote import RemoteStateService
from kollabor_rpc.errors import RpcMethodNotFound


@pytest.mark.asyncio
async def test_connecting_new_server_does_not_wait_for_or_close_a_sibling(monkeypatch, tmp_path):
    started, release = asyncio.Event(), asyncio.Event()
    class Connection:
        def __init__(self, name, url):
            self.name, self.initialized, self.closed = name, False, False

        async def connect(self):
            if self.name == "slow":
                started.set()
                await release.wait()
            self.initialized = True
            return True

        async def initialize(self):
            return True

        async def list_tools(self):
            return [{"name": "read", "inputSchema": {"type": "object"}}]

        async def close(self):
            self.closed, self.initialized = True, False

    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda self: None)
    monkeypatch.setattr(integration_module, "MCPHttpConnection", Connection)
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    slow = {"type": "http", "url": "https://slow.example/mcp", "enabled": True}
    fresh = {"type": "http", "url": "https://fresh.example/mcp", "enabled": True}
    sibling = Connection("existing", "https://existing.example/mcp")
    sibling.initialized = True
    integration.server_connections["existing"] = sibling
    integration.mcp_servers["slow"] = slow
    discovery = asyncio.create_task(integration.discover_mcp_servers())
    try:
        await asyncio.wait_for(started.wait(), timeout=10)
        integration.mcp_servers["fresh"] = fresh
        integration.session_servers["fresh"] = fresh
        await asyncio.wait_for(integration.connect_mcp_server("fresh"), timeout=10)
        assert integration.server_connections["fresh"].initialized
        assert integration.server_connections["existing"] is sibling and not sibling.closed
        assert not discovery.done()
        release.set()
        await asyncio.wait_for(discovery, timeout=10)
        assert integration.server_connections["slow"].initialized
    finally:
        release.set()
        await asyncio.gather(discovery, return_exceptions=True)
        await integration.shutdown()


@pytest.mark.asyncio
async def test_concurrent_discovery_and_connect_do_not_restart_same_server(monkeypatch, tmp_path):
    started, release = asyncio.Event(), asyncio.Event()
    created = []

    class Connection:
        def __init__(self, name, url):
            self.initialized = False
            created.append(self)

        async def connect(self):
            started.set()
            await release.wait()
            self.initialized = True
            return True

        async def initialize(self):
            return True

        async def list_tools(self):
            return [{"name": "read", "inputSchema": {"type": "object"}}]

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda self: None)
    monkeypatch.setattr(integration_module, "MCPHttpConnection", Connection)
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["same"] = {"type": "http", "url": "https://example.com/mcp", "enabled": True}
    discovery = asyncio.create_task(integration.discover_mcp_servers())
    connecting = None
    try:
        await asyncio.wait_for(started.wait(), timeout=10)
        connecting = asyncio.create_task(integration.connect_mcp_server("same"))
        release.set()
        await asyncio.wait_for(asyncio.gather(discovery, connecting), timeout=10)
        assert len(created) == 1
        assert integration.server_connections["same"] is created[0]
    finally:
        release.set()
        await asyncio.gather(discovery, *([connecting] if connecting else []), return_exceptions=True)
        await integration.shutdown()


@pytest.mark.asyncio
async def test_shutdown_fences_in_progress_discovery(monkeypatch, tmp_path):
    started, release = asyncio.Event(), asyncio.Event()
    created = []

    class Connection:
        def __init__(self, name, url):
            self.name, self.initialized, self.closed = name, False, False
            created.append(self)

        async def connect(self):
            started.set()
            await release.wait()
            self.initialized = True
            return True

        async def initialize(self):
            return True

        async def list_tools(self):
            return [{"name": "read", "inputSchema": {"type": "object"}}]

        async def close(self):
            self.closed, self.initialized = True, False

    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda self: None)
    monkeypatch.setattr(integration_module, "MCPHttpConnection", Connection)
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers.update({
        name: {"type": "http", "url": f"https://{name}.example/mcp", "enabled": True}
        for name in ("slow", "later")
    })
    discovery = asyncio.create_task(integration.discover_mcp_servers())
    try:
        await asyncio.wait_for(started.wait(), timeout=10)
        await asyncio.wait_for(integration.shutdown(), timeout=10)
        assert created[0].closed
        release.set()
        await asyncio.wait_for(discovery, timeout=10)
        assert [connection.name for connection in created] == ["slow"]
        assert created[0].closed and not created[0].initialized
        assert not integration.server_connections
        assert not integration.tool_registry
        assert not integration._active_connections
    finally:
        release.set()
        await asyncio.gather(discovery, return_exceptions=True)
        await integration.shutdown()


@pytest.mark.asyncio
async def test_cancel_fences_connection_still_initializing(monkeypatch, tmp_path):
    started, release = asyncio.Event(), asyncio.Event()
    created = []

    class Connection:
        def __init__(self, name, url):
            self.initialized, self.closed = False, False
            self._pending_requests = set()
            created.append(self)

        async def connect(self):
            started.set()
            await release.wait()
            self.initialized = True
            return True

        async def initialize(self):
            return True

        async def list_tools(self):
            return [{"name": "read", "inputSchema": {"type": "object"}}]

        async def close(self):
            self.closed, self.initialized = True, False

    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda self: None)
    monkeypatch.setattr(integration_module, "MCPHttpConnection", Connection)
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["slow"] = {"type": "http", "url": "https://slow.example/mcp", "enabled": True}
    discovery = asyncio.create_task(integration.discover_mcp_servers())
    try:
        await asyncio.wait_for(started.wait(), timeout=10)
        await integration.cancel_active_connections()
        release.set()
        await asyncio.wait_for(discovery, timeout=10)
        assert created[0].closed and not created[0].initialized
        assert not integration.server_connections
        assert not integration.tool_registry
        assert not integration._active_connections
    finally:
        release.set()
        await asyncio.gather(discovery, return_exceptions=True)
        await integration.shutdown()


@pytest.mark.asyncio
async def test_older_agent_is_asked_to_restart_instead_of_reloading_siblings(monkeypatch):
    class OldRpc:
        async def call(self, name, params, timeout=None):
            raise RpcMethodNotFound(name)

    state = RemoteStateService(OldRpc())
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock(), mcp_server_names=[])
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session": session})

    async def snapshot(_session):
        return SimpleNamespace(servers=[])

    monkeypatch.setattr(sessions, "_mcp_snapshot", snapshot)
    with pytest.raises(HTTPException) as exc:
        await sessions.connect_server("session", "new")
    assert exc.value.status_code == 409
    assert "Restart this agent" in exc.value.detail
