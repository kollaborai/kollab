"""An open page must be able to refresh a snoozed update notice at its deadline."""

import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
from kollabor_engine.routes import update as update_routes


def test_update_check_returns_the_snooze_deadline(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("KOLLAB_CONFIG_DIR", raising=False)
    monkeypatch.delenv("KOLLAB_RUNTIME_CHANNEL", raising=False)
    app = FastAPI()
    app.include_router(update_routes.router)
    update_routes.attach_update_settings(app, {"kollabor.updates.check_enabled": False})

    with TestClient(app) as client:
        assert client.post("/update/remind-later", json={"version": "99.0.0"}).status_code == 200
        result = client.get("/update/check").json()

    assert result["snoozed_version"] == "99.0.0"
    assert result["snoozed_until"] > time.time()
