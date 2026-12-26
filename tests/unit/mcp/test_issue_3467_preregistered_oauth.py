"""Pre-registered clients take precedence only for their validated issuer."""

import asyncio
import base64
from urllib.parse import parse_qs, quote, urlsplit

import httpx2
import pytest
from mcp.client.auth import OAuthFlowError
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

import kollabor_agent.mcp_oauth as oauth_module
import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.mark.asyncio
@pytest.mark.parametrize("matching_issuer", [True, False])
@pytest.mark.parametrize("client_id", ["registered-client", "https://client.example/client.json"])
@pytest.mark.parametrize("token_result", ["success", "unauthorized", "invalid_body"])
@pytest.mark.parametrize("auth_method", ["none", "client_secret_basic", "client_secret_post"])
async def test_pre_registered_client_is_bound_to_discovered_issuer(
    monkeypatch, tmp_path, matching_issuer, client_id, token_result, auth_method, caplog,
):
    vault, registrations, exchanges = {}, [], []
    issuer = "https://fixture.test/auth"
    endpoint = "https://fixture.test/mcp"
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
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
            "token_endpoint_auth_methods_supported": ["none", "client_secret_basic", "client_secret_post"],
            "client_id_metadata_document_supported": True,
        })

    async def register(_request):
        registrations.append(True)
        return JSONResponse({}, status_code=400)

    async def token(request):
        exchanges.append((request.headers.get("authorization"), parse_qs((await request.body()).decode())))
        if token_result == "unauthorized":
            return JSONResponse({"error": "invalid_client", "detail": "fixture-secret"}, status_code=401)
        if token_result == "invalid_body":
            return JSONResponse({"access_token": {"detail": "fixture-secret"}, "token_type": "Bearer"})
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
        client_id=client_id,
        client_secret=None if auth_method == "none" else "fixture-secret",
        token_endpoint_auth_method=auth_method,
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
    connection = MCPHttpConnection(
        "fixture", endpoint, auth=auth.provider, http_transport=httpx2.ASGITransport(app=dispatch)
    )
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
            assert challenge["client_id"] == [client_id]
            auth.complete(code="fixture-code", state=challenge["state"][0])
            assert await asyncio.wait_for(task, 30) is (token_result == "success")
            encoded = base64.b64encode(f"{quote(client_id, safe='')}:fixture-secret".encode()).decode()
            assert len(exchanges) == 1
            header, body = exchanges[0]
            if auth_method == "client_secret_basic":
                assert header == f"Basic {encoded}"
                assert "client_secret" not in body
            elif auth_method == "client_secret_post":
                assert header is None and body["client_id"] == [client_id]
                assert body["client_secret"] == ["fixture-secret"]
            else:
                assert header is None and body["client_id"] == [client_id] and "client_secret" not in body
            assert "fixture-secret" not in caplog.text
        finally:
            auth.cancel()
            await connection.close()
            await asyncio.gather(task, challenge_task, return_exceptions=True)


@pytest.mark.asyncio
async def test_registration_key_change_withholds_old_credentials(monkeypatch, tmp_path):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    old = storage_module.MCPTokenStorage("fixture", "https://fixture.test/mcp", registration_key="old")
    async with old.lease():
        await old.set_client_info(OAuthClientInformationFull(client_id="old", issuer="https://fixture.test/auth"))
        await old.set_tokens(OAuthToken(access_token="old-token"))
    new = storage_module.MCPTokenStorage("fixture", "https://fixture.test/mcp", registration_key="new")
    async with new.lease():
        assert await new.get_client_info() is None
        assert await new.get_tokens() is None
        assert any("old-token" in value for value in vault.values())


@pytest.mark.asyncio
async def test_changed_registered_client_never_sends_a_cached_token(monkeypatch, tmp_path):
    vault, requests = {}, []
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    endpoint = "https://fixture.test/mcp"
    issuer = "https://fixture.test/auth"
    store = storage_module.MCPTokenStorage("fixture", endpoint, registration_key="same")
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(
            client_id="old", issuer=issuer, token_endpoint_auth_method="none",
        ))
        await store.set_tokens(OAuthToken(access_token="old-token"))
    auth = MCPAuthorization(
        endpoint, "http://127.0.0.1:54321/callback", store, registration_key="same",
        client_registration=OAuthClientInformationFull(
            client_id="new", issuer=issuer, token_endpoint_auth_method="none",
        ),
    )
    async def send(request):
        requests.append(request)
        return httpx2.Response(200)

    try:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(send), auth=auth.provider) as client:
            with pytest.raises(RuntimeError, match="registration"):
                await client.get(endpoint)
        assert requests == []
    finally:
        auth.cancel()


@pytest.mark.asyncio
async def test_registered_client_never_falls_back_to_unadvertised_registration(monkeypatch, tmp_path):
    vault, requests = {}, []
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    endpoint = "https://fixture.test/mcp"
    store = storage_module.MCPTokenStorage("fixture", endpoint, registration_key="key")
    auth = MCPAuthorization(
        endpoint, "http://127.0.0.1:54321/callback", store, registration_key="key",
        client_registration=OAuthClientInformationFull(
            client_id="id", issuer="https://fixture.test", token_endpoint_auth_method="none",
        ),
    )
    async def send(request):
        requests.append((request.method, request.url.path))
        return httpx2.Response(401 if request.url.path == "/mcp" else 404)

    try:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(send), auth=auth.provider) as client:
            with pytest.raises(OAuthFlowError):
                await client.post(endpoint)
        assert all(method != "POST" or path == "/mcp" for method, path in requests)
    finally:
        auth.cancel()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 401])
