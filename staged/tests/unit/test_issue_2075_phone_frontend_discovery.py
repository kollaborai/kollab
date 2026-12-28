"""The phone app still resolves the selected WebUI frontend."""

from kollabor_engine.phone_link import app_directory


def test_phone_app_uses_explicit_frontend_dist(tmp_path, monkeypatch):
    root = tmp_path / "frontend"
    app = root / "phonelink" / "app"
    app.mkdir(parents=True)
    (root / "index.html").write_text("entry")
    (app / "phone-app.js.gz").write_bytes(b"asset")
    monkeypatch.setenv("KOLLAB_FRONTEND_DIST", str(root))

    assert app_directory() == app
