"""The SDK selects URL-based client metadata when the issuer supports it."""

import asyncio
import logging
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
from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("supports_cimd", "valid_document", "has_registration"),
    [(False, True, True), (True, True, True), (True, False, True), (False, True, False)],
)
async def test_sdk_selects_advertised_client_metadata_or_dynamic_fallback(
    monkeypatch,
    tmp_path,
    caplog,
    supports_cimd,
    valid_document,
    has_registration,
):
    caplog.set_level(logging.DEBUG)
    vault, registered, exchanges, fetched, guessed = {}, [], [], [], []
    issuer = "https://fixture.test/auth"
    metadata_url = "https://client.example/mcp/client.json?version=fixture-private-query"
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)

    async def resource(_request):
        return JSONResponse({"resource": "https://fixture.test/mcp", "authorization_servers": [issuer]})

    async def metadata(_request):
        return JSONResponse(
            {
                "issuer": issuer,
                "authorization_endpoint": f"{issuer}/authorize",
                "token_endpoint": f"{issuer}/token",
                **({"registration_endpoint": f"{issuer}/register"} if has_registration else {}),
                "response_types_supported": ["code"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"],
                "client_id_metadata_document_supported": supports_cimd,
            }
        )

    async def register(request):
        registered.append(True)
        return JSONResponse(
            {**await request.json(), "client_id": "dynamic-client", "token_endpoint_auth_method": "none"},
            status_code=201,
        )

    async def token(request):
        exchanges.append(parse_qs((await request.body()).decode()))
        return JSONResponse({"access_token": "fixture-token", "token_type": "Bearer"})

    async def client_document(request):
        fetched.append(request.headers.get("authorization"))
        return JSONResponse(
            {
                "client_id": metadata_url if valid_document else "https://client.example/wrong",
                "client_name": "Kollab",
                "redirect_uris": ["http://127.0.0.1/callback"],
                "token_endpoint_auth_method": "none",
            }
        )

    app = Starlette(
        routes=[
            Route("/.well-known/oauth-protected-resource/mcp", resource),
            Route("/.well-known/oauth-authorization-server/auth", metadata),
            Route("/auth/register", register, methods=["POST"]),
            Route("/auth/token", token, methods=["POST"]),
            Route("/mcp/client.json", client_document),
        ]
    )
    manager = StreamableHTTPSessionManager(app=Server("fixture", version="1"), stateless=True, json_response=True)

    async def dispatch(scope, receive, send):
        if scope["path"] == "/register":
            guessed.append(True)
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
        return await app(scope, receive, send)

    store = storage_module.MCPTokenStorage("fixture", "https://fixture.test/mcp", client_metadata_url=metadata_url)
    auth = MCPAuthorization(
        "https://fixture.test/mcp", "http://127.0.0.1:54321/callback", store, client_metadata_url=metadata_url
    )
    connection = MCPHttpConnection(
        "fixture", "https://fixture.test/mcp", auth=auth.provider, http_transport=httpx2.ASGITransport(app=dispatch)
    )
    async with manager.run():
        task = asyncio.create_task(connection.connect())
        challenge_task = asyncio.create_task(auth.challenge())
        try:
            done, _ = await asyncio.wait((task, challenge_task), timeout=30, return_when=asyncio.FIRST_COMPLETED)
            if supports_cimd and not valid_document:
                assert task in done and not await task
                assert fetched == [None] and not registered and not exchanges
                return
            if not supports_cimd and not has_registration:
                assert task in done and not await task
                assert not registered and not guessed and not exchanges
                return
            assert challenge_task in done
            challenge = parse_qs(urlsplit(await challenge_task).query)
            expected = metadata_url if supports_cimd else "dynamic-client"
            assert challenge["client_id"] == [expected]
            assert registered == ([] if supports_cimd else [True])
            assert fetched == ([None] if supports_cimd else [])
            auth.complete(code="fixture-code", state=challenge["state"][0])
            assert await asyncio.wait_for(task, 30)
            assert exchanges[0]["client_id"] == [expected]
            assert "fixture-private-query" not in caplog.text
        finally:
            auth.cancel()
            await connection.close()
            await asyncio.gather(task, challenge_task, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "http://client.example/mcp.json",
        "https://user:fixture-secret@client.example/mcp.json",
        "https://client.example/mcp.json#fragment",
        "https://client.example/../mcp.json",
        "https://client.example/a/%2e%2e/mcp.json",
        "https://client.example/a/%2e%2e%2fmcp.json",
        "https://client.example/",
        "https://client.example:bad/mcp.json",
    ],
)
async def test_unsafe_metadata_urls_are_rejected_without_echoing_them(url, monkeypatch, tmp_path):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    store = storage_module.MCPTokenStorage("fixture", "https://fixture.test/mcp", client_metadata_url=url)
    with pytest.raises(ValueError) as error:
        MCPAuthorization("https://fixture.test/mcp", "http://127.0.0.1:54321/callback", store, client_metadata_url=url)
    assert "fixture-secret" not in str(error.value)


@pytest.mark.asyncio
async def test_metadata_client_id_retains_its_original_spelling(monkeypatch, tmp_path):
    metadata_url = "https://CLIENT.example:443/mcp/client.json?version=public"
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    store = storage_module.MCPTokenStorage("fixture", "https://fixture.test/mcp", client_metadata_url=metadata_url)
    auth = MCPAuthorization(
        "https://fixture.test/mcp", "http://127.0.0.1:54321/callback", store, client_metadata_url=metadata_url
    )
    try:
        assert auth.provider.context.client_metadata_url == metadata_url
    finally:
        auth.cancel()


@pytest.mark.asyncio
async def test_metadata_cannot_bypass_validation_with_an_unprotected_storage():
    with pytest.raises(ValueError, match="protected"):
        MCPAuthorization(
            "https://fixture.test/mcp",
            "http://127.0.0.1:54321/callback",
            object(),
            client_metadata_url="https://client.example/client.json",
        )
