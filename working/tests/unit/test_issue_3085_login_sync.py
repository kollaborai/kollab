"""One ChatGPT login on several devices (#3085): real login files, a simulated
network and clock, and a stand-in for OpenAI whose refresh tokens work once."""

import asyncio
import base64
import hashlib
import json
import logging
from types import SimpleNamespace

import pytest
from nacl.signing import SigningKey

from kollabor_ai.oauth import openai_oauth, token_storage
from plugins.hub import login_sync_service as service_module
from plugins.hub.config_sync import seal
from plugins.hub.login_sync import MAX_DEVICES
from plugins.hub.login_sync_service import EXPIRED_MARK, LoginSync, share_line

LIFE = 10_000  # so W, the last tenth, is 1000 seconds
START = 1_000_000


def jwt(iat, identity="person", exp=None, extra=""):
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    claims = {
        "iat": iat,
        "exp": iat + LIFE if exp is None else exp,
        "https://api.openai.com/auth": {"chatgpt_account_user_id": identity},
        "extra": extra,
    }
    return f"{part({'alg': 'none'})}.{part(claims)}.signature"


class OpenAI:
    """Hands out single-use refresh tokens and counts what it was asked."""

    def __init__(self, net):
        self.net, self.live, self.refreshes, self.down, self.count = net, {}, [], False, 0
        self.issued = []  # every token ever handed out

    def login(self, identity="person", iat=None):
        self.count += 1
        refresh = f"refresh-secret-{self.count}"
        self.live[refresh] = identity
        iat = self.net.now if iat is None else iat
        access = jwt(iat, identity, extra=str(self.count))
        self.issued += [access, refresh]
        return openai_oauth.OAuthTokens(access, refresh, iat + LIFE, "account")

    async def refresh(self, _client, refresh_token, previous_account_id=None):
        self.refreshes.append(refresh_token)
        if self.down:
            raise openai_oauth.OAuthError("Refresh failed (HTTP 503)")
        identity = self.live.pop(refresh_token, None)
        if identity is None:
            raise openai_oauth.OAuthRefusedError("Refresh failed (HTTP 400)")
        return self.login(identity)


class Device:
    def __init__(self, net, name, folder, key=None):
        self.net, self.name = net, name
        self.signing = key or SigningKey.generate()
        self.key = self.signing.verify_key.encode().hex()
        folder.mkdir(exist_ok=True)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(token_storage, "get_config_directory", lambda: folder)
            self.storage = token_storage.OAuthTokenStorage()
        self.storage._token_path_candidates = lambda provider: [folder / "oauth" / f"{provider}.json"]
        self.state = SimpleNamespace(
            login_group={}, login_told=[], revoked=[], inviter="", config_recipients=[], trust="open", peer_trust={}
        )
        self.notices, self.applied, self.on = [], [], True
        self.restart()

    def restart(self):
        def remember(group, told):
            # Through JSON, as the state file would keep it.
            self.state.login_group, self.state.login_told = json.loads(json.dumps([group, told]))

        async def applied():
            self.applied.append(self.net.now)

        client = SimpleNamespace(
            public_key=self.key,
            _store=SimpleNamespace(key=self.signing),
            state=self.state,
            members=lambda: [key for key in self.net.members if key != self.key],
            status=lambda: {"state": "offline" if self.key in self.net.offline else "online"},
            remember_login=remember,
        )
        self.sync = LoginSync(
            client=client,
            transport=SimpleNamespace(request=self.request),
            online=lambda: self.net.roster(self.key),
            storage=self.storage,
            enabled=lambda: self.on,
            device_name=lambda key: self.net.names.get(key, "unknown"),
            notice=self.notices.append,
            network_name=lambda: "home-net",
            after_apply=applied,
            clock=lambda: self.net.now,
        )

    async def request(self, peer, method, payload, *, timeout):
        assert method == "login_sync" and timeout == 10
        wire = json.dumps(payload)
        self.net.wire.append((self.name, self.net.names[peer], wire))
        if peer in self.net.deaf or peer not in self.net.roster(self.key):
            raise TimeoutError
        reply = json.dumps(await self.net.devices[peer].sync.receive(self.key, json.loads(wire)))
        self.net.wire.append((self.net.names[peer], self.name, reply))
        if peer in self.net.lost:
            raise TimeoutError
        return json.loads(reply)

    async def login(self, identity="person", iat=None):
        tokens = self.net.openai.login(identity, iat)
        await self.storage.store_tokens("openai", tokens)
        return tokens.access_token

    async def token(self):
        tokens = await self.storage.read_login("openai")
        return tokens and tokens.access_token

    async def served(self):
        await self.storage.login_served("openai", await self.token())