async def test_registered_client_token_error_does_not_echo_secret(monkeypatch, tmp_path, caplog, status):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    endpoint = "https://fixture.test/mcp"
    issuer = "https://fixture.test/auth"
    store = storage_module.MCPTokenStorage("fixture", endpoint, registration_key="key")
    auth = MCPAuthorization(
        endpoint, "http://127.0.0.1:54321/callback", store, registration_key="key",
        client_registration=OAuthClientInformationFull(
            client_id="id", issuer=issuer, token_endpoint_auth_method="client_secret_basic",
            client_secret="fixture-secret",
        ),
    )

    async def send(request):
        if request.url.path == "/mcp":
            return httpx2.Response(401, headers={
                "WWW-Authenticate": 'Bearer resource_metadata="https://fixture.test/.well-known/oauth-protected-resource/mcp"',
            })
        if request.url.path == "/.well-known/oauth-protected-resource/mcp":
            return httpx2.Response(200, json={"resource": endpoint, "authorization_servers": [issuer]})
        if request.url.path == "/.well-known/oauth-authorization-server/auth":
            return httpx2.Response(200, json={"issuer": issuer, "authorization_endpoint": f"{issuer}/authorize",
                "token_endpoint": f"{issuer}/token", "response_types_supported": ["code"],
                "code_challenge_methods_supported": ["S256"]})
        return httpx2.Response(status, json={"access_token": {"detail": "fixture-secret"},
                                             "error_description": "fixture-secret"})

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(send), auth=auth.provider) as client:
        task = asyncio.create_task(client.post(endpoint))
        try:
            challenge = parse_qs(urlsplit(await asyncio.wait_for(auth.challenge(), 10)).query)
            auth.complete(code="fixture-code", state=challenge["state"][0])
            with pytest.raises(OAuthFlowError) as error:
                await task
            assert "fixture-secret" not in str(error.value)
            assert "fixture-secret" not in caplog.text
        finally:
            auth.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    {"issuer": "https://fixture.test/auth\n"},
    {"issuer": "https://fixture.test/auth?secret=fixture-secret"},
    {"client_id": "bad\nclient"},
    {"client_secret_expires_at": 1},
    {"client_secret": ""},
    {"token_endpoint_auth_method": "private_key_jwt"},
    {"redirect_uris": ["https://other.example/callback"]},
])
async def test_bad_registered_client_is_rejected_without_exposing_secrets(tmp_path, monkeypatch, change):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    value = {"client_id": "id", "issuer": "https://fixture.test/auth", "client_secret": "fixture-secret",
             "token_endpoint_auth_method": "client_secret_basic", **change}
    store = storage_module.MCPTokenStorage("fixture", "https://fixture.test/mcp", registration_key="key")
    with pytest.raises(ValueError) as error:
        MCPAuthorization(
            "https://fixture.test/mcp", "http://127.0.0.1:54321/callback", store,
            registration_key="key", client_registration=OAuthClientInformationFull(**value),
        )
    assert "fixture-secret" not in str(error.value)


@pytest.mark.asyncio
async def test_registered_client_accepts_loopback_port_change(tmp_path, monkeypatch):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    store = storage_module.MCPTokenStorage("fixture", "https://fixture.test/mcp", registration_key="key")
    auth = MCPAuthorization(
        "https://fixture.test/mcp", "http://127.0.0.1:54321/callback", store, registration_key="key",
        client_registration=OAuthClientInformationFull(
            client_id="id", issuer="https://fixture.test/auth", token_endpoint_auth_method="none",
            redirect_uris=["http://127.0.0.1:1/callback"],
        ),
    )
    auth.cancel()


@pytest.mark.asyncio
async def test_expired_client_secret_is_not_sent_by_a_long_lived_client(tmp_path, monkeypatch):
    vault, requests = {}, []
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    monkeypatch.setattr(oauth_module.time, "time", lambda: 100.0)
    endpoint = "https://fixture.test/mcp"
    store = storage_module.MCPTokenStorage("fixture", endpoint, registration_key="key")
    auth = MCPAuthorization(
        endpoint, "http://127.0.0.1:54321/callback", store, registration_key="key",
        client_registration=OAuthClientInformationFull(
            client_id="id", issuer="https://fixture.test/auth", client_secret="fixture-secret",
            token_endpoint_auth_method="client_secret_basic", client_secret_expires_at=101,
        ),
    )
    monkeypatch.setattr(oauth_module.time, "time", lambda: 102.0)

    async def send(request):
        requests.append(request)
        return httpx2.Response(401)

    try:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(send), auth=auth.provider) as client:
            with pytest.raises(RuntimeError, match="registration"):
                await client.post(endpoint)
        assert requests == []
    finally:
        auth.cancel()
