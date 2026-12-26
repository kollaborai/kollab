"""OAuth issuer comparison uses the exact string published by the issuer."""

import asyncio
import json
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from mcp.client.auth import OAuthFlowError
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.mark.asyncio
@pytest.mark.parametrize("mismatch", [False, True])
async def test_oauth_preserves_published_issuer_spelling(monkeypatch, tmp_path, mismatch):
    published = "https://FIXTURE.test:443/api/auth"
    normalized = "https://fixture.test/api/auth"
    saved = {}
    registered = []
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (saved.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: saved.__setitem__(key, value) or True)

    async def resource(_request):
        return JSONResponse({"resource": "https://fixture.test/mcp", "authorization_servers": [published]})

    async def metadata(_request):
        return JSONResponse({
            "issuer": normalized if mismatch else published,
            "authorization_endpoint": "https://fixture.test/api/auth/authorize",
            "token_endpoint": "https://fixture.test/api/auth/token",
            "registration_endpoint": "https://fixture.test/api/auth/register",
            "response_types_supported": ["code"], "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "authorization_response_iss_parameter_supported": True,
        })

    async def register(request):
        registered.append(True)
        return JSONResponse({**await request.json(), "client_id": "fixture", "token_endpoint_auth_method": "none"},
                            status_code=201)

    async def token(_request):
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
                    "WWW-Authenticate": 'Bearer resource_metadata="https://fixture.test/.well-known/oauth-protected-resource/mcp"'
                })(scope, receive, send)
            return await manager.handle_request(scope, receive, send)
        return await app(scope, receive, send)

    storage = storage_module.MCPTokenStorage("fixture", "https://fixture.test/mcp")
    auth = MCPAuthorization("https://fixture.test/mcp", "http://127.0.0.1:54321/callback", storage)
    connection = MCPHttpConnection("fixture", "https://fixture.test/mcp", auth=auth.provider,
                                   http_transport=httpx2.ASGITransport(app=dispatch))
    async with manager.run():
        task = asyncio.create_task(connection.connect())
        challenge_task = asyncio.create_task(auth.challenge(timeout=30))
        try:
            if mismatch:
                done, _ = await asyncio.wait((task, challenge_task), timeout=30, return_when=asyncio.FIRST_COMPLETED)
                assert task in done and not await task
                assert not registered
            else:
                challenge = await challenge_task
                query = parse_qs(urlsplit(challenge).query)
                auth.validate_response_issuer(published)
                with pytest.raises(OAuthFlowError):
                    auth.validate_response_issuer(normalized)
                auth.complete(code="fixture-code", state=query["state"][0], issuer=published)
                assert await asyncio.wait_for(task, timeout=30)
                assert registered == [True]
                active = next(value for key, value in saved.items() if key.endswith("-active"))
                assert json.loads(active)["issuer"] == published
        finally:
            auth.cancel()
            await connection.close()
            await asyncio.gather(task, challenge_task, return_exceptions=True)
