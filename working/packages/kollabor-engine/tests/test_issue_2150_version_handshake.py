"""PhoneLink's initial hello advertises versions and refuses unsupported apps (#2150)."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from kollabor_engine.phone_link import PhoneLink

PHONE_ID = "phone-2150"
PHONE_KEY = "ab" * 32
HOST_SESSION = "cd" * 16


class FakeRelayClient:
    def peers(self):
        return [{"key": PHONE_KEY, "session": "ef" * 16}]

    def status(self):
        return {"session": HOST_SESSION}


def make_phone_link(tmp_path: Path) -> PhoneLink:
    link = PhoneLink(SimpleNamespace(), directory=tmp_path)
    link.records[PHONE_ID] = {"key": PHONE_KEY, "name": "Test phone"}
    link.clients[PHONE_ID] = FakeRelayClient()
    link._event = lambda *_args, **_kwargs: None
    link._invalidate = lambda *_args, **_kwargs: None
    return link


def hello(*, api_version: int | None = 1) -> dict:
    payload = {"public_key": "12" * 32}
    if api_version is not None:
        payload["api_version"] = api_version
    return payload


@pytest.mark.asyncio
async def test_phone_session_hello_carries_host_version_and_features(tmp_path):
    link = make_phone_link(tmp_path)

    response = await link._receive(PHONE_ID, PHONE_KEY, "phone_session", hello())

    assert response["api_version"] == 1
    assert response["min_client_api"] == 1
    assert isinstance(response["kollab_version"], str)
    assert response["kollab_version"]
    assert response["features"] == []


@pytest.mark.asyncio
async def test_phone_session_refuses_api_below_minimum_before_creating_session(
    tmp_path,
):
    link = make_phone_link(tmp_path)

    response = await link._receive(
        PHONE_ID, PHONE_KEY, "phone_session", hello(api_version=0)
    )

    assert response["error_code"] == "app_too_old"
    assert response["min_client_api"] == 1
    assert "public_key" not in response
    assert PHONE_ID not in link.sessions


@pytest.mark.asyncio
async def test_phone_session_treats_missing_api_version_as_current_store_api(tmp_path):
    link = make_phone_link(tmp_path)

    response = await link._receive(
        PHONE_ID, PHONE_KEY, "phone_session", hello(api_version=None)
    )

    assert response["api_version"] == 1
    assert "error_code" not in response
