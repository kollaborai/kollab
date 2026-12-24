"""Phone-originated unpairing is bound to the authenticated relay peer (#2156)."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from kollabor_engine.phone_link import PhoneLink

from plugins.hub.relay_state import RelayError

PHONE_ID = "phone-2156"
PHONE_KEY = "ab" * 32
OTHER_ID = "other-2156"
OTHER_KEY = "cd" * 32


class FakeRelayClient:
    def __init__(self, key: str):
        self.key = key
        self.closed = False

    def peers(self):
        return [{"key": self.key, "session": "ef" * 16}]

    def status(self):
        return {"session": "12" * 16}

    async def close(self):
        self.closed = True


def make_phone_link(tmp_path: Path) -> PhoneLink:
    link = PhoneLink(SimpleNamespace(), directory=tmp_path)
    link.records.update(
        {
            PHONE_ID: {"key": PHONE_KEY, "name": "My Phone", "network": "home"},
            OTHER_ID: {"key": OTHER_KEY, "name": "Work Phone", "network": "home"},
        }
    )
    link.clients[PHONE_ID] = FakeRelayClient(PHONE_KEY)
    link.clients[OTHER_ID] = FakeRelayClient(OTHER_KEY)
    link.start = AsyncMock()
    link._persist = Mock()
    link._invalidate = Mock()
    link.status = AsyncMock(return_value={"phones": []})
    return link


@pytest.mark.asyncio
async def test_phone_unpair_revokes_only_the_authenticated_calling_phone(tmp_path):
    link = make_phone_link(tmp_path)

    response = await link._receive(PHONE_ID, PHONE_KEY, "phone_unpair", {})

    assert response == {"revoked": True}
    assert set(link.records) == {OTHER_ID}
    assert PHONE_ID not in link.sessions
    assert link.clients[PHONE_ID].closed is False
    link._invalidate.assert_called_once_with(
        PHONE_ID,
        cause="revoked",
        peer=PHONE_KEY,
        device_name="My Phone",
        network="home",
    )


@pytest.mark.asyncio
async def test_phone_unpair_rejects_a_request_that_names_another_phone(tmp_path):
    link = make_phone_link(tmp_path)

    with pytest.raises(RelayError, match="does not accept a phone id"):
        await link._receive(PHONE_ID, PHONE_KEY, "phone_unpair", {"phone_id": OTHER_ID})

    assert set(link.records) == {PHONE_ID, OTHER_ID}
    assert link.clients[PHONE_ID].closed is False
    assert link._persist.call_count == 0
