"""A fake session in one test must not affect a later sidebar request."""

from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from kollabor_engine.server import create_app, get_session_registry


def test_a_fake_session_can_be_left_in_the_registry():
    get_session_registry()["fake-2276"] = SimpleNamespace()


@pytest.mark.asyncio
async def test_sidebar_round_trip_after_another_test(no_real_hidden_agents):
    entry = {"key": "offline", "label": "Lapis", "detail": ""}
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
        assert (await client.get("/sidebar/hidden")).json() == {"hidden": []}
        assert (await client.post("/sidebar/hide", json=entry)).json() == {"hidden": [entry]}
        assert (await client.post("/sidebar/unhide", json={"all": True})).json() == {"hidden": []}
        assert (await client.get("/sidebar/hidden")).json() == {"hidden": []}
