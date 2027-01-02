"""Who may use a computer's voice from another computer of the network (#904), and what goes through.

Two bridges on the fake relay from test_relay_agent_bridge.py. The right device runs a stand-in voice service.
"""

import asyncio
import base64
import dataclasses
import shutil
import tempfile
from pathlib import Path

import pytest
import pytest_asyncio

from plugins.hub.network_attach import ATTACH_DATA, ATTACH_VOICE, AttachRefused, NetworkAttach
from plugins.hub.relay_agent import RelayAgentBridge
from plugins.hub.relay_state import RelayError
from plugins.hub.secure_conversation import MAX_WIRE_PACKET_BYTES
from tests.unit.test_network_attach import Pair, _opened
from tests.unit.test_network_members import approve_all, close_net, make_net
from tests.unit.test_relay_agent_bridge import handle


async def _shout(reader, writer):
    writer.write(b"voice here\n")
    while line := await reader.readline():
        writer.write(line.upper())
        await writer.drain()
    writer.close()


@pytest_asyncio.fixture
async def devices(bridges, monkeypatch):
    members, _ = bridges
    (left, *_), (right, *_) = members
    folder = Path(tempfile.mkdtemp(dir="/tmp", prefix="kvc"))
    monkeypatch.setenv("KOLLAB_VOICE_ROOT", str(folder))
    monkeypatch.setattr("kollabor_engine.auth.validate_token", lambda token: token == "engine")
    notices = []
    for bridge in (left, right):
        bridge.network_attach = NetworkAttach(
            request=bridge.secure_transport.request,
            guarded_request=bridge.secure_transport.request,
            capture_peer_guard=bridge.secure_transport.capture_peer_guard,
            target=bridge.attach_target,
            voice_target=bridge.voice_target,
            peer_name=bridge._peer_name,
            notice=notices.append,
            halt_active=lambda b=bridge: b.commands.client.control.halt_book().active(),
        )
        bridge.set_trust_level("open")
    right.bind_peer_device(left.commands.client.public_key, "left-box")
    agents = []

    async def agent(reader, writer):
        agents.append(writer)

    agent_server = await asyncio.start_unix_server(agent, path=str(folder / "agent.sock"))
    row = right.directory.rows[0]
    right.directory.rows[0] = dataclasses.replace(row, socket_path=str(folder / "agent.sock"))
    voice_server = await asyncio.start_unix_server(_shout, path=str(folder / "link.sock"))
    yield left, right, voice_server
    assert not notices and not agents, "a talk is no agent that somebody opened"
    voice_server.close()
    agent_server.close()
    shutil.rmtree(folder, ignore_errors=True)


async def link(left, right):
    return await left._rpc_voice_link({"engine_token": "engine", "handle": await handle(left, right)})


async def connect(left, right):
    reader, writer = await asyncio.open_unix_connection((await link(left, right))["socket_path"])
    assert await reader.readline() == b"voice here\n"
    return reader, writer


@pytest.mark.asyncio
async def test_a_computer_with_open_trust_reaches_the_voice_service(devices):
    left, right, _ = devices
    reader, writer = await connect(left, right)
    writer.write(b"a line\n")
    assert await reader.readline() == b"A LINE\n"
    writer.close()


@pytest.mark.asyncio
async def test_a_line_of_four_seconds_crosses_in_one_piece(devices, monkeypatch):
    """Each piece waits for its answer, and somebody waits for all of them."""
    left, right, _ = devices
    transport, pieces = left.secure_transport, []
    send = transport._transport_request

    async def counted(peer, method, payload, **rest):
        pieces.append(len(base64.b64decode(payload["data"])))
        return await send(peer, method, payload, **rest)

    async def pieces_for(size):
        pieces.clear()
        request = {"channel": "0" * 32, "seq": 0, "data": base64.b64encode(bytes(size)).decode()}
        assert await transport.request(right.commands.client.public_key, ATTACH_DATA, request) == {"closed": True}
        return len(pieces)

    await pieces_for(1)  # the two ends greet each other first
    monkeypatch.setattr(transport, "_transport_request", counted)
    assert await pieces_for(8_200) == 1
    assert await pieces_for(45_000) == 6 and max(pieces) <= MAX_WIRE_PACKET_BYTES


@pytest.mark.asyncio
async def test_nobody_else_does(devices):
    left, right, _ = devices
    me = left.commands.client.public_key

    right.set_trust_level("agents")
    right.store.grant(right.commands.client.state.room, me, "sapphire")
    assert await right.attach_target(me, right.directory.rows[0].agent_id, "sapphire"), "the agent itself may be opened"
    assert "does not let left-box use its voice" in (await link(left, right))["refused"]

    right.set_trust_level("manual")
    assert "manual" in (await link(left, right))["refused"]

    right.set_trust_level("open")
    right.commands.client.revoke(me)
    with pytest.raises((RelayError, AttachRefused, TimeoutError)):
        await right.voice_target(me, right.directory.rows[0].agent_id, "sapphire")


