import base64
import json
from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from nacl.signing import SigningKey

from plugins.hub.login_sync_service import LoginSync


def token(iat=1000, exp=2000, identity='person'):
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b'=').decode()
    claims = {"iat": iat, "exp": exp, "https://api.openai.com/auth": {"chatgpt_account_user_id": identity}}
    return f'{part({"alg": "none"})}.{part(claims)}.signature'


@dataclass(repr=False)
class Tokens:
    access_token: str
    refresh_token: str = 'refresh-secret'
    expires_at: float = 2000
    account_id: str = 'account'
    shared_by: str | None = None
    made_by: str | None = None

    def to_dict(self):
        return vars(self).copy()

    @classmethod
    def from_dict(cls, data):
        return cls(**data)


class Storage:
    def __init__(self, tokens):
        self.tokens = tokens
        self.off = False
        self.refreshes = 0

    def is_off(self, provider):
        return self.off

    async def read_login(self, provider):
        return self.tokens

    async def claim_shared_by(self, provider, device_key):
        if self.tokens is None:
            return 'none'
        if self.tokens.shared_by not in (None, device_key):
            return 'other'
        result = 'mine' if self.tokens.shared_by else 'claimed'
        self.tokens.shared_by = device_key
        return result

    async def release_shared_by(self, provider, device_key):
        if self.tokens and self.tokens.shared_by == device_key:
            self.tokens.shared_by = None
            return True
        return False

    async def replace_login(self, provider, tokens, *, keep_previous, accept):
        if self.off:
            return 'off'
        if not accept(self.tokens):
            return 'stale'
        if self.tokens and not tokens.shared_by:
            tokens.shared_by = self.tokens.shared_by
        self.tokens = tokens
        return 'ok'

    async def refresh_now(self, provider, *, made_by, expect):
        if not self.tokens:
            return SimpleNamespace(status='gone', tokens=None)
        if not expect(self.tokens):
            return SimpleNamespace(status='newer', tokens=self.tokens)
        self.refreshes += 1
        return SimpleNamespace(status='no_answer', tokens=None)


class Transport:
    def __init__(self):
        self.calls = []

    async def request(self, peer, method, payload, timeout):
        self.calls.append((peer, method, payload))
        return {'none': True}


def make_service(storage, *, enabled=True, now=1000):
    key = SigningKey.generate()
    client = SimpleNamespace(
        public_key=key.verify_key.encode().hex(), _store=SimpleNamespace(key=key),
        state=SimpleNamespace(inviter=''), members=lambda: [],
    )
    transport = Transport()
    service = LoginSync(
        client=client, transport=transport, online=lambda: {}, storage=storage, enabled=lambda: enabled,
        device_name=lambda key: key, notice=lambda text: None, clock=lambda: now,
    )
    return service, transport


@pytest.mark.asyncio
async def test_shared_by_other_answers_none_and_never_refreshes():
    storage = Storage(Tokens(token(), shared_by='a' * 64))
    service, transport = make_service(storage, now=1990)
    await service.tick()
    assert storage.refreshes == 0
    assert await service.receive('b' * 64, {'op': 'question', 'refreshing': False}) == {'none': True}
    assert not transport.calls


@pytest.mark.asyncio
async def test_disabled_does_not_claim_or_send():
    storage = Storage(Tokens(token()))
    service, transport = make_service(storage, enabled=False, now=1990)
    await service.tick()
    assert storage.tokens.shared_by is None
    assert await service.receive('b' * 64, {'op': 'question', 'refreshing': False}) == {'none': True}
    assert not transport.calls


@pytest.mark.asyncio
async def test_no_refresh_outside_window():
    storage = Storage(Tokens(token()))
    service, _ = make_service(storage)
    await service.tick()
    assert storage.refreshes == 0
