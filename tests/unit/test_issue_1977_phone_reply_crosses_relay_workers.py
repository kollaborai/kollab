"""Phone download replies must reach a phone on another relay worker (#1977).

A relay with more than one worker passes a message between workers only when its sealed
text is at most 48 KiB: the receiving worker drops a longer one without a word, the
sending worker waits three seconds and reports the phone offline, and the phone waits
out its own timeout on a reply that never comes. The computer therefore has to size its
download chunks so that even data that does not compress stays under that length, with
and without frame compression.
"""

import base64
import json
import random
import secrets

import pytest
from kollabor_engine import phone_link

from plugins.hub.relay_backend import RedisRelayBackend
from tests.unit.test_phone_link import secure_phone
from tests.unit.test_phone_link import setup_link as setup_link

APP_FILE = "phone-app.js.gz"
APP_BYTES = 300_000  # enough for several full chunks; a gzip file does not compress again
PHONE_REQUESTED_CHUNK = 160 * 1024  # the chunk the shipped phone app asks for


def _crosses_workers(ciphertext: str) -> bool:
    """Whether the worker that holds the phone accepts this message from another worker."""
    backend = RedisRelayBackend.__new__(RedisRelayBackend)
    backend._state = object()
    route = {
        "type": "route",
        "route_id": "c" * 32,
        "reply_node": "d" * 32,
        "room_hash": "b" * 64,
        "connection_id": "e" * 32,
        "to": "f" * 64,
        "to_session": "1" * 32,
        "from": "2" * 64,
        "session": "3" * 32,
        "id": "4" * 32,
        "ciphertext": ciphertext,
        "kind": "message",
        "ticket": "",
    }
    return backend._parse_node_message(json.dumps(route)) is not None


@pytest.fixture
def app_bundle(tmp_path, monkeypatch):
    payload = random.Random(1977).randbytes(APP_BYTES)
    (tmp_path / APP_FILE).write_bytes(payload)
    monkeypatch.setattr(phone_link, "app_directory", lambda: tmp_path)
    return payload


@pytest.mark.asyncio
@pytest.mark.parametrize("frame_compression", [True, False])
async def test_download_replies_cross_relay_workers(
    setup_link, app_bundle, monkeypatch, frame_compression
):
    host = setup_link[2]
    packet = await secure_phone(
        setup_link, max_chunk=PHONE_REQUESTED_CHUNK, frame_compression=frame_compression
    )
    sealed = []
    send_frame = host._send_frame

    async def record(frame, *args, **kwargs):
        if frame.get("type") == "send":
            sealed.append(frame["ciphertext"])
        return await send_frame(frame, *args, **kwargs)

    monkeypatch.setattr(host, "_send_frame", record)
    identifier = secrets.token_hex(16)
    await packet(
        op="start",
        id=identifier,
        method="GET",
        path=f"/phone-app/{APP_FILE}",
        headers=[],
        size=0,
    )
    await packet(op="run", id=identifier)
    downloaded = bytearray()
    while (event := await packet(op="read", id=identifier))["type"] != "end":
        if event["type"] == "data":
            downloaded += base64.b64decode(event["data"])
    assert bytes(downloaded) == app_bundle
    assert sealed, "the computer's replies went through the relay client"

    dropped = [len(ciphertext) for ciphertext in sealed if not _crosses_workers(ciphertext)]
    assert not dropped, (
        f"{len(dropped)} of {len(sealed)} download replies are too long for a relay to pass "
        f"between its workers; longest {max(dropped)} chars"
    )


@pytest.mark.asyncio
async def test_an_oversized_response_header_does_not_stretch_a_reply(setup_link, monkeypatch):
    # The reply that carries the headers is sized by its body alone, so one very long header
    # from a route behind the phone would push it past what crosses relay workers.
    manager, _, host, *_ = setup_link

    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", b"text/plain"),
                    (b"content-disposition", b"attachment; filename=" + b"x" * 60_000),
                ],
            }
        )
        await send({"type": "http.response.body", "body": b"ok"})

    monkeypatch.setattr(manager, "app", app)
    packet = await secure_phone(setup_link, max_chunk=PHONE_REQUESTED_CHUNK, frame_compression=False)
    sealed = []
    send_frame = host._send_frame

    async def record(frame, *args, **kwargs):
        if frame.get("type") == "send":
            sealed.append(frame["ciphertext"])
        return await send_frame(frame, *args, **kwargs)

    monkeypatch.setattr(host, "_send_frame", record)
    identifier = secrets.token_hex(16)
    await packet(op="start", id=identifier, method="GET", path="/sessions/long-header", headers=[], size=0)
    await packet(op="run", id=identifier)
    headers = None
    body = bytearray()
    while (event := await packet(op="read", id=identifier))["type"] != "end":
        if event["type"] == "headers":
            headers = dict(event["headers"])
        if event.get("data"):
            body += base64.b64decode(event["data"])
        if event.get("end"):
            break
    assert headers == {"content-type": "text/plain"}, "the usable header still arrives"
    assert bytes(body) == b"ok"
    assert all(_crosses_workers(ciphertext) for ciphertext in sealed), max(map(len, sealed))


