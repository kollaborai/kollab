"""WebSocket proxy behavior and security boundary regressions for #2073."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import socket

import kollabor_webui.server as webui_server
import pytest
import uvicorn
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import serve as ws_serve
from websockets.exceptions import ConnectionClosed, InvalidStatus

ORIGIN = "http://127.0.0.1"
NETWORKS = (ipaddress.ip_network("127.0.0.0/8"),)


async def run_uvicorn(app):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    sock.setblocking(False)
    port = sock.getsockname()[1]
    config = uvicorn.Config(app, log_level="critical", lifespan="on")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(sockets=[sock]))
    while not server.started:
        await asyncio.sleep(0.01)
    return server, task, port


@pytest.mark.asyncio
async def test_terminal_websocket_proxies_text_binary_close_and_negotiated_protocol(monkeypatch):
    monkeypatch.setattr(webui_server, "interface_networks_for_hosts", lambda _hosts: NETWORKS)
    upstream_seen = asyncio.Event()
    upstream_frames = []

    async def upstream_handler(websocket):
        upstream_seen.set()
        assert websocket.request.headers.get("Authorization") == "Bearer local-token"
        assert websocket.request.headers.get("X-Kollab-Plugin-Remote") is None
        assert websocket.subprotocol == "terminal-v1"
        upstream_frames.append(await websocket.recv())
        upstream_frames.append(await websocket.recv())
        await websocket.send("upstream text")
        await websocket.send(b"upstream bytes")
        await websocket.close(code=4321, reason="upstream done")

    async with ws_serve(upstream_handler, "127.0.0.1", 0, subprotocols=["terminal-v1"]) as upstream:
        upstream_port = upstream.sockets[0].getsockname()[1]
        app = webui_server.create_app(
            f"http://127.0.0.1:{upstream_port}", bind_hosts=["127.0.0.1"]
        )
        server, task, port = await run_uvicorn(app)
        try:
            async with ws_connect(
                f"ws://127.0.0.1:{port}/engine/sessions/s1/code/terminal",
                origin=f"{ORIGIN}:{port}",
                additional_headers={"Authorization": "Bearer local-token"},
                subprotocols=["terminal-v1"],
            ) as client:
                assert client.subprotocol == "terminal-v1"
                await client.send("client text")
                await client.send(b"client bytes")
                assert await client.recv() == "upstream text"
                assert await client.recv() == b"upstream bytes"
                with pytest.raises(Exception) as closed:
                    await client.recv()
                assert getattr(closed.value, "rcvd", None).code == 4321
                assert getattr(closed.value, "rcvd", None).reason == "upstream done"
            assert upstream_seen.is_set()
            assert upstream_frames == ["client text", b"client bytes"]
        finally:
            server.should_exit = True
            await task


@pytest.mark.asyncio
async def test_remote_websocket_boundary_refuses_before_upstream_and_cannot_spoof_plugin_marker(monkeypatch):
    monkeypatch.setattr(webui_server, "interface_networks_for_hosts", lambda _hosts: NETWORKS)
    monkeypatch.setattr(webui_server, "_is_local", lambda _request: False)
    upstream_paths = []
    upstream_headers = []

    async def upstream_handler(websocket):
        upstream_paths.append(websocket.request.path)
        upstream_headers.append(websocket.request.headers)
        try:
            message = await websocket.recv()
            await websocket.send(message)
        except ConnectionClosed:
            pass

    async with ws_serve(upstream_handler, "127.0.0.1", 0) as upstream:
        upstream_port = upstream.sockets[0].getsockname()[1]
        app = webui_server.create_app(
            f"http://127.0.0.1:{upstream_port}", bind_hosts=["127.0.0.1"]
        )
        server, task, port = await run_uvicorn(app)
        try:
            base = f"ws://127.0.0.1:{port}/engine"
            safe_origin = f"{ORIGIN}:{port}"
            for path, headers in (
                ("/sessions/s1/code/terminal", {"Origin": "http://203.0.113.42"}),
                ("/sessions/s1/code/terminal", {}),
                ("/sessions/s1/code/terminal", {"Origin": safe_origin, "X-Forwarded-For": "10.0.0.2"}),
                ("/plugins/jobs/job-1", {"Origin": safe_origin}),
                ("/phonelink/session", {"Origin": safe_origin}),
            ):
                with pytest.raises(InvalidStatus):
                    await ws_connect(
                        base + path,
                        origin=headers.pop("Origin", None),
                        additional_headers=headers,
                    )
            assert upstream_paths == []

            for path, spoofed in (
                ("/ws/hub/feed", None),
                ("/plugins/demo/api/socket", "0"),
            ):
                async with ws_connect(
                    base + path,
                    origin=safe_origin,
                    additional_headers=(
                        {"X-Kollab-Plugin-Remote": spoofed} if spoofed is not None else None
                    ),
                ) as client:
                    await client.send("round trip")
                    assert await client.recv() == "round trip"
            assert [header.get("X-Kollab-Plugin-Remote") for header in upstream_headers] == [None, "1"]
        finally:
            server.should_exit = True
            await task


@pytest.mark.asyncio
async def test_client_close_code_and_reason_reach_upstream(monkeypatch):
    monkeypatch.setattr(webui_server, "interface_networks_for_hosts", lambda _hosts: NETWORKS)
    observed_close = asyncio.get_running_loop().create_future()

    async def upstream_handler(websocket):
        try:
            await websocket.recv()
        except ConnectionClosed as exc:
            if not observed_close.done():
                observed_close.set_result((exc.rcvd.code, exc.rcvd.reason))

    async with ws_serve(upstream_handler, "127.0.0.1", 0) as upstream:
        upstream_port = upstream.sockets[0].getsockname()[1]
        app = webui_server.create_app(
            f"http://127.0.0.1:{upstream_port}", bind_hosts=["127.0.0.1"]
        )
        server, task, port = await run_uvicorn(app)
        try:
            async with ws_connect(
                f"ws://127.0.0.1:{port}/engine/ws/hub/feed",
                origin=f"{ORIGIN}:{port}",
            ) as client:
                await client.close(code=4322, reason="client done")
            assert await asyncio.wait_for(observed_close, timeout=2) == (4322, "client done")
        finally:
            server.should_exit = True
            await task


@pytest.mark.asyncio
async def test_client_outside_configured_network_is_refused_before_upstream(monkeypatch):
    monkeypatch.setattr(
        webui_server,
        "interface_networks_for_hosts",
        lambda _hosts: (ipaddress.ip_network("10.8.0.0/24"),),
    )
    upstream_connections = 0

    async def upstream_handler(_websocket):
        nonlocal upstream_connections
        upstream_connections += 1

    async with ws_serve(upstream_handler, "127.0.0.1", 0) as upstream:
        upstream_port = upstream.sockets[0].getsockname()[1]
        app = webui_server.create_app(
            f"http://127.0.0.1:{upstream_port}", bind_hosts=["127.0.0.1"]
        )
        server, task, port = await run_uvicorn(app)
        try:
            with pytest.raises(InvalidStatus):
                await ws_connect(
                    f"ws://127.0.0.1:{port}/engine/ws/hub/feed",
                    origin=f"{ORIGIN}:{port}",
                )
            assert upstream_connections == 0
        finally:
            server.should_exit = True
            await task


@contextlib.asynccontextmanager
async def proxied(monkeypatch, upstream_handler):
    """The web UI as it is served, in front of a real local engine socket."""
    from kollabor_webui import build_uvicorn_config

    monkeypatch.setattr(webui_server, "interface_networks_for_hosts", lambda _hosts: NETWORKS)
    async with ws_serve(upstream_handler, "127.0.0.1", 0, max_size=None) as upstream:
        app = webui_server.create_app(
            f"http://127.0.0.1:{upstream.sockets[0].getsockname()[1]}", bind_hosts=["127.0.0.1"]
        )
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        sock.setblocking(False)
        port = sock.getsockname()[1]
        server = uvicorn.Server(build_uvicorn_config(app))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started:
            await asyncio.sleep(0.01)
        try:
            yield f"ws://127.0.0.1:{port}/engine/ws/hub/feed", f"{ORIGIN}:{port}"
        finally:
            server.should_exit = True
            await task


@pytest.mark.asyncio
async def test_a_frame_the_engine_allows_passes_both_ways(monkeypatch):
    async def echo(websocket):
        await websocket.send(await websocket.recv())

    frame = "x" * (3 * 1024 * 1024)
    async with proxied(monkeypatch, echo) as (url, origin):
        async with ws_connect(url, origin=origin, max_size=None) as client:
            await client.send(frame)
            assert await client.recv() == frame


@pytest.mark.asyncio
async def test_a_proxy_in_the_environment_does_not_get_the_engine_connection(monkeypatch):
    for name in ("http_proxy", "https_proxy", "all_proxy", "ws_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
        monkeypatch.setenv(name.upper(), "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)

    async def hello(websocket):
        await websocket.send("hello")

    async with proxied(monkeypatch, hello) as (url, origin):
        async with ws_connect(url, origin=origin, proxy=None) as client:
            assert await client.recv() == "hello"


@pytest.mark.asyncio
async def test_a_client_that_leaves_while_the_engine_sends_ends_both_sides_quietly(
    monkeypatch, caplog
):
    engine_side_ended = asyncio.Event()

    async def flood(websocket):
        try:
            while True:
                await websocket.send("y" * 65536)
        except ConnectionClosed:
            engine_side_ended.set()

    with caplog.at_level(logging.ERROR):
        async with proxied(monkeypatch, flood) as (url, origin):
            for _ in range(5):
                engine_side_ended.clear()
                client = await ws_connect(url, origin=origin)
                await client.recv()
                client.transport.abort()
                async with asyncio.timeout(5):
                    await engine_side_ended.wait()
    assert [record.getMessage() for record in caplog.records] == []


@pytest.mark.asyncio
async def test_a_plain_close_without_a_code_reaches_the_engine_as_normal(monkeypatch):
    closed = asyncio.get_running_loop().create_future()

    async def wait(websocket):
        try:
            await websocket.recv()
        except ConnectionClosed as exc:
            closed.set_result(exc.rcvd.code)

    async with proxied(monkeypatch, wait) as (url, origin):
        client = await ws_connect(url, origin=origin)
        # A browser's socket.close() sends a close frame without a code.
        client.protocol.send_close()
        client.transport.write(b"".join(client.protocol.data_to_send()))
        assert await asyncio.wait_for(closed, timeout=5) == 1000
