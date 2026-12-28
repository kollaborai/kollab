"""Phone app download replies stay inside the relay backplane message bound (#1798).

A relay route whose sender and receiver sit on different workers goes through the
backplane as one message. plugins/hub/relay_backend.py refuses any message over
MAX_BACKPLANE_MESSAGE_BYTES, and the relay then stops accepting connections on that
worker. The shipped phone app asks for 160 KiB chunks, and each download reply carries
its chunk base64-encoded, encrypted, then base64-encoded again.
"""

import base64
import random
import secrets

import pytest
from kollabor_engine import phone_link

from plugins.hub.relay_backend import (
    MAX_BACKPLANE_MESSAGE_BYTES,
    RelayBackendError,
    RelayRouteTooLargeError,
    _bounded_json,
)
from tests.unit.test_phone_link import secure_phone
from tests.unit.test_phone_link import setup_link as setup_link

APP_FILE = "phone-app.js.gz"
APP_BYTES = 2_409_186  # the phone app bundle that never arrived on a fresh phone
PHONE_REQUESTED_CHUNK = 160 * 1024  # the chunk the shipped phone app asks for


def _relayed_route(ciphertext: str) -> dict[str, str]:
    # Route envelope fields as the relay builds them; same shape as test_relay_backend_bounds.py.
    return {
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


@pytest.fixture
def app_bundle(tmp_path, monkeypatch):
    payload = random.Random(1798).randbytes(APP_BYTES)
    (tmp_path / APP_FILE).write_bytes(payload)
    monkeypatch.setattr(phone_link, "app_directory", lambda: tmp_path)
    return payload


@pytest.mark.asyncio
async def test_download_replies_fit_the_relay_backplane_bound(
    setup_link, app_bundle, monkeypatch
):
    phone = setup_link[3]
    packet = await secure_phone(setup_link, max_chunk=PHONE_REQUESTED_CHUNK)
    replies = []
    request = phone.request

    async def record(*args, **kwargs):
        response = await request(*args, **kwargs)
        replies.append(response["packet"])
        return response

    monkeypatch.setattr(phone, "request", record)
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

    refused = []
    for reply in replies:
        try:
            _bounded_json(_relayed_route(reply))
        except (RelayBackendError, RelayRouteTooLargeError):
            refused.append(len(reply))
    assert not refused, (
        f"{len(refused)} of {len(replies)} download replies exceed the "
        f"{MAX_BACKPLANE_MESSAGE_BYTES}-byte backplane bound once relayed; largest {max(refused)} chars"
    )


def test_relay_refuses_a_route_over_the_backplane_bound():
    with pytest.raises(RelayRouteTooLargeError):
        _bounded_json(_relayed_route("A" * MAX_BACKPLANE_MESSAGE_BYTES))
