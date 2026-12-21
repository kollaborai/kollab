"""An ambiguous attach write retires its channel before the frame can replay."""

import asyncio

import pytest

from plugins.hub import network_attach
from plugins.hub.network_attach import ATTACH_DATA, NetworkAttach


@pytest.mark.asyncio
async def test_cancelled_drain_retires_channel_before_same_sequence_retry():
    written = bytearray()
    drain_started = asyncio.Event()
    release_drain = asyncio.Event()

    class Writer:
        def write(self, data):
            written.extend(data)

        async def drain(self):
            drain_started.set()
            await release_drain.wait()

        def close(self):
            pass

    async def unused_request(*args, **kwargs):
        return {"closed": True}

    async def unused_target(*args):
        raise AssertionError("requester channel does not open a local agent")

    attach = NetworkAttach(
        request=unused_request,
        target=unused_target,
        peer_name=lambda _: "peer",
        notice=lambda _: None,
    )
    channel = network_attach._Channel(
        id="0" * 32,
        peer="b" * 64,
        name="agent",
        requester=True,
        writer=Writer(),
    )
    attach._channels[(channel.peer, channel.id)] = channel
    frame = {
        "channel": channel.id,
        "seq": 0,
        "data": network_attach._pack(b"private input\n"),
    }

    receive = asyncio.create_task(attach.receive("b" * 64, ATTACH_DATA, frame))
    await asyncio.wait_for(drain_started.wait(), 1)
    receive.cancel()
    with pytest.raises(asyncio.CancelledError):
        await receive

    assert bytes(written) == b"private input\n"
    assert channel.closed
    assert (channel.peer, channel.id) not in attach._channels
    assert await attach.receive("b" * 64, ATTACH_DATA, frame) == {"closed": True}
    assert bytes(written) == b"private input\n"
    release_drain.set()
