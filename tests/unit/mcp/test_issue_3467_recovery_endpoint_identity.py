"""The recovery identity binds the effective endpoint without exposing its query."""

import asyncio
from types import SimpleNamespace

import pytest

import kollabor_agent.mcp_integration as integration_module
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_rpc import RpcCallerContext, RpcServer

OPERATION = "a" * 32
CALLBACK = "https://callback.example/callback"


@pytest.fixture(autouse=True)
def isolated_fences(monkeypatch):
    monkeypatch.setattr(MCPIntegration, "fenced_mcp_recovery_scope", lambda _self: "1:2")
    monkeypatch.setattr(integration_module, "_REMOTE_AUTH_FENCES", {})


def configured(tmp_path):
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers.update({
        "one": {"type": "http", "url": "https://EXAMPLE.invalid:443/mcp?token=fixture-secret"},
        "alias": {"type": "http", "url": "https://example.invalid/mcp?token=fixture-secret"},
        "other": {"type": "http", "url": "https://example.invalid/mcp?token=other-secret"},
    })
    return integration


def test_aliases_share_identity_without_exposing_effective_url(tmp_path):
    integration = configured(tmp_path)
    identity = integration.fenced_mcp_server_identity("one")
    assert identity == integration.fenced_mcp_server_identity("alias")
    assert identity != integration.fenced_mcp_server_identity("other")
    assert len(identity) == 64 and "fixture-secret" not in identity


@pytest.mark.asyncio
async def test_changed_endpoint_is_rejected_before_connection(tmp_path, monkeypatch):
    integration = configured(tmp_path)
    identity = integration.fenced_mcp_server_identity("one")
    monkeypatch.setattr(integration_module, "MCPConnectionRegistry", lambda *_args: pytest.fail("connected"))
    asyncio.get_running_loop().call_soon(
        lambda: integration.mcp_servers.update({"one": {"type": "http", "url": "https://replacement.invalid/mcp"}})
    )
    with pytest.raises(ValueError, match="identity"):
        await integration.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, identity, "1:2")


@pytest.mark.asyncio
async def test_identity_rpc_never_returns_the_secret_query(tmp_path):
    integration = configured(tmp_path)
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    rpc = RpcServer()
    image = "b" * 12
    register_state_handlers(rpc, local, daemon_image=image)
    replies = []

    class Bridge:
        async def call(self, method, params, timeout=None):
            result = await rpc.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": method, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            replies.append(result)
            assert result["error"] is None
            return result["result"]

    remote = RemoteStateService(Bridge(), daemon_image=image)
    assert await remote.fenced_mcp_server_identity("one") == await remote.fenced_mcp_server_identity("alias")
    assert "fixture-secret" not in str(replies)