class Net:
    def __init__(self, folder):
        self.folder, self.now = folder, START
        self.devices, self.names, self.members, self.wire = {}, {}, [], []
        self.offline, self.deaf, self.sessions = set(), set(), {}
        self.lost = set()  # devices whose answers never arrive
        self.openai = OpenAI(self)

    def add(self, name, *, member=True):
        device = Device(self, name, self.folder / name)
        self.devices[device.key], self.names[device.key] = device, name
        if member:
            self.members.append(device.key)
        return device

    def by_key(self, count):
        """Devices named d0, d1, ... in the order of their keys."""
        devices = sorted((self.add(f"tmp{i}") for i in range(count)), key=lambda device: device.key)
        for index, device in enumerate(devices):
            device.name = self.names[device.key] = f"d{index}"
        return devices

    def roster(self, me):
        if me in self.offline:
            return {}
        return {key: f"s{self.sessions.get(key, 0)}" for key in self.members if key != me and key not in self.offline}

    def drop(self, *devices):
        self.offline |= {device.key for device in devices}

    def back(self, *devices):
        for device in devices:
            self.offline.discard(device.key)
            self.sessions[device.key] = self.sessions.get(device.key, 0) + 1

    async def settle(self, rounds=3):
        for _ in range(rounds):
            for device in self.devices.values():
                await device.sync.tick()
            await asyncio.sleep(0)

    async def walk(self, seconds, step=50):
        for _ in range(seconds // step):
            self.now += step
            await self.settle(1)

    async def one_login(self):
        return len({await device.token() for device in self.devices.values()}) == 1


@pytest.fixture
def net(tmp_path, monkeypatch):
    net = Net(tmp_path)

    async def refresh(client, refresh_token, previous_account_id=None):
        return await net.openai.refresh(client, refresh_token, previous_account_id)

    monkeypatch.setattr(openai_oauth.OpenAIOAuthClient, "refresh_access_token", refresh)
    return net


async def shared(net, count):
    """`count` devices by key order, all on d-last's login."""
    devices = net.by_key(count)
    owner = devices[-1]
    await owner.login()
    for device in devices[:-1]:
        assert await owner.sync.share(device.key) == "shared"
    await net.settle()
    assert await net.one_login()
    return devices


# ---- who gets it ----


@pytest.mark.asyncio
async def test_share_gives_a_device_the_login(net):
    mac, server = net.add("mac"), net.add("server")
    token = await mac.login()
    assert await mac.sync.share(server.key) == "shared"
    await net.settle()
    assert await server.token() == token
    assert server.storage._token_path("openai").stat().st_mode & 0o777 == 0o600
    shared_status = {"login": "shared", "refreshed_by": "mac", "without": []}
    assert await mac.sync.status() == await server.sync.status() == shared_status
    assert server.notices == ["The ChatGPT login arrived from mac."]
    assert server.applied == [START]  # the ChatGPT profile registers there


@pytest.mark.asyncio
async def test_nothing_is_shared_or_marked_until_a_person_shares(net):
    mac, server = net.add("mac"), net.add("server")
    await mac.login()
    await server.login()
    await net.walk(LIFE)
    assert net.wire == [] and net.openai.refreshes == []
    for device in (mac, server):
        assert (await device.storage.read_login("openai")).shared_by is None  # still refreshes on use
        assert (await device.sync.status())["login"] == "local"
    assert (await mac.sync.status())["without"] == ["server"]


@pytest.mark.asyncio
async def test_claiming_the_account_does_not_get_the_login(net):
    mac, server, liar = net.add("mac"), net.add("server"), net.add("liar")
    await mac.login()
    await mac.sync.share(server.key)
    question = {"op": "question", "identity": "person", "version": [1, "0" * 64], "refreshing": False}
    assert await mac.sync.receive(liar.key, question) == {"status": "off"}
    net.wire.clear()
    await net.walk(LIFE - 500)
    assert not [line for line in net.wire if "liar" in line[:2]]
    assert await liar.token() is None


@pytest.mark.asyncio
async def test_a_made_up_newer_record_does_not_join_a_shared_login(net):
    mac, server, liar = net.add("mac"), net.add("server"), net.add("liar")
    token = await mac.login()
    await mac.sync.share(server.key)
    net.now += 10
    await liar.login()
    assert await liar.sync.share(server.key) == "not_shared"
    await net.settle()
    assert await server.token() == token
    assert liar.key not in server.state.login_group["devices"]


@pytest.mark.asyncio
async def test_a_forged_record_never_draws_out_a_persons_own_login(net):
    """Even the primary only gets its own forgery back, never the real login."""
    server, boss = net.add("server"), net.add("boss")
    server.state.inviter = boss.key
    own = await server.login()
    net.now += 10
    forged = await boss.login()  # the same account id, but OpenAI rejects it
    net.openai.live.popitem()
    assert await boss.sync.share(server.key) == "shared"
    assert await server.token() == forged
    assert (await server.storage.login_rejected("openai", forged)).access_token == own
    net.wire.clear()
    await net.walk(LIFE + 200)
    assert await boss.token() != own
    assert not [line for line in net.wire if line[0] == "server" and '"record"' in line[2]]
    # Nor does the forger's silence hold up the person's own refresh.
    assert (await server.storage.read_login("openai")).shared_by is None


@pytest.mark.asyncio
async def test_a_login_made_on_a_device_that_took_one_reaches_the_list_once_proven(net):
    mac, server = net.add("mac"), net.add("server")
    await mac.login()
    await mac.sync.share(server.key)
    net.now += 10
    await server.login()
    await net.settle()
    assert await mac.token() != await server.token()  # OpenAI never served mac's login here
    net.now += 10
    await mac.login()
    await net.settle()
    await server.served()
    await net.settle()
    net.now += 10
    token = await server.login()
    await net.settle()
    assert await mac.token() == token


@pytest.mark.asyncio
async def test_a_login_used_right_before_it_was_replaced_still_proves_the_list(net):
    mac, server = net.add("mac"), net.add("server")
    await mac.login()
    await mac.sync.share(server.key)
    await server.served()
    net.now += 10
    await mac.login()
    await mac.sync.tick()  # the next one lands before the server looks at its file again
    assert await server.token() == await mac.token()
    net.now += 10
    token = await server.login()
    await net.settle()
    assert await mac.token() == token


@pytest.mark.asyncio
async def test_a_device_shared_with_while_joining_gets_it_when_it_lands(net):
    mac, server = net.add("mac"), net.add("server", member=False)
    token = await mac.login()
    assert await mac.sync.share(server.key) == "not_member"
    assert await mac.sync.share(server.key, joining=True) == "queued"
    await net.settle()
    assert await server.token() is None
    net.members.append(server.key)
    await net.settle()
    assert await server.token() == token


@pytest.mark.asyncio
async def test_a_device_that_turns_the_login_down_later_is_named_once(net):
    mac, off, other = net.add("mac"), net.add("off", member=False), net.add("other", member=False)
    await mac.login()
    off.on = False
    await other.login("somebody-else")
    for device in (off, other):
        assert await mac.sync.share(device.key, joining=True) == "queued"
        net.members.append(device.key)
    await net.walk(700)
    assert sorted(mac.notices) == [
        "off is logged out of ChatGPT or has login sharing turned off",
        "other is logged in to a different ChatGPT account and keeps it",
    ]


@pytest.mark.asyncio
async def test_a_device_accepted_without_the_login_gets_nothing(net):
    mac, server = net.add("mac"), net.add("server", member=False)
    await mac.login()
    await mac.sync.share(server.key, joining=True)
    assert not mac.sync.forget(server.key)
    net.members.append(server.key)
    await net.settle()
    assert await server.token() is None


@pytest.mark.asyncio
async def test_sharing_offline_waits_and_backs_off(net):
    mac, server = net.add("mac"), net.add("server")
    token = await mac.login()
    net.drop(server)
    assert await mac.sync.share(server.key) == "queued"
    net.back(server)
    net.deaf.add(server.key)
    net.wire.clear()
    await net.walk(700, step=10)
    assert 5 <= len(net.wire) <= 8  # 10 s doubling to 5 minutes, not every tick
    net.deaf.clear()
    await net.walk(320, step=10)
    assert await server.token() == token


@pytest.mark.asyncio
async def test_share_says_why_it_cannot(net):
    mac, server, other = net.add("mac"), net.add("server"), net.add("other")
    assert await mac.sync.share(server.key) == "no_login"
    await mac.login()
    mac.on = False
    assert await mac.sync.share(server.key) == "off"
    mac.on = True
    net.deaf.add(server.key)
    assert await mac.sync.share(server.key) == "silent"
    net.deaf.clear()
    server.on = False
    assert await mac.sync.share(server.key) == "peer_off"
    await other.login("someone else")
    assert await mac.sync.share(other.key) == "own_account"
    mac.state.login_group["devices"] = {f"{i:064x}": "new" for i in range(MAX_DEVICES)}
    assert await mac.sync.share(server.key) == "full"
    for status in ("off", "no_login", "silent", "peer_off", "own_account", "full", "own_login", "not_shared", "?"):
        listed, line = share_line(status, "server")
        assert line and "None" not in line and listed is (status == "silent")


# ---- which login wins ----


@pytest.mark.asyncio
async def test_a_login_on_any_holder_moves_the_others_and_makes_it_the_refresher(net):
    first, _, owner = await shared(net, 3)
    await first.served()
    await net.settle()
    net.now += 10
    token = await first.login()
    await net.settle()
    assert await owner.token() == token and await net.one_login()
    assert (await owner.sync.status())["refreshed_by"] == first.name


@pytest.mark.asyncio
async def test_an_older_or_replayed_record_changes_nothing(net):
    mac, server = net.add("mac"), net.add("server")
    await mac.login()
    await mac.sync.share(server.key)
    replay = [json.loads(wire) for _, _, wire in net.wire if '"record"' in wire][-1]
    net.now += 10
    token = await mac.login()
    await net.settle()
    assert await server.sync.receive(mac.key, replay) == {"status": "older"}
    assert await server.token() == token


@pytest.mark.asyncio
async def test_a_login_openai_rejects_is_undone_and_not_taken_again(net):
    mac, server = net.add("mac"), net.add("server")
    good = await mac.login()
    await mac.sync.share(server.key)
    await server.served()
    net.now += 10
    bad = await mac.login()
    await net.settle()
    assert await server.token() == bad
    assert (await server.storage.login_rejected("openai", bad)).access_token == good
    server.sync._synced.clear()
    mac.sync._synced.clear()
    await net.settle()
    assert await server.token() == good


@pytest.mark.asyncio
async def test_another_account_on_the_primary_moves_the_devices_that_follow_it(net):
    mac, server, friend = net.add("mac"), net.add("server"), net.add("friend")
    server.state.inviter, mac.state.config_recipients = mac.key, [server.key]
    first = await mac.login()
    await mac.sync.share(server.key)
    await mac.sync.share(friend.key)
    await net.settle()
    net.now += 10
    net.wire.clear()
    second = await mac.login("work account")
    await net.settle()
    assert await server.token() == second
    assert await friend.token() == first
    assert not [line for line in net.wire if line[:2] == ("mac", "friend") and '"record"' in line[2]]


@pytest.mark.asyncio
async def test_a_device_with_its_own_account_keeps_it_and_says_so_once(net):
    mac, server = net.add("mac"), net.add("server")
    server.state.inviter = mac.key
    own = await server.login("someone else")
    await mac.login()
    assert await mac.sync.share(server.key) == "own_account"
    server.restart()
    mac.sync._synced.clear()
    await net.settle()
    assert await server.token() == own
    assert server.notices == [service_module.OTHER_ACCOUNT]


# ---- who refreshes ----


@pytest.mark.asyncio
async def test_one_refresh_per_window_and_everyone_follows(net):
    devices = await shared(net, 3)
    for window in range(1, 4):
        await net.walk(LIFE - 1100)
        assert len(net.openai.refreshes) == window - 1  # nothing before W
        await net.walk(100)
        assert len(net.openai.refreshes) == window
        assert await net.one_login()
    assert not any("signed out" in line for device in devices for line in device.notices)


@pytest.mark.asyncio
async def test_the_smallest_key_takes_over_for_a_refresher_that_is_gone(net):
    first, second, owner = await shared(net, 3)
    await net.walk(LIFE - 2000)
    net.drop(owner)
    await net.walk(1450)
    assert net.openai.refreshes == []  # W began, W/2 did not
    await net.walk(150)
    assert len(net.openai.refreshes) == 1
    assert await first.token() == await second.token() != await owner.token()
    assert (await second.sync.status())["refreshed_by"] == first.name
    net.back(owner)
    await net.walk(200)
    assert len(net.openai.refreshes) == 1 and await net.one_login()


@pytest.mark.asyncio
async def test_no_takeover_when_the_refresher_was_there_inside_the_window(net):
    first, second, owner = await shared(net, 3)
    net.deaf.add(second.key)  # blocks the owner's refresh, so it leaves W unused
    await net.walk(LIFE - 900)
    net.drop(owner)
    net.deaf.clear()
    await net.walk(900)
    assert net.openai.refreshes == []
    net.back(owner)
    await net.walk(700)
    assert len(net.openai.refreshes) == 1 and await net.one_login()


@pytest.mark.asyncio
async def test_no_takeover_by_a_device_that_was_itself_away(net):
    first, owner = await shared(net, 2)
    await net.walk(LIFE - 2000)
    net.drop(owner)
    await net.walk(1200)
    first.restart()  # inside W: it cannot know what happened before
    await net.walk(700)
    assert net.openai.refreshes == []


@pytest.mark.asyncio
async def test_a_dead_directory_stops_every_refresh_and_one_follows_its_return(net):
    devices = await shared(net, 3)
    await net.walk(LIFE - 2000)
    net.drop(*devices)
    await net.walk(1700)
    assert net.openai.refreshes == []
    net.back(*devices)
    await net.walk(100)
    assert len(net.openai.refreshes) == 1 and await net.one_login()


@pytest.mark.asyncio
async def test_back_with_an_expired_login_and_nobody_there(net):
    server, mac = await shared(net, 2)
    net.drop(mac, server)
    net.now += LIFE + 100
    await net.settle()
    net.back(mac)
    await net.walk(1300)
    assert net.openai.refreshes == []
    line = service_module.expired_line("home-net")
    assert mac.notices == [line] and mac.state.login_told[-1].startswith(EXPIRED_MARK)
    net.back(server)
    await net.walk(700)
    assert len(net.openai.refreshes) == 1 and await net.one_login()


@pytest.mark.asyncio
async def test_a_silent_holder_blocks_until_it_answers(net):
    first, _, owner = await shared(net, 3)
    net.deaf.add(first.key)
    await net.walk(LIFE - 500)
    assert net.openai.refreshes == []
    net.deaf.clear()
    await net.walk(700)
    assert len(net.openai.refreshes) == 1 and await net.one_login()


@pytest.mark.asyncio
async def test_an_announced_newer_login_is_awaited_for_a_minute(net):
    first, owner = await shared(net, 2)
    await net.walk(LIFE - 1050)
    real, newer = first.sync.receive, [net.now, "f" * 64]

    async def boasts(peer, payload):
        reply = await real(peer, payload)
        return {**reply, "version": newer} if payload["op"] == "question" else reply

    first.sync.receive = boasts
    net.now += 60
    await owner.sync.tick()
    await owner.sync.tick()
    assert net.openai.refreshes == []
    net.now += 61
    await owner.sync.tick()
    assert len(net.openai.refreshes) == 1


@pytest.mark.asyncio
async def test_a_smaller_key_about_to_refresh_goes_first(net):
    first, owner = await shared(net, 2)
    await net.walk(LIFE - 1050)
    net.now += 60
    info = service_module.rules.inspect_token(await owner.token(), now=net.now)
    asks = {"op": "question", "identity": info.identity, "version": list(info.version), "refreshing": True}
    await owner.sync.receive(first.key, asks)
    await owner.sync.tick()
    assert net.openai.refreshes == []
    net.now += 61
    await owner.sync.tick()
    assert len(net.openai.refreshes) == 1


@pytest.mark.asyncio
async def test_an_outage_is_retried_with_the_same_token(net):
    _, owner = await shared(net, 2)
    net.openai.down = True
    await net.walk(LIFE - 900)
    assert len(net.openai.refreshes) == 2  # at once, after 60 s, then every 10 minutes
    await net.walk(500)
    assert len(net.openai.refreshes) == 2
    net.openai.down = False
    await net.walk(200)
    assert len(net.openai.refreshes) == 3 and len(set(net.openai.refreshes)) == 1
    assert await net.one_login()


@pytest.mark.asyncio
async def test_a_spent_token_is_tried_once_and_reported_once(net):
    server, mac = await shared(net, 2)
    net.openai.live.clear()
    await net.walk(LIFE - 200)
    assert len(net.openai.refreshes) == 1
    assert mac.notices == [service_module.SIGNED_OUT]
    net.now += 10
    token = await mac.login()
    await net.settle()
    assert await server.token() == token


@pytest.mark.asyncio
async def test_a_login_openai_rejects_everywhere_is_reported_once(net):
    server, mac = await shared(net, 2)
    assert await mac.storage.login_rejected("openai", await mac.token()) is None
    await net.walk(400)
    assert mac.notices == [service_module.SIGNED_OUT]
    assert net.openai.refreshes == []


@pytest.mark.asyncio
async def test_closing_waits_for_a_refresh_openai_already_has(net, monkeypatch):
    _, owner = await shared(net, 2)
    before = await owner.token()
    net.now += LIFE - 1050
    await owner.sync.tick()
    net.now += 60
    asked, answer = asyncio.Event(), asyncio.Event()
    real = net.openai.refresh

    async def slow(*args, **kwargs):
        asked.set()
        await answer.wait()
        return await real(*args, **kwargs)

    monkeypatch.setattr(net.openai, "refresh", slow)
    owner.sync.start()
    await asyncio.wait_for(asked.wait(), 5)
    closing = asyncio.create_task(owner.sync.close())
    await asyncio.sleep(0)
    answer.set()
    await asyncio.wait_for(closing, 5)
    assert await owner.token() != before


# ---- off, logout, leave, revoke ----


@pytest.mark.asyncio
async def test_logout_keeps_records_out_until_the_next_login(net):
    server, mac = await shared(net, 2)
    await server.served()
    await net.settle()
    await server.storage.logout("openai")
    net.now += 10
    await mac.login()
    await net.settle()
    assert await server.token() is None and await mac.token() is not None
    net.now += 10
    token = await server.login()
    await net.settle()
    assert await mac.token() == token


@pytest.mark.asyncio
async def test_leaving_drops_the_copy_unless_nobody_else_has_it(net):
    server, mac = await shared(net, 2)
    assert await server.sync.leave() == "holds"
    assert await server.token() is None and not server.storage.is_off("openai")
    net.members.remove(server.key)
    await net.settle()
    assert not await mac.sync.leave()
    assert await mac.token() is not None
    assert (await mac.storage.read_login("openai")).shared_by is None


@pytest.mark.asyncio
async def test_leaving_right_after_the_other_one_logged_out_keeps_the_login(net):
    server, mac = await shared(net, 2)
    await server.storage.logout("openai")
    assert not await mac.sync.leave()
    assert await mac.token() is not None


@pytest.mark.asyncio
async def test_leaving_never_keeps_a_login_that_another_device_may_hold(net):
    mac, server = net.add("mac"), net.add("server")
    await mac.login()
    net.lost.add(server.key)
    assert await mac.sync.share(server.key) == "silent"
    assert await mac.sync.leave() == "sent"  # two devices with one refresh token sign each other out
    assert await mac.token() is None and await server.token()


@pytest.mark.asyncio
@pytest.mark.parametrize("trust, peer_trust", [("agents", None), ("manual", None), ("open", "agents")])
async def test_a_device_that_is_not_open_takes_a_first_login_only_from_its_primary(net, trust, peer_trust):
    mac, server, other = net.add("mac"), net.add("server"), net.add("other")
    server.state.inviter, server.state.trust = mac.key, trust
    if peer_trust:
        server.state.peer_trust[other.key] = peer_trust
    await other.login("somebody-else")
    assert await other.sync.share(server.key) == "not_primary"
    assert await server.token() is None and server.state.login_group == {}
    assert "takes a ChatGPT login only from the device that accepted it" in share_line("not_primary", "server")[1]
    token = await mac.login()
    assert await mac.sync.share(server.key) == "shared"
    assert await server.token() == token


@pytest.mark.asyncio
async def test_a_device_whose_answer_got_lost_may_hold_the_login(net):
    mac, server, far = net.add("mac"), net.add("server"), net.add("far")
    token = await mac.login()
    net.lost.add(server.key)
    assert await mac.sync.share(server.key) == "silent"
    assert await server.token() == token
    net.drop(far)
    assert await mac.sync.share(far.key) == "queued"  # nothing was sent to it
    assert not mac.sync.forget(far.key)
    assert await mac.sync.clear() == {"server": "sent"}
    assert await mac.sync.share(server.key) == "silent"
    assert mac.sync.forget(server.key) == "sent"


@pytest.mark.asyncio
async def test_a_lost_answer_is_settled_by_the_next_one(net):
    mac, server = net.add("mac"), net.add("server")
    await mac.login()
    net.lost.add(server.key)
    await mac.sync.share(server.key)
    net.lost.clear()
    await net.walk(100)
    assert mac.sync.forget(server.key) == "holds"
    await server.storage.logout("openai")
    net.lost.add(server.key)
    assert await mac.sync.share(server.key) == "silent"
    net.lost.clear()
    await net.walk(100)
    assert not mac.sync.forget(server.key)  # it said it did not take it


@pytest.mark.asyncio
async def test_sharing_turned_off_sends_and_takes_nothing(net):
    server, mac = await shared(net, 2)
    server.on = False
    old = await server.token()
    net.now += 10
    await mac.login()
    await net.settle()
    assert await server.token() == old
    assert (await server.storage.read_login("openai")).shared_by  # others use this chain: never refresh it here
    net.now += 10
    await server.login()
    await net.settle()
    assert (await server.storage.read_login("openai")).shared_by is None  # its own again
    assert await mac.token() != await server.token()


@pytest.mark.asyncio
async def test_a_revoked_device_never_gets_the_next_login(net):
    lost, server, mac = await shared(net, 3)
    net.drop(lost)
    assert mac.sync.forget(lost.key) == "holds"
    for device in (mac, server):
        device.state.revoked.append(lost.key)
    net.now += 10
    await mac.login()
    net.wire.clear()
    await net.settle()
    net.back(lost)
    await net.walk(2 * LIFE)
    assert await mac.token() == await server.token() != await lost.token()
    assert not [line for line in net.wire if line[1] == lost.name and '"record"' in line[2] and line[0] != lost.name]
    assert not any("signed out" in line for line in mac.notices + server.notices)


@pytest.mark.asyncio
async def test_a_lone_holder_goes_back_to_refreshing_on_use(net):
    server, mac = await shared(net, 2)
    mac.sync.forget(server.key)
    await net.settle()
    assert (await mac.storage.read_login("openai")).shared_by is None
    assert (await mac.sync.status())["login"] == "local"


@pytest.mark.asyncio
async def test_starting_a_new_room_names_who_still_holds_it(net):
    server, mac = await shared(net, 2)
    assert await mac.sync.clear() == {server.name: "holds"}
    assert mac.state.login_group == {} and (await mac.storage.read_login("openai")).shared_by is None


@pytest.mark.asyncio
async def test_two_networks_on_one_machine_share_the_file_once(net):
    server, mac = await shared(net, 2)
    twin = net.add("twin")
    twin.storage = mac.storage
    twin.restart()
    assert await twin.sync.share(server.key) == "other_network"
    assert (await twin.sync.status())["login"] == "other_network"
    net.now += 10
    await server.sync.share(twin.key)
    assert twin.notices == [service_module.OTHER_NETWORK]
    assert (await mac.storage.read_login("openai")).shared_by == mac.key


# ---- the wire ----


def record(sender, receiver, now, **change):
    value = {
        "tokens": {"access_token": jwt(now), "refresh_token": "r", "expires_at": now + LIFE, "account_id": None},
        "maker": sender.key,
        "devices": [],
    }
    for name, new in change.items():
        (value["tokens"] if name in value["tokens"] else value)[name] = new
    sealed = seal(
        "login",
        {},
        json.dumps(value).encode(),
        issuer_key=sender.signing,
        recipient_public_key=bytes.fromhex(receiver.key),
        revision=0,
        now=now,
    )
    return {"op": "record", "bundle": base64.b64encode(sealed).decode()}


@pytest.mark.asyncio
async def test_a_bad_record_writes_nothing(net):
    mac, server, third = net.add("mac"), net.add("server"), net.add("third")
    bad = [
        {},
        {"op": "question"},
        {"op": "record"},
        {"op": "record", "bundle": 7},
        {"op": "record", "bundle": "!!"},
        {"op": "record", "bundle": base64.b64encode(b"x" * 9000).decode()},
        record(third, server, net.now),  # signed by another device
        record(mac, third, net.now),  # sealed to another device
        record(mac, server, net.now, access_token="not.a.jwt"),
        record(mac, server, net.now, access_token=jwt(net.now, identity="")),
        record(mac, server, net.now, access_token=jwt(net.now + 700)),
        record(mac, server, net.now, access_token=jwt(net.now, exp=net.now + 31 * 86400)),
        record(mac, server, net.now, refresh_token=""),
        record(mac, server, net.now, account_id=5),
        record(mac, server, net.now, expires_at="soon"),
        record(mac, server, net.now, maker="mac"),
        record(mac, server, net.now, devices=[["mac", True]]),
        record(mac, server, net.now, devices=[[f"{i:064x}", True] for i in range(MAX_DEVICES + 1)]),
        record(mac, server, net.now, devices=None),
    ]
    for payload in [*bad, "text", None]:
        assert await server.sync.receive(mac.key, payload) == {"error": "invalid"}, payload
    assert await server.token() is None
    good = record(mac, server, net.now)
    assert await server.sync.receive("f" * 64, good) == {"status": "off"}  # not a member
    assert await server.sync.receive(mac.key, good) == {"status": "ok"}


@pytest.mark.asyncio
async def test_a_full_list_still_fits_one_record(net):
    mac, server = net.add("mac"), net.add("server")
    tokens = net.openai.login()
    tokens.access_token = jwt(net.now, extra="x" * 1500)  # about 2.2 KB, like a real one
    await mac.storage.store_tokens("openai", tokens)
    await mac.sync.share(server.key)
    others = [SigningKey.generate().verify_key.encode().hex() for _ in range(MAX_DEVICES - 1)]
    mac.state.login_group["devices"].update(dict.fromkeys(others, "new"))
    net.members.extend(others)
    net.names.update(dict.fromkeys(others, "other"))
    net.deaf.update(others)
    mac.sync._synced.clear()
    await mac.sync.tick()
    assert len(server.state.login_group["devices"]) == MAX_DEVICES


@pytest.mark.asyncio
async def test_no_token_shows_anywhere(net, caplog):
    with caplog.at_level(logging.DEBUG):
        first, _, owner = await shared(net, 3)
        await net.walk(LIFE - 500)
        net.openai.live.clear()
        await net.walk(LIFE)
        await owner.sync.receive(first.key, {"op": "record", "bundle": "x"})
    seen = [caplog.text, *(wire for _, _, wire in net.wire)]
    for device in net.devices.values():
        seen += [*device.notices, json.dumps(vars(device.state)), json.dumps(await device.sync.status())]
    text = "\n".join(seen)
    # Not a search for "eyJ": sealed records are random text, which holds it by chance.
    assert len(net.openai.issued) >= 4 and "refresh-secret" not in text and ".signature" not in text
    for token in net.openai.issued:
        assert token not in text and token.split(".")[1 if "." in token else 0] not in text
    # Only a digest of the access token travels in the clear.
    assert hashlib.sha256((await owner.token()).encode()).hexdigest() in text
