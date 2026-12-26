"""PhoneLink, mailbox, SDK OAuth, and a tool call work together offline."""

import asyncio
import base64
import datetime
import hashlib
import json
import logging
import os
import socket
import ssl
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import httpx2
import psutil
import pytest
import pytest_asyncio
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.x509.oid import NameOID
from kollabor_engine.mcp_callback_mailbox import create_callback_app
from kollabor_engine.mcp_callback_mailbox_client import CallbackMailboxClient
from kollabor_engine.mcp_recovery_journal import MCPRecoveryJournal
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.routes import sessions
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool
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
from tests.unit.test_issue_3467_mcp_phone_transport import _post
from tests.unit.test_phone_link import secure_phone, setup_link  # noqa: F401


@pytest_asyncio.fixture(params=["asgi", "loopback-tls"])
async def callback_target(request, monkeypatch, tmp_path):
    app = create_callback_app("T" * 43)
    if request.param == "asgi":
        yield {
            "uri": "https://callback.example/callback",
            "transport": httpx2.ASGITransport(app=app),
            "browser": {"transport": httpx.ASGITransport(app=app), "base_url": "https://callback.example"},
        }
        return

    key = ed25519.Ed25519PrivateKey.generate()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, algorithm=None)
    )
    cert_path, key_path = tmp_path / "callback-cert.pem", tmp_path / "callback-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    key_path.chmod(0o600)
    monkeypatch.setenv("SSL_CERT_FILE", str(cert_path))
    monkeypatch.setattr("urllib.request.getproxies", lambda: {})
    ready = asyncio.Event()

    class CallbackServer(uvicorn.Server):
        async def startup(self, sockets=None):
            try:
                await super().startup(sockets=sockets)
            finally:
                ready.set()

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]

        async def local_only(host, target_port, *_args, **_kwargs):
            if host not in ("localhost", b"localhost") or int(target_port) != port:
                raise AssertionError("The fixture attempted a non-local network request")
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", port))]

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", local_only)
        server = CallbackServer(uvicorn.Config(
            app, host="127.0.0.1", port=port, ssl_certfile=str(cert_path), ssl_keyfile=str(key_path),
            access_log=False, proxy_headers=False, log_level="warning", log_config=None,
        ))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            await ready.wait()
            if task.done():
                await task
            uri = f"https://localhost:{port}/callback"
            yield {
                "uri": uri,
                "transport": None,
                "browser": {
                    "base_url": f"https://localhost:{port}",
                    "verify": ssl.create_default_context(cafile=str(cert_path)),
                    "trust_env": False,
                },
            }
        finally:
            server.should_exit = True
            await task


@pytest.fixture(params=[False, True], ids=["ordinary", "durable"])
def recovery_journal(request, tmp_path):
    if not request.param:
        yield None
    else:
        (tmp_path / "config" / "engine").mkdir(parents=True, mode=0o700)
        with MCPRecoveryJournal(tmp_path / "config" / "engine" / "mcp-authorization") as journal:
            yield journal


