"""Regression coverage for WebUI compression and plugin snapshot cleanup."""

import json
import ipaddress

from fastapi import FastAPI
from fastapi.responses import Response
from fastapi.responses import StreamingResponse as StarletteStreamingResponse
from fastapi.testclient import TestClient
from httpx import ASGITransport
from kollabor_webui import server

from kollabor_plugins import packages
from kollabor_plugins.packages import files_sha256


def test_gzip_skips_event_stream_and_precompressed_assets(monkeypatch, tmp_path):
    selected = tmp_path / "frontend"
    assets = selected / "assets"
    assets.mkdir(parents=True)
    (selected / "index.html").write_text("entry")
    (assets / "bundle.gz").write_bytes(b"g" * 5000)
    (assets / "image.webp").write_bytes(b"w" * 5000)
    monkeypatch.setenv("KOLLAB_FRONTEND_DIST", str(selected))
    app = server.create_app()

    async def events():
        yield b"data: ready\n\n"

    app.add_api_route(
        "/events",
        lambda: StarletteStreamingResponse(events(), media_type="text/event-stream"),
    )
    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 12345)
    ) as client:
        events_response = client.get("/events", headers={"Accept-Encoding": "gzip"})
        gzip_asset = client.get("/assets/bundle.gz", headers={"Accept-Encoding": "gzip"})
        webp_asset = client.get("/assets/image.webp", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in events_response.headers
    assert "content-encoding" not in gzip_asset.headers
    assert "content-encoding" not in webp_asset.headers


def test_gzip_does_not_change_engine_proxy_vary_headers(monkeypatch):
    upstream = FastAPI()

    @upstream.get("/headers")
    async def headers():
        response = Response(content=b"ok")
        response.raw_headers.extend(
            [(b"vary", b"Accept"), (b"vary", b"Origin")]
        )
        return response

    monkeypatch.setattr(
        server,
        "interface_networks_for_hosts",
        lambda _hosts: (ipaddress.ip_network("127.0.0.0/8"),),
    )
    app = server.create_app(
        "http://engine",
        transport=ASGITransport(app=upstream),
        bind_hosts=["127.0.0.1"],
    )
    with TestClient(
        app, base_url="http://127.0.0.1:8080", client=("127.0.0.1", 12345)
    ) as client:
        response = client.get(
            "/engine/headers",
            headers={
                "Origin": "http://127.0.0.1:8080",
                "Accept-Encoding": "gzip",
            },
        )

    assert response.status_code == 200
    assert response.headers.get_list("vary") == ["Accept", "Origin"]


def test_installed_plugin_snapshot_has_response_and_error_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    home = tmp_path / ".kollab"
    root = home / "plugins" / "hello"
    dist = root / "web" / "dist"
    dist.mkdir(parents=True)
    (dist / "main.js").write_text("export default 1")
    digest = files_sha256(root)
    (home / "plugins.json").write_text(
        json.dumps({"plugins": {"hello": {"enabled": True, "files_sha256": digest}}, "dev": {}})
    )
    original_snapshot = packages.files_sha256_with_asset_snapshot
    snapshots = []

    def capture_snapshot(package_root, asset):
        digest_value, snapshot = original_snapshot(package_root, asset)
        snapshots.append(snapshot)
        return digest_value, snapshot

    monkeypatch.setattr(packages, "files_sha256_with_asset_snapshot", capture_snapshot)
    responses = []
    original_response = server.StreamingResponse

    def capture_response(*args, **kwargs):
        response = original_response(*args, **kwargs)
        responses.append(response)
        return response

    monkeypatch.setattr(server, "StreamingResponse", capture_response)
    with TestClient(
        server.create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 12345)
    ) as client:
        response = client.get("/plugins/hello/web/main.js")
    assert response.status_code == 200
    assert snapshots and snapshots[0].closed
    assert responses and responses[0].background is not None


def test_plugin_snapshot_closes_if_response_construction_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    home = tmp_path / ".kollab"
    root = home / "plugins" / "hello"
    dist = root / "web" / "dist"
    dist.mkdir(parents=True)
    (dist / "main.js").write_text("export default 1")
    digest = files_sha256(root)
    (home / "plugins.json").write_text(
        json.dumps({"plugins": {"hello": {"enabled": True, "files_sha256": digest}}, "dev": {}})
    )
    original_snapshot = packages.files_sha256_with_asset_snapshot
    snapshots = []

    def capture_snapshot(package_root, asset):
        digest_value, snapshot = original_snapshot(package_root, asset)
        snapshots.append(snapshot)
        return digest_value, snapshot

    monkeypatch.setattr(packages, "files_sha256_with_asset_snapshot", capture_snapshot)

    def fail_response(*_args, **_kwargs):
        raise RuntimeError("response construction failed")

    monkeypatch.setattr(server, "StreamingResponse", fail_response)
    with TestClient(
        server.create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 12345)
    ) as client:
        response = client.get("/plugins/hello/web/main.js")
    assert response.status_code == 404
    assert snapshots and snapshots[0].closed
