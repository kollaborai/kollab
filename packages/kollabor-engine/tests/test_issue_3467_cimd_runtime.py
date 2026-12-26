"""Configured client metadata reaches an agent's real SDK OAuth flow."""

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
async def test_engine_definition_drives_sdk_client_metadata_sign_in(monkeypatch, tmp_path):
    vault, docs, tokens = {}, [], []
    metadata_url = "https://client.example/client.json"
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
        return JSONResponse(
            {
                "issuer": issuer,
                "authorization_endpoint": f"{issuer}/authorize",
                "token_endpoint": f"{issuer}/token",
                "client_id_metadata_document_supported": True,
                "response_types_supported": ["code"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"],
            }
        )

    async def document(request):
        docs.append(request.headers.get("authorization"))
        return JSONResponse(
            {
                "client_id": metadata_url,
                "client_name": "Kollab",
                "redirect_uris": ["http://127.0.0.1/callback"],
                "token_endpoint_auth_method": "none",
            }
        )

    async def token(request):
        tokens.append(parse_qs((await request.body()).decode()))
        return JSONResponse({"access_token": "fixture-token", "token_type": "Bearer"})

    auth_app = Starlette(
        routes=[
            Route("/.well-known/oauth-protected-resource/mcp", resource),
            Route("/.well-known/oauth-authorization-server/auth", metadata),
            Route("/client.json", document),
            Route("/auth/token", token, methods=["POST"]),
        ]
    )
    manager = StreamableHTTPSessionManager(app=Server("fixture", version="1"), stateless=True, json_response=True)

    async def dispatch(scope, receive, send):
        if scope["path"] == "/mcp":
            if dict(scope["headers"]).get(b"authorization") != b"Bearer fixture-token":
                return await JSONResponse(
                    {"error": "unauthorized"},
                    status_code=401,
                    headers={
                        "WWW-Authenticate": 'Bearer resource_metadata="https://fixture.test/.well-known/oauth-protected-resource/mcp"',
                    },
                )(scope, receive, send)
            return await manager.handle_request(scope, receive, send)
        return await auth_app(scope, receive, send)

    monkeypatch.setattr(
        mcp_integration,
        "MCPHttpConnection",
        lambda *args, **kwargs: MCPHttpConnection(
            *args,
            http_transport=httpx2.ASGITransport(app=dispatch),
            **kwargs,
        ),
    )
    engine = FastAPI()
    engine.include_router(mcp.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=engine), base_url="http://engine") as client:
        response = await client.post(
            "/mcp/servers",
            json={
                "name": "fixture",
                "type": "http",
                "url": endpoint,
                "client_metadata_url": metadata_url,
            },
        )
        assert response.status_code == 201
    integration = mcp_integration.MCPIntegration(workspace=project_dir)
    registry = MCPConnectionRegistry(config_dir / "oauth", "fixture", endpoint)
    async with manager.run():
        try:
            result = await integration.begin_mcp_authorization("fixture", "http://127.0.0.1:54321/callback")
            assert result["status"] == "authorization_required"
            with pytest.raises(MCPConnectionBusy):
                async with registry.forget_guard():
                    pass
            challenge = parse_qs(urlsplit(result["authorization_url"]).query)
            assert challenge["client_id"] == [metadata_url]
            completed = await integration.complete_mcp_authorization(
                result["attempt_id"], "fixture-code", challenge["state"][0]
            )
            assert completed["status"] == "connected"
            assert integration.server_connections["fixture"].initialized
            assert docs == [None] and tokens[0]["client_id"] == [metadata_url]
            await integration.disconnect_mcp_server("fixture")
            async with registry.forget_guard():
                pass
            await integration.connect_mcp_server("fixture")
            assert integration.server_connections["fixture"].initialized
        finally:
            await integration.shutdown()
