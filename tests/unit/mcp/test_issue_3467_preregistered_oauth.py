"""Pre-registered clients take precedence only for their validated issuer."""

import asyncio
import base64
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.shared.auth import OAuthClientInformationFull
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.mark.asyncio
@pytest.mark.parametrize("matching_issuer", [True, False])
async def test_pre_registered_client_is_bound_to_discovered_issuer(monkeypatch, tmp_path, matching_issuer, caplog):
    vault, registrations, exchanges = {}, [], []
    issuer = "https://fixture.test/auth"
    endpoint = "https://fixture.test/mcp"
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "_keyring_get", lambda key: vault.get(key))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)

    async def resource(_request):
        return JSONResponse({"resource": endpoint, "authorization_servers": [issuer]})

    async def metadata(_request):
        return JSONResponse({
            "issuer": issuer,
            "authorization_endpoint": f"{issuer}/authorize",
            "token_endpoint": f"{issuer}/token",
            "registration_endpoint": f"{issuer}/register",
            "response_types_supported": ["code"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["client_secret_basic"],
            "client_id_metadata_document_supported": True,
        })

    async def register(_request):
        registrations.append(True)
        return JSONResponse({}, status_code=400)

    async def token(request):
        exchanges.append(request.headers.get("authorization"))
        return JSONResponse({"access_token": "fixture-token", "token_type": "Bearer"})

    app = Starlette(routes=[
        Route("/.well-known/oauth-protected-resource/mcp", resource),
        Route("/.well-known/oauth-authorization-server/auth", metadata),
        Route("/auth/register", register, methods=["POST"]),
        Route("/auth/token", token, methods=["POST"]),
    ])
    manager = StreamableHTTPSessionManager(app=Server("fixture", version="1"), stateless=True, json_response=True)

    async def dispatch(scope, receive, send):
        if scope["path"] == "/mcp":
            if dict(scope["headers"]).get(b"authorization") != b"Bearer fixture-token":
                return await JSONResponse(
                    {}, status_code=401,
                    headers={"WWW-Authenticate": 'Bearer resource_metadata="https://fixture.test/.well-known/oauth-protected-resource/mcp"'},
                )(scope, receive, send)
            return await manager.handle_request(scope, receive, send)
        return await app(scope, receive, send)

    registration = OAuthClientInformationFull(
        client_id="registered-client",
        client_secret="fixture-secret",
        token_endpoint_auth_method="client_secret_basic",
        issuer=issuer if matching_issuer else "https://other.test/auth",
    )
    store = storage_module.MCPTokenStorage(
        "fixture", endpoint, registration_key="registration-fixture",
        client_metadata_url="https://client.example/client.json",
    )
    auth = MCPAuthorization(
        endpoint, "http://127.0.0.1:54321/callback", store,
        client_metadata_url="https://client.example/client.json",
        client_registration=registration,
        registration_key="registration-fixture",
    )
    connection = MCPHttpConnection("fixture", endpoint, auth=auth.provider, http_transport=httpx2.ASGITransport(app=dispatch))
    async with manager.run():
        task = asyncio.create_task(connection.connect())
        challenge_task = asyncio.create_task(auth.challenge())
        try:
            done, _ = await asyncio.wait((task, challenge_task), timeout=30, return_when=asyncio.FIRST_COMPLETED)
            assert not registrations
            if not matching_issuer:
                assert task in done and not await task
                assert not exchanges
                return
            assert challenge_task in done
            challenge = parse_qs(urlsplit(await challenge_task).query)
            assert challenge["client_id"] == ["registered-client"]
            auth.complete(code="fixture-code", state=challenge["state"][0])
            assert await asyncio.wait_for(task, 30)
            encoded = base64.b64encode(b"registered-client:fixture-secret").decode()
            assert exchanges == [f"Basic {encoded}"]
            assert "fixture-secret" not in caplog.text
        finally:
            auth.cancel()
            await connection.close()
            await asyncio.gather(task, challenge_task, return_exceptions=True)
