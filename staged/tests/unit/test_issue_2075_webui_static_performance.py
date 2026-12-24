"""Regression coverage for WebUI static asset request costs and caching."""

import json
from pathlib import Path

from fastapi.testclient import TestClient
from kollabor_webui import server

from kollabor_plugins.packages import files_sha256


def test_frontend_validation_runs_once_and_assets_are_compressed_and_immutable(
    monkeypatch, tmp_path
):
    selected = tmp_path / "frontend"
    assets = selected / "assets"
    assets.mkdir(parents=True)
    (selected / "index.html").write_text("<html>entry</html>")
    (assets / "app-deadbeef.js").write_text("const payload = '" + ("x" * 5000) + "';")
    monkeypatch.setenv("KOLLAB_FRONTEND_DIST", str(selected))
    original_rglob = Path.rglob
    scans = []

    def counted_rglob(path, pattern):
        if path == selected:
            scans.append(pattern)
        return original_rglob(path, pattern)

    monkeypatch.setattr(Path, "rglob", counted_rglob)
    with TestClient(
        server.create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 12345)
    ) as client:
        responses = [
            client.get("/assets/app-deadbeef.js", headers={"Accept-Encoding": "gzip"})
            for _ in range(10)
        ]
    assert len(scans) <= 1
    assert all(response.headers.get("content-encoding") == "gzip" for response in responses)
    assert all(
        response.headers.get("cache-control")
        == "public, max-age=31536000, immutable"
        for response in responses
    )


def test_spa_import_map_hash_is_cached_until_index_signature_changes(monkeypatch, tmp_path):
    selected = tmp_path / "frontend"
    selected.mkdir()
    index = selected / "index.html"
    index.write_text('<script type="importmap">{"imports":{"x":"/x.js"}}</script>')
    monkeypatch.setenv("KOLLAB_FRONTEND_DIST", str(selected))
    original_read_bytes = Path.read_bytes
    reads = []

    def counted_read_bytes(path):
        if path == index:
            reads.append(path)
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", counted_read_bytes)
    with TestClient(
        server.create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 12345)
    ) as client:
        first = client.get("/")
        second = client.get("/route")
    assert first.headers["content-security-policy"] == second.headers[
        "content-security-policy"
    ]
    assert len(reads) == 1


def test_installed_plugin_asset_honors_if_none_match(tmp_path, monkeypatch):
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
    with TestClient(
        server.create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 12345)
    ) as client:
        response = client.get(
            "/plugins/hello/web/main.js", headers={"If-None-Match": f'"{digest}"'}
        )
    assert response.status_code == 304
    assert response.content == b""
