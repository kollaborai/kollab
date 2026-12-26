"""An internal remote callback completes a real SDK OAuth exchange offline."""

import base64
import hashlib
import logging
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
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


@pytest.mark.asyncio
@pytest.mark.parametrize("token_failure", [False, True])
async def test_remote_callback_runs_real_oauth_over_internal_state_rpc(monkeypatch, tmp_path, caplog, token_failure):
    caplog.set_level(logging.DEBUG)
    saved = {}
    registrations = []
    token_calls = []
    callback_uri = "https://callback.example/mcp/return"
    issuer = "https://fixture.test/api/auth"
    monkeypatch.delenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", raising=False)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (saved.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: saved.__setitem__(key, value) or True)
    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)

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
        registrations.append(body)
        return JSONResponse({**body, "client_id": "fixture", "token_endpoint_auth_method": "none"}, status_code=201)

    async def token(request):
        body = parse_qs((await request.body()).decode())
        token_calls.append(body)
        if token_failure:
            return JSONResponse({"error": "invalid_grant"}, status_code=400)
        return JSONResponse({"access_token": "fixture-token", "token_type": "Bearer", "expires_in": 3600})

    app = Starlette(routes=[
        Route("/.well-known/oauth-protected-resource/mcp", resource),
        Route("/.well-known/oauth-authorization-server/api/auth", metadata),
        Route("/api/auth/register", register, methods=["POST"]),
        Route("/api/auth/token", token, methods=["POST"]),
    ])
    manager = StreamableHTTPSessionManager(app=Server("fixture", version="1"), stateless=True, json_response=True)

    async def dispatch(scope, receive, send):
        if scope["path"] == "/mcp":
            if dict(scope["headers"]).get(b"authorization") != b"Bearer fixture-token":
                return await JSONResponse({"error": "unauthorized"}, status_code=401, headers={
                    "WWW-Authenticate": 'Bearer resource_metadata="https://fixture.test/.well-known/oauth-protected-resource/mcp"',
                })(scope, receive, send)
            return await manager.handle_request(scope, receive, send)
        return await app(scope, receive, send)

    def connection(*args, **kwargs):
        return MCPHttpConnection(*args, http_transport=httpx2.ASGITransport(app=dispatch), **kwargs)

    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": "https://fixture.test/mcp"}
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    server = RpcServer()
    register_state_handlers(server, local)

    class Bridge:
        async def call(self, name, params, timeout=None):
            response = await server.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": name, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert response["error"] is None
            return response["result"]

    remote = RemoteStateService(Bridge())
    async with manager.run():
        try:
            result = await remote.begin_remote_mcp_authorization("fixture", "https://CALLBACK.example:443/mcp/return")
            assert result["status"] == "authorization_required"
            assert result["callback_uri"] == callback_uri
            query = parse_qs(urlsplit(result["authorization_url"]).query)
            assert query["redirect_uri"] == [callback_uri]
            assert registrations[0]["redirect_uris"] == [callback_uri]
            with pytest.raises(ValueError):
                await remote.complete_remote_mcp_authorization(
                    "fixture", result["attempt_id"], "wrong-state", issuer, "fixture-code", None,
                )
            assert not token_calls
            if token_failure:
                with pytest.raises(ValueError):
                    await remote.complete_remote_mcp_authorization(
                        "fixture", result["attempt_id"], query["state"][0], issuer, "fixture-code", None,
                    )
                assert "fixture" not in integration.server_connections
                assert result["attempt_id"] not in integration._oauth_attempts
            else:
                completed = await remote.complete_remote_mcp_authorization(
                    "fixture", result["attempt_id"], query["state"][0], issuer, "fixture-code", None,
                )
                assert completed["status"] == "connected"
                assert integration.server_connections["fixture"].initialized
            assert token_calls[0]["code"] == ["fixture-code"]
            verifier = token_calls[0]["code_verifier"][0]
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            assert query["code_challenge"] == [challenge]
            assert all(
                value not in caplog.text for value in ("fixture-code", "fixture-token", verifier, query["state"][0])
            )
        finally:
            await integration.shutdown()
