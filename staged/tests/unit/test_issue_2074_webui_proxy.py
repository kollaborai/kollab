"""WebUI engine proxy timeouts, ACL ordering, streaming, and header fidelity (#2074)."""

from __future__ import annotations

import asyncio
import ipaddress
import threading

import httpx
import kollabor_webui.server as webui_server
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import Response
from httpx import ASGITransport, AsyncClient

NETWORKS = (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("10.0.0.0/8"))
ORIGIN = "http://localhost:8080"


def make_app(monkeypatch, upstream=None, *, engine_url="http://engine", transport=None):
    monkeypatch.setattr(webui_server, "interface_networks_for_hosts", lambda _hosts: NETWORKS)
    monkeypatch.setattr("kollabor_engine.auth.read_token_from_disk", lambda: "test-token")
    return webui_server.create_app(
        engine_url,
        transport=transport or ASGITransport(app=upstream),
        bind_hosts=["127.0.0.1"],
    )


async def request(app, method, path, *, client_ip="127.0.0.1", **kwargs):
    transport = ASGITransport(app=app, client=(client_ip, 50000), raise_app_exceptions=False)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=transport, base_url=ORIGIN) as client:
            return await client.request(method, path, **kwargs)


@pytest.mark.asyncio
async def test_config_survives_non_json_version_and_bounds_stalled_probe(monkeypatch):
    upstream = FastAPI()
    @upstream.get("/version")
    async def version():
        return Response("not json", media_type="text/plain")

    app = make_app(monkeypatch, upstream)
    response = await request(app, "GET", "/api/config", headers={"Origin": ORIGIN})
    assert response.status_code == 200
    assert response.json()["engine_version"] == ""

    class StallingVersionTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            assert request.extensions["timeout"]["read"] == 2.0
            raise httpx.ReadTimeout("version probe stalled", request=request)

    stalled_app = make_app(monkeypatch, transport=StallingVersionTransport())
    response = await request(
        stalled_app, "GET", "/api/config", headers={"Origin": ORIGIN}
    )
    assert response.status_code == 200
    assert response.json()["engine_version"] == ""


@pytest.mark.asyncio
async def test_config_token_read_does_not_block_event_loop(monkeypatch):
    loop = asyncio.get_running_loop()
    loop_progress = threading.Event()
    read_finished_after_loop_progress = []

    def blocking_token_read():
        loop.call_soon_threadsafe(loop_progress.set)
        # The timeout prevents a regression from hanging the test if this runs inline.
        read_finished_after_loop_progress.append(loop_progress.wait(timeout=2))
        return "test-token"

    app = make_app(monkeypatch)
    monkeypatch.setattr(
        "kollabor_engine.auth.read_token_from_disk", blocking_token_read
    )
    response = await request(app, "GET", "/api/config", headers={"Origin": ORIGIN})

    assert response.status_code == 200
    assert read_finished_after_loop_progress == [True]


@pytest.mark.asyncio
async def test_remote_phone_link_upload_is_denied_without_consuming_body(monkeypatch):
    upstream = FastAPI()
    consumed = False

    @upstream.api_route("/{path:path}", methods=["GET", "POST", "HEAD"])
    async def engine(_path: str):
        return {"unexpected": True}

    app = make_app(monkeypatch, upstream)

    async def body():
        nonlocal consumed
        consumed = True
        yield b"sensitive upload"

    response = await request(
        app, "POST", "/engine/phonelink/session", client_ip="10.0.0.5",
        headers={"Origin": ORIGIN}, content=body(),
    )
    assert response.status_code == 403
    assert not consumed


@pytest.mark.asyncio
async def test_proxy_streams_request_body_and_accepts_head(monkeypatch):
    upstream = FastAPI()
    received = []

    @upstream.post("/upload")
    async def upload(request: Request):
        async for chunk in request.stream():
            received.append(chunk)
        return {"size": sum(map(len, received))}

    @upstream.head("/head")
    async def head():
        return Response(status_code=204)

    app = make_app(monkeypatch, upstream)
    response = await request(
        app, "POST", "/engine/upload", headers={"Origin": ORIGIN}, content=b"abc"
    )
    head_response = await request(app, "HEAD", "/engine/head", headers={"Origin": ORIGIN})
    assert response.status_code == 200 and response.json() == {"size": 3}
    assert received == [b"abc", b""]
    assert head_response.status_code == 204


@pytest.mark.asyncio
async def test_proxy_preserves_duplicate_headers_and_strips_connection_tokens(monkeypatch):
    upstream = FastAPI()

    @upstream.get("/headers")
    async def headers():
        response = Response(content=b"ok")
        response.raw_headers.extend(
            [
                (b"vary", b"Accept"),
                (b"vary", b"Origin"),
                (b"link", b"</a>; rel=next"),
                (b"link", b"</b>; rel=prev"),
                (b"set-cookie", b"a=1"),
                (b"set-cookie", b"b=2"),
                (b"connection", b"x-hop"),
                (b"x-hop", b"private"),
            ]
        )
        return response

    app = make_app(monkeypatch, upstream)
    response = await request(app, "GET", "/engine/headers", headers={"Origin": ORIGIN})
    assert response.status_code == 200
    assert response.headers.get_list("vary") == ["Accept", "Origin"]
    assert response.headers.get_list("link") == ["</a>; rel=next", "</b>; rel=prev"]
    assert response.headers.get_list("set-cookie") == ["a=1", "b=2"]
    assert "connection" not in response.headers and "x-hop" not in response.headers


def test_client_is_allocated_in_lifespan_and_versions_are_cached(monkeypatch):
    from importlib import metadata

    original_client = AsyncClient
    created = []
    version_calls = []
    original_version = metadata.version

    def create_client(*args, **kwargs):
        client = original_client(*args, **kwargs)
        created.append(client)
        return client

    def read_version(name):
        version_calls.append(name)
        return original_version(name)

    monkeypatch.setattr(webui_server, "interface_networks_for_hosts", lambda _hosts: NETWORKS)
    monkeypatch.setattr(webui_server.httpx, "AsyncClient", create_client)
    monkeypatch.setattr(metadata, "version", read_version)
    app = webui_server.create_app("http://engine", bind_hosts=["127.0.0.1"])
    assert created == []
    assert sorted(version_calls) == ["kollab", "kollabor-webui"]

    async def exercise_lifespan():
        async with app.router.lifespan_context(app):
            assert len(created) == 1
            assert not created[0].is_closed
            assert app.state.engine is created[0]
        assert created[0].is_closed

    asyncio.run(exercise_lifespan())
