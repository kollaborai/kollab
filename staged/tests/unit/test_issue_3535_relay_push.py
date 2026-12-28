"""Push frames are bounded, private, and do not hold up relay traffic."""

import asyncio
import base64
import hashlib
import json
import logging
import secrets
from types import SimpleNamespace

import h2.config
import h2.connection
import h2.events
import httpx
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils
from nacl.signing import SigningKey

from plugins.hub import push_sender, relay_backend
from plugins.hub import relay_service as relay
from plugins.hub.push_sender import PushConfig, PushSender, load_config


@pytest.mark.asyncio
async def test_unavailable_push_and_invalid_frame():
    app = relay.create_app(
        relay.RelayConfig("https://relay.example", "a" * 32, dev_in_memory=True)
    )
    assert (
        app["relay_state"].push_sender.client is None
    )  # no keys: nothing to connect to
    async with TestClient(TestServer(app)) as client:
        status = await (await client.get("/relay/v1/phone/status")).json()
        assert status["push"] == []
        ws = await client.ws_connect(relay.WEBSOCKET_PATH)
        challenge = await ws.receive_json()
        key = SigningKey.generate()
        room, session = secrets.token_hex(32), secrets.token_hex(16)
        public = key.verify_key.encode().hex()
        message = relay._registration_message(
            "https://relay.example", challenge["nonce"], public, room, session
        )
        await ws.send_json(
            {
                "type": "register",
                "key": public,
                "room": room,
                "session": session,
                "signature": key.sign(message).signature.hex(),
            }
        )
        assert (await ws.receive_json())["type"] == "registered"
        await ws.receive_json()
        frame = {
            "type": "push",
            "id": "b" * 32,
            "platform": "ios",
            "token": "a" * 64,
            "sealed": base64.b64encode(b"secret").decode(),
            "replace": "c" * 16,
        }
        await ws.send_json(frame)
        assert await ws.receive_json() == {
            "type": "push_result",
            "id": "b" * 32,
            "result": "unavailable",
        }
        frame["token"] = "not-a-token"
        await ws.send_json(frame)
        assert await ws.receive_json() == {
            "type": "error",
            "id": "b" * 32,
            "code": "invalid_frame",
        }
        frame["token"], frame["sealed"] = "a" * 64, ""
        await ws.send_json(frame)
        assert (await ws.receive_json())["result"] == "unavailable"
        assert not next(iter(app["relay_state"].connections)).speaks_knocks
        await ws.close()


def decode_part(part):

    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


@pytest.mark.asyncio
async def test_apple_http2_signature_and_renewal(caplog):

    key = ec.generate_private_key(ec.SECP256R1())
    requests = []

    async def server(reader, writer):
        connection = h2.connection.H2Connection(
            config=h2.config.H2Configuration(client_side=False)
        )
        connection.initiate_connection()
        writer.write(connection.data_to_send())
        await writer.drain()
        streams = {}
        try:
            while data := await reader.read(65536):
                for event in connection.receive_data(data):
                    if isinstance(event, h2.events.RequestReceived):
                        streams[event.stream_id] = [dict(event.headers), b""]
                    elif isinstance(event, h2.events.DataReceived):
                        streams[event.stream_id][1] += event.data
                        connection.acknowledge_received_data(
                            event.flow_controlled_length, event.stream_id
                        )
                    elif isinstance(event, h2.events.StreamEnded):
                        headers, body = streams.pop(event.stream_id)
                        requests.append((headers, json.loads(body)))
                        connection.send_headers(
                            event.stream_id, [(":status", "200")], end_stream=True
                        )
                writer.write(connection.data_to_send())
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server_obj = await asyncio.start_server(server, "127.0.0.1", 0)
    port = server_obj.sockets[0].getsockname()[1]
    now = [10000]
    client = httpx.AsyncClient(http1=False, http2=True)
    sender = PushSender(
        PushConfig(apns_key=key, apns_key_id="kid", apns_team_id="team"),
        client=client,
        apns_base=f"http://127.0.0.1:{port}",
        clock=lambda: now[0],
    )
    caplog.set_level(logging.INFO)
    try:
        assert await sender.send("ios", "a" * 64, "c2VjcmV0", "b" * 16) == "sent"
        now[0] += 2400
        assert await sender.send("ios", "a" * 64, "c2VjcmV0", "b" * 16) == "sent"
        headers, body = requests[0]
        assert headers[b":path"] == b"/3/device/" + b"a" * 64
        assert headers[b"apns-topic"] == b"ai.kollabor.kollab"
        assert headers[b"apns-collapse-id"] == b"b" * 16
        assert headers[b"apns-expiration"] == b"13600"
        assert body["sealed"] == "c2VjcmV0"
        assert body["aps"]["mutable-content"] == 1
        first = headers[b"authorization"].decode().split()[1]
        second = requests[1][0][b"authorization"].decode().split()[1]
        assert first != second
        head, claims, signature = first.split(".")
        assert decode_part(head) == {"alg": "ES256", "kid": "kid"}
        assert decode_part(claims) == {"iss": "team", "iat": 10000}
        raw = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
        key.public_key().verify(
            utils.encode_dss_signature(
                int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")
            ),
            f"{head}.{claims}".encode(),
            ec.ECDSA(hashes.SHA256()),
        )
        assert "a" * 64 not in caplog.text
        assert "c2VjcmV0" not in caplog.text
    finally:
        await sender.close()
        server_obj.close()
        await server_obj.wait_closed()


