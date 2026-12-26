"""HTTP MCP interoperability against the official SDK's in-process server."""

import httpx2
import pytest
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_mcp_diagnostic_filter_is_scoped_to_mcp_tasks(caplog):
    import asyncio
    import logging

    from kollabor_agent.mcp_log_redaction import protected_mcp_diagnostics

    caplog.set_level(logging.INFO, logger="httpx2")
    caplog.set_level(logging.INFO, logger="mcp.client.auth.oauth2")
    logger = logging.getLogger("httpx2")
    oauth_logger = logging.getLogger("mcp.client.auth.oauth2")

    async def log_protected():
        logger.info("private endpoint %s", "fixture-query-secret")
        oauth_logger.info("private OAuth value %s", "fixture-oauth-secret")

    with protected_mcp_diagnostics():
        child = asyncio.create_task(log_protected())
    logger.info("ordinary request log")
    oauth_logger.info("ordinary OAuth log")
    await child
    assert "fixture-query-secret" not in caplog.text
    assert "fixture-oauth-secret" not in caplog.text
    assert "MCP transport diagnostic omitted" in caplog.text
    assert "ordinary request log" in caplog.text
    assert "ordinary OAuth log" in caplog.text


@pytest.mark.asyncio
async def test_remote_http_discovers_paginated_tools_and_calls_them(caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    async def list_tools(_ctx, params):
        if params and params.cursor:
            return ListToolsResult(
                tools=[Tool(name="two", inputSchema={"type": "object"})]
            )
        return ListToolsResult(
            tools=[Tool(name="one", inputSchema={"type": "object"})],
            nextCursor="second",
        )

    async def call_tool(_ctx, params):
        return CallToolResult(content=[TextContent(type="text", text=params.name)])

    server = Server(
        "fixture", version="1", on_list_tools=list_tools, on_call_tool=call_tool
    )
    manager = StreamableHTTPSessionManager(
        app=server, stateless=True, json_response=True
    )
    async with manager.run():
        conn = MCPHttpConnection(
            "fixture",
            "http://localhost/mcp?api_key=fixture-query-secret",
            http_transport=httpx2.ASGITransport(app=manager.handle_request),
        )
        try:
            assert await conn.connect()
            assert await conn.initialize()
            assert [tool["name"] for tool in await conn.list_tools()] == ["one", "two"]
            result = await conn.call_tool("two", {"probe": "fixture-argument-secret"})
            assert result["content"][0]["text"] == "two"
        finally:
            await conn.close()
        assert not conn.initialized
    client_logs = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name == "httpx2" or record.name.startswith("mcp.client")
    )
    assert "fixture-query-secret" not in client_logs
    assert "fixture-argument-secret" not in client_logs
    assert "MCP transport diagnostic omitted" in client_logs


@pytest.mark.asyncio
async def test_http_server_uses_existing_integration_tool_path(monkeypatch, tmp_path):
    import kollabor_agent.mcp_integration as integration_module

    async def list_tools(_ctx, _params):
        return ListToolsResult(
            tools=[Tool(name="read_probe", inputSchema={"type": "object"})]
        )

    async def call_tool(_ctx, _params):
        return CallToolResult(content=[TextContent(type="text", text="read result")])

    server = Server(
        "fixture", version="1", on_list_tools=list_tools, on_call_tool=call_tool
    )
    manager = StreamableHTTPSessionManager(
        app=server, stateless=True, json_response=True
    )
    monkeypatch.setattr(
        integration_module.MCPIntegration, "_load_mcp_config", lambda self: None
    )
    monkeypatch.setattr(
        integration_module,
        "MCPHttpConnection",
        lambda name, url: MCPHttpConnection(
            name, url, http_transport=httpx2.ASGITransport(app=manager.handle_request)
        ),
    )
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    config = {"type": "http", "url": "http://localhost/mcp", "enabled": True}
    integration.mcp_servers["fixture"] = config
    assert integration._validate_server_config("fixture", config) == []
    async with manager.run():
        try:
            await integration._connect_and_list_tools("fixture", config["url"])
            assert integration.server_connections["fixture"].initialized
            tool_name = next(iter(integration.tool_registry))
            assert (await integration.call_mcp_tool(tool_name, {}))["content"][0][
                "text"
            ] == "read result"
        finally:
            await integration.shutdown()