@pytest.mark.asyncio
async def test_phone_mailbox_completes_sdk_exchange_without_sending_code_to_phone(
    setup_link, monkeypatch, tmp_path, caplog, callback_target, recovery_journal  # noqa: F811
):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.WARNING, logger="httpx")
    callback = callback_target["uri"]
    issuer = "https://fixture.test/api/auth"
    config = tmp_path / "config"
    oauth_dir = config / "oauth"
    oauth_dir.mkdir(parents=True)
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(config))
    monkeypatch.setattr(mcp_integration, "get_config_directory", lambda: config)
    monkeypatch.delenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", raising=False)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: oauth_dir)
    saved = {}
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (saved.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: saved.__setitem__(key, value) or True)
    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    token_calls = []
    expected_challenge = []

    async def resource(_request):
        return JSONResponse({"resource": "https://fixture.test/mcp", "authorization_servers": [issuer]})

    async def metadata(_request):
        return JSONResponse(
            {
                "issuer": issuer,
                "authorization_endpoint": f"{issuer}/authorize",
                "token_endpoint": f"{issuer}/token",
                "registration_endpoint": f"{issuer}/register",
                "response_types_supported": ["code"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"],
                "authorization_response_iss_parameter_supported": True,
            }
        )

    async def register(request):
        body = await request.json()
        assert body["redirect_uris"] == [callback]
        return JSONResponse({**body, "client_id": "fixture", "token_endpoint_auth_method": "none"}, status_code=201)

    async def token(request):
        body = parse_qs((await request.body()).decode())
        assert body["code"] == ["fixture-private-code"]
        digest = hashlib.sha256(body["code_verifier"][0].encode()).digest()
        assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == expected_challenge[0]
        token_calls.append(body)
        return JSONResponse({"access_token": "fixture-private-token", "token_type": "Bearer", "expires_in": 3600})

    oauth_app = Starlette(
        routes=[
            Route("/.well-known/oauth-protected-resource/mcp", resource),
            Route("/.well-known/oauth-authorization-server/api/auth", metadata),
            Route("/api/auth/register", register, methods=["POST"]),
            Route("/api/auth/token", token, methods=["POST"]),
        ]
    )

    async def list_tools(_context, _params):
        return ListToolsResult(tools=[Tool(name="read", inputSchema={"type": "object"})])

    async def call_tool(_context, params):
        assert params.name == "read" and params.arguments == {}
        return CallToolResult(content=[TextContent(type="text", text="fixture-result")])

    mcp_server = Server("fixture", version="1", on_list_tools=list_tools, on_call_tool=call_tool)
    mcp_manager = StreamableHTTPSessionManager(app=mcp_server, stateless=True, json_response=True)

    async def dispatch(scope, receive, send):
        if scope["path"] == "/mcp":
            if dict(scope["headers"]).get(b"authorization") != b"Bearer fixture-private-token":
                return await JSONResponse(
                    {"error": "unauthorized"},
                    status_code=401,
                    headers={
                        "WWW-Authenticate": 'Bearer resource_metadata="https://fixture.test/.well-known/oauth-protected-resource/mcp"',
                    },
                )(scope, receive, send)
            return await mcp_manager.handle_request(scope, receive, send)
        return await oauth_app(scope, receive, send)

    def connection(*args, **kwargs):
        return MCPHttpConnection(*args, http_transport=httpx2.ASGITransport(app=dispatch), **kwargs)

    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": "https://fixture.test/mcp"}
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    rpc = RpcServer()
    image = "a" * 12
    register_state_handlers(rpc, local, daemon_image=image)

    class Bridge:
        async def call(self, name, params, timeout=None):
            response = await rpc.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": name, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert response["error"] is None
            return response["result"]

    state = RemoteStateService(Bridge(), daemon_image=image)
    daemon = SimpleNamespace(pid=os.getpid(), process_started_at=psutil.Process().create_time(),
                             _daemon_image=image, state=state)
    session = SimpleNamespace(state=state, daemon=daemon, _mcp_lock=asyncio.Lock())
    registry = {"agent": session}
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    mailbox = CallbackMailboxClient(callback, "T" * 43, transport=callback_target["transport"])
    broker = RemoteMCPAuthorizationBroker(callback, registry.get, mailbox=mailbox, journal=recovery_journal)
    phone_manager, _offer, _host, _phone, wire, _ = setup_link
    phone_manager.app.include_router(sessions.router)
    phone_manager.app.state.mcp_remote_authorization = broker
    path = "/sessions/agent/mcp/fixture/authorization"
    async with mailbox, mcp_manager.run():
        try:
            packet = await secure_phone(setup_link)
            phone_packets = []

            async def recorded_packet(**data):
                phone_packets.append(data)
                return await packet(**data)

            status, started = await _post(recorded_packet, path)
            assert status == 200 and started["status"] == "authorization_required" and started["transport"] == "remote"
            if recovery_journal is not None:
                assert len(recovery_journal.snapshot()) == 1
            retrieval = broker._attempts[started["attempt_id"]].mailbox_secret
            assert retrieval and retrieval not in json.dumps(started)
            query = parse_qs(urlsplit(started["authorization_url"]).query)
            assert query["redirect_uri"] == [callback]
            assert query["code_challenge_method"] == ["S256"]
            expected_challenge.append(query["code_challenge"][0])
            async with httpx.AsyncClient(**callback_target["browser"]) as browser:
                response = await browser.get(
                    "/callback", params={"state": query["state"][0], "iss": issuer, "code": "fixture-private-code"}
                )
                assert response.status_code == 200 and "fixture-private-code" not in response.text
            status_path = f"{path}/remote/{started['attempt_id']}/poll"
            assert await _post(recorded_packet, status_path) == (200, {"status": "connected"})
            if recovery_journal is not None:
                assert recovery_journal.snapshot() == []
            assert len(token_calls) == 1
            client = integration.server_connections["fixture"]
            assert [tool["name"] for tool in await client.list_tools()] == ["read"]
            tool_id = next(iter(integration.tool_registry))
            assert (await integration.call_mcp_tool(tool_id, {}))["content"][0]["text"] == "fixture-result"
            private = (
                "fixture-private-code",
                "fixture-private-token",
                query["state"][0],
                token_calls[0]["code_verifier"][0],
                retrieval,
            )
            assert all(value not in json.dumps(wire.sent) and value not in caplog.text for value in private)
            assert all(value not in json.dumps(phone_packets) for value in private)
        finally:
            await broker.close()
            await integration.shutdown()
