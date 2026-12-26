"""Client secrets are accepted only from the computer hosting Kollab."""

import ipaddress

import httpx
import kollabor_webui.server as webui_server
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp
from kollabor_engine.session_context import SESSION_READ_CONTEXT_SCOPE_KEY


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path", [
    ("PUT", "/engine/mcp/servers/docs/client-registration"),
    ("PUT", "/engine/mcp/servers/docs/../docs/client-registration"),
    ("PUT", "/engine/mcp/servers/docs/%63lient-registration"),
    ("POST", "/engine/mcp/servers/docs/forget-authorization"),
    ("POST", "/engine/mcp/servers/docs/../docs/forget-authorization"),
    ("POST", "/engine/mcp/servers/docs/%66orget-authorization"),
])
async def test_remote_webui_blocks_registration_before_forwarding(monkeypatch, method, path):
    calls = []
    monkeypatch.setattr(webui_server, "interface_networks_for_hosts", lambda _hosts: (
        ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("10.8.0.0/24"),
    ))
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"{}"

    engine = httpx.MockTransport(
        lambda request: calls.append(request.url.path) or httpx.Response(200, stream=Stream())
    )
    app = webui_server.create_app("http://127.0.0.1:7433", transport=engine, bind_hosts=["127.0.0.1", "10.8.0.1"])
    transport = httpx.ASGITransport(app=app, client=("10.8.0.2", 50000))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://10.8.0.1:8080") as client:
            response = await client.request(method, path, json={"client_secret": "fixture-secret"}, headers={
                "Origin": "http://10.8.0.1:8080",
            })
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    assert "fixture-secret" not in response.text
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["remote", "phone", "remote-header"])
@pytest.mark.parametrize("method,path", [
    ("PUT", "/mcp/servers/docs/client-registration"),
    ("POST", "/mcp/servers/docs/forget-authorization"),
])
async def test_engine_rejects_registration_from_remote_devices(source, method, path, monkeypatch):
    monkeypatch.setenv("KOLLAB_MCP_FORGET_EXPERIMENTAL", "1")
    app = FastAPI()
    app.include_router(mcp.router)

    async def dispatch(scope, receive, send):
        if source == "phone":
            scope["state"] = {SESSION_READ_CONTEXT_SCOPE_KEY: object()}
        await app(scope, receive, send)

    address = "10.8.0.2" if source == "remote" else "127.0.0.1"
    headers = {"x-kollab-plugin-remote": "1"} if source == "remote-header" else {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=dispatch, client=(address, 1234)),
                                 base_url="http://engine") as client:
        response = await client.request(method, path, json={"client_secret": "fixture-secret"}, headers=headers)
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    assert "fixture-secret" not in response.text


@pytest.mark.asyncio
async def test_local_webui_forwards_registration(monkeypatch):
    calls = []

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"{}"

    monkeypatch.setattr(webui_server, "interface_networks_for_hosts", lambda _hosts: (
        ipaddress.ip_network("127.0.0.0/8"),
    ))
    engine = httpx.MockTransport(
        lambda request: calls.append(request.url.path) or httpx.Response(200, stream=Stream())
    )
    app = webui_server.create_app("http://127.0.0.1:7433", transport=engine, bind_hosts=["127.0.0.1"])
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8080") as client:
            response = await client.put("/engine/mcp/servers/docs/client-registration", json={}, headers={
                "Origin": "http://127.0.0.1:8080",
            })
    assert response.status_code == 200
    assert calls == ["/mcp/servers/docs/client-registration"]
