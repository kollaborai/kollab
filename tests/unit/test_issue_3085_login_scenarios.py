"""In-process shared-login scenarios using isolated OAuth files."""
import asyncio
import base64
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from nacl.signing import SigningKey

from kollabor_ai.oauth import openai_oauth, token_storage
from plugins.hub.login_sync_service import LoginSync


def jwt(iat=1000, exp=2000, identity="person", extra=""):
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    claims = {"iat": iat, "exp": exp, "https://api.openai.com/auth": {
        "chatgpt_account_user_id": identity}, "extra": extra}
    return f'{part({"alg": "none"})}.{part(claims)}.signature'


def tokens(iat=1000, exp=2000, identity="person", extra=""):
    return openai_oauth.OAuthTokens(jwt(iat, exp, identity, extra), "refresh-secret", exp)


class Network:
    def __init__(self):
        self.nodes = {}
        self.dropped = set()
        self.offline = set()
        self.calls = []
        self.now = 1000

    def add(self, path, monkeypatch):
        path.mkdir(exist_ok=True)
        monkeypatch.setattr(token_storage, "get_config_directory", lambda: path)
        monkeypatch.setattr(token_storage, "get_config_directory_candidates", lambda: [path])
        storage = token_storage.OAuthTokenStorage()
        storage._token_path_candidates = lambda provider: [path / "oauth" / f"{provider}.json"]
        key = SigningKey.generate()
        public = key.verify_key.encode().hex()
        state = SimpleNamespace(inviter="", login_recipients=[], login_holders={}, login_from="")
        store = SimpleNamespace(key=key, save=lambda: None)
        client = SimpleNamespace(public_key=public, _store=store, state=state,
                                 members=lambda: list(self.nodes),
                                 status=lambda: {"state": "online"})
        notices = []
        enabled = [True]
        network = self

        class Transport:
            async def request(self, peer, method, payload, timeout):
                network.calls.append((public, peer, payload))
                if peer in network.dropped:
                    return None
                return await network.nodes[peer].receive(public, payload)

        service = LoginSync(client=client, transport=Transport(),
                            online=lambda: {k: "session" for k in self.nodes
                                            if k != public and k not in self.offline},
                            storage=storage, enabled=lambda: enabled[0], device_name=lambda k: k,
                            notice=notices.append, clock=lambda: self.now, sleep=AsyncMock())
        service.test_storage, service.test_notices, service.test_enabled = storage, notices, enabled
        self.nodes[public] = service
        return service


@pytest.fixture
def network(tmp_path, monkeypatch):
    net = Network()
    net.a = net.add(tmp_path / "a", monkeypatch)
    net.b = net.add(tmp_path / "b", monkeypatch)
    monkeypatch.setattr(openai_oauth.OpenAIOAuthClient, "refresh_access_token", AsyncMock())
    return net


@pytest.mark.asyncio
async def test_share_and_status(network):
    a, b = network.a, network.b
    await a.test_storage.store_tokens("openai", tokens())
    await a.share(b._key)
    got = await b.test_storage.read_login("openai")
    assert got is not None and got.network_from == a._key
    await a.tick()
    await b.tick()
    assert a.status()["login"] == b.status()["login"] == "shared"
    assert b.status()["from"] == a._key


@pytest.mark.asyncio
async def test_newer_and_replay(network):
    a, b = network.a, network.b
    await a.test_storage.store_tokens("openai", tokens())
    await a.share(b._key)
    await a.test_storage.store_tokens("openai", tokens(iat=1100))
    await a._send_record(b._key, await a.test_storage.read_login("openai"))
    assert (await b.test_storage.read_login("openai")).access_token == jwt(iat=1100)
    await a.test_storage.store_tokens("openai", tokens(iat=1000))
    assert not await a._send_record(b._key, await a.test_storage.read_login("openai"))
    assert (await b.test_storage.read_login("openai")).access_token == jwt(iat=1100)