@pytest.mark.asyncio
async def test_google_grant_and_unregistered():

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    messages, grants = [], []

    async def grant(request):
        form = await request.post()
        grants.append(form["assertion"])
        assert form["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer"
        return web.json_response({"access_token": "bearer", "expires_in": 3600})

    async def message(request):
        assert request.headers["Authorization"] == "Bearer bearer"
        messages.append(await request.json())
        return web.json_response(
            {"error": {"details": [{"errorCode": "UNREGISTERED"}]}}, status=400
        )

    app = web.Application()
    app.router.add_post("/token", grant)
    app.router.add_post("/v1/projects/project/messages:send", message)
    async with TestServer(app) as server:
        base = str(server.make_url("/")).rstrip("/")
        config = PushConfig(
            fcm_key=key,
            fcm_email="test@example.com",
            fcm_project="project",
            fcm_token_uri=base + "/token",
        )
        sender = PushSender(
            config, client=httpx.AsyncClient(), fcm_base=base, clock=lambda: 10000
        )
        try:
            assert (
                await sender.send("android", "token" * 4, "c2VjcmV0", "b" * 16)
                == "gone"
            )
            assert (
                await sender.send("android", "token" * 4, "c2VjcmV0", "b" * 16)
                == "gone"
            )
            assert len(grants) == 1
            head, claims, sig = grants[0].split(".")
            assert decode_part(head)["alg"] == "RS256"
            assert decode_part(claims)["aud"] == base + "/token"
            key.public_key().verify(
                base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4)),
                f"{head}.{claims}".encode(),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
            assert messages[0]["message"] == {
                "token": "token" * 4,
                "data": {"sealed": "c2VjcmV0"},
                "android": {
                    "priority": "HIGH",
                    "collapse_key": "b" * 16,
                    "ttl": "3600s",
                },
            }
        finally:
            await sender.close()


@pytest.mark.asyncio
async def test_slow_delivery_does_not_block_frames_and_quota(monkeypatch):
    # The relay counts in fixed windows of ten minutes; none may end during the test.
    clock = SimpleNamespace(monotonic=lambda: 1000.0)
    monkeypatch.setattr(relay_backend, "time", clock)
    app = relay.create_app(
        relay.RelayConfig("https://relay.example", "a" * 32, dev_in_memory=True)
    )
    started, release = asyncio.Event(), asyncio.Event()
    state = app["relay_state"]

    async def grant(_request):
        return web.json_response({"access_token": "bearer", "expires_in": 3600})

    async def slow_send(_request):
        started.set()
        await release.wait()
        return web.json_response({"name": "ok"})

    fake = web.Application()
    fake.router.add_post("/token", grant)
    fake.router.add_post("/v1/projects/project/messages:send", slow_send)
    async with TestServer(fake) as server, TestClient(TestServer(app)) as client:
        base = str(server.make_url("/")).rstrip("/")
        await state.push_sender.close()
        state.push_sender = PushSender(
            PushConfig(
                fcm_key=rsa.generate_private_key(public_exponent=65537, key_size=2048),
                fcm_email="test@example.com",
                fcm_project="project",
                fcm_token_uri=base + "/token",
            ),
            client=httpx.AsyncClient(),
            fcm_base=base,
        )

        ws = await client.ws_connect(relay.WEBSOCKET_PATH)
        challenge = await ws.receive_json()
        key = SigningKey.generate()
        room, session, public = (
            secrets.token_hex(32),
            secrets.token_hex(16),
            key.verify_key.encode().hex(),
        )
        message = relay._registration_message(
            "https://relay.example", challenge["nonce"], public, room, session
        )
        await ws.send_json(
            {
                "type": "register",
                "key": public,
                "room": room,
                "session": session,
                "signature": key.sign(message).signature.hex(),
            }
        )
        await ws.receive_json()
        await ws.receive_json()
        frame = {
            "type": "push",
            "id": "b" * 32,
            "platform": "android",
            "token": "a" * 64,
            "sealed": "c2VjcmV0",
            "replace": "c" * 16,
        }
        await ws.send_json(frame)
        await started.wait()
        await ws.send_json({"type": "lookup", "route": "f" * 16})
        assert (await ws.receive_json())["type"] == "lookup_result"
        release.set()
        assert (await ws.receive_json())["result"] == "sent"
        # Fill the same room's shared quota directly to avoid the separate frame burst limiter.

        bucket = hashlib.sha256(f"push\0{relay.room_digest(room)}".encode()).hexdigest()
        for _ in range(19):
            assert await state.backend.consume_enrollment_rate(
                bucket, limit=20, window_ms=600000, rate_scope="push"
            )
        await ws.send_json(frame)
        assert (await ws.receive_json())["result"] == "limited"
        assert state.metrics["relay_push_sent_total"] == 1
        assert state.metrics["relay_push_limited_total"] == 1
        assert "a" * 64 not in repr(vars(state.backend))
        assert "c2VjcmV0" not in repr(vars(state.backend))
        await ws.close()


