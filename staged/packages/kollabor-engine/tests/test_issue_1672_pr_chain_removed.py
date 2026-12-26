"""The built-in PR Chain routes are no longer part of the engine (#1672)."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine.server import create_app  # type: ignore[import-not-found]


@pytest_asyncio.fixture
async def client(monkeypatch):
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as ac:
        yield ac


@pytest.mark.asyncio
async def test_pr_chain_routes_are_not_registered(client):
    assert (await client.get("/pr-chain")).status_code == 404
    assert (await client.get("/pr-chain/pr/1")).status_code == 404
    assert (await client.get("/pr-chain/issue/1")).status_code == 404
