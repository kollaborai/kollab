"""The pure rules of the shared ChatGPT login (#3085): tokens, versions, who wins."""

import base64
import json

import pytest

from plugins.hub import login_sync as rules


def jwt(iat=1000, exp=2000, identity="person"):
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    claims = {"iat": iat, "exp": exp, "https://api.openai.com/auth": {"chatgpt_account_user_id": identity}}
    return f"{part({'alg': 'none'})}.{part(claims)}.signature"


def login(iat=1000, identity="person", exp=2000):
    return rules.inspect_token(jwt(iat, exp, identity), now=1000)


def test_a_token_says_who_it_is_for_and_when_it_is_refreshed():
    info = login()
    assert (info.identity, info.window, info.time_left(1950)) == ("person", 100, 50)
    assert login(iat=1001).version > info.version


@pytest.mark.parametrize(
    "token",
    [
        None,
        "bad",
        "a.b.c",
        jwt(identity=""),
        jwt(identity=42),
        jwt(identity="x" * 513),
        jwt(iat=1601),  # more than 10 minutes ahead
        jwt(exp=1000),
        jwt(exp=1000 + 30 * 86400 + 1),
        jwt(iat="1000"),
    ],
)
def test_a_token_no_device_may_take(token):
    assert rules.inspect_token(token, now=1000) is None


def test_the_live_rigs_can_shorten_a_tokens_life(monkeypatch):
    monkeypatch.setenv("KOLLAB_LOGIN_LIFETIME_SECONDS", "300")
    assert login().exp == 1300
    monkeypatch.setenv("KOLLAB_LOGIN_LIFETIME_SECONDS", "not a number")
    assert login().exp == 2000


@pytest.mark.parametrize("value", [None, [], [1], ["1", "a" * 64], [True, "a" * 64], [1, "A" * 64], [1, "a" * 63]])
def test_a_malformed_version_is_no_version(value):
    assert rules.parse_version(value) is None


def judge(current, incoming, **facts):
    base = {"from_primary": False, "from_network": False, "shares_with_sender": False, "shares_with_anyone": False}
    return rules.judge(current, incoming, **{**base, **facts})


def test_which_record_wins():
    old, new = login(1000), login(1001)
    listed = {"shares_with_sender": True, "shares_with_anyone": True}
    assert judge(None, new) == "ok"
    assert judge(old, new, **listed) == "ok"
    assert judge(new, old, **listed) == "older"
    assert judge(old, old, **listed) == "same"
    low, high = sorted((login(1000, exp=2000), login(1000, exp=2001)), key=lambda info: info.digest)
    assert judge(low, high, **listed) == "ok" and judge(high, low, **listed) == "older"


def test_only_a_listed_device_replaces_a_shared_login():
    assert judge(login(1000), login(1001), shares_with_anyone=True) == "not_shared"
    assert judge(login(1000), login(1001), shares_with_anyone=True, from_primary=True) == "not_shared"


def test_another_account_comes_only_from_the_primary_over_a_network_login():
    mine, other = login(1000), login(1001, "other")
    assert judge(mine, other, from_primary=True, from_network=True) == "ok"
    assert judge(mine, other, from_primary=True) == "own_account"
    assert judge(mine, other, from_network=True) == "own_account"


def test_a_devices_own_newer_login_stays():
    assert judge(login(1001), login(1000)) == "own_login"
