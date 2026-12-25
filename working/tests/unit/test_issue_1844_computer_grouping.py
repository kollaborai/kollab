"""Other computers group a joined folder's agents under its computer (#1844).

docs/specs/computer-network-membership.md, "Grouping under the computer".
A folder that joined through another folder on the same computer says so in
its directory rows (the inviter's public key and its folder name). A receiver
honors that only when the named member vouched for the folder, and turns the
key into its own name for that computer: no key ever reaches a row.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from kollabor_engine.network_aggregate import _ingest_remote_rows
from nacl.signing import SigningKey

from plugins.hub import relay_agent as relay_agent_module
from plugins.hub.device_record import computer_keys

from .test_relay_agent_bridge import _directory_reply, address, bridges  # noqa: F401

LAPTOP = SigningKey(bytes(range(32)))  # fixed: test ids must match across xdist workers
LAPTOP_KEY = LAPTOP.verify_key.encode().hex()


def _seed(path, key: SigningKey) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(key.encode().hex() + "\n")
    path.chmod(0o600)  # key files are private, like the real ones


def test_computer_keys_are_every_folder_key_on_this_computer(tmp_path):
    folder, legacy, device = SigningKey.generate(), SigningKey.generate(), SigningKey.generate()
    _seed(tmp_path / "workspaces" / "a" / "networks" / "n1" / "device.key", folder)
    _seed(tmp_path / "network" / "b" / "device.key", legacy)
    _seed(tmp_path / "device" / "networks" / "n1" / "key", device)
    (tmp_path / "network" / "c").mkdir(parents=True)
    (tmp_path / "network" / "c" / "device.key").write_text("not a key\n")

    keys = computer_keys(tmp_path)

    assert keys == {
        folder.verify_key.encode().hex(),
        legacy.verify_key.encode().hex(),
        device.verify_key.encode().hex(),
    }


def test_computer_keys_of_an_empty_home_are_none(tmp_path):
    assert computer_keys(tmp_path / "missing") == frozenset()


# -- the folder that joined: what its directory says -------------------------


@pytest.mark.asyncio
async def test_a_folder_that_joined_through_its_computer_names_it(bridges, monkeypatch):  # noqa: F811
    members, _ = bridges
    (left, _, _, _), (right, _, _, _) = members
    right.commands.client.state.inviter = LAPTOP_KEY
    monkeypatch.setattr(relay_agent_module, "computer_keys", lambda: frozenset({LAPTOP_KEY}))

    result = await right._receive(
        left.commands.client.public_key, "directory", {"agent_type": True}, _secure=True
    )

    row = result["agents"][0]
    assert row["computer"] == LAPTOP_KEY
    assert row["folder"] == right.workspace.name


@pytest.mark.asyncio
async def test_a_folder_that_joined_from_another_computer_says_nothing(bridges, monkeypatch):  # noqa: F811
    members, _ = bridges
    (left, _, _, _), (right, _, _, _) = members
    right.commands.client.state.inviter = LAPTOP_KEY
    monkeypatch.setattr(relay_agent_module, "computer_keys", lambda: frozenset())

    result = await right._receive(
        left.commands.client.public_key, "directory", {"agent_type": True}, _secure=True
    )

    assert "computer" not in result["agents"][0]
    assert "folder" not in result["agents"][0]


# -- another computer: what it shows -------------------------------------------


def _vouched(left, right_key: str, voucher: str = LAPTOP_KEY) -> None:
    state = left.commands.client.state
    state.approvals.append(LAPTOP_KEY)
    state.peer_devices[LAPTOP_KEY] = "laptop"
    state.vouched_by[right_key] = [voucher]


@pytest.mark.asyncio
async def test_a_vouched_folder_is_shown_under_its_computer(bridges):  # noqa: F811
    members, _ = bridges
    (left, _, _, _), (right, _, _, _) = members
    right_key = right.commands.client.public_key
    _vouched(left, right_key)
    left.secure_transport.request = AsyncMock(
        return_value=_directory_reply(right, computer=LAPTOP_KEY, folder="kollab")
    )

    await left._rpc_directory({"peer": right_key})
    (row,) = [r for r in await left.remote_agents() if r["address"] == address(right)]

    assert row["computer"] == "laptop"
    assert row["workspace"] == "kollab"
    assert row["device"] != "laptop"  # addressing keeps the folder's own device name
    assert LAPTOP_KEY not in repr(row)


@pytest.mark.asyncio
async def test_a_claim_no_member_vouched_for_is_dropped(bridges):  # noqa: F811
    members, _ = bridges
    (left, _, _, _), (right, _, _, _) = members
    right_key = right.commands.client.public_key
    _vouched(left, right_key, voucher="f" * 64)  # someone else vouched
    left.secure_transport.request = AsyncMock(
        return_value=_directory_reply(right, computer=LAPTOP_KEY, folder="kollab")
    )

    await left._rpc_directory({"peer": right_key})
    (row,) = [r for r in await left.remote_agents() if r["address"] == address(right)]

    assert "computer" not in row and "workspace" not in row
    assert LAPTOP_KEY not in repr(row)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "computer, folder",
    [("zz", "kollab"), (LAPTOP_KEY, ""), (LAPTOP_KEY, "a" * 64), (LAPTOP_KEY, "x\ny")],
    ids=["short-key", "empty-folder", "long-folder", "control-char-folder"],
)
async def test_a_malformed_claim_is_dropped_and_the_agent_kept(bridges, computer, folder):  # noqa: F811
    members, _ = bridges
    (left, _, _, _), (right, _, _, _) = members
    right_key = right.commands.client.public_key
    _vouched(left, right_key)
    left.secure_transport.request = AsyncMock(
        return_value=_directory_reply(right, computer=computer, folder=folder)
    )

    await left._rpc_directory({"peer": right_key})
    (row,) = [r for r in await left.remote_agents() if r["address"] == address(right)]

    assert "computer" not in row and "workspace" not in row


def test_the_sidebar_groups_a_folder_under_its_computer():
    blocks = [{"id": "net", "name": "home-net", "devices": []}]
    rows = [
        {"name": "lapis", "device": "laptop", "handle": "lapis@laptop"},
        {"name": "onyx", "device": "laptop-kollab", "handle": "onyx@laptop-kollab",
         "computer": "laptop", "workspace": "kollab"},
    ]

    _ingest_remote_rows(blocks, rows, network_id="net", network_name="home-net", device="desk")

    (laptop,) = blocks[0]["devices"]
    assert laptop["device"] == "laptop"
    by_label = {ws["label"]: ws["agents"] for ws in laptop["workspaces"]}
    assert [a["handle"] for a in by_label["kollab"]] == ["onyx@laptop-kollab"]
    assert by_label["kollab"][0]["device"] == "laptop-kollab"
    assert [a["handle"] for a in by_label[""]] == ["lapis@laptop"]
