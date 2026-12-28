"""The web UI saves a plugin's granted secret through the engine, never sees it again (#2590)."""

import json

import pytest
from fastapi.testclient import TestClient
from kollabor_engine.server import create_app

from kollabor_ai.profile_manager import _keyring_get, _keyring_set
from kollabor_plugins.packages import files_sha256


@pytest.fixture
def client(tmp_path, monkeypatch):
    import asyncio

    from kollabor_engine import auth

    from kollabor_plugins import services

    async def idle_supervisor():
        await asyncio.Event().wait()

    monkeypatch.setattr(services, "supervise_services", idle_supervisor)
    monkeypatch.setattr(auth, "_token_file", lambda: tmp_path / "absent-engine-token")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    home = tmp_path / ".kollab"
    root = home / "plugins" / "demo"
    root.mkdir(parents=True)
    (root / "kollab-plugin.json").write_text(json.dumps({"id": "demo"}))
    record = {"enabled": True, "granted": ["secret:DEMO_TOKEN"], "files_sha256": files_sha256(root)}
    (home / "plugins.json").write_text(json.dumps({"plugins": {"demo": record}, "dev": {}}))
    with TestClient(create_app()) as test_client:
        yield test_client


def test_lists_granted_secrets_without_values(client):
    response = client.get("/plugins/demo/secrets")
    assert response.status_code == 200
    assert response.json() == [{"name": "DEMO_TOKEN", "saved": False}]
    _keyring_set("\x1fplugin:demo:DEMO_TOKEN", "test-value-not-real")
    assert client.get("/plugins/demo/secrets").json() == [{"name": "DEMO_TOKEN", "saved": True}]
    assert "test-value-not-real" not in client.get("/plugins/demo/secrets").text


def test_saves_into_the_plugins_own_slot_and_returns_no_value(client):
    response = client.put("/plugins/demo/secrets/DEMO_TOKEN", json={"value": "test-value-not-real"})
    assert response.status_code == 200
    assert "test-value-not-real" not in response.text
    assert _keyring_get("\x1fplugin:demo:DEMO_TOKEN") == "test-value-not-real"
    assert _keyring_get("DEMO_TOKEN") is None


def test_replaces_a_saved_value(client):
    _keyring_set("\x1fplugin:demo:DEMO_TOKEN", "old")
    assert client.put("/plugins/demo/secrets/DEMO_TOKEN", json={"value": "new"}).status_code == 200
    assert _keyring_get("\x1fplugin:demo:DEMO_TOKEN") == "new"


@pytest.mark.parametrize("name", ["OTHER_TOKEN", "bad name"])
def test_refuses_a_name_not_granted(client, name):
    response = client.put(f"/plugins/demo/secrets/{name}", json={"value": "x"})
    assert response.status_code in {404, 422}
    assert _keyring_get(f"\x1fplugin:demo:{name}") is None


def test_refuses_an_empty_value(client):
    assert client.put("/plugins/demo/secrets/DEMO_TOKEN", json={"value": ""}).status_code == 422
    assert _keyring_get("\x1fplugin:demo:DEMO_TOKEN") is None


def test_unknown_plugin_is_404(client):
    assert client.get("/plugins/nope/secrets").status_code == 404
    assert client.put("/plugins/nope/secrets/DEMO_TOKEN", json={"value": "x"}).status_code == 404
