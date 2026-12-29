"""A sealed notification goes over the computer's own relay connection (#3534)."""

import asyncio
import json
import secrets

import httpx
import pytest
import pytest_asyncio
from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from kollabor_engine.phone_link import PhoneLink
from kollabor_engine.session_context import current_phone

from plugins.hub import relay_service
from plugins.hub.push_sender import PushConfig
from plugins.hub.relay_client import CONTROL_TIMEOUT, RelayClient
from tests.unit.test_phone_link import secure_phone, setup_link  # noqa: F401  (a fixture)

NOTE = {"platform": "ios", "token": "a" * 64, "sealed": "c2VhbGVk", "replace": "b" * 32}


@pytest_asyncio.fixture
async def relay(tmp_path):
    client = RelayClient(tmp_path / "workspace", state_dir=tmp_path / "state")
    client._state = "online"
    client.sent = []

    async def send_frame(frame):
        client.sent.append(frame)

    client._send_frame = send_frame
    yield client


async def answered(relay, *frames):
    """Push the note, let the relay say ``frames``, and return what push makes of it."""
    push = asyncio.create_task(relay.push(**NOTE))
    while not relay.sent:
        await asyncio.sleep(0)
    for frame in frames:
        await relay._apply_frame({"id": relay.sent[-1]["id"], **frame})
    return await asyncio.wait_for(push, timeout=5)


@pytest.mark.asyncio
@pytest.mark.parametrize("result", ["sent", "gone", "limited", "unavailable", "failed"])
async def test_the_relays_answer_comes_back(relay, result):
    assert await answered(relay, {"type": "push_result", "result": result}) == result
    [frame] = relay.sent
    assert frame == {"type": "push", "id": frame["id"], **NOTE}
    assert len(frame["id"]) == 32


@pytest.mark.asyncio
async def test_an_answer_to_another_note_is_not_this_ones(relay):
    late = {"type": "push_result", "id": "0" * 32, "result": "gone"}
    assert await answered(relay, late, {"type": "push_result", "result": "sent"}) == "sent"


@pytest.mark.asyncio
async def test_no_answer_and_no_connection_are_busy(relay, monkeypatch):
    waits = []

    async def give_up(future, timeout):
        waits.append(timeout)
        raise TimeoutError

    monkeypatch.setattr("plugins.hub.relay_client.asyncio.wait_for", give_up)
    assert await relay.push(**NOTE) == "busy"
    assert waits == [CONTROL_TIMEOUT + 5]  # the relay itself gives Apple and Google ten seconds
    relay._state = "offline"
    assert await relay.push(**NOTE) == "busy"
    assert len(relay.sent) == 1


@pytest.mark.asyncio
async def test_a_note_reaches_apple_through_the_real_relay(tmp_path):
    """The computer's half and the relay's half (#3535) speak the same frames. Only Apple is played."""
    asked, answer = [], [200]

    def apple(request):
        asked.append((request.url.path, json.loads(request.content)))
        return httpx.Response(answer[0], json={} if answer[0] == 200 else {"reason": "Unregistered"})

    origin, key = "https://relay.example", ec.generate_private_key(ec.SECP256R1())
    app = relay_service.create_app(relay_service.RelayConfig(
        origin, "e" * 32, dev_in_memory=True, push=PushConfig(apns_key=key, apns_key_id="KEYID", apns_team_id="TEAM")))
    sender = app["relay_state"].push_sender
    await sender.close()
    sender.client = httpx.AsyncClient(transport=httpx.MockTransport(apple))
    computer = RelayClient(tmp_path / "workspace", state_dir=tmp_path / "state")
    async with TestClient(TestServer(app)) as directory:
        assert (await (await directory.get("/relay/v1/phone/status")).json())["push"] == ["ios"]
        socket = await directory.ws_connect(relay_service.WEBSOCKET_PATH)
        challenge, room, session = await socket.receive_json(), computer.state.room, secrets.token_hex(16)
        signed = relay_service._registration_message(origin, challenge["nonce"], computer.public_key, room, session)
        await socket.send_json({"type": "register", "key": computer.public_key, "room": room, "session": session,
                                "signature": computer.sign(signed)})
        assert (await socket.receive_json())["type"] == "registered"
        await socket.receive_json()  # who else is online
        computer._session_id, computer._ws, computer._state = session, socket, "online"

        async def listen():
            async for message in socket:
                await computer._handle_frame(json.loads(message.data))

        listening = asyncio.create_task(listen())
        assert await computer.push(**NOTE) == "sent"
        answer[0] = 410
        assert await computer.push(**NOTE) == "gone"
        await socket.close()
        await listening
    assert [path for path, _ in asked] == [f"/3/device/{NOTE['token']}"] * 2
    assert asked[0][1]["sealed"] == NOTE["sealed"]


@pytest.mark.asyncio
async def test_what_a_phone_asks_for_runs_as_that_phone(setup_link, tmp_path):  # noqa: F811
    """Through the phone's own encrypted channel, not a hand-made request."""
    manager, offer, *_ = setup_link
    app, seen = FastAPI(), []

    @app.get("/sessions/who")
    async def who():
        seen.append(current_phone.get())
        return {}

    manager.app = PhoneLink(app, tmp_path / "unused").app
    packet = await secure_phone(setup_link)
    request = secrets.token_hex(16)
    await packet(op="start", id=request, method="GET", path="/sessions/who", headers=[], size=0)
    await packet(op="run", id=request)
    assert (await packet(op="read", id=request))["status"] == 200
    assert seen == [offer["id"]]
    assert current_phone.get() == ""
