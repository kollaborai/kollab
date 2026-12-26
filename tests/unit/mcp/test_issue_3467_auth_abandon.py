"""Abandoned authorization starts may close only their own connection."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx2
import pytest

from kollabor_agent import mcp_integration


@pytest.fixture
def integration(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": "https://example.invalid/mcp"}
    integration._finish_authorized_server = AsyncMock()
    return integration


class Authorization:
    def __init__(self, *_args, **_kwargs):
        self.provider = object()

    async def challenge(self):
        await asyncio.Event().wait()

    def cancel(self):
        pass


class Connection:
    def __init__(self, *_args, **_kwargs):
        self.initialized = True
        self.close = AsyncMock()


async def immediate_connection(integration, monkeypatch):
    monkeypatch.setattr(mcp_integration, "MCPAuthorization", Authorization)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", Connection)

    async def connect(server, _url, connection_override=None):
        integration.server_connections[server] = connection_override
        integration._active_connections.add(connection_override)
        return []

    integration._connect_and_list_tools = connect
    result = await integration.begin_mcp_authorization("fixture", "http://127.0.0.1:12345/callback")
    return result, integration.server_connections["fixture"]


@pytest.mark.asyncio
async def test_abandon_closes_immediate_connection_from_that_attempt(integration, monkeypatch):
    result, connection = await immediate_connection(integration, monkeypatch)
    assert result["status"] == "connected"
    await integration.abandon_mcp_authorization_start("fixture", result["attempt_id"])
    connection.close.assert_awaited_once()
    assert "fixture" not in integration.server_connections


@pytest.mark.asyncio
async def test_abandon_does_not_close_a_replacement(integration, monkeypatch):
    result, original = await immediate_connection(integration, monkeypatch)
    replacement = Connection()
    integration.server_connections["fixture"] = replacement
    await integration.abandon_mcp_authorization_start("fixture", result["attempt_id"])
    assert integration.server_connections["fixture"] is replacement
    original.close.assert_not_awaited()
    replacement.close.assert_not_awaited()


@pytest.mark.asyncio
async def test_abandon_closes_owned_connection_after_configuration_removal(integration, monkeypatch):
    result, connection = await immediate_connection(integration, monkeypatch)
    integration.mcp_servers.pop("fixture")
    await integration.abandon_mcp_authorization_start("fixture", result["attempt_id"])
    connection.close.assert_awaited_once()
    assert "fixture" not in integration.server_connections


@pytest.mark.asyncio
async def test_abandon_rejects_wrong_server_or_attempt(integration, monkeypatch):
    result, connection = await immediate_connection(integration, monkeypatch)
    await integration.abandon_mcp_authorization_start("other", result["attempt_id"])
    await integration.abandon_mcp_authorization_start("fixture", "wrong-attempt")
    assert integration.server_connections["fixture"] is connection
    connection.close.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_attempt_cannot_match_an_untagged_connection(integration):
    connection = Connection()
    integration.server_connections["fixture"] = connection
    await integration.abandon_mcp_authorization_start("fixture", None)
    assert integration.server_connections["fixture"] is connection
    connection.close.assert_not_awaited()


@pytest.mark.asyncio
async def test_abandon_pending_attempt_closes_its_published_connection(integration, monkeypatch):
    started = asyncio.Event()

    class PendingAuthorization(Authorization):
        async def challenge(self):
            await started.wait()
            return "https://issuer.example/authorize?state=example"

    monkeypatch.setattr(mcp_integration, "MCPAuthorization", PendingAuthorization)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", Connection)

    async def connect(server, _url, connection_override=None):
        async with integration._server_connection_lock(server):
            integration.server_connections[server] = connection_override
            integration._active_connections.add(connection_override)
            started.set()
            await asyncio.Event().wait()

    integration._connect_and_list_tools = connect
    result = await integration.begin_mcp_authorization("fixture", "http://127.0.0.1:12345/callback")
    connection = integration.server_connections["fixture"]
    assert result["status"] == "authorization_required"
    await integration.abandon_mcp_authorization_start("fixture", result["attempt_id"])
    connection.close.assert_awaited_once()
    assert "fixture" not in integration.server_connections


@pytest.mark.asyncio
async def test_old_authorization_cannot_grant_a_replacement_tools(integration):
    old = Connection()
    new = Connection()
    integration.server_connections["fixture"] = new
    integration.tool_registry["same-wire-name"] = {"server": "fixture"}
    integration._finish_authorized_server = (
        mcp_integration.MCPIntegration._finish_authorized_server.__get__(integration)
    )
    integration._auto_grant_mcp_tools = AsyncMock()
    await integration._finish_authorized_server("fixture", [{"name": "same-wire-name"}], old)
    integration._auto_grant_mcp_tools.assert_not_awaited()


@pytest.mark.asyncio
async def test_abandon_rpc_targets_the_requested_server_and_attempt():
    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.remote import RemoteStateService

    handlers = {}
    abandon = AsyncMock()
    register_state_handlers(SimpleNamespace(register=handlers.__setitem__),
                            SimpleNamespace(abandon_mcp_authorization_start=abandon))

    class Bridge:
        async def call(self, name, params, timeout=None):
            return await handlers[name](params)

    await RemoteStateService(Bridge()).abandon_mcp_authorization_start("fixture", "attempt")
    abandon.assert_awaited_once_with("fixture", "attempt")


@pytest.mark.asyncio
async def test_abandon_immediate_start_through_local_and_remote_state(integration, monkeypatch):
    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.local import LocalStateService
    from kollabor.state.remote import RemoteStateService

    monkeypatch.setattr(mcp_integration, "MCPAuthorization", Authorization)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", Connection)

    async def connect(server, _url, connection_override=None):
        integration.server_connections[server] = connection_override
        integration._active_connections.add(connection_override)
        return []

    integration._connect_and_list_tools = connect
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    handlers = {}
    register_state_handlers(SimpleNamespace(register=handlers.__setitem__), local)

    class Bridge:
        async def call(self, name, params, timeout=None):
            return await handlers[name](params)

    remote = RemoteStateService(Bridge())
    result = await remote.begin_mcp_authorization("fixture")
    connection = integration.server_connections["fixture"]
    assert result["status"] == "connected"
    await remote.abandon_mcp_authorization_start("fixture", result["attempt_id"])
    connection.close.assert_awaited_once()
    assert "fixture" not in integration.server_connections


@pytest.mark.asyncio
async def test_abandon_stops_real_sdk_http_connection(monkeypatch, tmp_path):
    from kollabor_agent import mcp_oauth_storage
    from kollabor_agent.mcp_http import MCPHttpConnection
    from kollabor_ai.oauth import token_storage

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    monkeypatch.setattr(mcp_oauth_storage, "read_credential_copies_checked",
                        lambda _key, *, require_keyring=False: (True, (None, None), bool(require_keyring)))
    monkeypatch.setattr(mcp_oauth_storage, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(token_storage, "get_config_directory", lambda: tmp_path)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": "https://fixture.invalid/mcp"}

    async def respond(request):
        body = json.loads(await request.aread())
        if body["method"] == "server/discover":
            result = {"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {}}}
        elif body["method"] == "tools/list":
            result = {"resultType": "complete", "ttlMs": 0, "cacheScope": "private", "tools": []}
        else:
            raise AssertionError("Unexpected fixture request")
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    def connection(*args, **kwargs):
        return MCPHttpConnection(*args, http_transport=httpx2.MockTransport(respond), **kwargs)

    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", connection)
    try:
        result = await integration.begin_local_mcp_authorization("fixture")
        active = integration.server_connections["fixture"]
        assert result["status"] == "connected" and active.initialized
        await integration.abandon_mcp_authorization_start("fixture", result["attempt_id"])
        assert "fixture" not in integration.server_connections
        assert not active.initialized
    finally:
        await integration.shutdown()
