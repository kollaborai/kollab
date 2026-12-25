"""HTTP MCP interoperability against the official SDK's in-process server."""

import httpx2
import pytest
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_remote_http_discovers_paginated_tools_and_calls_them():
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
            "http://localhost/mcp",
            http_transport=httpx2.ASGITransport(app=manager.handle_request),
        )
        try:
            assert await conn.connect()
            assert await conn.initialize()
            assert [tool["name"] for tool in await conn.list_tools()] == ["one", "two"]
            result = await conn.call_tool("two", {})
            assert result["content"][0]["text"] == "two"
        finally:
            await conn.close()
        assert not conn.initialized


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
async def test_sdk_oauth_provider_can_authorize_http_connection(correct_state, caplog):
    import asyncio
    from urllib.parse import parse_qs, urlsplit

    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    from kollabor_agent.mcp_oauth import MCPAuthorization

    class Storage:
        tokens = None
        client = None

        async def get_tokens(self):
            return self.tokens

        async def set_tokens(self, value):
            self.tokens = value

        async def get_client_info(self):
            return self.client

        async def set_client_info(self, value):
            self.client = value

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

    storage = Storage()
    authorization = MCPAuthorization(
        server_url="https://fixture.test/mcp",
        redirect_uri="http://127.0.0.1:54321/callback",
        storage=storage,
    )
    async with manager.run():
        connection = MCPHttpConnection(
            "protected",
            "https://fixture.test/mcp",
            auth=authorization.provider,
            http_transport=httpx2.ASGITransport(app=dispatch),
        )
        try:
            connecting = asyncio.create_task(connection.connect())
            query = parse_qs(urlsplit(await authorization.challenge()).query)
            assert query["code_challenge_method"] == ["S256"]
            authorization.complete(
                code="fixture-code",
                state=query["state"][0] if correct_state else "incorrect",
            )
            connected = await connecting
            assert connected is correct_state
            if correct_state:
                assert [tool["name"] for tool in await connection.list_tools()] == [
                    "read"
                ]
                assert storage.tokens is not None
            else:
                assert storage.tokens is None
                assert query["state"][0] not in caplog.text
                assert "incorrect" not in caplog.text
        finally:
            await connection.close()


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
