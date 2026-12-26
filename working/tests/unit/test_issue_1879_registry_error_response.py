"""A registry error wrapped for the app picker still closes its response body (#1879)."""

import asyncio
import io
import urllib.error

from kollabor.apps import registry
from kollabor.apps.service import AppsService


def test_form_target_closes_http_error_response(monkeypatch):
    response = io.BytesIO(b"temporary registry response")
    error = urllib.error.HTTPError("https://registry.invalid", 503, "Busy", {}, response)

    async def fetch_server(*args):
        raise error

    monkeypatch.setattr(registry, "fetch_server", fetch_server)
    service = AppsService.__new__(AppsService)
    service.rows = lambda: []
    service.registry_get = lambda path: None

    try:
        asyncio.run(service.form_target("registry:vendor/server"))
    except ValueError:
        pass

    assert response.closed
