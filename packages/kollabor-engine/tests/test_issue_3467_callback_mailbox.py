"""Dedicated callback mailbox keeps OAuth responses short-lived and private."""

import asyncio
import base64
import hashlib
import logging
from types import SimpleNamespace

import httpx
import pytest
from kollabor_engine import mcp_callback_mailbox
from kollabor_engine.mcp_callback_mailbox import create_callback_app

SERVICE = "T" * 43
RETRIEVAL = "R" * 43
STATE = "S" * 43
AUTH = {"Authorization": f"Bearer {SERVICE}"}


async def mailbox_auth(client):
    response = await client.post("/v1/generation", json={}, headers=AUTH)
    assert response.status_code == 200
    return {**AUTH, "X-Kollab-Mailbox-Generation": response.json()["generation"]}


@pytest.fixture
def callback_app():
    now = [1000.0]
    return create_callback_app(SERVICE, clock=lambda: now[0], ttl=30, limit=2), now


@pytest.mark.asyncio
async def test_authorized_single_use_success_has_no_reflected_values(callback_app, caplog):
    app, _now = callback_app
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.WARNING, logger="httpx")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        auth = await mailbox_auth(client)
        body = {"state": STATE, "secret": RETRIEVAL}
        assert (await client.post("/v1/arm", json=body)).status_code == 401
        assert (await client.post("/v1/arm", json=body, headers=auth)).status_code == 201
        assert (await client.post("/v1/arm", json=body, headers=auth)).status_code == 409
        assert (await client.post("/v1/poll", json=body, headers=auth)).json() == {"status": "pending"}
        callback = await client.get(
            "/callback", params={"state": STATE, "code": "synthetic-code", "iss": "https://issuer.test"}
        )
        assert callback.status_code == 200
        assert callback.headers["cache-control"] == "no-store"
        assert callback.headers["referrer-policy"] == "no-referrer"
        assert "synthetic-code" not in callback.text and STATE not in callback.text
        assert "history.replaceState" in callback.text
        script = 'history.replaceState(null,"",location.pathname);'
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        assert f"'sha256-{digest}'" in callback.headers["content-security-policy"]
        assert "default-src 'none'" in callback.headers["content-security-policy"]
        wrong = {**body, "secret": "W" * 43}
        assert (await client.post("/v1/poll", json=wrong, headers=auth)).status_code == 404
        response = await client.post("/v1/poll", json=body, headers=auth)
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {
            "status": "complete",
            "state": STATE,
            "code": "synthetic-code",
            "issuer": "https://issuer.test",
            "error": None,
        }
        assert (await client.post("/v1/poll", json=body, headers=auth)).status_code == 404
        assert (await client.post("/v1/arm", json=body, headers=auth)).status_code == 409
        for secret in (SERVICE, RETRIEVAL, STATE, "synthetic-code"):
            assert secret not in caplog.text


@pytest.mark.asyncio
async def test_bad_or_duplicate_callback_does_not_consume_pending_attempt(callback_app):
    app, _now = callback_app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        auth = await mailbox_auth(client)
        body = {"state": STATE, "secret": RETRIEVAL}
        assert (await client.post("/v1/arm", json=body, headers=auth)).status_code == 201
        bad = await client.get(f"/callback?state={STATE}&code=synthetic-code&code=another")
        assert bad.status_code == 200 and "synthetic-code" not in bad.text
        assert (await client.post("/v1/poll", json=body, headers=auth)).json() == {"status": "pending"}
        await client.get(
            "/callback", params={"state": STATE, "error": "access_denied", "error_description": "private-detail"}
        )
        await client.get("/callback", params={"state": STATE, "code": "replacement"})
        result = (await client.post("/v1/poll", json=body, headers=auth)).json()
        assert result == {"status": "complete", "state": STATE, "code": None, "issuer": None, "error": "access_denied"}


@pytest.mark.asyncio
async def test_capacity_expiry_and_cancellation_fail_closed(callback_app):
    app, now = callback_app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        auth = await mailbox_auth(client)
        one = {"state": STATE, "secret": RETRIEVAL}
        two = {"state": "A" * 43, "secret": "B" * 43}
        three = {"state": "C" * 43, "secret": "D" * 43}
        assert (await client.post("/v1/arm", json=one, headers=auth)).status_code == 201
        assert (await client.post("/v1/arm", json=two, headers=auth)).status_code == 201
        assert (await client.post("/v1/arm", json=three, headers=auth)).status_code == 503
        assert (await client.post("/v1/cancel", json=one, headers=auth)).status_code == 200
        await client.get("/callback", params={"state": STATE, "code": "synthetic-code"})
        assert (await client.post("/v1/poll", json=one, headers=auth)).status_code == 404
        assert (await client.post("/v1/arm", json=one, headers=auth)).status_code == 409
        now[0] += 31
        assert (await client.post("/v1/poll", json=two, headers=auth)).status_code == 404
        assert (await client.post("/v1/arm", json=three, headers=auth)).status_code == 503


