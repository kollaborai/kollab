"""An idle event stream must not delay a phone's other requests (#2021).

A read on a response with nothing to send yet waits on the computer for up to 15 seconds.
The phone app keeps several event streams open, so those waits have to fit beside its
ordinary requests and its call packets: the computer admits them all at once and tells the
phone how many of each kind it takes.
"""

import asyncio

import pytest
from kollabor_engine import phone_link
from nacl.public import PrivateKey

from plugins.hub.relay_client import RelayError
from tests.unit.test_phone_link import setup_link as setup_link
from tests.unit.test_relay_application_transport import encrypted, until
from tests.unit.test_relay_application_transport import pair as pair

STREAM_WAITS = 12  # the phone holds at most twelve app exchanges open
REQUESTS = 4
CALL_PACKETS = 4


@pytest.mark.asyncio
async def test_waiting_stream_reads_requests_and_call_packets_are_all_admitted(pair):
    left, right, _ = pair
    admitted = []

    async def handle(peer, method, payload):
        admitted.append(payload["index"])
        await asyncio.Event().wait()

    right.set_request_handler(handle)
    total = STREAM_WAITS + REQUESTS + CALL_PACKETS
    for index in range(total):
        await right._handle_frame(
            encrypted(
                left,
                right,
                "request",
                {"method": "message", "arguments": {"index": index}, "timeout_ms": 30_000},
            )
        )
    await until(lambda: len(admitted) == total)
    assert len(right._dispatch) == total
    with pytest.raises(RelayError, match="busy"):
        await left.request(right.public_key, "message", {"index": total})
    assert len(admitted) == total, "one device still cannot run more than its share"


@pytest.mark.asyncio
async def test_the_computer_tells_the_phone_how_many_requests_it_admits(setup_link):
    manager, offer, host, phone, *_ = setup_link
    await manager.approve(offer["id"], phone.public_key)
    response = await phone.request(
        host.public_key,
        "phone_session",
        {"public_key": PrivateKey.generate().public_key.encode().hex()},
    )
    assert response["request_lanes"] == {"normal": REQUESTS, "stream": STREAM_WAITS}
    assert phone_link.PHONE_REQUEST_LANES == response["request_lanes"]
