"""Review pairing stays isolated from ordinary PhoneLink approval."""

import json
import logging

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from kollabor_engine.phone_link import PhoneLink
from kollabor_engine.routes.phonelink import router
from nacl.signing import SigningKey


@pytest_asyncio.fixture
async def link(monkeypatch, tmp_path):
    app = FastAPI()
    monkeypatch.setattr("kollabor_engine.phone_link.get_token", lambda: "host")
    manager = PhoneLink(app, tmp_path / "phones", review_token="review-secret")

    async def network():
        return {"origin": "https://relay.example", "network": "relay.example", "device": "review"}

    async def ready(_origin):
        return True

    manager.network = network
    manager.directory_ready = ready
    app.state.phone_link = manager
    app.include_router(router)
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 8765))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        try:
            yield manager, client
        finally:
            await manager.close()


@pytest.mark.asyncio
async def test_token_unset_normal_invite_stays_pending(link):
    manager, _ = link
    manager.review_token = ""
    offer = await manager.offer("Phone")
    manager.clients[offer["id"]]._peers["a" * 64] = "b" * 32

    status = await manager.status()

    assert status["phones"][0]["linked"] is False
    assert status["phones"][0]["pending"]


@pytest.mark.asyncio
async def test_review_invite_auto_approves_only_its_phone(link):
    manager, client = link
    response = await client.post("/phonelink/review-invite", json={"token": "review-secret"})
    assert response.status_code == 200
    review = response.json()
    again = await client.post("/phonelink/review-invite", json={"token": "review-secret"})
    assert again.json()["id"] == review["id"]
    assert review["expires_at"] > 4_000_000_000
    review_key = SigningKey.generate().verify_key.encode().hex()
    manager.clients[review["id"]]._peers[review_key] = "b" * 32

    await manager.status()

    assert manager.records[review["id"]]["key"] == review_key
    ordinary = await manager.offer("Ordinary")
    ordinary_key = SigningKey.generate().verify_key.encode().hex()
    manager.clients[ordinary["id"]]._peers[ordinary_key] = "d" * 32
    status = await manager.status()
    phone = next(row for row in status["phones"] if row["id"] == ordinary["id"])
    assert not phone["linked"]
    assert phone["pending"]


@pytest.mark.asyncio
@pytest.mark.parametrize("provided", ["wrong", ""])
async def test_wrong_or_empty_token_cannot_get_review_invite(link, provided):
    _, client = link

    response = await client.post("/phonelink/review-invite", json={"token": provided})

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_review_token_is_absent_from_routes_and_logs(link, caplog):
    manager, client = link
    caplog.set_level(logging.DEBUG)
    response = await client.post("/phonelink/review-invite", json={"token": "review-secret"})
    assert response.status_code == 200
    status = await client.get("/phonelink")
    events = await client.get("/phonelink/events")
    serialized = json.dumps([response.json(), status.json(), events.json()])

    assert "review-secret" not in serialized
    assert "review-secret" not in caplog.text
    assert "review-secret" not in json.dumps(manager.records)
