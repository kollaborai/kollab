"""#3037: a knock on this device reaches the web UI, whichever chat is open.

Knock lines go to the relay owner's renderer, which web clients never get. The
device-wide summary (who is ringing, how many were missed, the latest call
outcomes) rides the hub's `network_status` answer instead, which the engine
asks every few seconds for the sidebar.
"""

import os
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state import handlers as state_handlers
from plugins.hub.knocks import NOTICE_SECONDS, Ringing
from plugins.hub.messenger import AgentMessenger, AgentSocketServer
from tests.unit.test_hub_network_cli_requests import _make_plugin
from tests.unit.test_knock_accept import _bridge
from tests.unit.test_knocks import ANA, BOB_HEX, BOB_ROUTE, _answer, _knock, _world


def _ring(world, sender=ANA, device="ana-laptop"):
    return world.svc.on_frame(_knock(world, sender, device=device))


@pytest.mark.asyncio
async def test_the_summary_names_ringing_devices_and_never_their_text(tmp_path):
    world = _world(tmp_path)
    await _ring(world)

    summary = world.svc.summary()

    assert summary["ringing"] == ["ana-laptop"]
    assert summary["missed"] == 0
    assert "Ana from Acme" not in repr(summary)  # a stranger's text stays on the knock screen


@pytest.mark.asyncio
async def test_reading_the_summary_does_not_mute_the_main_pane(tmp_path):
    # The knock screen being open mutes the main-pane line for a few seconds;
    # the engine reads the summary every few seconds and must never count as it.
    world = _world(tmp_path)
    world.svc.summary()

    await _ring(world)

    assert any("is knocking" in line for line in world.said)


@pytest.mark.asyncio
async def test_a_missed_knock_is_counted(tmp_path):
    world = _world(tmp_path)
    await _ring(world)
    world.clock.now += 301
    await world.svc.tick()

    summary = world.svc.summary()

    assert summary["ringing"] == [] and summary["missed"] == 1


@pytest.mark.asyncio
async def test_a_call_outcome_shows_for_a_while_then_goes(tmp_path):
    world = _world(tmp_path, links_changed=AsyncMock())
    world.client.lookups[BOB_ROUTE] = ("found", BOB_HEX)
    await world.svc.knock("relay.example", BOB_ROUTE, "hello", "ops")
    call_id = world.client.knocks[-1][1]

    await world.svc.on_frame(_answer(world, call_id))

    notices = world.svc.summary()["notices"]
    assert [row["text"] for row in notices] == ["bob-desk accepted. Its agents appear once it allows them."]
    assert notices[0]["at"] == int(world.clock.now)

    world.clock.now += NOTICE_SECONDS + 1
    assert world.svc.summary()["notices"] == []


