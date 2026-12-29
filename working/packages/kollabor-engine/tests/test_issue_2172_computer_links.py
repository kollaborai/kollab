"""The phone can ask its computer to open only computer-local web addresses."""

from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from kollabor_engine.server import create_app


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "http://localhost:3000/a", "https://child.localhost:443/",
    "http://127.0.0.1/", "http://127.255.2.3:8080/",
    "http://0.0.0.0:3000/", "http://[::]:3000/", "https://[::1]:3000/",
])
async def test_opens_computer_addresses(monkeypatch, url):
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    with patch("webbrowser.open", return_value=True) as opened:
        async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
            response = await client.post("/open-on-computer", json={"url": url})
    assert response.status_code == 200
    opened.assert_called_once_with(url)


@pytest.mark.asyncio
async def test_opens_browser_loopback_ipv4_shorthand(monkeypatch):
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    url = "http://127.1:3000/"
    with patch("webbrowser.open", return_value=True) as opened:
        async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
            response = await client.post("/open-on-computer", json={"url": url})
    assert response.status_code == 200
    opened.assert_called_once_with(url)


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "https://example.com", "http://192.168.1.2/", "file:///tmp/a",
    "http://localhost.example.com/", "http://localhost@evil.test/",
    "http://128.0.0.1/", "http://[::2]/", "", "http://localhost:bad/",
])
async def test_refuses_other_addresses(monkeypatch, url):
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    with patch("webbrowser.open") as opened:
        async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
            response = await client.post("/open-on-computer", json={"url": url})
    assert response.status_code in (400, 422)
    opened.assert_not_called()


@pytest.mark.asyncio
async def test_browser_failure_is_reported(monkeypatch):
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    with patch("webbrowser.open", return_value=False):
        async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
            response = await client.post("/open-on-computer", json={"url": "http://localhost:3000/"})
    assert response.status_code >= 500
