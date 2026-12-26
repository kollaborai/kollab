"""Device ownership reaches the daemon's actual remote OAuth control path."""

import asyncio
import logging
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.routes.sessions import router
from kollabor_engine.session_context import SESSION_READ_CONTEXT_SCOPE_KEY, SessionReadContext

from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_agent import mcp_integration
from kollabor_rpc import RpcCallerContext, RpcServer


@pytest.mark.asyncio
async def test_owned_callback_crosses_state_rpc_without_leaking_values(monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    callback = "https://callback.example/mcp/return"
    challenge = (
        "https://issuer.example/authorize?state=fixture-private-state&"
        "redirect_uri=https%3A%2F%2Fcallback.example%2Fmcp%2Freturn"
    )
    monkeypatch.delenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", raising=False)
    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    original_authorization = mcp_integration.MCPAuthorization
    authorizations = []

    def authorization(*args, **kwargs):
        result = original_authorization(*args, **kwargs)
        authorizations.append(result)
        return result

    class Connection:
        def __init__(self, *_args, **_kwargs):
            self.initialized = False

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(mcp_integration, "MCPAuthorization", authorization)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", Connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": "https://server.example/mcp"}

    async def connect(server, _url, connection_override=None):
        auth = authorizations[0]
        await auth._redirect(challenge)
        result = await auth._receive_callback()
        assert result.code == "fixture-private-code" and result.state == "fixture-private-state"
        connection_override.initialized = True
        integration.server_connections[server] = connection_override
        integration._active_connections.add(connection_override)
        return []

    integration._connect_and_list_tools = connect
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    rpc = RpcServer()
    register_state_handlers(rpc, local)

    class Bridge:
        async def call(self, name, params, timeout=None):
            response = await rpc.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": name, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert response["error"] is None
            return response["result"]

    session = SimpleNamespace(state=RemoteStateService(Bridge()), _mcp_lock=asyncio.Lock())
    registry = {"agent": session}
    broker = RemoteMCPAuthorizationBroker(callback, registry.get)
    owner = SessionReadContext(owner_id="local", phone_id="phone-one")
    other = SessionReadContext(owner_id="local", phone_id="phone-two")
    app = FastAPI()
    app.include_router(router)
    app.state.mcp_remote_authorization = broker

    def scoped(context):
        async def dispatch(scope, receive, send):
            scope.setdefault("state", {})[SESSION_READ_CONTEXT_SCOPE_KEY] = context
            await app(scope, receive, send)

        return dispatch

    path = "/sessions/agent/mcp/fixture/authorization/remote"
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=scoped(owner)), base_url="http://test") as first:
            result = await first.post(path)
            assert result.status_code == 200
            attempt = result.json()["attempt_id"]
            payload = {"state": "fixture-private-state", "issuer": None, "code": "fixture-private-code", "error": None}
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=scoped(other)), base_url="http://test"
            ) as second:
                assert (await second.post(f"{path}/{attempt}/complete", json=payload)).status_code == 409
            response = await first.post(f"{path}/{attempt}/complete", json=payload)
            assert response.status_code == 200 and response.json() == {"status": "connected"}
        assert integration.server_connections["fixture"].initialized
        assert "fixture-private-state" not in caplog.text
        assert "fixture-private-code" not in caplog.text
    finally:
        await broker.close()
        await integration.shutdown()
