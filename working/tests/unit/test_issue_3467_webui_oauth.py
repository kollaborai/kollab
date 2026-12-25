"""Loopback OAuth setup must start from the same machine as the daemon."""

import ipaddress

import httpx
import kollabor_webui.server as webui_server
import pytest


@pytest.mark.asyncio
async def test_remote_webui_cannot_start_local_oauth(monkeypatch):
    networks = (
        ipaddress.ip_network("127.0.0.0/8"),
        ipaddress.ip_network("10.8.0.0/24"),
    )
    monkeypatch.setattr(
        webui_server, "interface_networks_for_hosts", lambda _: networks
    )
    calls = []
    engine = httpx.MockTransport(
        lambda request: (
            calls.append(request.url.path),
            httpx.Response(200, stream=httpx.ByteStream(b'{"status":"ok"}')),
        )[1]
    )
    app = webui_server.create_app(
        "http://127.0.0.1:7433", transport=engine, bind_hosts=["127.0.0.1", "10.8.0.1"]
    )
    async with app.router.lifespan_context(app):
        for client_ip, expected in [("10.8.0.2", 403), ("127.0.0.1", 200)]:
            transport = httpx.ASGITransport(app=app, client=(client_ip, 50000))
            async with httpx.AsyncClient(
                transport=transport, base_url="http://10.8.0.1:8080"
            ) as client:
                response = await client.post(
                    "/engine/sessions/s/mcp/server/%61uthorization",
                    headers={"Origin": "http://10.8.0.1:8080"},
                )
            assert response.status_code == expected
    assert calls == ["/sessions/s/mcp/server/authorization"]
