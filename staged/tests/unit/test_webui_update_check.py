"""The engine's update routes report truthful update-check states and bounds lookups."""

import asyncio

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from kollabor_engine.routes import update as update_routes

from kollabor.updates import VersionCheckService
from kollabor.version import __version__


def _app(settings=None) -> FastAPI:
    """The engine's update routes on their own, the way the engine mounts them."""
    app = FastAPI()
    app.include_router(update_routes.router)
    update_routes.attach_update_settings(app, settings)
    return app



@pytest.fixture(autouse=True)
def _scratch_home(tmp_path, monkeypatch):
    """The update-notice read lives under the config folder; keep it off the real ~/.kollab (issue 3048)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("KOLLAB_CONFIG_DIR", raising=False)
    monkeypatch.delenv("KOLLAB_RUNTIME_CHANNEL", raising=False)


def test_update_check_reports_a_newer_release(monkeypatch):
    async def latest(self):
        return {"tag_name": "v99.0.0", "name": "Kollab 99", "html_url": "https://example.invalid/v99"}

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", latest)
    with TestClient(
        _app(),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 12345),
    ) as client:
        response = client.get("/update/check")
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is True
    assert body["release"]["version"] == "99.0.0"
    assert body["status"] == "available"


def test_update_check_reports_current_after_a_successful_lookup(monkeypatch):
    async def latest(self):
        return {"tag_name": f"v{__version__}", "name": "Current", "html_url": "https://example.invalid/current"}

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", latest)
    with TestClient(_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as client:
        body = client.get("/update/check").json()

    assert body["status"] == "current"
    assert body["available"] is False
    assert body["last_successful_check"]


@pytest.mark.parametrize("release_data", [None, {"tag_name": "not-a-version"}])
def test_update_check_reports_unknown_when_release_lookup_fails(monkeypatch, release_data):
    async def latest(self):
        return release_data

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", latest)
    with TestClient(_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as client:
        body = client.get("/update/check").json()

    assert body["status"] == "failed"
    assert body["available"] is False
    assert body["last_successful_check"] is None


def test_update_check_reports_disabled_separately(monkeypatch):
    async def latest(self):
        raise AssertionError("disabled update checks must not fetch releases")

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", latest)
    app = _app({"kollabor.updates.check_enabled": False})
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as client:
        body = client.get("/update/check").json()

    assert body["status"] == "disabled"
    assert body["available"] is False


@pytest.mark.asyncio
async def test_concurrent_update_check_requests_share_one_release_lookup(monkeypatch):
    calls = 0
    started = asyncio.Event()
    release_lookup = asyncio.Event()

    async def latest(self):
        nonlocal calls
        calls += 1
        started.set()
        await release_lookup.wait()
        return {"tag_name": f"v{__version__}", "name": "Current", "html_url": "https://example.invalid/current"}

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", latest)
    app = _app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
        requests = [asyncio.create_task(client.get("/update/check")) for _ in range(3)]
        await asyncio.wait_for(started.wait(), timeout=2)
        await asyncio.sleep(0)
        release_lookup.set()
        responses = await asyncio.gather(*requests)

    assert calls == 1
    assert all(response.json()["status"] == "current" for response in responses)


@pytest.mark.asyncio
async def test_timeout_is_unknown_and_next_check_recovers(monkeypatch):
    calls = 0

    async def latest(self):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("release lookup timed out")
        return {"tag_name": f"v{__version__}", "name": "Current", "html_url": "https://example.invalid/current"}

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", latest)
    app = _app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
        failed = (await client.get("/update/check")).json()
        app.state.update_runtime.service._retry_until = 0
        recovered = (await client.get("/update/check?refresh=true")).json()

    assert failed["status"] == "failed"
    assert recovered["status"] == "current"
    assert recovered["last_successful_check"]


@pytest.mark.asyncio
async def test_forced_retry_respects_transient_failure_cooldown(monkeypatch):
    calls = 0

    async def fail(self):
        nonlocal calls
        calls += 1
        return None

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", fail)
    app = _app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
        first = await client.get("/update/check")
        retry = await client.get("/update/check?refresh=true")

    assert first.json()["status"] == "failed"
    assert retry.json()["status"] == "failed"
    assert retry.json()["retry_after_seconds"] > 0
    assert calls == 1


@pytest.mark.asyncio
async def test_repeated_forced_successful_checks_share_the_fresh_result(monkeypatch):
    calls = 0

    async def latest(self):
        nonlocal calls
        calls += 1
        return {"tag_name": f"v{__version__}", "name": "Current", "html_url": "https://example.invalid/current"}

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", latest)
    app = _app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
        first = await client.get("/update/check?refresh=true")
        second = await client.get("/update/check?refresh=true")

    assert first.json()["status"] == "current"
    assert second.json()["status"] == "current"
    assert calls == 1
