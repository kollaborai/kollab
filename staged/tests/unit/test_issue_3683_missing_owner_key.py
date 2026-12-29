import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from plugins.hub import enrollment_client
from plugins.hub.dns.identity import IdentityManager
from plugins.hub.dns.storage import DNSStorage
from plugins.hub.enrollment_client import EnrollmentIssuer
from plugins.hub.relay_client import RelayClient


@pytest.mark.asyncio
async def test_missing_owner_key_sets_aside_directory(tmp_path, monkeypatch):
    origin = "https://kollabor.ai"
    relay = RelayClient(tmp_path / "workspace", state_dir=tmp_path / "network", label="owner")
    relay.state.origin = origin
    relay._store.save()
    relay._state = "online"
    relay._session_id = "1" * 32
    discovery = SimpleNamespace(origin=origin, publisher_principal_id="did:key:z6MkExample", manifest={})
    manager = IdentityManager(DNSStorage(tmp_path / "dns"))
    polls = {}

    class Transport:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def post_signed_retry(self, _key, _path, offer_id, fields, **_kwargs):
            return {"status": "offered", "offer_id": offer_id, "expires_at": fields["expires_at"]}

        async def post_signed(self, _key, _path, offer_id, _fields, **_kwargs):
            polls.setdefault(offer_id, asyncio.Event()).set()
            return {"status": "empty"}

    monkeypatch.setattr(enrollment_client, "EnrollmentHTTPClient", lambda *_a, **_kw: Transport())
    bridge = SimpleNamespace(
        _turn=SimpleNamespace(get=lambda: None),
        commands=SimpleNamespace(
            client=relay,
            _discover=AsyncMock(return_value=(discovery, "", (), False)),
            _relay_url=lambda _result: "wss://kollabor.ai/relay/v1/ws",
        ),
        identity=SimpleNamespace(is_coordinator=True, identity="first", agent_id="first", profile=None),
        plugin=SimpleNamespace(_dns_identity=manager, event_bus=SimpleNamespace(get_service=lambda _name: None)),
        owner=SimpleNamespace(state_dir=tmp_path),
        _closed=False,
    )
    issuer = EnrollmentIssuer(bridge)
    try:
        first = (await issuer.create_offer("kollabor.ai"))["offer_id"]
        await asyncio.wait_for(polls.setdefault(first, asyncio.Event()).wait(), 2)
        (tmp_path / "dns" / "keys" / "first.key").unlink()
        bridge.identity = SimpleNamespace(
            is_coordinator=True, identity="second-agent", agent_id="second-agent", profile=None
        )
        second = (await issuer.create_offer("kollabor.ai"))["offer_id"]
        await asyncio.wait_for(polls.setdefault(second, asyncio.Event()).wait(), 2)
        assert len(list((tmp_path / "network").glob("private-directory.*.replaced"))) == 1
    finally:
        await issuer.close()
