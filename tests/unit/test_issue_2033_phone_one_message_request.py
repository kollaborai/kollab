"""A small phone request is one message, and its reply carries the response (#2033).

Each message between a phone and the computer takes 130 to 250 ms through a relay, and the
phone used to send two for a request without a body (start, read) and four for one with a
body (start, write, run, read). When both sides agree to it in `phone_session`, `start`
carries the whole body and its reply is the first response event.
"""

import base64
import hashlib
import json
import secrets

import pytest
from nacl.public import Box, PrivateKey, PublicKey
from nacl.secret import SecretBox

from tests.unit.test_phone_link import session_keys
from tests.unit.test_phone_link import setup_link as setup_link


async def phone_session(setup_link, **capabilities):
    """A phone session with these capabilities: its `phone_session` reply and a packet sender."""
    manager, offer, host, phone, *_ = setup_link
    await manager.approve(offer["id"], phone.public_key)
    private = PrivateKey.generate()
    reply = await phone.request(
        host.public_key,
        "phone_session",
        {
            "public_key": private.public_key.encode().hex(),
            "coalesce_reads": True,
            "zero_body_autorun": True,
            **capabilities,
        },
    )
    shared = Box(private, PublicKey(bytes.fromhex(reply["public_key"]))).shared_key()
    outgoing, incoming = session_keys(shared, host._session_id, phone._session_id)
    sent = []

    async def packet(**data):
        data["seq"] = len(sent)
        sent.append(data["op"])
        sealed = SecretBox(outgoing).encrypt(json.dumps(data).encode())
        answer = await phone.request(host.public_key, "phone_http", {"packet": base64.b64encode(sealed).decode()})
        return json.loads(SecretBox(incoming).decrypt(base64.b64decode(answer["packet"])))

    return reply, packet, sent


def start(method, path, body=b"", **extra):
    return {
        "op": "start",
        "id": secrets.token_hex(16),
        "method": method,
        "path": path,
        "headers": [["content-type", "application/octet-stream"]] if body else [],
        "size": len(body),
        **extra,
    }


@pytest.mark.asyncio
async def test_a_request_without_a_body_is_answered_in_one_message(setup_link):
    reply, packet, sent = await phone_session(setup_link, one_message=True)
    assert reply["one_message"] is True
    event = await packet(**start("GET", "/sessions", read=True))
    assert event["type"] == "headers" and event["status"] == 200 and event["end"] is True
    assert json.loads(base64.b64decode(event["data"]))["sessions"] == []
    assert sent == ["start"]


@pytest.mark.asyncio
async def test_a_small_body_travels_in_the_same_message(setup_link):
    _, packet, sent = await phone_session(setup_link, one_message=True)
    body = b"k" * 2000
    event = await packet(
        **start("POST", "/sessions/echo", body, read=True, data=base64.b64encode(body).decode())
    )
    assert event["type"] == "headers" and event["status"] == 200 and event["end"] is True
    assert json.loads(base64.b64decode(event["data"])) == {
        "length": 2000,
        "sha256": hashlib.sha256(body).hexdigest(),
    }
    assert sent == ["start"]


@pytest.mark.asyncio
async def test_the_exchange_is_gone_once_its_one_reply_ended(setup_link):
    manager, *_ = setup_link
    _, packet, _ = await phone_session(setup_link, one_message=True)
    await packet(**start("GET", "/sessions", read=True))
    assert not manager.exchanges


@pytest.mark.asyncio
@pytest.mark.parametrize("data", [b"short", b"x" * 2001, "not base64 !!"])
async def test_a_body_that_does_not_match_its_size_is_refused(setup_link, data):
    manager, *_ = setup_link
    _, packet, _ = await phone_session(setup_link, one_message=True)
    encoded = data if isinstance(data, str) else base64.b64encode(data).decode()
    request = start("POST", "/sessions/echo", b"k" * 2000, read=True, data=encoded)
    answer = await packet(**request)
    assert answer.get("error") and "type" not in answer, answer
    assert not manager.exchanges, "a refused request leaves nothing behind"


@pytest.mark.asyncio
async def test_a_phone_that_did_not_ask_keeps_the_separate_steps(setup_link):
    reply, packet, _ = await phone_session(setup_link)
    assert reply.get("one_message") is not True
    request = start("GET", "/sessions", read=True)
    answer = await packet(**request)
    assert answer.get("ok") is True and "type" not in answer, answer
    event = await packet(op="read", id=request["id"])
    assert event["type"] == "headers" and event["end"] is True