@pytest.mark.asyncio
async def test_a_talk_ends_when_trust_is_taken_back(devices):
    left, right, _ = devices
    reader, writer = await connect(left, right)
    right.set_trust_level("agents")
    right.store.grant(right.commands.client.state.room, left.commands.client.public_key, "sapphire")
    writer.write(b"still there?\n")
    assert await asyncio.wait_for(reader.read(), 10) == b""
    writer.close()


@pytest.mark.asyncio
async def test_both_ends_may_close_at_once():
    """A talk ends on both ends. Each waited until the other heard of it, and all else between the two waited too."""
    pair = Pair(latency=0.05)
    await pair.start_agent()
    await _opened(pair)
    ends = [(side, *side._channels.values()) for side in (pair.mac, pair.server)]
    await asyncio.wait_for(asyncio.gather(*(side._close(channel, tell_peer=True) for side, channel in ends)), 3)
    assert not pair.mac._channels and not pair.server._channels
    await pair.stop()


@pytest.mark.asyncio
async def test_no_voice_service_is_said_in_words(devices):
    left, right, voice_server = devices
    voice_server.close()
    assert (await link(left, right))["refused"] == "voice is not running here any more"


@pytest.mark.asyncio
async def test_open_agents_leave_room_for_voice(devices):
    left, right, _ = devices
    talks = [await connect(left, right) for _ in range(4)]
    assert "too many" in (await link(left, right))["refused"]
    me, row = left.commands.client.public_key, right.directory.rows[0]
    request = {"channel": "a" * 32, "agent_id": row.agent_id, "name": "sapphire", "quiet": True}
    try:
        right.network_attach._target = right.voice_target  # any socket that answers
        assert await right.network_attach.receive(me, "attach_open", request) == {"open": True}
    finally:
        for _, writer in talks:
            writer.close()
        await right.network_attach.close()


@pytest.mark.asyncio
async def test_a_device_without_this_refuses():
    async def never(*_, **__):
        raise AssertionError("no agent may be opened instead")

    old = NetworkAttach(
        request=never,
        guarded_request=never,
        capture_peer_guard=lambda peer: lambda: True,
        target=never,
        peer_name=str,
        notice=never,
    )
    request = {"channel": "b" * 32, "agent_id": "some-session", "name": "sapphire"}
    assert "unavailable" in (await old.receive("peer", ATTACH_VOICE, request))["refused"]


@pytest.mark.asyncio
async def test_only_the_engine_here_may_ask(devices):
    left, right, _ = devices
    for token in (None, "", "somebody else"):
        with pytest.raises(RelayError, match="local engine"):
            await left._rpc_voice_link({"engine_token": token, "handle": await handle(left, right)})


@pytest.mark.asyncio
async def test_another_agent_here_passes_it_on_to_the_one_with_the_network(monkeypatch):
    monkeypatch.setattr("kollabor_engine.auth.validate_token", lambda token: True)
    asked = []

    class Window:
        commands = None

        async def _owner_call(self, method, params, timeout):
            asked.append((method, params["handle"]))
            return {"socket_path": "/tmp/one.sock"}

    reply = await RelayAgentBridge._rpc_voice_link(Window(), {"engine_token": "engine", "handle": "onyx@studio"})
    assert reply == {"socket_path": "/tmp/one.sock"} and asked == [("relay.voice_link", "onyx@studio")]


@pytest.mark.asyncio
async def test_a_computer_that_comes_back_is_seen_at_once(tmp_path):
    """Its agents and its voice were off for everybody until the next full read, up to 15 seconds."""
    wire, nodes = await make_net(tmp_path, "mac", "srv-b", "srv-c")
    a, b, c = nodes
    approve_all(*nodes)

    def relay_names(*there):
        a.client._set_peers(
            {"type": "peers", "peers": [{"key": n.key, "session": n.client._session_id} for n in there]}
        )

    async def seen():
        return {row["device"] for row in await a.bridge.remote_agents()}

    try:
        await a.bridge._rpc_directory({"peer": ""})
        assert await seen() == {"srv-b", "srv-c"} and not a.bridge._busy_peers()
        relay_names(c)
        assert not a.bridge._busy_peers(), "nobody asks one that is off"
        b.client._session_id = "f" * 32
        a.bridge._next_busy_directory = float("inf")
        relay_names(b, c)
        assert a.bridge._busy_peers() == [b.key] and a.bridge._next_busy_directory == 0
        await a.bridge._refresh_busy_peers(a.bridge._busy_peers())
        assert await seen() == {"srv-b", "srv-c"} and not a.bridge._busy_peers(), "and asked once"
    finally:
        await close_net(wire, nodes)
