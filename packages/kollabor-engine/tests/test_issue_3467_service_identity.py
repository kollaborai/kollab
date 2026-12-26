"""Recovery identity changes with the service origin, credential or instance."""

import httpx2
import pytest
from kollabor_engine.mcp_callback_mailbox import create_callback_app
from kollabor_engine.mcp_callback_mailbox_client import CallbackMailboxClient

SECRET = "T" * 43


@pytest.mark.asyncio
async def test_identity_binds_origin_credential_and_generation():
    app = create_callback_app(SECRET)
    first = CallbackMailboxClient("https://one.example/callback", SECRET, transport=httpx2.ASGITransport(app=app))
    second = CallbackMailboxClient("https://one.example/callback", SECRET, transport=httpx2.ASGITransport(app=app))
    other_origin = CallbackMailboxClient(
        "https://two.example/callback", SECRET, transport=httpx2.ASGITransport(app=app)
    )
    other_service = create_callback_app(SECRET)
    restarted = CallbackMailboxClient(
        "https://one.example/callback", SECRET, transport=httpx2.ASGITransport(app=other_service)
    )
    other_secret = "R" * 43
    other_credential = CallbackMailboxClient(
        "https://one.example/callback", other_secret,
        transport=httpx2.ASGITransport(app=create_callback_app(other_secret)),
    )
    clients = (first, second, other_origin, restarted, other_credential)
    try:
        identities = [await client.service_identity() for client in clients]
        assert identities[0] == identities[1]
        assert len(set(identities)) == 4
        assert all(len(value) == 64 and SECRET not in value and other_secret not in value for value in identities)
    finally:
        for client in clients:
            await client.aclose()


@pytest.mark.asyncio
async def test_identity_changes_when_only_credential_changes():
    generation = "G" * 43

    def handle(_request):
        return httpx2.Response(200, json={"generation": generation},
                               headers={"X-Kollab-Mailbox-Generation": generation})

    first = CallbackMailboxClient("https://one.example/callback", SECRET, transport=httpx2.MockTransport(handle))
    second = CallbackMailboxClient("https://one.example/callback", "R" * 43, transport=httpx2.MockTransport(handle))
    try:
        assert await first.service_identity() != await second.service_identity()
    finally:
        await first.aclose()
        await second.aclose()
