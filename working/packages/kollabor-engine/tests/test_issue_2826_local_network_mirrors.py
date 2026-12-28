"""Local relay mirrors are identified by machine identity, not device name."""

import hashlib
import json
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.network_aggregate import aggregate_network_snapshot

from plugins.hub.relay_agent import RelayAgentBridge

WORKSPACE = "/Users/box"
MACHINE_ID = "a" * 32


def _legacy_and_unjoined_memberships(root):
    digest = hashlib.sha256(WORKSPACE.encode()).hexdigest()
    legacy = root / "network" / digest / "state.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text(
        json.dumps(
            {
                "origin": "https://relay.example",
                "network_name": "home-net",
                "room": "shared-room",
                "device_name": "box",
                "enabled": True,
            }
        )
    )
    joined = root / "workspaces" / ("b" * 64) / "networks" / "unjoined" / "state.json"
    joined.parent.mkdir(parents=True)
    joined.write_text(
        json.dumps(
            {
                "origin": "https://relay.example",
                "room": "shared-room",
                "device_name": "box-project",
                "enabled": True,
            }
        )
    )
    (root / "machine-id").write_text(f"{MACHINE_ID}\n")


def test_local_mirrors_filter_by_machine_identity_with_legacy_unjoined_membership(tmp_path):
    _legacy_and_unjoined_memberships(tmp_path)
    live = {
        "networks": [
            {
                "network": "home-net",
                "device": "box",
                "remote": [
                    {
                        "name": "koordinator",
                        "device": "box-project",
                        "handle": "koordinator@box-project",
                        "machine_id": MACHINE_ID,
                        "state": "offline",
                    },
                    {
                        "name": "lapis",
                        "device": "box-project",
                        "handle": "lapis@box-project",
                        "machine_id": "b" * 32,
                        "state": "idle",
                    },
                    {
                        "name": "ruby",
                        "device": "box-project",
                        "handle": "ruby@box-project",
                        "state": "idle",
                    },
                ],
            }
        ]
    }

    result = aggregate_network_snapshot(home=tmp_path, workspace=WORKSPACE, live=live)

    agents = result["networks"][0]["devices"][0]["workspaces"][0]["agents"]
    assert [row["name"] for row in agents] == ["lapis", "ruby"]


@pytest.mark.asyncio
async def test_relay_bridge_carries_only_valid_machine_ids():
    bridge = RelayAgentBridge.__new__(RelayAgentBridge)
    bridge._owner_call = AsyncMock(
        return_value={
            "agents": [
                {
                    "name": "koordinator",
                    "device": "same-name",
                    "state": "idle",
                    "address": "relay:address",
                    "is_coordinator": True,
                    "workspace_id": "c" * 32,
                    "machine_id": MACHINE_ID,
                },
                {
                    "name": "lapis",
                    "device": "same-name",
                    "state": "idle",
                    "address": "relay:address",
                    "is_coordinator": False,
                    "workspace_id": "d" * 32,
                    "machine_id": "invalid",
                },
                {
                    "name": "ruby",
                    "device": "same-name",
                    "state": "idle",
                    "address": "relay:address",
                    "is_coordinator": False,
                    "workspace_id": "e" * 32,
                },
            ]
        }
    )

    rows = await bridge.remote_agents()

    assert len(rows) == 3
    assert rows[0]["machine_id"] == MACHINE_ID
    assert all("machine_id" not in row for row in rows[1:])
