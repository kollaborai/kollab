"""Role labels survive local presence export and the remote network row path."""

pytest_plugins = ("unit.test_relay_agent_bridge", "unit.test_hub_local_directory")

from dataclasses import replace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.network_aggregate import _ingest_remote_rows

from .test_relay_agent_bridge import _directory_reply, address


def test_local_presence_exports_role_metadata_to_the_directory(directory):
    view, publish = directory
    _, _, workspace = publish(
        "one",
        agent_name="claims-agent",
        display_name="Claims Specialist",
        division="Claims",
    )

    [agent] = view.agents(workspace)
    [row] = view.publishable_agents(workspace, "b" * 32)

    assert (agent.display_name, agent.division) == ("Claims Specialist", "Claims")
    assert (row["display_name"], row["division"]) == ("Claims Specialist", "Claims")


@pytest.mark.asyncio
async def test_remote_network_rows_keep_role_metadata_through_sidebar_aggregation(bridges):
    members, _ = bridges
    (left, _, _, _), (right, _, _, _) = members
    left.secure_transport.request = AsyncMock(
        return_value=_directory_reply(
            right,
            agent_type="claims-agent",
            display_name="Claims Specialist",
            division="Claims",
        )
    )

    await left._rpc_directory({"peer": right.commands.client.public_key})
    [row] = [item for item in await left.remote_agents() if item["address"] == address(right)]
    blocks = [{"id": "network", "devices": []}]
    _ingest_remote_rows(
        blocks,
        [row],
        network_id="network",
        network_name="Claims",
        device="local",
    )

    [agent] = blocks[0]["devices"][0]["workspaces"][0]["agents"]
    assert (agent["display_name"], agent["division"]) == ("Claims Specialist", "Claims")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("display_name", None),
        ("display_name", "x" * 129),
        ("division", None),
        ("division", "Claims\nOps"),
    ],
)
@pytest.mark.asyncio
async def test_remote_directory_rejects_malformed_role_metadata(bridges, field, value):
    members, _ = bridges
    (left, _, _, _), (right, _, _, _) = members
    left.secure_transport.request = AsyncMock(
        return_value=_directory_reply(
            right,
            agent_type="claims-agent",
            **{field: value},
        )
    )

    await left._rpc_directory({"peer": right.commands.client.public_key})

    assert [row for row in await left.remote_agents() if row["address"] == address(right)] == []


@pytest.mark.asyncio
async def test_directory_role_metadata_is_opt_in_for_legacy_requesters(bridges):
    members, _ = bridges
    (left, _, _, _), (right, _, _, _) = members
    right.directory.rows[0] = replace(
        right.directory.rows[0],
        agent_type="claims-agent",
        display_name="Claims Specialist",
        division="Claims",
    )
    original_export = right.directory.publishable_agents

    def export_with_role_metadata(*args, **kwargs):
        rows = original_export(*args, **kwargs)
        rows[0].update(display_name="Claims Specialist", division="Claims")
        return rows

    right.directory.publishable_agents = export_with_role_metadata

    opted_in = await right._receive(
        left.commands.client.public_key,
        "directory",
        {"agent_type": True},
        _secure=True,
    )
    legacy = await right._receive(
        left.commands.client.public_key,
        "directory",
        {},
        _secure=True,
    )

    assert opted_in["agents"][0]["display_name"] == "Claims Specialist"
    assert opted_in["agents"][0]["division"] == "Claims"
    assert "display_name" not in legacy["agents"][0]
    assert "division" not in legacy["agents"][0]