def test_the_relay_drops_a_longer_message_between_workers():
    assert _crosses_workers("A" * (48 * 1024))
    assert not _crosses_workers("A" * (48 * 1024 + 4))


# Header values that take the most room once the reply is written as JSON: a control
# byte becomes six characters, a two-byte letter becomes six as well.
LONGEST_HEADERS = {
    "control bytes": b"\0" * 1024,
    "two-byte letters": ("é" * 512).encode(),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("frame_compression", [True, False])
@pytest.mark.parametrize("value", LONGEST_HEADERS.values(), ids=LONGEST_HEADERS.keys())
@pytest.mark.parametrize("copies", [1, 40])
async def test_headers_and_first_body_bytes_cross_relay_workers_together(
    setup_link, monkeypatch, frame_compression, value, copies
):
    # A phone that asks for it gets the headers and the first body bytes in one reply, so
    # the two together have to fit, however many allowed headers the route sends.
    manager, _, host, *_ = setup_link
    payload = random.Random(1977).randbytes(60_000)

    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", value)] + [(b"content-disposition", value)] * copies,
            }
        )
        await send({"type": "http.response.body", "body": payload})

    monkeypatch.setattr(manager, "app", app)
    packet = await secure_phone(
        setup_link,
        max_chunk=PHONE_REQUESTED_CHUNK,
        frame_compression=frame_compression,
        coalesce_reads=True,
    )
    sealed = []
    send_frame = host._send_frame

    async def record(frame, *args, **kwargs):
        if frame.get("type") == "send":
            sealed.append(frame["ciphertext"])
        return await send_frame(frame, *args, **kwargs)

    monkeypatch.setattr(host, "_send_frame", record)
    identifier = secrets.token_hex(16)
    await packet(op="start", id=identifier, method="GET", path="/sessions/long-headers", headers=[], size=0)
    await packet(op="run", id=identifier)
    status = None
    body = bytearray()
    while True:
        event = await packet(op="read", id=identifier)
        if event["type"] == "headers":
            status = event["status"]
        if event.get("data"):
            body += base64.b64decode(event["data"])
        if event["type"] == "end" or event.get("end"):
            break
    assert status == 200
    assert bytes(body) == payload
    assert all(_crosses_workers(ciphertext) for ciphertext in sealed), max(map(len, sealed))


async def _response_through_the_phone(setup_link, monkeypatch, response_headers, **phone):
    """Headers the phone receives and every sealed reply sent, for one small JSON response."""
    manager, _, host, *_ = setup_link

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": response_headers})
        await send({"type": "http.response.body", "body": b"{}"})

    monkeypatch.setattr(manager, "app", app)
    packet = await secure_phone(setup_link, max_chunk=PHONE_REQUESTED_CHUNK, **phone)
    sealed = []
    send_frame = host._send_frame

    async def record(frame, *args, **kwargs):
        if frame.get("type") == "send":
            sealed.append(frame["ciphertext"])
        return await send_frame(frame, *args, **kwargs)

    monkeypatch.setattr(host, "_send_frame", record)
    identifier = secrets.token_hex(16)
    await packet(op="start", id=identifier, method="GET", path="/sessions/headers", headers=[], size=0)
    await packet(op="run", id=identifier)
    received = None
    while True:
        event = await packet(op="read", id=identifier)
        if event["type"] == "headers":
            received = event["headers"]
        if event["type"] == "end" or event.get("end"):
            break
    return received, sealed


@pytest.mark.asyncio
@pytest.mark.parametrize("frame_compression", [True, False])
@pytest.mark.parametrize("coalesce_reads", [True, False])
async def test_many_short_headers_do_not_stretch_a_reply(
    setup_link, monkeypatch, frame_compression, coalesce_reads
):
    # Each header also costs its name and punctuation, so thousands of one-byte values add up.
    _, sealed = await _response_through_the_phone(
        setup_link,
        monkeypatch,
        [(b"content-type", b"application/json")] + [(b"content-disposition", b"x")] * 2048,
        frame_compression=frame_compression,
        coalesce_reads=coalesce_reads,
    )
    assert all(_crosses_workers(ciphertext) for ciphertext in sealed), max(map(len, sealed))


@pytest.mark.asyncio
async def test_the_content_type_arrives_whatever_comes_before_it(setup_link, monkeypatch):
    # The phone app and plugins pick JSON or text by the content type, so other headers
    # must not use up its place.
    received, _ = await _response_through_the_phone(
        setup_link,
        monkeypatch,
        [(b"content-disposition", b"a" * 1024)] * 2 + [(b"Content-Type", b"application/json")],
        coalesce_reads=True,
    )
    assert ["Content-Type", "application/json"] in received
