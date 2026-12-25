"""A join request carries the id of the offer it used (#1844).

The engine's one-click "Use This Computer's Network" makes an offer in the
folder that holds the network and accepts only the request made with that
offer. docs/specs/computer-network-membership.md, "Exact request match".
"""

from __future__ import annotations

import json
from dataclasses import fields
from types import SimpleNamespace

import pytest

from plugins.hub.enrollment_client import EnrollmentApprovalRequest
from plugins.hub.relay_commands import ConnectSnapshot, JoinRequestRow

from .test_connect_no_keys_on_screen import _commands

OFFER = "ab" * 16


def _row(**extra) -> SimpleNamespace:
    return SimpleNamespace(
        enrollment_id="f" * 32,
        device_name="kollab-folder",
        device_key_fingerprint="7a7a" + "0" * 56 + "1b1b",
        credential_categories=(),
        **extra,
    )


def test_approval_request_has_a_hidden_offer_id():
    field = next(f for f in fields(EnrollmentApprovalRequest) if f.name == "offer_id")
    assert field.repr is False
    assert field.default == ""


@pytest.mark.asyncio
async def test_snapshot_rows_carry_the_offer_id_on_the_wire_only(tmp_path):
    commands = _commands(tmp_path)
    commands.agent_bridge.pending_enrollment_requests = lambda *, source_agent: [
        _row(offer_id=OFFER)
    ]
    snapshot = await commands.connect_snapshot()
    (row,) = snapshot.requests
    assert row.offer_id == OFFER
    assert OFFER not in repr(row)
    wire = json.loads(json.dumps(snapshot.to_wire()))
    assert wire["requests"][0]["offer_id"] == OFFER
    assert ConnectSnapshot.from_wire(wire).requests[0].offer_id == OFFER


@pytest.mark.asyncio
async def test_a_row_without_a_live_offer_sends_an_empty_offer_id(tmp_path):
    commands = _commands(tmp_path)
    commands.agent_bridge.pending_enrollment_requests = lambda *, source_agent: [_row()]
    snapshot = await commands.connect_snapshot()
    assert snapshot.requests[0].offer_id == ""


def _wire(**row) -> dict:
    return {
        "network": "laptop-net",
        "domain": "kollabor.ai",
        "trust": "open",
        "device": "laptop",
        "relay_online": True,
        "knocks": 0,
        "local_agents": [],
        "remote_agents": [],
        "offline_devices": [],
        "config_from": "",
        "requests": [
            {
                "enrollment_id": "f" * 32,
                "device": "kollab-folder",
                "fingerprint": "7a7a-1b1b",
                "categories": [],
                **row,
            }
        ],
    }


def test_an_older_daemon_without_offer_ids_still_parses():
    assert ConnectSnapshot.from_wire(_wire()).requests[0].offer_id == ""


@pytest.mark.parametrize("bad", ["XYZ", "ab" * 17, 7, None])
def test_a_malformed_offer_id_is_refused(bad):
    with pytest.raises(ValueError):
        ConnectSnapshot.from_wire(_wire(offer_id=bad))


def test_join_request_row_offer_id_defaults_empty():
    row = JoinRequestRow(enrollment_id="f" * 32, device="d", fingerprint="x")
    assert row.offer_id == ""