def test_config_rejects_invalid_files_and_missing_ids(tmp_path):

    assert load_config({}).apns_key is None
    with pytest.raises(relay.RelayConfigError, match="KOLLAB_RELAY_APNS_KEY_ID"):
        load_config({"KOLLAB_RELAY_APNS_KEY_FILE": str(tmp_path / "missing")})
    with pytest.raises(relay.RelayConfigError, match="KOLLAB_RELAY_FCM_FILE"):
        load_config({"KOLLAB_RELAY_FCM_FILE": str(tmp_path / "missing")})


@pytest.mark.asyncio
async def test_provider_retries_and_error_results():

    seen = []
    replies = [
        (403, {"reason": "ExpiredProviderToken"}),
        (200, {}),
        (400, {"reason": "BadDeviceToken"}),
        (410, {}),
        (429, {}),
        (500, {}),
    ]

    async def apple(request):
        seen.append(request.headers["authorization"])
        status, body = replies.pop(0)
        return httpx.Response(status, json=body)

    key = ec.generate_private_key(ec.SECP256R1())
    now = [10000]
    sender = PushSender(
        PushConfig(apns_key=key, apns_key_id="kid", apns_team_id="team"),
        client=httpx.AsyncClient(transport=httpx.MockTransport(apple)),
        clock=lambda: now[0],
    )
    try:
        assert await sender.send("ios", "a" * 64, "c2VjcmV0", "b" * 16) == "sent"
        assert len(seen) == 2
        assert [
            await sender.send("ios", "a" * 64, "c2VjcmV0", "b" * 16) for _ in range(4)
        ] == ["gone", "gone", "limited", "failed"]
    finally:
        await sender.close()

    grants, messages = [], []

    async def google(request):
        if request.url.path == "/token":
            grants.append(1)
            return httpx.Response(
                200, json={"access_token": f"token{len(grants)}", "expires_in": 3600}
            )
        messages.append(request.headers["authorization"])
        if len(messages) == 1:
            return httpx.Response(401)
        return httpx.Response(200, json={})

    config = PushConfig(
        fcm_key=rsa.generate_private_key(public_exponent=65537, key_size=2048),
        fcm_email="test@example.com",
        fcm_project="project",
        fcm_token_uri="https://fake.test/token",
    )
    sender = PushSender(
        config, client=httpx.AsyncClient(transport=httpx.MockTransport(google))
    )
    try:
        assert await sender.send("android", "token" * 4, "c2VjcmV0", "b" * 16) == "sent"
        assert messages == ["Bearer token1", "Bearer token2"]
        assert len(grants) == 2
    finally:
        await sender.close()


@pytest.mark.asyncio
async def test_delivery_deadline_includes_provider_auth(monkeypatch):

    deadlines = []

    class Expired:
        async def __aenter__(self):
            raise TimeoutError

        async def __aexit__(self, *_args):
            return False

    def timeout(seconds):
        deadlines.append(seconds)
        return Expired()

    sender = push_sender.PushSender(
        push_sender.PushConfig(apns_key=ec.generate_private_key(ec.SECP256R1())),
        client=httpx.AsyncClient(),
    )
    try:
        with monkeypatch.context() as patch:
            patch.setattr(push_sender.asyncio, "timeout", timeout)
            assert await sender.send("ios", "a" * 64, "c2VjcmV0", "b" * 16) == "failed"
        assert deadlines == [10]
    finally:
        await sender.close()


@pytest.mark.asyncio
async def test_config_loads_keys_and_reports_platforms(tmp_path):

    def pem(key):
        return key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()

    apple = tmp_path / "apple.pem"
    google = tmp_path / "google.json"
    apple.write_text(pem(ec.generate_private_key(ec.SECP256R1())))
    google.write_text(
        json.dumps(
            {
                "private_key": pem(
                    rsa.generate_private_key(public_exponent=65537, key_size=2048)
                ),
                "client_email": "test@example.com",
                "project_id": "project",
                "token_uri": "https://example.test/token",
            }
        )
    )
    config = load_config(
        {
            "KOLLAB_RELAY_APNS_KEY_FILE": str(apple),
            "KOLLAB_RELAY_APNS_KEY_ID": "kid",
            "KOLLAB_RELAY_APNS_TEAM_ID": "team",
            "KOLLAB_RELAY_FCM_FILE": str(google),
        }
    )
    # No requests are made; the injected client has no open connection.
    sender = PushSender(config, client=httpx.AsyncClient())
    try:
        assert sender.platforms == ["ios", "android"]
    finally:
        await sender.close()
