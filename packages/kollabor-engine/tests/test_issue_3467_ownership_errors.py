"""MCP settings report changed credential ownership without leaking values."""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from kollabor_engine.routes import mcp, sessions
from starlette.requests import Request

from kollabor.state.snapshots import McpServerInfo, McpSnapshot
from kollabor_agent.mcp_connection_lease import MCPConnectionOwnershipChanged, MCPConnectionRegistry


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Needs an open-directory replacement fixture")
async def test_changed_oauth_directory_is_reported_by_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path / "mcp")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp" / "mcp_settings.json")
    monkeypatch.setattr(mcp, "get_config_directory", lambda: tmp_path)
    endpoint = "https://server.example/mcp"
    app = FastAPI()
    app.include_router(mcp.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as client:
        added = await client.post("/mcp/servers", json={"name": "fixture", "type": "http", "url": endpoint})
        assert added.status_code == 201
        revision = (await client.get("/mcp/servers")).json()["servers"]["fixture"]["connection_revision"]
        registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", endpoint)
        lease = await registry.acquire()
        lease.close()
        (tmp_path / "oauth").rename(tmp_path / "old-oauth")
        (tmp_path / "oauth").mkdir(mode=0o700)
        updated = await client.put("/mcp/servers/fixture", json={"type": "http", "url": endpoint + "/new"})
        assert updated.status_code == 503
        assert updated.json()["detail"] == "MCP credential ownership changed"
        saved = await client.put("/mcp/servers/fixture/client-registration", json={
            "revision": revision, "issuer": "https://issuer.example/auth", "client_id": "client",
            "client_secret": "fixture-secret", "token_endpoint_auth_method": "client_secret_basic",
        })
        assert saved.status_code == 503
        assert saved.json()["detail"] == "MCP credential ownership changed"
        assert "fixture-secret" not in saved.text
        assert (await client.get("/mcp/servers")).json()["servers"]["fixture"]["url"] == endpoint


@pytest.mark.asyncio
async def test_connect_response_carries_ownership_error_code(monkeypatch):
    server = McpServerInfo(name="fixture", enabled=True, connected=False, error_code="connection_guard_changed")
    state = SimpleNamespace(
        get_mcp_state=AsyncMock(return_value=McpSnapshot(servers=[server])),
        get_mcp_server_details=AsyncMock(return_value={"fixture": {
            "connected": False, "tool_ids": [], "error_code": "connection_guard_changed",
            "start_error": "MCP sign-in storage changed.",
        }}),
        connect_mcp_server=AsyncMock(),
    )
    session = SimpleNamespace(session_id="agent", state=state, _mcp_lock=asyncio.Lock(), mcp_server_names=[])
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"agent": session})
    result = await sessions.connect_server("agent", "fixture")
    assert result["status"] == "enabled"
    assert result["error_code"] == "connection_guard_changed"


@pytest.mark.asyncio
async def test_authorization_start_reports_the_safe_ownership_code(monkeypatch):
    state = SimpleNamespace(
        begin_mcp_authorization=AsyncMock(side_effect=MCPConnectionOwnershipChanged("private fixture detail")),
        get_mcp_server_details=AsyncMock(return_value={"fixture": {"error_code": "connection_guard_changed"}}),
    )
    session = SimpleNamespace(session_id="agent", state=state, _mcp_lock=asyncio.Lock())
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"agent": session})
    request = Request({"type": "http", "headers": [], "state": {}})
    with pytest.raises(HTTPException) as caught:
        await sessions.begin_mcp_authorization("agent", "fixture", request)
    assert caught.value.status_code == 409
    assert caught.value.detail == {"code": "mcp_ownership_changed"}


@pytest.mark.asyncio
async def test_unrelated_authorization_failure_stays_generic(monkeypatch):
    state = SimpleNamespace(begin_mcp_authorization=AsyncMock(side_effect=RuntimeError("private fixture detail")))
    session = SimpleNamespace(session_id="agent", state=state, _mcp_lock=asyncio.Lock())
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"agent": session})
    request = Request({"type": "http", "headers": [], "state": {}})
    with pytest.raises(HTTPException) as caught:
        await sessions.begin_mcp_authorization("agent", "fixture", request)
    assert caught.value.status_code == 502
    assert caught.value.detail == "MCP authorization could not start"


@pytest.mark.asyncio
async def test_ownership_error_survives_agent_rpc_without_private_details():
    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.remote import RemoteStateService
    from kollabor_rpc import RpcCallerContext, RpcServer

    state = SimpleNamespace(begin_mcp_authorization=AsyncMock(
        side_effect=MCPConnectionOwnershipChanged("private fixture detail"),
    ))
    rpc = RpcServer()
    register_state_handlers(rpc, state)

    class Bridge:
        async def call(self, method, params, timeout=None):
            response = await rpc.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": method, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert "private fixture detail" not in str(response)
            assert response["error"] is None
            return response["result"]

    with pytest.raises(MCPConnectionOwnershipChanged):
        await RemoteStateService(Bridge()).begin_mcp_authorization("fixture")
