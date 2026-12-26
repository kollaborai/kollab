"""Saved client registration reaches the SDK and survives a reconnect."""

import base64
from urllib.parse import parse_qs, urlsplit

import httpx
import httpx2
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent import mcp_integration
from kollabor_agent.mcp_connection_lease import MCPConnectionBusy, MCPConnectionRegistry
from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
@pytest.mark.parametrize("expire_token", [False, True])
async def test_saved_registration_drives_sign_in_and_reconnect(monkeypatch, tmp_path, expire_token):
    vault, exchanges, grants, registrations = {}, [], [], []
    endpoint, issuer = "https://fixture.test/mcp", "https://fixture.test/auth"
    config_dir, project_dir = tmp_path / "config", tmp_path / "project"
    project_dir.mkdir()
    (config_dir / "oauth").mkdir(parents=True)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", config_dir / "mcp")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", config_dir / "mcp" / "mcp_settings.json")
    monkeypatch.setattr(mcp, "get_config_directory", lambda: config_dir)
    monkeypatch.setattr(mcp_integration, "get_config_directory", lambda: config_dir)
    monkeypatch.setattr(mcp_integration, "get_config_directory_candidates", lambda: [config_dir])
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: config_dir)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: config_dir / "oauth")
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)

    async def resource(_request):
        return JSONResponse({"resource": endpoint, "authorization_servers": [issuer]})

    async def metadata(_request):
        return JSONResponse({
            "issuer": issuer, "authorization_endpoint": f"{issuer}/authorize", "token_endpoint": f"{issuer}/token",
            "registration_endpoint": f"{issuer}/register", "response_types_supported": ["code"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["client_secret_basic"],
        })

    async def register(_request):
        registrations.append(True)
        return JSONResponse({}, status_code=400)

    async def token(request):
        exchanges.append(request.headers.get("authorization"))
        grant = parse_qs((await request.body()).decode()).get("grant_type", [""])[0]
        grants.append(grant)
        if expire_token and grant == "authorization_code":
            return JSONResponse({"access_token": "fixture-token", "token_type": "Bearer", "expires_in": 0,
                                 "refresh_token": "fixture-refresh"})
        return JSONResponse({"access_token": "fixture-token", "token_type": "Bearer"})

    auth_app = Starlette(routes=[
        Route("/.well-known/oauth-protected-resource/mcp", resource),
        Route("/.well-known/oauth-authorization-server/auth", metadata),
        Route("/auth/register", register, methods=["POST"]),
        Route("/auth/token", token, methods=["POST"]),
    ])
    manager = StreamableHTTPSessionManager(app=Server("fixture", version="1"), stateless=True, json_response=True)

    async def dispatch(scope, receive, send):
        if scope["path"] == "/mcp":
            if dict(scope["headers"]).get(b"authorization") != b"Bearer fixture-token":
                return await JSONResponse({}, status_code=401, headers={
                    "WWW-Authenticate": 'Bearer resource_metadata="https://fixture.test/.well-known/oauth-protected-resource/mcp"',
                })(scope, receive, send)
            return await manager.handle_request(scope, receive, send)
        return await auth_app(scope, receive, send)

    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", lambda *args, **kwargs: MCPHttpConnection(
        *args, http_transport=httpx2.ASGITransport(app=dispatch), **kwargs,
    ))
    engine = FastAPI()
    engine.include_router(mcp.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=engine), base_url="http://engine") as client:
        await client.post("/mcp/servers", json={"name": "fixture", "type": "http", "url": endpoint})
        revision = (await client.get("/mcp/servers")).json()["servers"]["fixture"]["connection_revision"]
        saved = await client.put("/mcp/servers/fixture/client-registration", json={
            "revision": revision, "issuer": issuer, "client_id": "registered-client",
            "token_endpoint_auth_method": "client_secret_basic", "client_secret": "fixture-secret",
        })
        assert saved.status_code == 200
        assert "fixture-secret" not in saved.text
    assert "fixture-secret" not in (config_dir / "mcp" / "mcp_settings.json").read_text()
    integration = mcp_integration.MCPIntegration(workspace=project_dir)
    registry = MCPConnectionRegistry(config_dir / "oauth", "fixture", endpoint)
    async with manager.run():
        try:
            result = await integration.begin_mcp_authorization("fixture", "http://127.0.0.1:54321/callback")
            with pytest.raises(MCPConnectionBusy):
                async with registry.forget_guard():
                    pass
            challenge = parse_qs(urlsplit(result["authorization_url"]).query)
            assert challenge["client_id"] == ["registered-client"]
            completed = await integration.complete_mcp_authorization(
                result["attempt_id"], "code", challenge["state"][0]
            )
            assert completed["status"] == "connected"
            await integration.disconnect_mcp_server("fixture")
            async with registry.forget_guard():
                pass
            await integration.connect_mcp_server("fixture")
            assert integration.server_connections["fixture"].initialized
            expected_header = "Basic " + base64.b64encode(b"registered-client:fixture-secret").decode()
            assert exchanges == [expected_header] * (2 if expire_token else 1)
            assert grants == (["authorization_code", "refresh_token"] if expire_token else ["authorization_code"])
            assert not registrations
        finally:
            await integration.shutdown()
