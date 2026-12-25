"""A delayed mailbox arm must not outlive confirmed cleanup."""

import hashlib

import httpx
import httpx2
import pytest
from kollabor_engine.mcp_callback_mailbox import create_callback_app
from kollabor_engine.mcp_callback_mailbox_client import CallbackMailboxClient, CallbackMailboxError

SERVICE = "T" * 43
AUTH = {"Authorization": f"Bearer {SERVICE}"}


def digest(state):
    return hashlib.sha256(state.encode("ascii")).hexdigest()


@pytest.mark.asyncio
async def test_abandon_fences_delayed_arm_after_expiry():
    now = [1000.0]
    app = create_callback_app(SERVICE, clock=lambda: now[0], ttl=30, limit=2)
    state, secret = "S" * 43, "R" * 43
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        generation = (await client.post("/v1/generation", json={}, headers=AUTH)).json()["generation"]
        auth = {**AUTH, "X-Kollab-Mailbox-Generation": generation}
        assert (await client.post("/v1/abandon", json={"state_digest": digest(state)}, headers=auth)).status_code == 200
        now[0] += 300
        assert (await client.post("/v1/arm", json={"state": state, "secret": secret}, headers=auth)).status_code == 409
        assert (await client.post("/v1/abandon", json={"state_digest": digest(state)}, headers=auth)).status_code == 200


@pytest.mark.asyncio
async def test_expired_attempt_keeps_fence_and_capacity_until_service_stops():
    now = [1000.0]
    app = create_callback_app(SERVICE, clock=lambda: now[0], ttl=30, limit=1)
    first = {"state": "S" * 43, "secret": "R" * 43}
    second = {"state": "A" * 43, "secret": "B" * 43}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        generation = (await client.post("/v1/generation", json={}, headers=AUTH)).json()["generation"]
        auth = {**AUTH, "X-Kollab-Mailbox-Generation": generation}
        assert (await client.post("/v1/arm", json=first, headers=auth)).status_code == 201
        now[0] += 300
        assert (await client.post("/v1/poll", json=first, headers=auth)).status_code == 404
        assert (await client.post("/v1/arm", json=first, headers=auth)).status_code == 409
        assert (await client.post("/v1/arm", json=second, headers=auth)).status_code == 503


@pytest.mark.asyncio
async def test_service_restart_rejects_old_generation_for_cleanup_and_arm():
    first_app, second_app = create_callback_app(SERVICE), create_callback_app(SERVICE)
    async with (
        httpx.AsyncClient(transport=httpx.ASGITransport(app=first_app), base_url="https://callback.test") as first,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=second_app), base_url="https://callback.test") as second,
    ):
        first_generation = (await first.post("/v1/generation", json={}, headers=AUTH)).json()["generation"]
        second_generation = (await second.post("/v1/generation", json={}, headers=AUTH)).json()["generation"]
        assert first_generation != second_generation
        old_headers = {**AUTH, "X-Kollab-Mailbox-Generation": first_generation}
        state = "S" * 43
        abandoned = {"state_digest": digest(state)}
        delayed = {"state": state, "secret": "R" * 43}
        assert (await first.post("/v1/abandon", json=abandoned, headers=old_headers)).status_code == 200
        assert (await second.post("/v1/abandon", json=abandoned, headers=old_headers)).status_code == 409
        assert (await second.post("/v1/arm", json=delayed, headers=old_headers)).status_code == 409


@pytest.mark.asyncio
async def test_client_pins_service_generation_across_restart():
    first_app, second_app = create_callback_app(SERVICE), create_callback_app(SERVICE)

    class RestartableTransport(httpx2.AsyncBaseTransport):
        def __init__(self):
            self.first = httpx2.ASGITransport(app=first_app)
            self.second = httpx2.ASGITransport(app=second_app)
            self.current = self.first

        async def handle_async_request(self, request):
            return await self.current.handle_async_request(request)

        async def aclose(self):
            await self.first.aclose()
            await self.second.aclose()

    transport = RestartableTransport()
    state = "S" * 43
    async with CallbackMailboxClient("https://callback.test/callback", SERVICE, transport=transport) as mailbox:
        first_generation = await mailbox.service_generation()
        await mailbox.arm(state, "R" * 43)
        transport.current = transport.second
        assert await mailbox.service_generation() == first_generation
        with pytest.raises(CallbackMailboxError):
            await mailbox.abandon_digest(digest(state))
        with pytest.raises(CallbackMailboxError):
            await mailbox.arm("A" * 43, "B" * 43)


@pytest.mark.asyncio
async def test_service_requires_authenticated_single_generation_header():
    app = create_callback_app(SERVICE)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://callback.test") as client:
        assert (await client.post("/v1/generation", json={})).status_code == 401
        response = await client.post("/v1/generation", json={}, headers=AUTH)
        generation = response.json()["generation"]
        assert response.headers["x-kollab-mailbox-generation"] == generation
        payload = {"state": "S" * 43, "secret": "R" * 43}
        assert (await client.post("/v1/arm", json=payload, headers=AUTH)).status_code == 409
        duplicate = [
            ("Authorization", f"Bearer {SERVICE}"),
            ("X-Kollab-Mailbox-Generation", generation),
            ("X-Kollab-Mailbox-Generation", generation),
        ]
        assert (await client.post("/v1/arm", json=payload, headers=duplicate)).status_code == 409
        assert (await client.post(
            "/v1/arm", json=payload, headers={**AUTH, "X-Kollab-Mailbox-Generation": generation}
        )).status_code == 201


@pytest.mark.asyncio
@pytest.mark.parametrize("generation_response", [
    httpx2.Response(404, json={"error": "missing"}),
    httpx2.Response(200, json={"generation": "G" * 43}),
    httpx2.Response(200, json={"generation": "G" * 43}, headers={"X-Kollab-Mailbox-Generation": "H" * 43}),
])
async def test_client_rejects_unverified_generation_before_sending_arm(generation_response):
    requested = []

    def handle(request):
        requested.append(request.url.path)
        return generation_response

    async with CallbackMailboxClient(
        "https://callback.test/callback", SERVICE, transport=httpx2.MockTransport(handle)
    ) as mailbox:
        with pytest.raises(CallbackMailboxError):
            await mailbox.arm("S" * 43, "R" * 43)
    assert requested == ["/v1/generation"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reply_generation", [None, "H" * 43])
async def test_client_rejects_unverified_cleanup_acknowledgement(reply_generation):
    generation = "G" * 43

    def handle(request):
        if request.url.path == "/v1/generation":
            return httpx2.Response(200, json={"generation": generation},
                                   headers={"X-Kollab-Mailbox-Generation": generation})
        headers = {} if reply_generation is None else {"X-Kollab-Mailbox-Generation": reply_generation}
        return httpx2.Response(200, json={"status": "abandoned"}, headers=headers)

    async with CallbackMailboxClient(
        "https://callback.test/callback", SERVICE, transport=httpx2.MockTransport(handle)
    ) as mailbox:
        with pytest.raises(CallbackMailboxError):
            await mailbox.abandon_digest(digest("S" * 43))