@pytest.mark.asyncio
async def test_resource_only_server_connects_without_requesting_tools(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from kollabor_engine.routes import sessions
    from mcp.types import ListResourcesResult

    import kollabor_agent.mcp_integration as integration_module
    from kollabor.state.local import LocalStateService
    from kollabor.state.snapshots import McpSnapshot

    async def list_resources(_ctx, _params):
        return ListResourcesResult(resources=[])

    manager = StreamableHTTPSessionManager(
        app=Server("resources", version="1", on_list_resources=list_resources),
        stateless=True,
        json_response=True,
    )
    monkeypatch.setattr(
        integration_module.MCPIntegration, "_load_mcp_config", lambda self: None
    )
    monkeypatch.setattr(
        integration_module,
        "MCPHttpConnection",
        lambda name, url: MCPHttpConnection(
            name, url, http_transport=httpx2.ASGITransport(app=manager.handle_request)
        ),
    )
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["resources"] = {"type": "http", "url": "https://fixture.test/mcp"}
    integration.session_servers["resources"] = integration.mcp_servers["resources"]
    async with manager.run():
        try:
            assert await integration._connect_and_list_tools("resources", "https://fixture.test/mcp") == []
            connection = integration.server_connections["resources"]
            assert connection.initialized
            assert connection.capabilities == ["resources"]
            assert connection.protocol_version
            state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
            restored = McpSnapshot.from_dict((await state.get_mcp_state()).to_dict())
            assert restored.servers[0].capabilities == []
            details = (await state.get_mcp_server_details())["resources"]
            assert details["capabilities"] == ["resources"]
            assert details["protocol_version"] == connection.protocol_version
            session = SimpleNamespace(state=state)
            monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session": session})
            reply = await sessions.get_session_mcp("session")
            assert reply["servers"]["resources"]["capabilities"] == ["resources"]
        finally:
            await integration.shutdown()


def test_invalid_http_server_urls_are_rejected(monkeypatch, tmp_path):
    from kollabor_agent.mcp_integration import MCPIntegration

    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    for value in (
        "ftp://example.com/mcp",
        "https://user:secret@example.com/mcp",
        "https://example.com/#fragment",
        "http://localhost:invalid/mcp",
    ):
        assert integration._validate_server_config(
            "fixture", {"type": "http", "url": value}
        )


@pytest.mark.asyncio
async def test_two_servers_with_same_tool_name_keep_distinct_identity(
    monkeypatch, tmp_path
):
    import kollabor_agent.mcp_integration as integration_module

    calls = []

    class Connection:
        def __init__(self, name, _url):
            self.name = name
            self.initialized = False
            self._pending_requests = set()

        async def connect(self):
            return True

        async def initialize(self):
            self.initialized = True
            return True

        async def list_tools(self):
            return [{"name": "same_name", "inputSchema": {"type": "object"}}]

        async def call_tool(self, name, _args, timeout=None):
            calls.append((self.name, name))
            return {"content": []}

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(
        integration_module.MCPIntegration, "_load_mcp_config", lambda self: None
    )
    monkeypatch.setattr(integration_module, "MCPHttpConnection", Connection)
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers = {
        "first": {"type": "http", "url": "https://example.com/one"},
        "second": {"type": "http", "url": "https://example.com/two"},
    }
    try:
        for name, config in integration.mcp_servers.items():
            await integration._connect_and_list_tools(name, config["url"])
        assert len(integration.tool_registry) == 2
        for name in list(integration.tool_registry):
            await integration.call_mcp_tool(name, {})
        assert calls == [("first", "same_name"), ("second", "same_name")]
        old_name = next(
            name
            for name, entry in integration.tool_registry.items()
            if entry["server"] == "first"
        )
        integration.mcp_servers["first"]["url"] = "https://example.com/replaced"
        integration.server_connections["first"].initialized = False
        result = await integration.call_mcp_tool(old_name, {})
        assert "no longer available" in result["error"]
        assert len(calls) == 2
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("correct_state", [True, False])
async def test_sdk_oauth_provider_can_authorize_http_connection(
    correct_state, caplog, monkeypatch, tmp_path
):
    import asyncio
    from urllib.parse import parse_qs, urlencode, urlsplit

    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    import kollabor_agent.mcp_integration as integration_module
    import kollabor_agent.mcp_oauth_storage as storage_module
    import kollabor_ai.oauth.token_storage as token_storage

    async def resource_metadata(_request):
        return JSONResponse(
            {
                "resource": "https://fixture.test/mcp",
                "authorization_servers": ["https://fixture.test"],
            }
        )

    async def auth_metadata(_request):
        return JSONResponse(
            {
                "issuer": "https://fixture.test",
                "authorization_endpoint": "https://fixture.test/authorize",
                "token_endpoint": "https://fixture.test/token",
                "registration_endpoint": "https://fixture.test/register",
                "response_types_supported": ["code"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"],
            }
        )

    async def register(request):
        data = await request.json()
        return JSONResponse(
            {
                **data,
                "client_id": "fixture-client",
                "token_endpoint_auth_method": "none",
            },
            status_code=201,
        )

    async def token(request):
        body = await request.body()
        form = parse_qs(body.decode())
        assert form.get("code") == ["fixture-code"]
        assert form.get("code_verifier")
        return JSONResponse(
            {
                "access_token": "fixture-access",
                "token_type": "Bearer",
                "expires_in": 3600,
            }
        )

    auth_app = Starlette(
        routes=[
            Route("/.well-known/oauth-protected-resource/mcp", resource_metadata),
            Route("/.well-known/oauth-authorization-server", auth_metadata),
            Route("/register", register, methods=["POST"]),
            Route("/token", token, methods=["POST"]),
        ]
    )

    async def list_tools(_ctx, _params):
        return ListToolsResult(
            tools=[Tool(name="read", inputSchema={"type": "object"})]
        )

    manager = StreamableHTTPSessionManager(
        app=Server("protected", version="1", on_list_tools=list_tools),
        stateless=True,
        json_response=True,
    )

    async def dispatch(scope, receive, send):
        if scope["path"] == "/mcp":
            headers = dict(scope["headers"])
            if headers.get(b"authorization") != b"Bearer fixture-access":
                return await JSONResponse(
                    {"error": "unauthorized"},
                    status_code=401,
                    headers={
                        "WWW-Authenticate": 'Bearer resource_metadata="https://fixture.test/.well-known/oauth-protected-resource/mcp"'
                    },
                )(scope, receive, send)
            return await manager.handle_request(scope, receive, send)
        return await auth_app(scope, receive, send)

    saved = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setattr(storage_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (saved.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))

    def save(key, value):
        saved[key] = value
        return True

    monkeypatch.setattr(storage_module, "_keyring_set", save)
    storage = storage_module.MCPTokenStorage("protected", "https://fixture.test/mcp")
    monkeypatch.setattr(
        integration_module.MCPIntegration, "_load_mcp_config", lambda self: None
    )
    monkeypatch.setattr(
        integration_module,
        "MCPHttpConnection",
        lambda name, url, **kwargs: MCPHttpConnection(
            name, url, http_transport=httpx2.ASGITransport(app=dispatch), **kwargs
        ),
    )
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["protected"] = {
        "type": "http",
        "url": "https://fixture.test/mcp",
    }
    async with manager.run():
        try:
            attempt = (
                await integration.begin_local_mcp_authorization("protected")
                if correct_state
                else await integration.begin_mcp_authorization(
                    "protected", "http://127.0.0.1:54321/callback"
                )
            )
            query = parse_qs(urlsplit(attempt["authorization_url"]).query)
            assert query["code_challenge_method"] == ["S256"]
            if correct_state:
                task = integration._oauth_attempts[attempt["attempt_id"]][2]
                redirect = urlsplit(query["redirect_uri"][0])
                reader, writer = await asyncio.open_connection(
                    redirect.hostname, redirect.port
                )
                params = urlencode({"code": "fixture-code", "state": query["state"][0]})
                writer.write(
                    f"GET {redirect.path}?{params} HTTP/1.1\r\nHost: {redirect.netloc}\r\n\r\n".encode()
                )
                await writer.drain()
                assert b"200 OK" in await reader.read()
                writer.close()
                await writer.wait_closed()
                await asyncio.wait_for(asyncio.shield(task), timeout=10)
                assert integration.server_connections["protected"].initialized
                assert len(integration.tool_registry) == 1
                assert await storage.get_tokens() is not None
                await integration.shutdown()
                restarted = integration_module.MCPIntegration(workspace=tmp_path)
                restarted.mcp_servers["protected"] = {
                    "type": "http",
                    "url": "https://fixture.test/mcp",
                }
                try:
                    await restarted._connect_and_list_tools(
                        "protected", "https://fixture.test/mcp"
                    )
                    assert restarted.server_connections["protected"].initialized
                    assert len(restarted.tool_registry) == 1
                finally:
                    await restarted.shutdown()
            else:
                with pytest.raises(ValueError, match="authorization failed"):
                    await integration.complete_mcp_authorization(
                        attempt["attempt_id"], "fixture-code", "incorrect"
                    )
                assert await storage.get_tokens() is None
                assert query["state"][0] not in caplog.text
                assert "incorrect" not in caplog.text
        finally:
            await integration.shutdown()


@pytest.mark.asyncio
async def test_oauth_rejects_insecure_non_loopback_endpoints():
    from kollabor_agent.mcp_oauth import MCPAuthorization

    with pytest.raises(ValueError):
        MCPAuthorization(
            "http://example.com/mcp", "http://localhost/callback", object()
        )
    with pytest.raises(ValueError):
        MCPAuthorization(
            "https://example.com/mcp", "http://example.net/callback", object()
        )


@pytest.mark.asyncio
async def test_oauth_storage_uses_existing_secret_store_and_records_expiry(
    monkeypatch, tmp_path
):
    from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

    import kollabor_agent.mcp_oauth_storage as storage_module
    import kollabor_ai.oauth.token_storage as token_storage

    secrets = {}

    def store(key, value):
        secrets[key] = value
        return True

    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (secrets.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", store)
    monkeypatch.setattr(storage_module.time, "time", lambda: 1000.0)
    storage = storage_module.MCPTokenStorage("server", "https://example.com/mcp")
    async with storage.lease():
        await storage.set_client_info(
            OAuthClientInformationFull(
                client_id="client-value", issuer="https://example.com"
            )
        )
        await storage.set_tokens(
            OAuthToken(
                access_token="access-value",
                refresh_token="refresh-value",
                expires_in=30,
            )
        )
    assert (await storage.get_tokens()).refresh_token == "refresh-value"
    assert await storage.get_expiry() == 1030.0
    assert (await storage.get_client_info()).client_id == "client-value"
    async with storage.lease():
        await storage.set_tokens(
            OAuthToken(
                access_token="new-access", refresh_token="new-refresh", expires_in=60
            )
        )
    assert (await storage.get_tokens()).refresh_token == "new-refresh"
    assert all("example.com" not in key for key in secrets)
    assert all(
        "access-value" not in path.read_text()
        for path in tmp_path.iterdir()
        if path.is_file()
    )


@pytest.mark.asyncio
async def test_oauth_storage_fails_closed_when_secret_store_unavailable(
    monkeypatch, tmp_path
):
    from mcp.shared.auth import OAuthToken

    import kollabor_agent.mcp_oauth_storage as storage_module
    import kollabor_ai.oauth.token_storage as token_storage

    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "_keyring_set", lambda *_: False)
    storage = storage_module.MCPTokenStorage("server", "https://example.com/mcp")
    with pytest.raises(RuntimeError, match="credential storage is unavailable"):
        await storage.set_tokens(OAuthToken(access_token="access-value"))
    assert all(
        "access-value" not in path.read_text()
        for path in tmp_path.iterdir()
        if path.is_file()
    )


@pytest.mark.asyncio
async def test_oauth_storage_lease_serializes_same_server(monkeypatch, tmp_path):
    import asyncio

    import kollabor_ai.oauth.token_storage as token_storage
    from kollabor_agent.mcp_oauth_storage import MCPTokenStorage

    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    first = MCPTokenStorage("server", "https://example.com/mcp")
    second = MCPTokenStorage("server", "https://example.com/mcp")
    acquired_first, started_second, acquired_second, release = (
        asyncio.Event() for _ in range(4)
    )
    blocked = asyncio.Event()
    try_lock = token_storage.try_lock

    def observed_lock(fd):
        result = try_lock(fd)
        if not result:
            blocked.set()
        return result

    monkeypatch.setattr(token_storage, "try_lock", observed_lock)

    async def one():
        async with first.lease():
            acquired_first.set()
            await release.wait()

    async def two():
        await acquired_first.wait()
        started_second.set()
        async with second.lease():
            acquired_second.set()

    task_one = asyncio.create_task(one())
    task_two = asyncio.create_task(two())
    await started_second.wait()
    await asyncio.wait_for(blocked.wait(), timeout=10)
    assert not acquired_second.is_set()
    release.set()
    await asyncio.gather(task_one, task_two)
    assert acquired_second.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize("issuer_changed", [False, True])
async def test_stored_oauth_refresh_rediscovers_non_root_issuer(
    monkeypatch, tmp_path, issuer_changed
):
    import asyncio
    from urllib.parse import parse_qs, urlsplit

    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    import kollabor_agent.mcp_oauth_storage as storage_module
    import kollabor_ai.oauth.token_storage as token_storage
    from kollabor_agent.mcp_oauth import MCPAuthorization

    secrets = {}
    clock = [1000.0]
    grants = []
    changed = [False]
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (secrets.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))

    def save(key, value):
        secrets[key] = value
        return True

    monkeypatch.setattr(storage_module, "_keyring_set", save)
    monkeypatch.setattr(storage_module.time, "time", lambda: clock[0])

    async def protected_metadata(_request):
        issuer = (
            "https://other.test/auth" if changed[0] else "https://fixture.test/api/auth"
        )
        return JSONResponse(
            {"resource": "https://fixture.test/mcp", "authorization_servers": [issuer]}
        )

    async def issuer_metadata(_request):
        return JSONResponse(
            {
                "issuer": "https://fixture.test/api/auth",
                "authorization_endpoint": "https://fixture.test/api/auth/oauth2/authorize",
                "token_endpoint": "https://fixture.test/api/auth/oauth2/token",
                "registration_endpoint": "https://fixture.test/api/auth/oauth2/register",
                "response_types_supported": ["code"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"],
            }
        )

    async def register(request):
        data = await request.json()
        return JSONResponse(
            {
                **data,
                "client_id": "fixture-client",
                "token_endpoint_auth_method": "none",
            },
            status_code=201,
        )

    async def token(request):
        form = parse_qs((await request.body()).decode())
        grant = form["grant_type"][0]
        grants.append(grant)
        if grant == "authorization_code":
            assert form["code"] == ["fixture-code"]
            return JSONResponse(
                {
                    "access_token": "first-access",
                    "refresh_token": "first-refresh",
                    "token_type": "Bearer",
                    "expires_in": 1,
                }
            )
        assert grant == "refresh_token" and form["refresh_token"] == ["first-refresh"]
        return JSONResponse(
            {
                "access_token": "second-access",
                "refresh_token": "second-refresh",
                "token_type": "Bearer",
                "expires_in": 60,
            }
        )

    auth_app = Starlette(
        routes=[
            Route("/.well-known/oauth-protected-resource/mcp", protected_metadata),
            Route("/.well-known/oauth-authorization-server/api/auth", issuer_metadata),
            Route("/api/auth/oauth2/register", register, methods=["POST"]),
            Route("/api/auth/oauth2/token", token, methods=["POST"]),
        ]
    )

    async def list_tools(_ctx, _params):
        return ListToolsResult(
            tools=[Tool(name="read", inputSchema={"type": "object"})]
        )

    manager = StreamableHTTPSessionManager(
        app=Server("protected", version="1", on_list_tools=list_tools),
        stateless=True,
        json_response=True,
    )

    async def dispatch(scope, receive, send):
        if scope["path"] == "/mcp":
            if dict(scope["headers"]).get(b"authorization") not in {
                b"Bearer first-access",
                b"Bearer second-access",
            }:
                return await JSONResponse(
                    {"error": "unauthorized"},
                    status_code=401,
                    headers={
                        "WWW-Authenticate": 'Bearer resource_metadata="https://fixture.test/.well-known/oauth-protected-resource/mcp"'
                    },
                )(scope, receive, send)
            return await manager.handle_request(scope, receive, send)
        return await auth_app(scope, receive, send)

    async with manager.run():
        store = storage_module.MCPTokenStorage("server", "https://fixture.test/mcp")
        auth = MCPAuthorization(
            "https://fixture.test/mcp", "http://127.0.0.1:54321/callback", store
        )
        first = MCPHttpConnection(
            "server",
            "https://fixture.test/mcp",
            auth=auth.provider,
            http_transport=httpx2.ASGITransport(app=dispatch),
        )
        try:
            connecting = asyncio.create_task(first.connect())
            query = parse_qs(urlsplit(await auth.challenge()).query)
            auth.complete(code="fixture-code", state=query["state"][0])
            assert await connecting
        finally:
            await first.close()
        clock[0] += 2
        changed[0] = issuer_changed
        fresh_store = storage_module.MCPTokenStorage(
            "server", "https://fixture.test/mcp"
        )
        fresh_auth = MCPAuthorization(
            "https://fixture.test/mcp", "http://127.0.0.1:54321/callback", fresh_store
        )
        second = MCPHttpConnection(
            "server",
            "https://fixture.test/mcp",
            auth=fresh_auth.provider,
            http_transport=httpx2.ASGITransport(app=dispatch),
        )
        try:
            assert await second.connect() is not issuer_changed
            if issuer_changed:
                assert grants == ["authorization_code"]
            else:
                assert grants == ["authorization_code", "refresh_token"]
                assert (
                    await fresh_store.get_tokens()
                ).refresh_token == "second-refresh"
        finally:
            await second.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "challenge", "expected"),
    [
        (401, "Bearer", "auth_required"),
        (403, 'Bearer error="insufficient_scope"', "auth_required"),
        (403, "", None),
    ],
)
async def test_http_unauthorized_is_distinct_from_connection_failure(
    status, challenge, expected
):
    from starlette.responses import JSONResponse

    async def unauthorized(scope, receive, send):
        await JSONResponse(
            {"error": "unauthorized"},
            status_code=status,
            headers={"WWW-Authenticate": challenge},
        )(scope, receive, send)

    connection = MCPHttpConnection(
        "protected",
        "https://FIXTURE.test:443/mcp",
        http_transport=httpx2.ASGITransport(app=unauthorized),
    )
    try:
        assert not await connection.connect()
        assert connection.error_kind == expected
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_auth_required_uses_optional_details_without_changing_snapshot(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from starlette.responses import JSONResponse

    import kollabor_agent.mcp_integration as integration_module
    from kollabor.state.local import LocalStateService
    from kollabor.state.snapshots import McpSnapshot

    async def unauthorized(scope, receive, send):
        await JSONResponse({"error": "unauthorized"}, status_code=401)(
            scope, receive, send
        )

    monkeypatch.setattr(
        integration_module.MCPIntegration, "_load_mcp_config", lambda self: None
    )
    monkeypatch.setattr(
        integration_module,
        "MCPHttpConnection",
        lambda name, url: MCPHttpConnection(
            name, url, http_transport=httpx2.ASGITransport(app=unauthorized)
        ),
    )
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    config = {"type": "http", "url": "https://fixture.test/mcp", "enabled": True}
    integration.mcp_servers["protected"] = config
    integration.session_servers["protected"] = config
    try:
        await integration._connect_and_list_tools("protected", config["url"])
        state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
        restored = McpSnapshot.from_dict((await state.get_mcp_state()).to_dict())
        assert restored.servers[0].error_code == ""
        assert (await state.get_mcp_server_details())["protected"]["error_code"] == "auth_required"
        assert not restored.servers[0].connected
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("issuer", ["http://other.test/auth", "http://127.0.0.1/auth"])
async def test_oauth_does_not_follow_insecure_authorization_server(
    monkeypatch, tmp_path, issuer
):
    from starlette.responses import JSONResponse

    import kollabor_agent.mcp_oauth_storage as storage_module
    import kollabor_ai.oauth.token_storage as token_storage
    from kollabor_agent.mcp_oauth import MCPAuthorization

    seen = []
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (None, None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda *_: True)

    async def dispatch(scope, receive, send):
        seen.append((scope["scheme"], scope["path"]))
        if scope["path"] == "/mcp":
            response = JSONResponse(
                {"error": "unauthorized"},
                status_code=401,
                headers={
                    "WWW-Authenticate": 'Bearer resource_metadata="https://fixture.test/.well-known/oauth-protected-resource/mcp"',
                },
            )
        else:
            response = JSONResponse(
                {
                    "resource": "https://fixture.test/mcp",
                    "authorization_servers": [issuer],
                }
            )
        await response(scope, receive, send)

    storage = storage_module.MCPTokenStorage("server", "https://fixture.test/mcp")
    auth = MCPAuthorization(
        "https://fixture.test/mcp", "http://localhost/callback", storage
    )
    connection = MCPHttpConnection(
        "server",
        "https://fixture.test/mcp",
        auth=auth.provider,
        http_transport=httpx2.ASGITransport(app=dispatch),
    )
    try:
        assert not await connection.connect()
        assert all(scheme == "https" for scheme, _ in seen)
    finally:
        await connection.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("denied", [False, True])
async def test_loopback_callback_requires_matching_state_and_accepts_once(denied):
    import asyncio

    from kollabor_agent.mcp_oauth_callback import MCPLoopbackCallback

    received = asyncio.get_running_loop().create_future()

    async def callback(code, state, issuer, error):
        received.set_result((code, state, issuer, error))

    server = MCPLoopbackCallback(callback)
    await server.start()
    server.expect_state("expected-state")

    async def request(target, host):
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        writer.write(f"GET {target} HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
        await writer.drain()
        response = await reader.read()
        writer.close()
        await writer.wait_closed()
        return response

    try:
        wrong = await request(
            "/callback?code=synthetic&state=wrong", f"127.0.0.1:{server.port}"
        )
        assert b"400 Bad Request" in wrong and not received.done()
        wrong_host = await request(
            "/callback?code=synthetic&state=expected-state", "other.example"
        )
        assert b"400 Bad Request" in wrong_host and not received.done()
        param = "error=access_denied" if denied else "code=synthetic"
        accepted = await request(
            f"/callback?{param}&state=expected-state", f"127.0.0.1:{server.port}"
        )
        assert b"200 OK" in accepted
        code, state, issuer, error = await asyncio.wait_for(received, timeout=10)
        assert state == "expected-state" and issuer is None
        assert (code, error) == (
            (None, "access_denied") if denied else ("synthetic", None)
        )
    finally:
        await server.close()


@pytest.mark.asyncio
async def test_oauth_control_rpc_round_trip_preserves_session_and_server():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.remote import RemoteStateService

    class Bridge:
        def __init__(self):
            self.handlers = {}

        def register(self, name, handler):
            self.handlers[name] = handler

        async def call(self, name, params, timeout=None):
            return await self.handlers[name](params)

    begin = AsyncMock(
        return_value={
            "status": "authorization_required",
            "attempt_id": "attempt",
            "authorization_url": "https://fixture.test/authorize",
        }
    )
    status = AsyncMock(return_value="pending")
    cancel = AsyncMock()
    state = SimpleNamespace(
        begin_mcp_authorization=begin,
        mcp_authorization_status=status,
        cancel_mcp_authorization=cancel,
    )
    bridge = Bridge()
    register_state_handlers(bridge, state)
    remote = RemoteStateService(bridge)
    assert (await remote.begin_mcp_authorization("server"))["attempt_id"] == "attempt"
    assert await remote.mcp_authorization_status("server", "attempt") == "pending"
    await remote.cancel_mcp_authorization("server", "attempt")
    begin.assert_awaited_once_with("server")
    status.assert_awaited_once_with("server", "attempt")
    cancel.assert_awaited_once_with("server", "attempt")
