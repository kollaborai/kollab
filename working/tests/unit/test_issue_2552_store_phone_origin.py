"""The phone socket accepts only relay and native store-app origins."""

import aiohttp
import pytest
from aiohttp.test_utils import TestClient, TestServer

from plugins.hub import relay_service


@pytest.mark.asyncio
async def test_phone_socket_allows_native_store_origins_only():
    app = relay_service.create_app(
        relay_service.RelayConfig("https://relay.example", "f" * 32, dev_in_memory=True)
    )
    async with TestClient(TestServer(app)) as client:
        for origin in ("tauri://localhost", "http://tauri.localhost"):
            socket = await client.ws_connect(
                "/relay/v1/phone/ws", headers={"Origin": origin}
            )
            challenge = await socket.receive_json()
            assert challenge["origin"] == "https://relay.example"
            await socket.close()

        for origin in ("https://other.example", "http://localhost", ""):
            with pytest.raises(aiohttp.WSServerHandshakeError) as caught:
                await client.ws_connect("/relay/v1/phone/ws", headers={"Origin": origin})
            assert caught.value.status == 403
