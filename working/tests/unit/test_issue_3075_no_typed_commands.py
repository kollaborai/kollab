"""The web UI has buttons, so what it shows about knocks and networks never says to type a command (#3075)."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from kollabor.panels import connect as connect_panel
from tests.unit.test_knocks import ANA_ROUTE, BOB_ROUTE, _knock, _world
from tests.unit.test_panels_connect import KNOCKS_SNAPSHOT, Hub

KNOCKS = connect_panel.PANELS["connect-knocks"]
CONNECT = connect_panel.PANELS["connect"]


@pytest.mark.parametrize(
    "line, shown",
    [
        (
            "kollabor.ai/c/1a2b3c4d5e6f7a8b unavailable. redialing for 1h, next in 1:00. /connect knocks to stop",
            "Kollabor.ai/c/1a2b3c4d5e6f7a8b unavailable. redialing for 1h, next in 1:00.",
        ),
        (
            "accepted friend-desk. /connect allow friend-desk <agent> lets it message one of your agents",
            "Accepted friend-desk.",
        ),
        ("knocking on kollabor.ai/c/1a2b3c4d5e6f7a8b, rings for 5:00", None),
    ],
)
def test_a_knock_result_drops_the_typed_command(line, shown):
    hub = Hub(knocks=KNOCKS_SNAPSHOT, line=line)
    result = asyncio.run(KNOCKS.act(hub, "knock", {"address": "1a2b3c4d5e6f7a8b"}))
    assert result["ok"] is True
    assert "/connect" not in result["message"]
    assert result["message"] == (shown or line[:1].upper() + line[1:] + ".")


def test_a_taken_name_error_drops_the_typed_command():
    line = (
        "connect: a device named box is already on this network; "
        "it must pick another name (/connect name) and knock again"
    )
    result = asyncio.run(KNOCKS.act(Hub(knocks=KNOCKS_SNAPSHOT, line=line), "accept", {"id": "ringing:" + "1" * 32}))
    assert result["ok"] is False
    assert result["message"].endswith("it must pick another name and knock again")


@pytest.mark.asyncio
async def test_a_notice_drops_the_command_the_terminal_line_keeps(tmp_path):
    world = _world(tmp_path, links_changed=AsyncMock())
    world.svc.store.contacts[ANA_ROUTE] = True  # expected: its first knock is accepted without ringing
    task = asyncio.create_task(world.svc.on_frame(_knock(world, device="ana-laptop")))
    for _ in range(20):
        await asyncio.sleep(0)
        if world.svc._answers:
            break
    for future in world.svc._answers.values():
        future.set_result("answered")
    await task

    assert any("/connect allow ana-laptop" in line for line in world.said)
    [notice] = world.svc.summary()["notices"]
    assert notice["text"] == "ana-laptop knocked and was accepted, as expected"


def test_the_network_panel_and_halt_lines_name_no_command():
    assert "/connect" not in json.dumps(asyncio.run(CONNECT.describe(Hub(), {})))
    assert "/connect" not in connect_panel.PROPOSED_LINE


def test_the_terminal_still_says_how_to_stop(tmp_path):
    world = _world(tmp_path)
    line = asyncio.run(world.svc.knock("relay.example", BOB_ROUTE, "hello", "ops"))
    assert line.endswith("/connect knocks to stop")
