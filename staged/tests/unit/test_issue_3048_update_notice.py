"""The update notice's closed and put-off state is per computer and works from any device (issue 3048)."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from kollabor_engine import update_notice
from kollabor_engine.routes import update as update_routes

from kollabor.updates import VersionCheckService

LOCAL = ("127.0.0.1", 12345)
PHONE = ("10.0.0.7", 12345)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Point HOME at a scratch folder, and clear the overrides that would move the config folder elsewhere."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("KOLLAB_CONFIG_DIR", raising=False)
    monkeypatch.delenv("KOLLAB_RUNTIME_CHANNEL", raising=False)
    return tmp_path


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(update_routes.router)
    update_routes.attach_update_settings(app, None)
    return app


def _newer_release(monkeypatch):
    async def latest(self):
        return {"tag_name": "v99.0.0", "name": "Kollab 99", "html_url": "https://example.invalid/v99"}

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", latest)


def _notice(home):
    return home / ".kollab" / "update-notice.json"


def test_a_closed_release_is_reported_on_the_next_check_and_app(home, monkeypatch):
    _newer_release(monkeypatch)
    with TestClient(_app(), base_url="http://127.0.0.1", client=LOCAL) as client:
        posted = client.post("/update/dismiss", json={"version": "99.0.0"})
    assert posted.status_code == 200
    assert posted.json() == {"dismissed_version": "99.0.0"}
    assert _notice(home).is_file()

    # A new app instance (a new page load, or a restarted engine) still reports the close.
    with TestClient(_app(), base_url="http://127.0.0.1", client=LOCAL) as client:
        body = client.get("/update/check").json()
    assert body["available"] is True
    assert body["release"]["version"] == "99.0.0"
    assert body["dismissed_version"] == "99.0.0"


@pytest.mark.parametrize("peer", [PHONE, ("203.0.113.7", 12345)])
def test_a_phone_or_other_device_can_close_the_notice(home, monkeypatch, peer):
    # Parity with the computer: the phone reaches the same route through the relay (#3048).
    _newer_release(monkeypatch)
    with TestClient(_app(), base_url="http://127.0.0.1", client=peer) as client:
        response = client.post("/update/dismiss", json={"version": "99.0.0"})
    assert response.status_code == 200
    assert update_notice.notice_snapshot()[0] == "99.0.0"


def test_nothing_is_closed_until_the_user_closes_a_notice(home, monkeypatch):
    _newer_release(monkeypatch)
    with TestClient(_app(), base_url="http://127.0.0.1", client=LOCAL) as client:
        body = client.get("/update/check").json()
    assert body["dismissed_version"] is None
    assert body["snoozed_version"] is None


def test_the_notice_follows_the_config_folder_override(home, monkeypatch, tmp_path):
    _newer_release(monkeypatch)
    config_dir = tmp_path / "elsewhere"
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(config_dir))
    with TestClient(_app(), base_url="http://127.0.0.1", client=LOCAL) as client:
        posted = client.post("/update/dismiss", json={"version": "99.0.0"})
    assert posted.status_code == 200
    assert (config_dir / "update-notice.json").is_file()
    assert not _notice(home).exists()


def test_remind_later_reports_the_release_as_put_off_until_its_time_passes(home, monkeypatch):
    _newer_release(monkeypatch)
    with TestClient(_app(), base_url="http://127.0.0.1", client=PHONE) as client:
        posted = client.post("/update/remind-later", json={"version": "99.0.0"})
        assert posted.status_code == 200
        assert posted.json() == {"snoozed_version": "99.0.0"}
        body = client.get("/update/check").json()
    assert body["snoozed_version"] == "99.0.0"
    assert body["dismissed_version"] is None

    # A day and a minute later the same release is no longer put off.
    later = time.time() + update_notice.REMIND_LATER_SECONDS + 60
    assert update_notice.notice_snapshot(now=later) == (None, None, None)


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/update/dismiss", {"version": ""}),
        ("/update/dismiss", {"version": "../escape"}),
        ("/update/dismiss", {"version": "1.0\n2"}),
        ("/update/dismiss", {"version": None}),
        ("/update/dismiss", {}),
        ("/update/remind-later", {"version": "../escape"}),
    ],
)
def test_a_version_that_is_not_a_release_name_is_refused(home, monkeypatch, path, payload):
    _newer_release(monkeypatch)
    with TestClient(_app(), base_url="http://127.0.0.1", client=LOCAL) as client:
        response = client.post(path, json=payload)
    assert response.status_code == 400
    assert not _notice(home).exists()


def test_a_body_that_is_not_json_is_refused(home, monkeypatch):
    _newer_release(monkeypatch)
    with TestClient(_app(), base_url="http://127.0.0.1", client=LOCAL) as client:
        response = client.post("/update/dismiss", content="not json", headers={"Content-Type": "application/json"})
    assert response.status_code == 400


def test_deeply_nested_json_is_refused_without_a_server_error(home, monkeypatch):
    _newer_release(monkeypatch)
    with TestClient(_app(), base_url="http://127.0.0.1", client=LOCAL) as client:
        response = client.post("/update/dismiss", content="[" * 2000 + "]" * 2000)
    assert response.status_code == 400
    assert not _notice(home).exists()


def test_an_oversized_body_is_refused(home, monkeypatch):
    _newer_release(monkeypatch)
    padded = '{"version": "99.0.0", "pad": "' + "x" * 8000 + '"}'
    with TestClient(_app(), base_url="http://127.0.0.1", client=LOCAL) as client:
        response = client.post("/update/dismiss", content=padded, headers={"Content-Type": "application/json"})
    assert response.status_code == 413
    assert not _notice(home).exists()


def test_a_damaged_notice_file_reads_as_nothing_closed(home, monkeypatch):
    _newer_release(monkeypatch)
    _notice(home).parent.mkdir(parents=True, exist_ok=True)
    _notice(home).write_text("[" * 2000, encoding="utf-8")
    with TestClient(_app(), base_url="http://127.0.0.1", client=LOCAL) as client:
        response = client.get("/update/check")
    assert response.status_code == 200
    assert response.json()["dismissed_version"] is None


def test_simultaneous_closes_all_record_and_leave_a_valid_file(home):
    versions = [f"99.0.{n}" for n in range(200)]
    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(update_notice.dismiss, versions))
    recorded = update_notice.notice_snapshot()[0]
    assert recorded in versions
    assert not list(_notice(home).parent.glob(".update-notice.json.*"))


def test_a_close_and_a_remind_at_once_keep_both(home):
    with ThreadPoolExecutor(max_workers=2) as pool:
        closing = pool.submit(update_notice.dismiss, "99.0.0")
        putting_off = pool.submit(update_notice.remind_later, "99.1.0")
        closing.result()
        putting_off.result()
    closed, put_off, _until = update_notice.notice_snapshot()
    assert closed == "99.0.0"
    assert put_off == "99.1.0"
