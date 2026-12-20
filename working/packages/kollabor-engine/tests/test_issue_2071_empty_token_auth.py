"""Security regressions for engine token validation and storage (#2071)."""

import os
import stat

import kollabor_engine.auth as auth
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from kollabor_engine.routes import code, hub_ws
from kollabor_engine.server import create_app
from starlette.websockets import WebSocketDisconnect


@pytest.fixture(autouse=True)
def no_auth_bypass(monkeypatch):
    monkeypatch.delenv("KOLLAB_ENGINE_BYPASS_AUTH", raising=False)
    monkeypatch.setattr(auth, "_current_token", "")


def test_empty_disk_token_never_authenticates(monkeypatch, tmp_path):
    token_file = tmp_path / "engine.token"
    token_file.write_text("")
    monkeypatch.setattr(auth, "_token_file", lambda: token_file)

    assert auth.validate_token("") is False


def test_http_empty_and_non_ascii_bearer_tokens_are_unauthorized(monkeypatch, tmp_path):
    token_file = tmp_path / "engine.token"
    token_file.write_text("")
    monkeypatch.setattr(auth, "_token_file", lambda: token_file)
    app = create_app()

    with TestClient(app) as client:
        empty = client.get("/sessions", headers={"Authorization": "Bearer "})
        non_ascii = client.get(
            "/sessions", headers=[(b"authorization", b"Bearer caf\xc3\xa9")]
        )

    assert empty.status_code == 401
    assert non_ascii.status_code == 401
    assert auth.validate_token("café") is False


def test_hub_and_terminal_websockets_reject_empty_token(monkeypatch, tmp_path):
    token_file = tmp_path / "engine.token"
    token_file.write_text("")
    monkeypatch.setattr(auth, "_token_file", lambda: token_file)
    app = FastAPI()
    app.include_router(hub_ws.router)
    app.include_router(code.router)

    with TestClient(app) as client:
        with client.websocket_connect("/ws/hub/feed") as ws:
            with pytest.raises(WebSocketDisconnect) as hub_error:
                ws.receive_text()
        assert hub_error.value.code == 1008
        with client.websocket_connect("/sessions/s/code/terminal") as ws:
            ws.send_json({"type": "auth", "token": ""})
            with pytest.raises(WebSocketDisconnect) as terminal_error:
                ws.receive_text()
        assert terminal_error.value.code == 4401


def test_token_creation_is_private_and_replaces_symlink_without_following(
    monkeypatch, tmp_path
):
    token_file = tmp_path / "engine.token"
    target = tmp_path / "outside"
    target.write_text("untouched")
    token_file.symlink_to(target)
    monkeypatch.setattr(auth, "_token_file", lambda: token_file)

    token = auth.generate_token()

    assert token_file.is_file()
    assert not token_file.is_symlink()
    assert token_file.read_text() == token
    assert target.read_text() == "untouched"
    assert stat.S_IMODE(token_file.stat().st_mode) == 0o600


def test_token_validation_handles_file_disappearing_after_stat(monkeypatch, tmp_path):
    token_file = tmp_path / "engine.token"
    token_file.write_text("valid")
    monkeypatch.setattr(auth, "_token_file", lambda: token_file)
    original_read_bytes = type(token_file).read_bytes

    def disappear(_path):
        raise FileNotFoundError

    monkeypatch.setattr(type(token_file), "read_bytes", disappear)

    assert auth.validate_token("invalid") is False

    monkeypatch.setattr(type(token_file), "read_bytes", original_read_bytes)
    assert os.path.exists(token_file)


def test_invalid_tokens_reuse_disk_token_until_file_metadata_changes(
    monkeypatch, tmp_path
):
    token_file = tmp_path / "engine.token"
    token_file.write_text("valid")
    monkeypatch.setattr(auth, "_token_file", lambda: token_file)
    original_read_bytes = type(token_file).read_bytes
    reads = 0

    def count_reads(path):
        nonlocal reads
        reads += 1
        return original_read_bytes(path)

    monkeypatch.setattr(type(token_file), "read_bytes", count_reads)

    assert auth.validate_token("invalid-one") is False
    assert auth.validate_token("invalid-two") is False
    assert reads == 1


def test_token_rotation_invalidates_cache_when_size_and_mtime_are_preserved(
    monkeypatch, tmp_path
):
    token_file = tmp_path / "engine.token"
    token_file.write_text("token-one")
    monkeypatch.setattr(auth, "_token_file", lambda: token_file)
    monkeypatch.setattr(auth, "_disk_token_cache_key", None)
    monkeypatch.setattr(auth, "_disk_token_cache_value", "")

    assert auth.validate_token("token-one") is True
    original = token_file.stat()
    token_file.write_text("token-two")
    os.utime(token_file, ns=(original.st_atime_ns, original.st_mtime_ns))

    assert auth.validate_token("token-one") is False
    assert auth.validate_token("token-two") is True
