"""#3071: messages waiting for the owner reach the sidebar's network block."""

import pytest
from kollabor_engine.routes import sessions as sessions_route
from test_network_snapshot import (
    _status,
    local_agents,
    registry,
)  # noqa: F401 (fixtures)

QUIET = {"ringing": [], "missed": 0, "notices": []}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sent, kept",
    [
        (
            {"asks": ["ana-laptop"], "waiting": 2},
            {"asks": ["ana-laptop"], "waiting": 2},
        ),
        (
            {"asks": ["x" * 500, 7, *"abcdef"], "waiting": 9},
            {"asks": ["x" * 64, *"abcd"], "waiting": 9},
        ),
        ({"asks": "ana", "waiting": "2"}, {}),
        ({"asks": [], "waiting": 0}, {}),
    ],
)
async def test_held_messages_ride_the_knock_summary(
    registry, local_agents, sent, kept
):  # noqa: F811
    local_agents.answers["/s/home.sock"] = {
        **_status("mac-net", "mac-box"),
        "knocks": {**QUIET, **sent},
    }

    network = await sessions_route._network_snapshot(registry)

    assert network["networks"][0]["knocks"] == {**QUIET, **kept}
