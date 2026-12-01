"""An attach stream must not starve secure application RPCs."""

import asyncio
import time

import pytest


@pytest.mark.asyncio
async def test_directory_rpc_overtakes_queued_attach_frames(bridges):
    """A queued bulk stream cannot hold an RPC behind its whole backlog."""
    members, _wire = bridges
    left, right = members[0][0], members[1][0]
    from plugins.hub.network_attach import NetworkAttach

    for bridge in (left, right):
        bridge.network_attach = NetworkAttach(
            request=bridge.secure_transport.request,
            guarded_request=bridge.secure_transport.request,
            capture_peer_guard=bridge.secure_transport.capture_peer_guard,
            target=bridge.attach_target,
            peer_name=bridge._peer_name,
            notice=lambda _text: None,
        )
        bridge.set_trust_level("open")
    right.bind_peer_device(left.commands.client.public_key, "left-box")
    peer = right.commands.client.public_key
    await left.secure_transport.ensure_session(peer, timeout=5)

    entered = asyncio.Event()
    release = asyncio.Event()
    methods = []
    bulk_sequences = []
    dispatch = right._receive_secure_application

    async def observe_dispatch(dispatch_peer, method, payload):
        methods.append(method)
        return await dispatch(dispatch_peer, method, payload)

    right._receive_secure_application = observe_dispatch

    class SlowAttach:
        async def receive(self, _peer, method, payload):
            if method == "attach_data":
                bulk_sequences.append(payload["seq"])
            if not entered.is_set():
                entered.set()
                await release.wait()
            return {"ack": payload["seq"]}

        async def close(self):
            pass

    right.network_attach = SlowAttach()
    frame = {"channel": "0" * 32, "seq": 0, "data": ""}
    bulk_count = 8
    started = 0
    all_started = asyncio.Event()

    async def send_bulk(index):
        nonlocal started
        started += 1
        if started == bulk_count:
            all_started.set()
        return await left.secure_transport.request(
            peer,
            "attach_data",
            {**frame, "seq": index, "data": "A" * 32_000 if index == 0 else ""},
            timeout=10,
        )

    bulk = [asyncio.create_task(send_bulk(index)) for index in range(bulk_count)]
    await entered.wait()
    await all_started.wait()
    rpc = asyncio.create_task(
        left.secure_transport.request(peer, "directory", {}, timeout=10)
    )
    started_at = time.monotonic()
    release.set()

    try:
        await asyncio.wait_for(rpc, 2)
        assert time.monotonic() - started_at < 2
        assert methods[1] == "directory"
        await asyncio.gather(*bulk)
        assert bulk_sequences == list(range(bulk_count))
    finally:
        release.set()
        for task in (*bulk, rpc):
            if not task.done():
                task.cancel()
        await asyncio.gather(*bulk, rpc, return_exceptions=True)
