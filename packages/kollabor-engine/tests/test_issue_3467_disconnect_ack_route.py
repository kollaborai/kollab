"""Disconnect must not report success when the agent could not stop."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import sessions

from kollabor.state.snapshots import McpServerInfo, McpSnapshot


@pytest.mark.asyncio
async def test_disconnect_reports_failed_stop_without_claiming_success(monkeypatch):
    state = SimpleNamespace(
        get_mcp_state=AsyncMock(return_value=McpSnapshot(servers=[McpServerInfo(name="fixture", connected=True)])),
        disconnect_mcp_server=AsyncMock(side_effect=ValueError("MCP server did not stop")),
    )
    session = SimpleNamespace(session_id="agent", state=state, _mcp_lock=asyncio.Lock(),
                              mcp_server_names=["fixture"])
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"agent": session})

    with pytest.raises(HTTPException) as error:
        await sessions.disconnect_server("agent", "fixture")
    assert error.value.status_code == 409
    assert "did not stop" in error.value.detail
    assert session.mcp_server_names == ["fixture"]


@pytest.mark.asyncio
async def test_unconfirmed_disconnect_requires_agent_restart(monkeypatch):
    state = SimpleNamespace(
        get_mcp_state=AsyncMock(return_value=McpSnapshot(servers=[McpServerInfo(name="fixture", connected=True)])),
        disconnect_mcp_server=AsyncMock(side_effect=ValueError("Agent could not confirm MCP disconnect")),
    )
    session = SimpleNamespace(session_id="agent", state=state, _mcp_lock=asyncio.Lock(),
                              mcp_server_names=["fixture"])
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"agent": session})
    with pytest.raises(HTTPException) as error:
        await sessions.disconnect_server("agent", "fixture")
    assert error.value.status_code == 409
    assert error.value.detail == {"code": "mcp_stop_unconfirmed"}
    assert session.mcp_server_names == ["fixture"]


@pytest.mark.asyncio
async def test_broker_keeps_failed_daemon_cleanup_for_retry(monkeypatch, tmp_path):
    from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
    from kollabor_engine.session_context import SessionReadContext

    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.local import LocalStateService
    from kollabor.state.remote import RemoteStateService
    from kollabor_agent.mcp_integration import MCPIntegration
    from kollabor_rpc import RpcCallerContext, RpcServer

    class Connection:
        _mcp_authorization_attempt_id = "a" * 32
        allow_close = False

        async def close(self):
            if not self.allow_close:
                raise RuntimeError("private connection detail")

    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": "https://example.invalid/mcp"}
    integration._refresh_native_tools_after_reload = AsyncMock()
    connection = Connection()
    integration.server_connections["fixture"] = connection
    integration._active_connections.add(connection)
    callback = "https://callback.example/callback"
    url = "https://issuer.example/authorize?" + urlencode({"redirect_uri": callback, "state": "s" * 43})
    integration.begin_remote_mcp_authorization = AsyncMock(return_value={
        "status": "authorization_required", "attempt_id": connection._mcp_authorization_attempt_id,
        "authorization_url": url, "callback_uri": callback,
    })
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    rpc = RpcServer()
    register_state_handlers(rpc, local)

    class Bridge:
        async def call(self, method, params, timeout=None):
            response = await rpc.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": method, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert response["error"] is None
            return response["result"]

    session = SimpleNamespace(state=RemoteStateService(Bridge()), _mcp_lock=asyncio.Lock())
    mailbox = SimpleNamespace(arm=AsyncMock(), cancel=AsyncMock())
    broker = RemoteMCPAuthorizationBroker(callback, {"agent": session}.get, mailbox=mailbox)
    owner = SessionReadContext(owner_id="local", phone_id="phone-one")
    try:
        attempt = (await broker.start("agent", "fixture", owner))["attempt_id"]
        with pytest.raises(ValueError, match="cleanup is incomplete"):
            await broker.cancel("agent", "fixture", attempt, owner)
        assert not broker._mailbox_cleanup[attempt].daemon_cleaned
        assert broker._mailbox_cleanup[attempt].mailbox_cleaned
        connection.allow_close = True
        await broker.cancel("agent", "fixture", attempt, owner)
        assert attempt not in broker._mailbox_cleanup
        mailbox.cancel.assert_awaited_once()
    finally:
        connection.allow_close = True
        await broker.close()
