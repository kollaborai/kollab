import base64
import json

import pytest

from plugins.hub import login_sync as rules


def jwt(iat=1000, exp=2000, identity='person'):
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b'=').decode()
    claims = {"iat": iat, "exp": exp, "https://api.openai.com/auth": {"chatgpt_account_user_id": identity}}
    return f'{part({"alg": "none"})}.{part(claims)}.signature'


def test_version_window_and_winner():
    token = jwt()
    record = rules.inspect_token(token, now=1000)
    assert record.identity == 'person'
    assert record.window == 100
    assert record.time_left(1950) == 50
    assert rules.inspect_token(jwt(iat=1001), now=1000).version > record.version
    assert rules.inspect_token(token, now=1000).version == record.version


@pytest.mark.parametrize('token,now', [
    ('bad', 1000), (jwt(identity=''), 1000), (jwt(iat=1601, exp=2000), 1000),
    (jwt(iat=1000, exp=1000), 1000), (jwt(iat=1000, exp=1000 + 30 * 86400 + 1), 1000),
])
def test_reject_bad_tokens(token, now):
    assert rules.inspect_token(token, now=now) is None
