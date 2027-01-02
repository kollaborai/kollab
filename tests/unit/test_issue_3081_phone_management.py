"""A paired phone manages PhoneLink and sets up the network the same as the computer (#3081)."""

import secrets
from types import SimpleNamespace

import pytest
from kollabor_engine import phone_link
from kollabor_engine.phone_link import PhoneLink, PhoneLinkError
from kollabor_engine.phonelink_events import actor_from_request

from tests.unit.test_phone_link import secure_phone, setup_link  # noqa: F401

ROUTES_A_PHONE_MAY_CALL = [
    ("GET", "/phonelink"),
    ("GET", "/phonelink/events"),
    ("POST", "/phonelink/refresh"),
    ("POST", "/phonelink/phones"),
    ("POST", "/phonelink/phones/0123abcd/approve"),
    ("DELETE", "/phonelink/phones/0123abcd"),
    ("GET", "/setup/panels/setup"),
    ("GET", "/setup/panels/connect"),
    ("POST", "/setup/panels/setup/actions/finish"),
    ("POST", "/setup/panels/connect/actions/join"),
    ("POST", "/setup/panels/connect/actions/new_code"),
    ("POST", "/network/halt/connect-halt/actions/propose_resume"),
    ("POST", "/network/halt/connect-halt/actions/confirm_resume"),
    ("POST", "/network/halt/connect-halt/actions/resume_local"),
    ("POST", "/network/halt/connect-halt/actions/confirm_revoke"),
]

PATHS_THE_APP_DOES_NOT_CALL = [
    ("POST", "/phonelink/review-invite"),
    ("GET", "/phonelink/invite"),
    ("PUT", "/phonelink/phones/0123abcd"),
    ("POST", "/phonelink/phones/0123abcd/approve/again"),
    ("GET", "/setup/panels/providers"),
    ("DELETE", "/setup/panels/connect"),
    ("GET", "/setup/other"),
]


@pytest.mark.parametrize(("method", "path"), ROUTES_A_PHONE_MAY_CALL)
def test_a_phone_may_invite_approve_revoke_and_set_up_the_network(method, path):
    assert phone_link.management_route_allowed(method, path)


@pytest.mark.parametrize(("method", "path"), PATHS_THE_APP_DOES_NOT_CALL)
def test_paths_the_app_does_not_call_stay_refused(method, path):
    assert not phone_link.management_route_allowed(method, path)


def test_phonelink_and_setup_are_phone_roots():
    assert {"phonelink", "setup", "network"} <= phone_link.API_ROOTS


def test_the_relay_gate_lets_an_approval_through_with_its_confirmation_flag():
    path, headers = PhoneLink._validate_http_request(
        "POST",
        "/phonelink/phones/0123abcd/approve",
        [
            ["content-type", "application/json"],
            ["x-kollab-confirmation-shown", "true"],
            ["x-kollab-client", "cli"],
            ["x-kollab-plugin-remote", "0"],
        ],
        20,
    )
    assert path == "/phonelink/phones/0123abcd/approve"
    names = [name.lower() for name, _ in headers]
    assert names == ["content-type", "x-kollab-confirmation-shown"]


def test_the_relay_gate_refuses_the_review_invite():
    with pytest.raises(PhoneLinkError, match="available only on the computer"):
        PhoneLink._validate_http_request("POST", "/phonelink/review-invite", [], 0)


def _request(headers):
    return SimpleNamespace(headers=headers, method="POST", client=SimpleNamespace(host="127.0.0.1"))


def test_an_approval_from_a_phone_is_recorded_as_the_phone():
    actor = actor_from_request(_request({"x-kollab-plugin-remote": "phone"}), "/phonelink/phones/{identifier}/approve")
    assert actor["client_kind"] == "phone"


def test_a_local_client_cannot_claim_to_be_a_phone():
    actor = actor_from_request(_request({"x-kollab-client": "phone"}), "/phonelink")
    assert actor["client_kind"] != "phone"


@pytest.mark.asyncio
async def test_a_phone_reaches_phonelink_but_not_the_review_invite(setup_link):  # noqa: F811
    packet = await secure_phone(setup_link)
    started = await packet(op="start", id=secrets.token_hex(16), method="GET", path="/phonelink", headers=[], size=0)
    assert "available only on the computer" not in started.get("error", "")
    refused = await packet(
        op="start", id=secrets.token_hex(16), method="POST", path="/phonelink/review-invite", headers=[], size=0
    )
    assert "available only on the computer" in refused.get("error", "")
