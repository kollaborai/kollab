"""Rate-limit backoff and failed-request coalescing for update checks."""

import asyncio
import time

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from kollabor_engine.routes import update as update_routes

from kollabor.updates.version_check_service import VersionCheckService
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


class _Config:
    def get(self, _key, default=None):
        return default

    def save_key(self, _key, _value, **_kwargs):
        return True


class _StoredConfig(_Config):
    def __init__(self):
        self.values = {}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def save_key(self, key, value, **_kwargs):
        self.values[key] = value
        return True


class _RateLimitedResponse:
    status = 429
    headers = {"Retry-After": "120"}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None


class _RateLimitedSession:
    def get(self, _url):
        return _RateLimitedResponse()


@pytest.mark.asyncio
async def test_rate_limit_honors_retry_after():
    service = VersionCheckService(_Config(), __version__)
    service.session = _RateLimitedSession()
    before = time.monotonic()

    assert await service._fetch_latest_release() is None
    assert service._rate_limit_retry_until - before >= 119


@pytest.mark.asyncio
async def test_rate_limited_refresh_still_serves_fresh_current_cache(monkeypatch):
    service = VersionCheckService(_StoredConfig(), __version__)
    calls = 0

    async def current_then_rate_limited(self):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {
                "tag_name": f"v{__version__}",
                "name": f"Version {__version__}",
                "html_url": "https://example.invalid/current",
            }
        self._rate_limit_retry_until = time.monotonic() + 120
        return None

    monkeypatch.setattr(
        VersionCheckService, "_fetch_latest_release", current_then_rate_limited
    )

    assert (await service.check_status()).status == "current"
    failed_refresh = await service.check_status(force=True)
    page_load = await service.check_status()

    assert failed_refresh.status == "failed"
    assert failed_refresh.retry_reason == "rate_limit"
    assert failed_refresh.retry_after_seconds >= 119
    assert page_load.status == "current"
    assert calls == 2


@pytest.mark.asyncio
async def test_concurrent_failed_requests_share_one_lookup(monkeypatch):
    calls = 0
    started = asyncio.Event()
    release_lookup = asyncio.Event()

    async def fail(self):
        nonlocal calls
        calls += 1
        started.set()
        await release_lookup.wait()
        return None

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", fail)
    async with AsyncClient(
        transport=ASGITransport(app=_app()),
        base_url="http://127.0.0.1",
    ) as client:
        requests = [asyncio.create_task(client.get("/update/check")) for _ in range(3)]
        await asyncio.wait_for(started.wait(), timeout=2)
        await asyncio.sleep(0)
        release_lookup.set()
        responses = await asyncio.gather(*requests)

    assert calls == 1
    assert all(response.json()["status"] == "failed" for response in responses)


def test_disabled_setting_is_loaded_by_the_app(monkeypatch):
    async def fail_if_called(self):
        raise AssertionError("disabled update checks must not fetch releases")

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", fail_if_called)
    app = _app({"kollabor.updates.check_enabled": False})
    from fastapi.testclient import TestClient

    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as client:
        body = client.get("/update/check").json()

    assert body["status"] == "disabled"
    assert body["available"] is False


def test_unparseable_release_version_is_unknown_and_not_cached(monkeypatch):
    async def latest(self):
        return {
            "tag_name": "release-candidate",
            "name": "Candidate",
            "html_url": "https://example.invalid/candidate",
        }

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", latest)
    app = _app()
    from fastapi.testclient import TestClient

    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as client:
        body = client.get("/update/check").json()

    assert body["status"] == "failed"
    assert body["last_successful_check"] is None
    assert app.state.update_runtime.config.values == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("prerelease", ["false", None, 0])
async def test_malformed_prerelease_flag_is_unknown_and_not_cached(
    monkeypatch, prerelease
):
    config = _StoredConfig()

    async def latest(self):
        return {
            "tag_name": "v999.0.0",
            "name": "Stable release",
            "html_url": "https://example.invalid/stable",
            "prerelease": prerelease,
        }

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", latest)

    web_result = await VersionCheckService(config, __version__).check_status()

    assert web_result.status == "failed"
    assert config.values == {}

    desktop_config = _StoredConfig()
    desktop_service = VersionCheckService(desktop_config, __version__)
    assert await desktop_service.check_for_updates() is None
    assert desktop_config.values == {}


