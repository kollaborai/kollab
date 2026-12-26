"""A local OAuth issuer, real vault, and MCP server work over loopback HTTP."""

import asyncio
import base64
import hashlib
import logging
import socket
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from kollabor_engine.routes import mcp
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.shared.auth import OAuthToken
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.mcp_oauth_storage import MCPTokenStorage


class ReadyServer(uvicorn.Server):
    def __init__(self, app):
        super().__init__(uvicorn.Config(app, lifespan="off", log_level="critical", access_log=False))
        self.ready = asyncio.Event()

    @contextmanager
    def capture_signals(self):
        yield

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        self.ready.set()


@pytest.mark.asyncio
async def test_oauth_callback_vault_tool_and_refresh_across_reconnect(monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.delenv("KOLLAB_KEY_ENCRYPTION_PASSWORD", raising=False)
    monkeypatch.setattr("urllib.request.getproxies", lambda: {})
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path / "config" / "mcp")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "config" / "mcp" / "mcp_settings.json")

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(64)
    base = f"http://127.0.0.1:{listener.getsockname()[1]}"
    grants = []
    challenge = []
    authorizations = []

    async def resource(_request):
        return JSONResponse({"resource": f"{base}/mcp", "authorization_servers": [base]})

    async def metadata(_request):
        return JSONResponse({
            "issuer": base, "authorization_endpoint": f"{base}/authorize",
            "token_endpoint": f"{base}/token", "registration_endpoint": f"{base}/register",
            "response_types_supported": ["code"], "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
        })

    async def register(request):
        return JSONResponse({**await request.json(), "client_id": "fixture", "token_endpoint_auth_method": "none"},
                            status_code=201)

    async def token(request):
        form = parse_qs((await request.body()).decode())
        grant = form["grant_type"][0]
        grants.append(grant)
        if grant == "authorization_code":
            assert form["code"] == ["fixture-code"]
            verifier = form["code_verifier"][0].encode()
            assert base64.urlsafe_b64encode(hashlib.sha256(verifier).digest()).rstrip(b"=").decode() == challenge[0]
            return JSONResponse({"access_token": "fixture-first", "refresh_token": "fixture-refresh",
                                 "token_type": "Bearer", "expires_in": 3600})
        assert grant == "refresh_token" and form["refresh_token"] == ["fixture-refresh"]
        return JSONResponse({"access_token": "fixture-second", "refresh_token": "fixture-next-refresh",
                             "token_type": "Bearer", "expires_in": 3600})

    issuer = Starlette(routes=[
        Route("/.well-known/oauth-protected-resource/mcp", resource),
        Route("/.well-known/oauth-authorization-server", metadata),
        Route("/register", register, methods=["POST"]),
        Route("/token", token, methods=["POST"]),
    ])

    async def list_tools(_context, _params):
        return ListToolsResult(tools=[Tool(name="read_probe", inputSchema={"type": "object"})])

    async def call_tool(_context, params):
        return CallToolResult(content=[TextContent(type="text", text=f"result:{params.name}")])

    manager = StreamableHTTPSessionManager(
        app=Server("fixture", version="1", on_list_tools=list_tools, on_call_tool=call_tool),
        stateless=True, json_response=True,
    )

    async def dispatch(scope, receive, send):
        if scope["path"] == "/mcp":
            authorization = dict(scope["headers"]).get(b"authorization")
            authorizations.append(authorization)
            if authorization not in (b"Bearer fixture-first", b"Bearer fixture-second"):
                return await JSONResponse({"error": "unauthorized"}, status_code=401, headers={
                    "WWW-Authenticate": f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource/mcp"',
                })(scope, receive, send)
            return await manager.handle_request(scope, receive, send)
        return await issuer(scope, receive, send)

    server = ReadyServer(dispatch)
    engine = FastAPI()
    engine.include_router(mcp.router)
    integration = None
    async with manager.run():
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            await asyncio.wait_for(server.ready.wait(), 30)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=engine), base_url="http://engine") as client:
                added = await client.post(
                    "/mcp/servers", json={"name": "fixture", "type": "http", "url": f"{base}/mcp"},
                )
                assert added.status_code == 201
            integration = MCPIntegration(workspace=tmp_path)
            await integration.connect_mcp_server("fixture")
            assert integration.server_errors["fixture"] == "auth_required"
            attempt = await integration.begin_local_mcp_authorization("fixture")
            query = parse_qs(urlsplit(attempt["authorization_url"]).query)
            assert query["code_challenge_method"] == ["S256"]
            challenge.append(query["code_challenge"][0])
            connection_task = integration._oauth_attempts[attempt["attempt_id"]][2]
            async with httpx.AsyncClient(trust_env=False) as browser:
                callback = await browser.get(
                    query["redirect_uri"][0], params={"code": "fixture-code", "state": query["state"][0]},
                )
                assert callback.status_code == 200
            await asyncio.wait_for(asyncio.shield(connection_task), 30)
            result = await integration.call_mcp_tool(next(iter(integration.tool_registry)), {})
            assert result["content"][0]["text"] == "result:read_probe"
            await integration.disconnect_mcp_server("fixture")

            storage = MCPTokenStorage("fixture", f"{base}/mcp")
            async with storage.lease():
                await storage.set_tokens(OAuthToken(access_token="fixture-first", refresh_token="fixture-refresh",
                                                    token_type="Bearer", expires_in=0))
            await integration.shutdown()
            integration = MCPIntegration(workspace=tmp_path)
            await integration.connect_mcp_server("fixture")
            assert integration.server_connections["fixture"].initialized
            result = await integration.call_mcp_tool(next(iter(integration.tool_registry)), {})
            assert result["content"][0]["text"] == "result:read_probe"
            assert grants == ["authorization_code", "refresh_token"]
            assert authorizations[-1] == b"Bearer fixture-second"
            async with storage.lease():
                assert (await storage.get_tokens()).refresh_token == "fixture-next-refresh"
            ciphertext = (tmp_path / "config" / "vault" / "secrets.enc").read_bytes()
            assert b"fixture-next-refresh" not in ciphertext
            assert "fixture-next-refresh" not in mcp.GLOBAL_MCP_CONFIG.read_text()
            client_logs = "\n".join(
                record.getMessage() for record in caplog.records
                if record.name.startswith(("kollabor_agent", "httpx2", "mcp.client"))
            )
            assert client_logs
            assert all(secret not in client_logs for secret in (
                "fixture-code", "fixture-first", "fixture-refresh", "fixture-second", "fixture-next-refresh",
            ))
        finally:
            if integration is not None:
                await integration.shutdown()
            server.should_exit = True
            await asyncio.wait_for(task, 30)
