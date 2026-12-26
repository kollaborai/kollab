"""PhoneLink carries an offline SDK OAuth exchange to an MCP tool call."""

import asyncio
import base64
import hashlib
import json
import logging
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.routes.sessions import router
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_agent import mcp_integration
from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_rpc import RpcCallerContext, RpcServer
from tests.unit.test_issue_3467_mcp_phone_transport import _post
from tests.unit.test_phone_link import secure_phone, setup_link  # noqa: F401


@pytest.mark.asyncio
async def test_phone_callback_completes_sdk_exchange_and_tool_call(setup_link, monkeypatch, tmp_path, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    callback = "https://callback.example/mcp/return"
    issuer = "https://fixture.test/api/auth"
    config = tmp_path / "config"
    oauth_dir = config / "oauth"
    oauth_dir.mkdir(parents=True)
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(config))
    monkeypatch.delenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", raising=False)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: oauth_dir)
    saved = {}
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (saved.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: saved.__setitem__(key, value) or True)
    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    token_calls = []
    expected_challenge = []

    async def resource(_request):
        return JSONResponse({"resource": "https://fixture.test/mcp", "authorization_servers": [issuer]})

    async def metadata(_request):
        return JSONResponse({
            "issuer": issuer,
            "authorization_endpoint": f"{issuer}/authorize",
            "token_endpoint": f"{issuer}/token",
            "registration_endpoint": f"{issuer}/register",
            "response_types_supported": ["code"], "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "authorization_response_iss_parameter_supported": True,
        })

    async def register(request):
        body = await request.json()
        assert body["redirect_uris"] == [callback]
        return JSONResponse({**body, "client_id": "fixture", "token_endpoint_auth_method": "none"}, status_code=201)

    async def token(request):
        body = parse_qs((await request.body()).decode())
        assert body["code"] == ["fixture-private-code"]
        digest = hashlib.sha256(body["code_verifier"][0].encode()).digest()
        assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == expected_challenge[0]
        token_calls.append(body)
        return JSONResponse({"access_token": "fixture-private-token", "token_type": "Bearer", "expires_in": 3600})

    oauth_app = Starlette(routes=[
        Route("/.well-known/oauth-protected-resource/mcp", resource),
        Route("/.well-known/oauth-authorization-server/api/auth", metadata),
        Route("/api/auth/register", register, methods=["POST"]),
        Route("/api/auth/token", token, methods=["POST"]),
    ])
    async def list_tools(_context, _params):
        return ListToolsResult(tools=[Tool(name="read", inputSchema={"type": "object"})])

    async def call_tool(_context, params):
        assert params.name == "read" and params.arguments == {}
        return CallToolResult(content=[TextContent(type="text", text="fixture-result")])

    mcp_server = Server("fixture", version="1", on_list_tools=list_tools, on_call_tool=call_tool)
    mcp_manager = StreamableHTTPSessionManager(app=mcp_server, stateless=True, json_response=True)

    async def dispatch(scope, receive, send):
        if scope["path"] == "/mcp":
            if dict(scope["headers"]).get(b"authorization") != b"Bearer fixture-private-token":
                return await JSONResponse({"error": "unauthorized"}, status_code=401, headers={
                    "WWW-Authenticate": 'Bearer resource_metadata="https://fixture.test/.well-known/oauth-protected-resource/mcp"',
                })(scope, receive, send)
            return await mcp_manager.handle_request(scope, receive, send)
        return await oauth_app(scope, receive, send)

    def connection(*args, **kwargs):
        return MCPHttpConnection(*args, http_transport=httpx2.ASGITransport(app=dispatch), **kwargs)

    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": "https://fixture.test/mcp"}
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
    broker = RemoteMCPAuthorizationBroker(callback, {"agent": session}.get)
    phone_manager, _offer, _host, _phone, wire, _ = setup_link
    phone_manager.app.include_router(router)
    phone_manager.app.state.mcp_remote_authorization = broker
    path = "/sessions/agent/mcp/fixture/authorization/remote"
    async with mcp_manager.run():
        try:
            packet = await secure_phone(setup_link)
            status, started = await _post(packet, path)
            assert status == 200 and started["status"] == "authorization_required"
            query = parse_qs(urlsplit(started["authorization_url"]).query)
            assert query["redirect_uri"] == [callback]
            assert query["code_challenge_method"] == ["S256"]
            expected_challenge.append(query["code_challenge"][0])
            body = {"state": query["state"][0], "issuer": issuer, "code": "fixture-private-code"}
            result = await _post(packet, f"{path}/{started['attempt_id']}/complete", body)
            assert result == (200, {"status": "connected"})
            assert len(token_calls) == 1
            client = integration.server_connections["fixture"]
            assert [tool["name"] for tool in await client.list_tools()] == ["read"]
            tool_id = next(iter(integration.tool_registry))
            assert (await integration.call_mcp_tool(tool_id, {}))["content"][0]["text"] == "fixture-result"
            private = (
                "fixture-private-code", "fixture-private-token", query["state"][0], token_calls[0]["code_verifier"][0],
            )
            assert all(value not in json.dumps(wire.sent) and value not in caplog.text for value in private)
        finally:
            await broker.close()
            await integration.shutdown()