@pytest.mark.asyncio
async def test_primary_can_move_network_login(network):
    a, b = network.a, network.b
    b._state().inviter = a._key
    await a.test_storage.store_tokens("openai", tokens())
    await a.share(b._key)
    await a.test_storage.store_tokens("openai", tokens(iat=1100, identity="other"))
    await a._send_record(b._key, await a.test_storage.read_login("openai"))
    assert (await b.test_storage.read_login("openai")).access_token == jwt(iat=1100, identity="other")


@pytest.mark.asyncio
async def test_local_other_identity_is_preserved_and_noticed(network):
    a, b = network.a, network.b
    b._state().inviter = a._key
    await a.test_storage.store_tokens("openai", tokens())
    await b.test_storage.store_tokens("openai", tokens(identity="other"))
    await a.share(b._key)
    await a.share(b._key)
    assert (await b.test_storage.read_login("openai")).access_token == jwt(identity="other")
    assert b.test_notices == ["This computer is logged in to a different ChatGPT account. "
                              "It keeps its own login and does not share the network's."]


@pytest.mark.asyncio
async def test_off_and_leave(network):
    a, b = network.a, network.b
    await a.test_storage.store_tokens("openai", tokens())
    b.test_enabled[0] = False
    await a.share(b._key)
    assert await b.test_storage.read_login("openai") is None
    b.test_enabled[0] = True
    await b.test_storage.logout("openai")
    await a.share(b._key)
    assert await b.test_storage.read_login("openai") is None
    await b.test_storage.store_tokens("openai", tokens())
    await a.share(b._key)
    await b.tick()
    assert await b.leave()
    assert await b.test_storage.read_login("openai") is None


@pytest.mark.asyncio
async def test_two_owners_claim_one_file(network):
    a, b = network.a, network.b
    b._storage = a._storage
    await a.test_storage.store_tokens("openai", tokens())
    answers = await asyncio.gather(a._read(), b._read())
    assert sum(x is not None for x in answers) == 1


@pytest.mark.asyncio
async def test_malformed_and_stranger_do_not_write(network):
    b = network.b
    for peer, body in [("f" * 64, {"op": "question"}), (network.a._key, None),
                       (network.a._key, {"op": "record", "bundle": "x" * 12000})]:
        await b.receive(peer, body)
    assert await b.test_storage.read_login("openai") is None


@pytest.mark.asyncio
async def test_failed_share_retries_when_device_returns(network):
    a, b = network.a, network.b
    await a.test_storage.store_tokens("openai", tokens())
    network.dropped.add(b._key)
    await a.share(b._key)
    assert await b.test_storage.read_login("openai") is None
    network.dropped.clear()
    network.now += 10
    await a.tick()
    assert await b.test_storage.read_login("openai") is not None


@pytest.mark.asyncio
async def test_maker_refreshes_and_delivers_to_holder(network):
    a, b = network.a, network.b
    await a.test_storage.store_tokens("openai", tokens())
    await a.share(b._key)
    await a.tick()
    network.now = 1910
    openai_oauth.OpenAIOAuthClient.refresh_access_token.return_value = tokens(iat=1910, exp=2910)
    await a.tick()
    assert openai_oauth.OpenAIOAuthClient.refresh_access_token.await_count == 1
    assert (await b.test_storage.read_login("openai")).access_token == jwt(iat=1910, exp=2910)


@pytest.mark.asyncio
async def test_refusal_notifies_when_no_newer_record(network):
    a, b = network.a, network.b
    await a.test_storage.store_tokens("openai", tokens())
    await a.share(b._key)
    await a.tick()
    network.now = 1910
    openai_oauth.OpenAIOAuthClient.refresh_access_token.side_effect = openai_oauth.OAuthRefusedError("secret")
    await a.tick()
    assert "ChatGPT login was signed out. Run /login on any device; the others pick it up." in a.test_notices


