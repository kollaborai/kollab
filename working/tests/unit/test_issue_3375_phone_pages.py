"""A paired phone opens the pages that the computer opens (#3375)."""

import re
import secrets
from pathlib import Path

import pytest
from kollabor_engine import phone_link
from kollabor_engine.phone_link import PhoneLink
from kollabor_engine.server import create_app

from tests.unit.test_phone_link import secure_phone, setup_link  # noqa: F401

API_CLIENT = Path(__file__).parents[2] / "packages/kollabor-webui/frontend/src/api.ts"


def first_part(path):
    return path.strip("/").split("/")[0]


def test_a_phone_reaches_every_address_the_app_calls():
    named = set(re.findall(r'[`"]/([a-z][a-z-]*)(?=[/`"?$])', API_CLIENT.read_text(encoding="utf-8")))
    served = {first_part(path) for path in create_app().openapi()["paths"]}
    called = named & served
    assert {"sessions", "agents", "media"} <= called, "the search still finds the app's addresses"
    # remote_plugin_route_allowed decides about plugins.
    assert called - {"plugins"} - phone_link.API_ROOTS == set()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/media?session_id=s1"),
        ("GET", "/media/0123abcd?session_id=s1"),
        ("GET", "/agent-types?workspace=%2Fproject"),
        ("PUT", "/agent-types/reviewer"),
        ("GET", "/skills"),
        ("GET", "/tools"),
        ("GET", "/loadouts"),
        ("PUT", "/loadouts/fast"),
        ("PUT", "/jobs"),
        ("GET", "/device-settings/remote-edits"),
        ("GET", "/sessions/s1/panels/voice"),
        ("POST", "/sessions/s1/panels/voice/actions/select"),
        ("GET", "/plugins/voice/settings?kind=built-in"),
    ],
)
def test_the_pages_of_the_app_load_on_a_phone(method, path):
    assert PhoneLink._validate_http_request(method, path, [], 0)[0] == path.split("?")[0].replace("%2F", "/")


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/voice/sessions/v1/join"),
        ("POST", "/voice/sessions/v1/turns"),
        ("DELETE", "/sessions/s1/voice"),
        ("GET", "/sessions/s1/voice/anything"),
        ("GET", "/voice"),
    ],
)
def test_a_phone_still_has_no_other_voice_call_address(method, path):
    assert not phone_link.voice_route_allowed(method, path)


@pytest.mark.asyncio
async def test_the_gallery_loads_through_the_link(setup_link):  # noqa: F811
    packet = await secure_phone(setup_link)
    started = await packet(
        op="start", id=secrets.token_hex(16), method="GET", path="/media?session_id=s1", headers=[], size=0
    )
    assert "error" not in started
