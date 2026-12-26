"""Daemon RPC stops only a live, authorized removal operation."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import kollabor_agent.mcp_integration as integration_module
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_agent.mcp_connection_lease import MCPConnectionRegistry
from kollabor_agent.mcp_oauth_storage import MCPTokenStorage
from kollabor_rpc import RpcCallerContext, RpcServer
from kollabor_rpc.errors import RpcTimeoutError


def wire_request(params):
    return {"action": "rpc_request", "request_id": "fixture", "method": "state.disconnect_mcp_identity",
            "params": params}


@pytest.mark.asyncio
async def test_rpc_requires_local_operator_and_current_daemon_image():
    stop = AsyncMock(return_value="stopped")
    server = RpcServer()
    register_state_handlers(server, SimpleNamespace(disconnect_mcp_identity=stop), daemon_image="image-a")
    params = {"name": "fixture", "identity": "mcp-oauth-" + "a" * 64, "scope": "1:2",
              "operation_id": "b" * 64, "daemon_image": "image-a"}
    absent = await server.handle_wire(wire_request(params))
    assert absent["result"]["error"] == "MCP connection stop is unavailable"
    wrong = await server.handle_wire(wire_request({**params, "daemon_image": "image-b"}),
                                     caller_context=RpcCallerContext.from_unix_peer(501))
    assert wrong["result"]["error"] == "MCP connection stop is unavailable"
    invalid = await server.handle_wire(wire_request({**params, "operation_id": "private-invalid-value"}),
                                       caller_context=RpcCallerContext.from_unix_peer(501))
    assert "private-invalid-value" not in str(invalid)
    stop.assert_not_awaited()
    allowed = await server.handle_wire(wire_request(params), caller_context=RpcCallerContext.from_unix_peer(501))
    assert allowed["result"]["status"] == "stopped"
    assert allowed["result"]["daemon_image_confirmed"] == "image-a"
    stop.assert_awaited_once_with("fixture", params["identity"], params["scope"], params["operation_id"])


@pytest.mark.asyncio
async def test_current_rpc_stops_the_matching_connection(monkeypatch, tmp_path):
    endpoint = "https://fixture.invalid/mcp"
    monkeypatch.setattr(integration_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": endpoint, "enabled": True}
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", endpoint)

    class Connection:
        url = endpoint
        server_name = "fixture"
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    connection = Connection()
    lease = await registry.acquire()
    integration.server_connections["fixture"] = connection
    integration._active_connections.add(connection)
    integration._remember_mcp_connection_lease(connection, lease)
    info = (tmp_path / "oauth").stat()
    identity, scope = MCPTokenStorage._identity("fixture", endpoint), f"{info.st_dev}:{info.st_ino}"
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    server = RpcServer()
    register_state_handlers(server, local, daemon_image="image-a")

    class Bridge:
        async def call(self, method, params, timeout=None):
            assert method == "state.disconnect_mcp_identity"
            response = await server.handle_wire(
                wire_request(params), caller_context=RpcCallerContext.from_unix_peer(501),
            )
            return response["result"]

    remote = RemoteStateService(Bridge(), daemon_image="image-a")

    async def drain(operation_id):
        assert await remote.disconnect_mcp_identity("fixture", identity, scope, operation_id) == "stopped"

    try:
        async with registry.forget_guard(drain=drain):
            assert "fixture" not in integration.server_connections
            connection.close.assert_awaited_once()
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_late_rpc_after_timeout_cannot_stop_new_connection(monkeypatch, tmp_path):
    endpoint = "https://fixture.invalid/mcp"
    monkeypatch.setattr(integration_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": endpoint, "enabled": True}
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", endpoint)
    registry.ensure_ownership()
    info = (tmp_path / "oauth").stat()
    identity, scope = MCPTokenStorage._identity("fixture", endpoint), f"{info.st_dev}:{info.st_ino}"
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    server = RpcServer()
    register_state_handlers(server, local, daemon_image="image-a")
    deliver = asyncio.Event()
    late = None

    class TimeoutBridge:
        async def call(self, method, params, timeout=None):
            nonlocal late
            assert method == "state.disconnect_mcp_identity"

            async def send_later():
                await deliver.wait()
                return await server.handle_wire(
                    wire_request(params), caller_context=RpcCallerContext.from_unix_peer(501),
                )

            late = asyncio.create_task(send_later())
            raise RpcTimeoutError("fixture timeout")

    remote = RemoteStateService(TimeoutBridge(), daemon_image="image-a")

    async def drain(operation_id):
        await remote.disconnect_mcp_identity("fixture", identity, scope, operation_id)

    try:
        with pytest.raises(RpcTimeoutError):
            async with registry.forget_guard(drain=drain):
                pytest.fail("Removal entered after an unconfirmed stop")
        class Connection:
            url = endpoint
            server_name = "fixture"
            initialized = True

            def __init__(self):
                self.close = AsyncMock()

        connection = Connection()
        lease = await registry.acquire()
        integration.server_connections["fixture"] = connection
        integration._remember_mcp_connection_lease(connection, lease)
        deliver.set()
        assert late is not None
        response = await asyncio.wait_for(late, 30)
        assert response["result"]["error"] == "MCP connection stop is unavailable"
        assert integration.server_connections["fixture"] is connection
        connection.close.assert_not_awaited()
    finally:
        deliver.set()
        if late is not None:
            await asyncio.gather(late, return_exceptions=True)
        await integration.shutdown()
