"""Role labels survive local presence export and the remote network row path."""

pytest_plugins = ("unit.test_relay_agent_bridge",)

import json
import os
import socket
import time
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.network_aggregate import _ingest_remote_rows

from kollabor_config.config_utils import encode_project_path
from plugins.hub.local_directory import LocalAgentDirectory

from .test_relay_agent_bridge import _directory_reply, address


def test_local_presence_exports_role_metadata_to_the_directory(tmp_path):
    config = tmp_path / "config"
    workspace = tmp_path / "project"
    workspace.mkdir()
    socket_root = tmp_path / "sockets"
    socket_root.mkdir(mode=0o700)
    route = socket_root / "agent.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(route))
    route.chmod(0o600)
    presence = config / "projects" / encode_project_path(workspace) / "hub" / "presence"
    presence.mkdir(parents=True)
    (presence / "claims-agent.json").write_text(
        json.dumps(
            {
                "agent_id": "claims-agent",
                "identity": "claims-agent",
                "agent_name": "claims-agent",
                "display_name": "Claims Specialist",
                "division": "Claims",
                "project": str(workspace),
                "pid": os.getpid(),
                "socket_path": str(route),
                "last_heartbeat": time.time(),
                "state": "ready",
                "is_coordinator": False,
            }
        ),
        encoding="utf-8",
    )
    (presence / "claims-agent.json").chmod(0o600)
    try:
        directory = LocalAgentDirectory(config, socket_dir=socket_root)
        [agent] = directory.agents(workspace)
        [row] = directory.publishable_agents(workspace, "b" * 32)

        assert (agent.display_name, agent.division) == ("Claims Specialist", "Claims")
        assert (row["display_name"], row["division"]) == ("Claims Specialist", "Claims")
    finally:
        listener.close()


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
