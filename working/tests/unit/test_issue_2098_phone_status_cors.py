"""PhoneLink's status endpoint must be readable by the native mobile WebView (#2098)."""

import pytest
from aiohttp.test_utils import TestClient, TestServer

from plugins.hub import phone_portal, relay_service


@pytest.mark.asyncio
async def test_phone_status_allows_cross_origin_read_and_disables_caching(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<!doctype html><title>PhoneLink</title>")
    monkeypatch.setattr(phone_portal, "static_directory", lambda: tmp_path)
    app = relay_service.create_app(
        relay_service.RelayConfig("https://relay.example", "f" * 32, dev_in_memory=True)
    )
    async with TestClient(TestServer(app)) as client:
        response = await client.get("/relay/v1/phone/status")

    assert response.headers["Access-Control-Allow-Origin"] == "*"
    assert response.headers["Cache-Control"] == "no-store"
