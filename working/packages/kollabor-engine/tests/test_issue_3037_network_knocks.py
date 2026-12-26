"""#3037: the knock summary a local agent answers reaches the sidebar's network block.

It is live state: shown while an agent here answers, never written to the
saved roster, so a network nobody answers for shows no stale knock.
"""

import json

import pytest
from kollabor_engine.network_aggregate import merge_view_and_memberships
from kollabor_engine.routes import sessions as sessions_route
from test_network_roster import LAPIS, home, live
from test_network_snapshot import _status, local_agents, registry  # noqa: F401 (fixtures)

RINGING = {"ringing": ["ana-laptop"], "missed": 1, "notices": [{"at": 1000, "text": "bob-desk accepted."}]}


@pytest.mark.asyncio
async def test_the_answering_agents_knock_summary_rides_its_network(registry, local_agents):  # noqa: F811
    local_agents.answers["/s/home.sock"] = {**_status("mac-net", "mac-box"), "knocks": RINGING}

    network = await sessions_route._network_snapshot(registry)

    assert network["networks"][0]["knocks"] == RINGING


@pytest.mark.asyncio
async def test_a_later_same_network_owner_keeps_its_knock_summary(registry, local_agents):  # noqa: F811
    local_agents.answers["/s/home.sock"] = _status("mac-net", "mac-box")
    local_agents.answers["/s/chat.sock"] = {
        **_status("mac-net", "mac-box"),
        "knocks": RINGING,
    }
    local_agents.answers["/s/other.sock"] = _status("mac-net", "mac-box")

    network = await sessions_route._network_snapshot(registry)

    assert network["networks"][0]["knocks"] == RINGING


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "knocks, kept",
    [
        (None, None),
        ("ringing", None),
        ({"ringing": ["x" * 500, 7], "missed": -3, "notices": [{"at": "soon", "text": 9}]},
         {"ringing": ["x" * 64], "missed": 0, "notices": []}),
        ({"ringing": [f"d{i}" for i in range(20)], "missed": 2, "notices": []},
         {"ringing": [f"d{i}" for i in range(5)], "missed": 2, "notices": []}),
    ],
)
async def test_a_malformed_summary_is_trimmed_or_dropped(registry, local_agents, knocks, kept):  # noqa: F811
    answer = _status("mac-net", "mac-box")
    if knocks is not None:
        answer["knocks"] = knocks
    local_agents.answers["/s/home.sock"] = answer

    network = await sessions_route._network_snapshot(registry)

    assert network["networks"][0].get("knocks") == kept


def test_the_view_shows_knocks_but_never_saves_them(tmp_path):
    answer = {**home(LAPIS), "knocks": RINGING}

    view = sessions_route._network_view(live(answer), now=1000.0)

    assert view["networks"][0]["knocks"] == RINGING
    saved = json.loads(sessions_route._network_cache_path().read_text())
    assert "knocks" not in json.dumps(saved)

    # Nobody answers now: the last roster shows, without the stale knock.
    later = sessions_route._network_view(live(), now=1500.0)
    assert "knocks" not in later["networks"][0]


def test_the_sidebar_block_carries_the_knocks(tmp_path):
    view = sessions_route._network_view(live({**home(LAPIS), "knocks": RINGING}), now=1000.0)

    merged = merge_view_and_memberships(view, home=tmp_path, workspace=str(tmp_path))

    block = next(block for block in merged["networks"] if block.get("live"))
    assert block["knocks"] == RINGING
