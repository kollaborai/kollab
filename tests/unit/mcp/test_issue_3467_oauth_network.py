"""The pinned transport carries a complete local OAuth and MCP exchange."""

import asyncio
import socket
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import uvicorn
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import ListToolsResult, Tool
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

import kollabor_agent.mcp_integration as integration_module
import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage

_WATCHDOG = 120  # Readiness comes from protocol events; this only bounds a stalled fixture.


@pytest.mark.asyncio
async def test_loopback_oauth_uses_network_boundary(monkeypatch, tmp_path):
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(128)
    listener.setblocking(False)
    base = f'http://127.0.0.1:{listener.getsockname()[1]}'
    seen = []

    async def resource(_request):
        seen.append('resource')
        return JSONResponse({'resource': base + '/mcp', 'authorization_servers': [base]})

    async def metadata(_request):
        seen.append('metadata')
        return JSONResponse({
            'issuer': base, 'authorization_endpoint': base + '/authorize',
            'token_endpoint': base + '/token', 'registration_endpoint': base + '/register',
            'response_types_supported': ['code'], 'code_challenge_methods_supported': ['S256'],
            'token_endpoint_auth_methods_supported': ['none'],
        })

    async def register(request):
        seen.append('register')
        return JSONResponse({**await request.json(), 'client_id': 'fixture', 'token_endpoint_auth_method': 'none'},
                            status_code=201)

    async def token(request):
        seen.append('token')
        form = parse_qs((await request.body()).decode())
        assert form['code'] == ['fixture-code'] and form['code_verifier']
        return JSONResponse({'access_token': 'fixture-token', 'token_type': 'Bearer', 'expires_in': 3600})

    auth_app = Starlette(routes=[
        Route('/.well-known/oauth-protected-resource/mcp', resource),
        Route('/.well-known/oauth-authorization-server', metadata),
        Route('/register', register, methods=['POST']),
        Route('/token', token, methods=['POST']),
    ])

    async def list_tools(_ctx, _params):
        return ListToolsResult(tools=[Tool(name='read', inputSchema={'type': 'object'})])

    manager = StreamableHTTPSessionManager(
        app=Server('protected', version='1', on_list_tools=list_tools), stateless=True, json_response=True
    )

    async def dispatch(scope, receive, send):
        if scope['path'] == '/mcp':
            if dict(scope['headers']).get(b'authorization') != b'Bearer fixture-token':
                return await JSONResponse(
                    {'error': 'unauthorized'}, status_code=401,
                    headers={
                        'WWW-Authenticate': f'Bearer resource_metadata="{base}/.well-known/'
                        'oauth-protected-resource/mcp"'
                    },
                )(scope, receive, send)
            return await manager.handle_request(scope, receive, send)
        return await auth_app(scope, receive, send)

    saved = {}
    monkeypatch.setattr(token_storage, '_get_oauth_dir', lambda: tmp_path / 'oauth')
    monkeypatch.setattr(storage_module, 'get_config_directory', lambda: tmp_path)
    monkeypatch.setattr(storage_module, 'read_credential_copies_checked',
                        lambda key, *, require_keyring=False: (True, (saved.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, 'write_inventory_checked',
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, '_keyring_set', lambda key, value: saved.__setitem__(key, value) or True)
    monkeypatch.setattr(integration_module.MCPIntegration, '_load_mcp_config', lambda self: None)
    monkeypatch.setattr('urllib.request.getproxies', lambda: {})
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers['protected'] = {'type': 'http', 'url': base + '/mcp'}
    server = uvicorn.Server(uvicorn.Config(dispatch, log_level='critical', lifespan='off'))
    async with manager.run():
        server_task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            attempt = await asyncio.wait_for(integration.begin_local_mcp_authorization('protected'), timeout=_WATCHDOG)
            query = parse_qs(urlsplit(attempt['authorization_url']).query)
            assert query['code_challenge_method'] == ['S256']
            task = integration._oauth_attempts[attempt['attempt_id']][2]
            redirect = urlsplit(query['redirect_uri'][0])
            reader, writer = await asyncio.open_connection(redirect.hostname, redirect.port)
            params = urlencode({'code': 'fixture-code', 'state': query['state'][0]})
            writer.write(f'GET {redirect.path}?{params} HTTP/1.1\r\nHost: {redirect.netloc}\r\n\r\n'.encode())
            await writer.drain()
            assert b'200 OK' in await reader.read()
            writer.close()
            await writer.wait_closed()
            await asyncio.wait_for(asyncio.shield(task), timeout=_WATCHDOG)
            assert integration.server_connections['protected'].initialized
            assert len(integration.tool_registry) == 1
            assert seen == ['resource', 'metadata', 'register', 'token']
        finally:
            await integration.shutdown()
            server.should_exit = True
            await asyncio.wait_for(server_task, timeout=_WATCHDOG)