@pytest.mark.asyncio
async def test_service_refuses_invalid_credentials_and_ambiguous_api_bodies(callback_app):
    app, _now = callback_app
    with pytest.raises(ValueError):
        create_callback_app("short")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        auth = await mailbox_auth(client)
        invalid = await client.post("/v1/arm", content=b'{"state":"bad","state":"bad","secret":"secret"}', headers=auth)
        assert invalid.status_code == 400
        assert "secret" not in invalid.text
        oversized = await client.post("/v1/arm", content=b"x" * 40000, headers=auth)
        assert oversized.status_code == 413
        wrong = await client.post(
            "/v1/arm", json={"state": STATE, "secret": RETRIEVAL}, headers={"Authorization": "Bearer wrong"}
        )
        assert wrong.status_code == 401
        duplicate = await client.post(
            "/v1/arm",
            json={"state": STATE, "secret": RETRIEVAL},
            headers=[("Authorization", f"Bearer {SERVICE}"), ("Authorization", f"Bearer {SERVICE}")],
        )
        assert duplicate.status_code == 401
        assert (await client.post("/v1/arm", json={"state": STATE, "secret": STATE}, headers=auth)).status_code == 400
        assert (await client.post("/v1/arm", json={"state": STATE, "secret": SERVICE}, headers=auth)).status_code == 400
        assert (
            await client.post("/v1/arm", json={"state": SERVICE, "secret": RETRIEVAL}, headers=auth)
        ).status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "suffix",
    [
        "code=first&error=access_denied",
        "code=first&iss=https%3A%2F%2Fissuer.test&iss=https%3A%2F%2Fother.test",
        "code=%00",
        "error=",
        "code=" + "x" * 33000,
    ],
)
async def test_malformed_callback_leaves_mailbox_pending(callback_app, suffix):
    app, _now = callback_app
    body = {"state": STATE, "secret": RETRIEVAL}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        auth = await mailbox_auth(client)
        assert (await client.post("/v1/arm", json=body, headers=auth)).status_code == 201
        page = await client.get(f"/callback?state={STATE}&{suffix}")
        assert page.status_code == 200 and STATE not in page.text
        assert (await client.post("/v1/poll", json=body, headers=auth)).json() == {"status": "pending"}


@pytest.mark.asyncio
async def test_service_shutdown_discards_pending_code(callback_app):
    app, _now = callback_app
    body = {"state": STATE, "secret": RETRIEVAL}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        auth = await mailbox_auth(client)
        async with app.router.lifespan_context(app):
            assert (await client.post("/v1/arm", json=body, headers=auth)).status_code == 201
            await client.get("/callback", params={"state": STATE, "code": "synthetic-code"})
        assert (await client.post("/v1/poll", json=body, headers=auth)).status_code == 404


@pytest.mark.asyncio
async def test_concurrent_arm_and_poll_have_one_winner(callback_app):
    app, _now = callback_app
    body = {"state": STATE, "secret": RETRIEVAL}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        auth = await mailbox_auth(client)
        responses = await asyncio.gather(*(client.post("/v1/arm", json=body, headers=auth) for _ in range(2)))
        assert sorted(response.status_code for response in responses) == [201, 409]
        await client.get("/callback", params={"state": STATE, "code": "synthetic-code"})
        responses = await asyncio.gather(*(client.post("/v1/poll", json=body, headers=auth) for _ in range(2)))
        assert sorted(response.status_code for response in responses) == [200, 404]
        assert sum("synthetic-code" in response.text for response in responses) == 1


@pytest.mark.asyncio
async def test_expiry_discards_code_without_a_followup_request(monkeypatch):
    now = [1000.0]
    scheduled = []

    class Timer:
        def __init__(self, callback, args):
            self.callback, self.args, self.cancelled = callback, args, False

        def cancel(self):
            self.cancelled = True

    def call_later(_delay, callback, *args):
        timer = Timer(callback, args)
        scheduled.append(timer)
        return timer

    monkeypatch.setattr(
        mcp_callback_mailbox,
        "asyncio",
        SimpleNamespace(get_running_loop=lambda: SimpleNamespace(call_later=call_later)),
    )
    app = create_callback_app(SERVICE, clock=lambda: now[0], ttl=30)
    body = {"state": STATE, "secret": RETRIEVAL}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        auth = await mailbox_auth(client)
        assert (await client.post("/v1/arm", json=body, headers=auth)).status_code == 201
        await client.get("/callback", params={"state": STATE, "code": "synthetic-code"})
        timer = scheduled[0]
        entry = timer.args[1]
        assert entry.response["code"] == "synthetic-code"
        now[0] += 31
        timer.callback(*timer.args)
        assert entry.response is None and timer.cancelled
        assert (await client.post("/v1/poll", json=body, headers=auth)).status_code == 404
