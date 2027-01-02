"""The Web UI never serves its removed static interface as a fallback."""

from fastapi.testclient import TestClient
from kollabor_webui import server


def test_missing_frontend_never_serves_the_removed_interface(monkeypatch, tmp_path):
    monkeypatch.delenv("KOLLAB_FRONTEND_DIST", raising=False)
    monkeypatch.setattr(
        server, "SOURCE_ASSISTANT_STATIC_DIR", tmp_path / "frontend" / "dist"
    )
    monkeypatch.setattr(
        server, "ASSISTANT_STATIC_DIR", tmp_path / "static" / "assistant"
    )
    app = server.create_app()

    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 12345)
    ) as client:
        for path in ("/", "/app.js", "/assets/missing.js", "/missing-route"):
            response = client.get(path)
            assert response.status_code == 503, path
            assert response.json() == {
                "detail": "Web UI frontend is missing. Update or reinstall Kollab."
            }

    assert not any(route.path == "/app.js" for route in app.routes)


def test_current_frontend_remains_the_only_spa_and_asset_source(monkeypatch, tmp_path):
    frontend = tmp_path / "frontend"
    assets = frontend / "assets"
    assets.mkdir(parents=True)
    (frontend / "index.html").write_text("current assistant UI")
    (assets / "current.js").write_text("current frontend asset")
    monkeypatch.setenv("KOLLAB_FRONTEND_DIST", str(frontend))

    app = server.create_app()
    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 12345)
    ) as client:
        assert client.get("/").text == "current assistant UI"
        assert client.get("/route").text == "current assistant UI"
        assert client.get("/assets/current.js").text == "current frontend asset"