@pytest.mark.asyncio
async def test_the_owner_answers_a_summary_over_the_local_knock_method(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    bridge.commands.knocks.ringing["b" * 32] = Ringing(
        "b" * 32, "a" * 64, "ana-laptop", "private introduction", {}, time.time() + 300
    )

    result = await bridge._rpc_knocks({"agent_id": "local-agent", "action": "summary", "args": {}})

    assert result == {"summary": {"ringing": ["ana-laptop"], "missed": 0, "notices": []}}
    await bridge.close()


@pytest.mark.asyncio
async def test_network_status_carries_the_knock_summary():
    relay = SimpleNamespace(
        device_name=lambda: "laptop-kollab",
        trust_level=lambda: "open",
        network_name=lambda: "laptop-kollab-net",
        _state=lambda: SimpleNamespace(state=SimpleNamespace(origin="https://kollabor.ai")),
        remote_agents=AsyncMock(return_value=[]),
        _owner_call=AsyncMock(return_value={"state": "online"}),
    )
    plugin = _make_plugin(relay_agent=relay)
    summary = {"ringing": ["ana-laptop"], "missed": 0, "notices": []}
    plugin._knocks = AsyncMock(return_value={"summary": summary})

    result = await plugin._handle_network_status_request()

    assert result["knocks"] == summary
    plugin._knocks.assert_awaited_once_with("summary", {})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [
        {"summary": {"ringing": [], "missed": 0, "notices": []}},  # nothing waiting
        {"text": "connect: the kollab on this computer needs an update for knocks"},
        RuntimeError("owner gone"),
    ],
)
async def test_network_status_leaves_knocks_out_when_nothing_waits(answer):
    relay = SimpleNamespace(
        device_name=lambda: "laptop-kollab",
        trust_level=lambda: "open",
        network_name=lambda: "laptop-kollab-net",
        _state=lambda: SimpleNamespace(state=SimpleNamespace(origin="https://kollabor.ai")),
        remote_agents=AsyncMock(return_value=[]),
        _owner_call=AsyncMock(return_value={"state": "online"}),
    )
    plugin = _make_plugin(relay_agent=relay)
    plugin._knocks = AsyncMock(side_effect=answer) if isinstance(answer, Exception) else AsyncMock(
        return_value=answer
    )

    result = await plugin._handle_network_status_request()

    assert "knocks" not in result


@pytest.mark.asyncio
async def test_the_summary_survives_the_status_socket(tmp_path):
    # The engine reads network_status over the agent's socket, not from the
    # handler: the frame must carry `knocks` through.
    summary = {"ringing": ["ana-laptop"], "missed": 0, "notices": []}

    async def on_status():
        return {"network": "net", "device": "laptop-kollab", "trust": "open", "agents": [], "knocks": summary}

    server = AgentSocketServer(
        "knock-status-id",
        lambda _message: None,
        on_network_status=on_status,
        socket_name=f"knock-status-{os.getpid()}",
    )
    sock_path = await server.start()
    try:
        result = await AgentMessenger.request_network_status(sock_path)
    finally:
        await server.stop()

    assert result["knocks"] == summary


@pytest.mark.asyncio
async def test_an_attached_window_gets_the_summary_from_its_daemon():
    # A window attached to a daemon asks it over state.hub_knocks.
    summary = {"ringing": [], "missed": 2, "notices": []}
    captured = {}

    class _RpcServer:
        def register(self, name, handler):
            captured[name] = handler

    state = SimpleNamespace(hub_knocks=AsyncMock(return_value={"summary": summary}))
    state_handlers.register_state_handlers(_RpcServer(), state)

    assert await captured["state.hub_knocks"]({"action": "summary", "args": {}}) == {"summary": summary}


@pytest.mark.asyncio
async def test_a_slow_summary_is_never_cancelled_by_the_status_timeout(monkeypatch):
    # The summary's first call may be the one that makes this process the relay
    # owner; the status answer stops waiting for it but must never cut it short.
    import asyncio

    from plugins.hub import plugin as hub_plugin

    monkeypatch.setattr(hub_plugin, "KNOCK_SUMMARY_TIMEOUT", 0.05)
    relay = SimpleNamespace(
        device_name=lambda: "laptop-kollab",
        trust_level=lambda: "open",
        network_name=lambda: "laptop-kollab-net",
        _state=lambda: SimpleNamespace(state=SimpleNamespace(origin="https://kollabor.ai")),
        remote_agents=AsyncMock(return_value=[]),
        _owner_call=AsyncMock(return_value={"state": "online"}),
    )
    plugin = _make_plugin(relay_agent=relay)
    finished = asyncio.Event()

    async def slow_knocks(action, args):
        await asyncio.sleep(0.2)
        finished.set()
        return {"summary": {"ringing": [], "missed": 0, "notices": []}}

    plugin._knocks = slow_knocks

    result = await plugin._handle_network_status_request()

    assert "knocks" not in result  # the answer did not wait
    await asyncio.wait_for(finished.wait(), 1.0)  # and the work still finished