def test_filtered_prerelease_is_a_successful_current_result(monkeypatch):
    async def latest(self):
        return {
            "tag_name": f"v{__version__}-rc1",
            "name": "Release candidate",
            "html_url": "https://example.invalid/candidate",
            "prerelease": True,
        }

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", latest)
    app = _app()
    from fastapi.testclient import TestClient

    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as client:
        body = client.get("/update/check").json()

    assert body["status"] == "current"
    assert body["last_successful_check"]
    assert app.state.update_runtime.config.values["kollabor.updates.cached_release_is_prerelease"] is True


@pytest.mark.asyncio
async def test_filtered_prerelease_cache_uses_current_result_freshness(monkeypatch):
    config = _StoredConfig()
    config.values.update(
        {
            "kollabor.updates.last_check_timestamp": time.time() - 7200,
            "kollabor.updates.cached_latest_version": "2.0.0rc1",
            "kollabor.updates.cached_release_name": "Release candidate",
            "kollabor.updates.cached_release_url": "https://example.invalid/rc",
            "kollabor.updates.cached_release_is_prerelease": True,
        }
    )
    service = VersionCheckService(config, "1.0.0")
    calls = 0

    async def stable_current(self):
        nonlocal calls
        calls += 1
        return {
            "tag_name": "v1.0.0",
            "name": "Current stable release",
            "html_url": "https://example.invalid/stable",
        }

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", stable_current)

    result = await service.check_status()

    assert result.status == "current"
    assert calls == 1


@pytest.mark.asyncio
async def test_invalid_cached_prerelease_flag_is_refetched(monkeypatch):
    config = _StoredConfig()
    config.values.update(
        {
            "kollabor.updates.last_check_timestamp": time.time() - 60,
            "kollabor.updates.cached_latest_version": "999.0.0",
            "kollabor.updates.cached_release_name": "Stable release",
            "kollabor.updates.cached_release_url": "https://example.invalid/stable",
            "kollabor.updates.cached_release_is_prerelease": "false",
        }
    )
    service = VersionCheckService(config, __version__)
    calls = 0

    async def stable_release(self):
        nonlocal calls
        calls += 1
        return {
            "tag_name": "v999.0.0",
            "name": "Stable release",
            "html_url": "https://example.invalid/stable",
            "prerelease": False,
        }

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", stable_release)

    result = await service.check_status()

    assert result.status == "available"
    assert calls == 1
    assert config.values["kollabor.updates.cached_release_is_prerelease"] is False


@pytest.mark.asyncio
async def test_invalid_cached_prerelease_flag_does_not_hide_terminal_update(monkeypatch):
    config = _StoredConfig()
    config.values.update(
        {
            "kollabor.updates.last_check_timestamp": time.time() - 60,
            "kollabor.updates.cached_latest_version": "999.0.0",
            "kollabor.updates.cached_release_name": "Stable release",
            "kollabor.updates.cached_release_url": "https://example.invalid/stable",
            "kollabor.updates.cached_release_is_prerelease": "false",
        }
    )
    service = VersionCheckService(config, __version__)
    calls = 0

    async def stable_release(self):
        nonlocal calls
        calls += 1
        return {
            "tag_name": "v999.0.0",
            "name": "Stable release",
            "html_url": "https://example.invalid/stable",
            "prerelease": False,
        }

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", stable_release)

    release = await service.check_for_updates()

    assert release is not None
    assert release.version == "999.0.0"
    assert calls == 1


@pytest.mark.asyncio
async def test_forced_request_waiting_on_lookup_shares_its_result(monkeypatch):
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
    async with AsyncClient(
        transport=ASGITransport(app=_app()),
        base_url="http://127.0.0.1",
    ) as client:
        ordinary = asyncio.create_task(client.get("/update/check"))
        await asyncio.wait_for(started.wait(), timeout=2)
        forced = asyncio.create_task(client.get("/update/check?refresh=true"))
        await asyncio.sleep(0)
        release_lookup.set()
        responses = await asyncio.gather(ordinary, forced)

    assert calls == 1
    assert all(response.json()["status"] == "current" for response in responses)


def test_update_now_runs_the_updater_and_returns_its_result(monkeypatch):
    from types import SimpleNamespace

    calls = 0

    def update():
        nonlocal calls
        calls += 1
        return SimpleNamespace(success=True, changed=True, message="Updated.", method="pip")

    monkeypatch.setattr("kollabor.updates.run_auto_update", update)
    from fastapi.testclient import TestClient

    with TestClient(_app(), base_url="http://127.0.0.1", client=("10.0.0.7", 12345)) as client:
        response = client.post("/update/apply")

    assert response.status_code == 200
    assert response.json() == {"success": True, "changed": True, "message": "Updated.", "method": "pip"}
    assert calls == 1