@pytest.mark.asyncio
async def test_equal_iat_uses_digest_tiebreak(network):
    import hashlib

    a, b = network.a, network.b
    choices = [tokens(extra="one"), tokens(extra="two")]
    low, high = sorted(choices, key=lambda t: hashlib.sha256(t.access_token.encode()).digest())
    await a.test_storage.store_tokens("openai", low)
    await a.share(b._key)
    await a.test_storage.store_tokens("openai", high)
    assert await a._send_record(b._key, await a.test_storage.read_login("openai"))
    assert (await b.test_storage.read_login("openai")).access_token == high.access_token
    await a.test_storage.store_tokens("openai", low)
    assert not await a._send_record(b._key, await a.test_storage.read_login("openai"))
    assert (await b.test_storage.read_login("openai")).access_token == high.access_token


@pytest.mark.asyncio
async def test_unresponsive_online_holder_blocks_refresh(network):
    a, b = network.a, network.b
    await a.test_storage.store_tokens("openai", tokens())
    await a.share(b._key)
    await a.tick()
    network.dropped.add(b._key)
    network.now = 1910
    await a.tick()
    openai_oauth.OpenAIOAuthClient.refresh_access_token.assert_not_awaited()


@pytest.mark.asyncio
async def test_newer_holder_delivers_instead_of_refresh(network):
    a, b = network.a, network.b
    await a.test_storage.store_tokens("openai", tokens())
    await a.share(b._key)
    await a.tick()
    await b.test_storage.store_tokens("openai", tokens(iat=1500, exp=2500))
    network.now = 1910
    await a.tick()
    await asyncio.gather(*list(b._deliveries))
    openai_oauth.OpenAIOAuthClient.refresh_access_token.assert_not_awaited()
    assert (await a.test_storage.read_login("openai")).access_token == jwt(iat=1500, exp=2500)


@pytest.mark.asyncio
async def test_invalid_jwt_never_sent(network):
    a, b = network.a, network.b
    invalid = tokens()
    invalid.access_token = "not-a-jwt"
    await a.test_storage.store_tokens("openai", invalid)
    await a.share(b._key)
    assert await b.test_storage.read_login("openai") is None


@pytest.mark.asyncio
async def test_bad_record_does_not_claim_existing_login(network):
    b = network.b
    await b.test_storage.store_tokens("openai", tokens())
    before = b.test_storage._token_path("openai").read_bytes()
    await b.receive(network.a._key, {"op": "record", "bundle": "not-valid"})
    assert b.test_storage._token_path("openai").read_bytes() == before


@pytest.mark.asyncio
async def test_fallback_when_maker_absent_since_window_start(network):
    a, b = network.a, network.b
    await a.test_storage.store_tokens("openai", tokens())
    await a.share(b._key)
    await b.tick()
    network.offline.add(a._key)
    network.now = 1890
    await b.tick()
    network.now = 1960
    openai_oauth.OpenAIOAuthClient.refresh_access_token.return_value = tokens(iat=1960, exp=2960)
    await b.tick()
    assert openai_oauth.OpenAIOAuthClient.refresh_access_token.await_count == 1
    assert (await b.test_storage.read_login("openai")).made_by == b._key


@pytest.mark.asyncio
async def test_newer_announcement_stops_blocking_after_sixty_seconds(network):
    a, b = network.a, network.b
    await a.test_storage.store_tokens("openai", tokens())
    await a.share(b._key)
    await a.tick()
    await b.test_storage.store_tokens("openai", tokens(iat=1500, exp=2500))
    b._send_record = AsyncMock(return_value=False)
    network.now = 1910
    await a.tick()
    openai_oauth.OpenAIOAuthClient.refresh_access_token.assert_not_awaited()
    network.now = 1971
    openai_oauth.OpenAIOAuthClient.refresh_access_token.return_value = tokens(iat=1971, exp=2971)
    await a.tick()
    assert openai_oauth.OpenAIOAuthClient.refresh_access_token.await_count == 1


@pytest.mark.asyncio
async def test_smaller_refreshing_peer_causes_sixty_second_holdoff(network):
    a, b = sorted((network.a, network.b), key=lambda service: service._key)
    await b.test_storage.store_tokens("openai", tokens())
    await b.share(a._key)
    await b.tick()
    network.now = 1910
    await b.receive(a._key, {"op": "question", "refreshing": True})
    await b.tick()
    openai_oauth.OpenAIOAuthClient.refresh_access_token.assert_not_awaited()
