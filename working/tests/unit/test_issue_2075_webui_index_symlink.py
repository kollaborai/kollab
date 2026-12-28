"""The SPA entrypoint stays confined to its validated frontend directory."""

from fastapi.testclient import TestClient
from kollabor_webui import server


def test_spa_route_does_not_serve_index_symlink_created_after_startup(
    tmp_path, monkeypatch
):
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    index = frontend / "index.html"
    index.write_text("safe entrypoint")
    outside = tmp_path / "outside.html"
    outside.write_text("outside-marker")
    monkeypatch.setenv("KOLLAB_FRONTEND_DIST", str(frontend))
    app = server.create_app()

    index.unlink()
    index.symlink_to(outside)

    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 12345)
    ) as client:
        response = client.get("/")

    assert response.status_code == 404
    assert "outside-marker" not in response.text
