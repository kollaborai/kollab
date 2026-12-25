"""An agent only starts remote authorization for its own recovery journal."""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import psutil
import pytest
from kollabor_engine.mcp_recovery_journal import MCPRecoveryJournal
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.session_context import SessionReadContext

import kollabor_agent.mcp_integration as integration_module
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_rpc import RpcCallerContext, RpcServer

OPERATION = "a" * 32
CALLBACK = "https://callback.example/callback"


@pytest.mark.skipif(os.name == "nt", reason="The durable journal is POSIX only")
@pytest.mark.asyncio
async def test_agent_rejects_a_different_configuration_journal(tmp_path, monkeypatch):
    first, second = tmp_path / "first", tmp_path / "second"
    for root in (first, second):
        (root / "engine").mkdir(parents=True, mode=0o700)
    monkeypatch.setattr(integration_module, "get_config_directory", lambda: first)
    monkeypatch.setattr(integration_module, "_REMOTE_AUTH_FENCES", {})
    agent = MCPIntegration(workspace=tmp_path)
    agent.mcp_servers["server"] = {"type": "http", "url": "https://example.invalid/mcp"}
    agent.begin_remote_mcp_authorization = AsyncMock(return_value={"status": "connected"})
    with MCPRecoveryJournal(first / "engine" / "mcp-authorization") as first_journal:
        with MCPRecoveryJournal(second / "engine" / "mcp-authorization") as second_journal:
            endpoint = agent.fenced_mcp_server_identity("server")
            assert agent.fenced_mcp_recovery_scope() == first_journal.scope_identity()
            with pytest.raises(ValueError, match="recovery"):
                await agent.begin_fenced_remote_mcp_authorization(
                    "server", CALLBACK, OPERATION, endpoint, second_journal.scope_identity()
                )
            agent.begin_remote_mcp_authorization.assert_not_awaited()
            assert await agent.begin_fenced_remote_mcp_authorization(
                "server", CALLBACK, OPERATION, endpoint, first_journal.scope_identity()
            ) == {"status": "connected"}


@pytest.mark.skipif(os.name == "nt", reason="The durable journal is POSIX only")
@pytest.mark.asyncio
async def test_other_engine_cannot_start_the_same_agent_with_its_own_journal(tmp_path, monkeypatch):
    first, second = tmp_path / "first", tmp_path / "second"
    for root in (first, second):
        (root / "engine").mkdir(parents=True, mode=0o700)
    monkeypatch.setattr(integration_module, "get_config_directory", lambda: first)
    agent = MCPIntegration(workspace=tmp_path)
    agent.mcp_servers["server"] = {"type": "http", "url": "https://example.invalid/mcp"}
    agent.begin_remote_mcp_authorization = AsyncMock()
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=agent)
    rpc, image = RpcServer(), "b" * 12
    register_state_handlers(rpc, local, daemon_image=image)

    class Bridge:
        async def call(self, method, params, timeout=None):
            result = await rpc.handle_wire(
                {"action": "rpc_request", "request_id": "scope", "method": method, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert result["error"] is None
            return result["result"]

    state = RemoteStateService(Bridge(), daemon_image=image)
    daemon = SimpleNamespace(pid=os.getpid(), process_started_at=psutil.Process().create_time(),
                             _daemon_image=image, state=state)
    session = SimpleNamespace(daemon=daemon, state=state, _mcp_lock=asyncio.Lock())
    with MCPRecoveryJournal(first / "engine" / "mcp-authorization"):
        with MCPRecoveryJournal(second / "engine" / "mcp-authorization") as journal:
            broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session": session}.get, journal=journal)
            try:
                with pytest.raises(ValueError, match="recovery"):
                    await broker.start("session", "server", SessionReadContext(owner_id="local", phone_id="fixture"))
                assert journal.snapshot() == []
                agent.begin_remote_mcp_authorization.assert_not_awaited()
            finally:
                await broker.close()
