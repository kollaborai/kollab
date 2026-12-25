"""Allow: which of this device's agents an accepted knock may message (#3041)."""

import pytest
from nacl.signing import SigningKey

from kollabor.panels import PanelError
from tests.unit.test_knock_accept import _SENDER, _accept, _bridge
from tests.unit.test_panels_connect import KNOCKS, KNOCKS_SNAPSHOT, Hub

KEY = "c" * 64


async def _list(bridge) -> dict:
    result = await bridge._rpc_knocks({"agent_id": "local-agent", "action": "list", "args": {}})
    return result["snapshot"]


@pytest.mark.asyncio
async def test_the_knock_list_names_accepted_devices_and_their_grants(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    member = SigningKey.generate().verify_key.encode().hex()
    bridge.commands.client.approve(member)  # a network member on open trust reaches every agent anyway
    assert (await _list(bridge))["allow"] == []

    await _accept(bridge)
    assert (await _list(bridge))["allow"] == [
        {
            "key": _SENDER, "device": "ana-laptop", "trust": "agents", "held": [], "waiting": 0,
            "agents": [{"name": "operator", "allowed": False, "online": True}],
        }
    ]

    room = bridge.commands.client.state.room
    bridge.store.grant(room, _SENDER, "operator")
    bridge.store.grant(room, _SENDER, "gone-agent")  # granted earlier, offline now: still listed to remove
    assert (await _list(bridge))["allow"][0]["agents"] == [
        {"name": "gone-agent", "allowed": True, "online": False},
        {"name": "operator", "allowed": True, "online": True},
    ]
    await bridge.close()


def _hub(**over):
    snap = dict(KNOCKS_SNAPSHOT, allow=[{
        "key": KEY,
        "device": "ana-laptop",
        "agents": [
            {"name": "koordinator", "allowed": True, "online": True},
            {"name": "lapis", "allowed": False, "online": True},
            {"name": "ruby", "allowed": True, "online": False},
        ],
    }])
    return Hub(knocks=snap, **over)


@pytest.mark.asyncio
async def test_the_knocks_panel_lists_each_agent_under_allow():
    panel = await KNOCKS.describe(_hub(), {})
    rows = [row for row in panel["rows"] if row["id"].startswith("allow:")]
    assert [(row["id"], row["label"], row["group"]) for row in rows] == [
        (f"allow:{KEY}:koordinator", "koordinator", "Allow ana-laptop"),
        (f"allow:{KEY}:lapis", "lapis", "Allow ana-laptop"),
        (f"allow:{KEY}:ruby", "ruby", "Allow ana-laptop"),
    ]
    assert [row["actions"] for row in rows] == [["disallow"], ["allow"], ["disallow"]]
    assert [row["badges"] for row in rows] == [[], [], []]  # the detail says it; no pill
    assert rows[0]["detail"] == "ana-laptop can message this agent"
    assert rows[1]["detail"] == "ana-laptop cannot message this agent"
    assert rows[2]["detail"] == "ana-laptop can message this agent · offline"
    assert {"id": "allow", "label": "Allow"} in panel["row_actions"]
    assert {"id": "disallow", "label": "Remove"} in panel["row_actions"]


@pytest.mark.asyncio
async def test_with_no_accepted_knock_allow_says_how_to_get_one():
    panel = await KNOCKS.describe(Hub(), {})
    assert not any(row["id"].startswith("allow:") for row in panel["rows"])
    assert panel["empty_groups"] == [{
        "group": "Allow",
        "reason": "Accept a knock, then choose here which of your agents that device may message.",
    }]


@pytest.mark.asyncio
async def test_allow_and_remove_run_the_connect_grant_commands():
    hub = _hub(connect={
        f"allow {KEY} lapis": "conversation allowed: ana-laptop -> lapis; local tool permissions still apply",
        f"deny {KEY} koordinator": "conversation grant revoked; affected work cancelled",
    })
    allowed = await KNOCKS.act(hub, "allow", {"id": f"allow:{KEY}:lapis"})
    removed = await KNOCKS.act(hub, "disallow", {"id": f"allow:{KEY}:koordinator"})
    assert [call for call in hub.calls if call[0] == "connect"] == [
        ("connect", f"allow {KEY} lapis"),
        ("connect", f"deny {KEY} koordinator"),
    ]
    assert allowed["ok"] and allowed["message"] == "ana-laptop can now message lapis."
    assert removed["ok"] and removed["message"] == "ana-laptop can no longer message koordinator."


@pytest.mark.asyncio
async def test_allow_refuses_a_pair_the_panel_does_not_show():
    hub = _hub()
    for action, row_id in (
        ("allow", f"allow:{KEY}:koordinator"),  # already allowed
        ("disallow", f"allow:{KEY}:lapis"),  # not allowed
        ("allow", f"allow:{'d' * 64}:lapis"),  # not an accepted device
        ("allow", f"allow:{KEY}:lapis extra"),
    ):
        with pytest.raises(PanelError) as err:
            await KNOCKS.act(hub, action, {"id": row_id})
        assert err.value.status == 404
    assert not [call for call in hub.calls if call[0] == "connect"]


@pytest.mark.asyncio
async def test_a_refused_grant_shows_the_reason():
    hub = _hub(connect={f"allow {KEY} lapis": "connect: grant requires an online agent name in this workspace"})
    result = await KNOCKS.act(hub, "allow", {"id": f"allow:{KEY}:lapis"})
    assert result["ok"] is False and result["message"] == "Grant requires an online agent name in this workspace"
