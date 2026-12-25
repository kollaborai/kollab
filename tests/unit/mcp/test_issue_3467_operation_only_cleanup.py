"""Recovery can fence an operation without persisting its server name."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import kollabor_agent.mcp_integration as integration_module
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_rpc import RpcCallerContext, RpcServer

OPERATION = "a" * 32
ENDPOINT = "e" * 64
CALLBACK = "https://callback.example/mcp/return"


@pytest.fixture(autouse=True)
def isolated_fences(monkeypatch):
    monkeypatch.setattr(MCPIntegration, "fenced_mcp_recovery_scope", lambda _self: "1:2")
    monkeypatch.setattr(integration_module, "_REMOTE_AUTH_FENCES", {})
    monkeypatch.setattr(MCPIntegration, "fenced_mcp_server_identity", lambda _self, _name: ENDPOINT)


@pytest.mark.asyncio
async def test_cleanup_before_start_blocks_any_late_server_name(tmp_path):
    integration = MCPIntegration(workspace=tmp_path)
    integration.begin_remote_mcp_authorization = AsyncMock()
    integration.abandon_mcp_authorization_start = AsyncMock()
    await integration.abandon_fenced_remote_mcp_authorization(None, OPERATION)
    for name in ("one", "replacement"):
        with pytest.raises(ValueError):
            await integration.begin_fenced_remote_mcp_authorization(name, CALLBACK, OPERATION, ENDPOINT, "1:2")
    integration.begin_remote_mcp_authorization.assert_not_awaited()
    integration.abandon_mcp_authorization_start.assert_not_awaited()


@pytest.mark.asyncio
async def test_cleanup_finds_exact_started_operation_without_its_name(tmp_path):
    integration = MCPIntegration(workspace=tmp_path)
    integration.begin_remote_mcp_authorization = AsyncMock(return_value={
        "status": "connected", "attempt_id": OPERATION,
    })
    integration.abandon_mcp_authorization_start = AsyncMock()
    await integration.begin_fenced_remote_mcp_authorization("original", CALLBACK, OPERATION, ENDPOINT, "1:2")
    await integration.abandon_fenced_remote_mcp_authorization(None, OPERATION)
    integration.abandon_mcp_authorization_start.assert_awaited_once_with("original", OPERATION)


@pytest.mark.asyncio
async def test_replacement_integration_cannot_claim_existing_operation(tmp_path):
    original, replacement = MCPIntegration(workspace=tmp_path), MCPIntegration(workspace=tmp_path)
    original.begin_remote_mcp_authorization = AsyncMock(return_value={"status": "connected"})
    replacement.abandon_mcp_authorization_start = AsyncMock()
    await original.begin_fenced_remote_mcp_authorization("original", CALLBACK, OPERATION, ENDPOINT, "1:2")
    with pytest.raises(ValueError):
        await replacement.abandon_fenced_remote_mcp_authorization(None, OPERATION)
    replacement.abandon_mcp_authorization_start.assert_not_awaited()


@pytest.mark.asyncio
async def test_operation_only_cleanup_crosses_image_bound_rpc(tmp_path):
    image = "b" * 12
    integration = MCPIntegration(workspace=tmp_path)
    integration.begin_remote_mcp_authorization = AsyncMock()
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    rpc = RpcServer()
    register_state_handlers(rpc, local, daemon_image=image)

    class Bridge:
        async def call(self, method, params, timeout=None):
            reply = await rpc.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": method, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert reply["error"] is None
            return reply["result"]

    remote = RemoteStateService(Bridge(), daemon_image=image)
    await remote.abandon_fenced_remote_mcp_authorization(None, OPERATION)
    with pytest.raises(ValueError):
        await remote.begin_fenced_remote_mcp_authorization("original", CALLBACK, OPERATION, ENDPOINT, "1:2")
    integration.begin_remote_mcp_authorization.assert_not_awaited()
