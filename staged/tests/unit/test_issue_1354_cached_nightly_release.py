"""Cached nightly metadata remains intact (issue #1354)."""

import asyncio
import time

from kollabor.updates.version_check_service import ReleaseInfo, VersionCheckService


class _Config:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def get(self, key, default=None):
        return self.values.get(key, default)

    def save_key(self, key, value, **_kwargs):
        self.values[key] = value


def _nightly_release():
    version = "0.23.1.dev202611270900"
    return ReleaseInfo(
        version=version,
        tag_name=f"nightly-{version}",
        name=f"Nightly {version}",
        url=f"https://example.invalid/releases/tag/nightly-{version}",
        is_prerelease=True,
    )


def test_cached_nightly_keeps_its_tag_and_prerelease_flag(monkeypatch):
    config = _Config({"kollabor.updates.include_prereleases": True})
    service = VersionCheckService(config, "0.23.0")
    service.include_prereleases = True
    release = _nightly_release()

    async def fetch_latest(_self):
        return {
            "tag_name": release.tag_name,
            "name": release.name,
            "html_url": release.url,
            "prerelease": release.is_prerelease,
        }

    monkeypatch.setattr(VersionCheckService, "_fetch_latest_release", fetch_latest)
    fetched = asyncio.run(service.check_for_updates())
    cached = asyncio.run(service.check_for_updates())

    assert fetched == release
    assert cached == release
    assert config.values["kollabor.updates.cached_release_tag_name"] == release.tag_name
    assert config.values["kollabor.updates.cached_release_is_prerelease"] is True


def test_legacy_cache_without_release_metadata_uses_defaults():
    version = "0.23.1.dev202611270900"
    config = _Config(
        {
            "kollabor.updates.last_check_timestamp": int(time.time()),
            "kollabor.updates.cached_latest_version": version,
            "kollabor.updates.cached_include_prereleases": True,
            "kollabor.updates.include_prereleases": True,
        }
    )
    service = VersionCheckService(config, "0.23.0")
    service.include_prereleases = True

    cached = asyncio.run(service.check_for_updates())

    assert cached is not None
    assert cached.tag_name == f"v{version}"
    assert cached.is_prerelease is False
