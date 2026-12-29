"""Shared login storage and request behavior without real credentials or network."""
import asyncio
import base64
import json
import logging
import os
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_ai.api_communication_service import APICommunicationService
from kollabor_ai.oauth import openai_oauth as oauth
from kollabor_ai.oauth import token_storage as ts
from kollabor_ai.providers.errors import AuthenticationError


def jwt(iat=100, exp=None, identity="person"):
    claims = {
        "iat": iat,
        "exp": exp if exp is not None else int(time.time()) + 3600,
        "https://api.openai.com/auth": {"chatgpt_account_user_id": identity},
    }
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"x.{payload}.x"


def tokens(access=None, refresh="secret-refresh", **kwargs):
    return oauth.OAuthTokens(access or jwt(), refresh, time.time() + 3600, **kwargs)


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(ts, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(ts, "get_config_directory_candidates", lambda: [tmp_path])
    return ts.OAuthTokenStorage()


def test_claims_and_secret_repr():
    t = tokens(shared_by="a" * 64, made_by="b" * 64)
    assert oauth.token_identity(t.access_token) == "person"
    assert oauth.token_times(t.access_token)[0] == 100
    assert oauth.token_identity("bad") is None
    assert oauth.token_times("bad") is None
    assert oauth.token_identity(jwt(identity=42)) is None
    assert oauth.token_times(jwt(iat=True)) is None
    assert t.access_token not in repr(t) and t.refresh_token not in repr(t)
    assert oauth.OAuthTokens.from_dict(t.to_dict()) == t
    assert "shared_by" not in tokens().to_dict()


@pytest.mark.asyncio
async def test_claim_release_concurrent(storage):
    assert await storage.claim_shared_by("openai", "a") == "none"
    await storage.store_tokens("openai", tokens())
    results = await asyncio.gather(storage.claim_shared_by("openai", "a"), storage.claim_shared_by("openai", "b"))
    assert sorted(results) == ["claimed", "other"]
    owner = (await storage.read_login("openai")).shared_by
    other = "b" if owner == "a" else "a"
    assert await storage.claim_shared_by("openai", owner) == "mine"
    assert not await storage.release_shared_by("openai", other)
    assert await storage.release_shared_by("openai", owner)
    assert (await storage.read_login("openai")).shared_by is None


@pytest.mark.asyncio
async def test_replace_rollback_ignore_and_logout(storage):
    old = tokens(shared_by="a" * 64)
    new = tokens(jwt(iat=200), refresh="new-secret", made_by="b" * 64)
    await storage.store_tokens("openai", old)
    assert await storage.replace_login("openai", new, keep_previous=True, accept=lambda current: False) == "stale"
    assert (await storage.read_login("openai")).access_token == old.access_token
    assert await storage.replace_login("openai", new, keep_previous=True, accept=lambda current: True) == "ok"
    assert (await storage.read_login("openai")).shared_by == old.shared_by
    prev = storage._oauth_dir / "openai.prev.json"
    assert prev.stat().st_mode & 0o777 == 0o600
    assert await storage.login_rejected("openai", "wrong") is None
    assert (await storage.login_rejected("openai", new.access_token)).access_token == old.access_token
    ignored = storage._oauth_dir / "openai.ignored"
    assert len(json.loads(ignored.read_text())) == 1 and new.access_token not in ignored.read_text()
    assert storage.is_ignored("openai", new.access_token) and not storage.is_ignored("openai", old.access_token)
    assert ignored.stat().st_mode & 0o777 == 0o600
    assert not prev.exists()
    assert await storage.replace_login("openai", new, keep_previous=False, accept=lambda current: True) == "ignored"
    assert await storage.logout("openai")
    assert storage.is_off("openai")
    assert await storage.replace_login("openai", old, keep_previous=False, accept=lambda current: True) == "off"
    await storage.store_tokens("openai", new)
    assert not storage.is_off("openai")
    assert (await storage.read_login("openai")).made_by is None


@pytest.mark.asyncio
async def test_served_and_shared_never_refresh(storage, monkeypatch):
    old = tokens(shared_by="a" * 64)
    await storage.store_tokens("openai", old)
    new = tokens(jwt(iat=200, exp=int(time.time()) + 10))
    assert await storage.replace_login("openai", new, keep_previous=True, accept=lambda current: True) == "ok"
    monkeypatch.setattr(oauth.OpenAIOAuthClient, "refresh_access_token", AsyncMock(side_effect=AssertionError()))
    assert (await storage.load_tokens("openai")).access_token == new.access_token
    await storage.login_served("openai", "wrong")
    assert (storage._oauth_dir / "openai.prev.json").exists()
    await storage.login_served("openai", new.access_token)
    assert not (storage._oauth_dir / "openai.prev.json").exists()
    expired = tokens(jwt(exp=int(time.time()) - 1))
    assert await storage.replace_login("openai", expired, keep_previous=False, accept=lambda current: True) == "ok"
    assert await storage.load_tokens("openai") is None


@pytest.mark.asyncio
async def test_refresh_results_and_preserves_sharer(storage, monkeypatch, caplog):
    expect = lambda current: True  # noqa: E731
    assert (await storage.refresh_now("openai", made_by="b", expect=expect)).status == "gone"
    await storage.store_tokens("openai", tokens(shared_by="a"))
    refresh = AsyncMock(return_value=tokens(jwt(iat=200), refresh="rotated"))
    monkeypatch.setattr(oauth.OpenAIOAuthClient, "refresh_access_token", refresh)
    newer = await storage.refresh_now("openai", made_by="b", expect=lambda current: False)
    assert newer.status == "newer" and newer.tokens.refresh_token == "secret-refresh"
    refresh.assert_not_awaited()
    result = await storage.refresh_now("openai", made_by="b", expect=expect)
    assert result.status == "ok" and result.tokens.shared_by == "a" and result.tokens.made_by == "b"
    assert refresh.await_args.args[0] == "secret-refresh"
    refresh.side_effect = oauth.OAuthRefusedError("secret-refresh")
    assert (await storage.refresh_now("openai", made_by="b", expect=expect)).status == "refused"
    refresh.side_effect = RuntimeError("body-secret")
    with caplog.at_level(logging.DEBUG):
        assert (await storage.refresh_now("openai", made_by="b", expect=expect)).status == "no_answer"
    assert "secret-refresh" not in caplog.text and "body-secret" not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("status,error,refused", [
    (400, {"code": "invalid_grant", "detail": "body-secret"}, True),
    (401, {"type": "refresh_token_reused"}, True),
    (400, "refresh_token_expired", True),
    (503, "body-secret", False),
])
async def test_refusal_and_outage_do_not_expose_secrets(status, error, refused, caplog):
    class Response:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def json(self):
            return {"error": error}

    response = Response()
    response.status = status

    class Session:
        closed = False

        def post(self, *args, **kwargs):
            return response

        async def close(self):
            self.closed = True

    client = oauth.OpenAIOAuthClient()
    client._session = Session()
    with caplog.at_level(logging.DEBUG), pytest.raises(oauth.OAuthError) as exc:
        await client.refresh_access_token("token-secret")
    assert isinstance(exc.value, oauth.OAuthRefusedError) is refused
    assert all(secret not in caplog.text + str(exc.value) + repr(exc.value)
               for secret in ("token-secret", "body-secret", "invalid_grant", "refresh_token_reused"))


@pytest.mark.asyncio
async def test_request_reloads_changed_file(storage):
    first = tokens(account_id="first")
    await storage.store_tokens("openai", first)
    service = APICommunicationService.__new__(APICommunicationService)
    service._profile = SimpleNamespace(name="openai-oauth", auth_type="oauth", api_key=first.access_token,
                                       extra_headers={}, model="fixed")
    service.enable_streaming = False
    service._provider_generation = 0
    service._initialize_provider = AsyncMock()
    seen = []

    async def send(*args):
        seen.append((service._profile.api_key, service._profile.extra_headers.get("ChatGPT-Account-Id")))
        return "ok"

    service._call_provider_nonstream = send
    await service._call_provider([], None, None)
    second = tokens(jwt(iat=300), account_id="second")
    await storage.store_tokens("openai", second)
    path = storage._token_path("openai")
    current = path.stat().st_mtime_ns
    os.utime(path, ns=(current + 1_000_000, current + 1_000_000))
    await service._call_provider([], None, None)
    assert seen[-1] == (second.access_token, "second")


@pytest.mark.asyncio
async def test_a_program_that_never_asked_yet_does_not_use_a_removed_login(storage):
    first = tokens(account_id="first")
    await storage.store_tokens("openai", first)
    service = APICommunicationService.__new__(APICommunicationService)
    service._profile = SimpleNamespace(name="openai-oauth", auth_type="oauth", api_key=first.access_token,
                                       extra_headers={}, model="fixed")
    service.enable_streaming = False
    service._provider_generation = 0
    service._call_provider_nonstream = AsyncMock(return_value="ok")
    await storage.logout("openai")
    with pytest.raises(AuthenticationError, match="removed from this computer"):
        await service._call_provider([], None, None)
    service._call_provider_nonstream.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_program_that_loaded_a_login_does_not_use_it_after_a_leave(storage):
    await storage.store_tokens("openai", tokens(shared_by="a" * 64))
    service = APICommunicationService.__new__(APICommunicationService)
    service._profile = SimpleNamespace(name="openai-oauth", auth_type="oauth", api_key="", extra_headers={},
                                       model="fixed")
    service.enable_streaming = False
    service._provider_generation = 0
    service._call_provider_nonstream = AsyncMock(return_value="ok")
    await service._refresh_oauth_token()  # as when the provider is built
    assert await storage.drop_shared_login("openai", "a" * 64)
    await service._refresh_oauth_token()  # and built again
    with pytest.raises(AuthenticationError, match="removed from this computer"):
        await service._call_provider([], None, None)
    service._call_provider_nonstream.assert_not_awaited()


@pytest.mark.asyncio
async def test_network_origin_travels_with_the_login(storage, monkeypatch):
    await storage.store_tokens("openai", tokens(shared_by="a" * 64))
    assert (await storage.read_login("openai")).network_from is None
    net = tokens(jwt(iat=200), refresh="net", network_from="c" * 64)
    assert await storage.replace_login("openai", net, keep_previous=True, accept=lambda cur: True) == "ok"
    assert (await storage.read_login("openai")).network_from == "c" * 64

    async def success(self, refresh_token, previous_account_id=None):
        return tokens(jwt(iat=300), refresh="rotated")

    monkeypatch.setattr(oauth.OpenAIOAuthClient, "refresh_access_token", success)
    result = await storage.refresh_now("openai", made_by="b" * 64, expect=lambda cur: True)
    assert result.status == "ok" and result.tokens.network_from == "c" * 64
    await storage.store_tokens("openai", tokens(jwt(iat=400), network_from="c" * 64))
    assert (await storage.read_login("openai")).network_from is None


@pytest.mark.asyncio
async def test_drop_shared_login_only_for_its_owner(storage):
    assert await storage.drop_shared_login("openai", "a" * 64) is False
    await storage.store_tokens("openai", tokens(shared_by="a" * 64))
    assert await storage.drop_shared_login("openai", "b" * 64) is False
    assert await storage.read_login("openai") is not None
    assert await storage.drop_shared_login("openai", "a" * 64) is True
    assert await storage.read_login("openai") is None
    assert not storage.is_off("openai")


@pytest.mark.asyncio
async def test_a_removed_login_stops_the_next_request(storage):
    await storage.store_tokens("openai", tokens())
    service = APICommunicationService.__new__(APICommunicationService)
    service._profile = SimpleNamespace(name="openai-oauth", auth_type="oauth", api_key="", extra_headers={}, model="m")
    service.enable_streaming = False
    service._provider_generation = 0
    service._oauth_refresh_lock = asyncio.Lock()
    service._initialize_provider = AsyncMock()
    service._call_provider_nonstream = AsyncMock(return_value="ok")
    assert await service._call_provider([], None, None) == "ok"
    await storage.logout("openai")
    with pytest.raises(AuthenticationError, match="removed from this computer"):
        await service._call_provider([], None, None)
    assert service._call_provider_nonstream.await_count == 1


@pytest.mark.asyncio
async def test_a_network_login_is_marked_served_once(storage):
    taken = tokens(network_from="c" * 64)
    await storage.replace_login("openai", taken, keep_previous=True, accept=lambda current: True)
    login = await storage.read_login("openai")
    assert login.served is False
    await storage.login_served("openai", login.access_token)
    assert (await storage.read_login("openai")).served is True
    await storage.store_tokens("openai", tokens(jwt(iat=300)))
    assert (await storage.read_login("openai")).served is False


@pytest.mark.asyncio
async def test_two_unserved_logins_keep_the_last_one_that_worked(storage):
    good, first, second = tokens(jwt(iat=1)), tokens(jwt(iat=2)), tokens(jwt(iat=3))
    await storage.store_tokens("openai", good)
    for new in (first, second):
        new.shared_by = "a" * 64
        await storage.replace_login("openai", new, keep_previous=True, accept=lambda current: True)
    assert (await storage.login_rejected("openai", second.access_token)).access_token == good.access_token


@pytest.mark.asyncio
async def test_a_login_made_here_is_never_undone_by_an_older_network_one(storage):
    await storage.store_tokens("openai", tokens(jwt(iat=1)))
    taken = tokens(jwt(iat=2), shared_by="a")
    await storage.replace_login("openai", taken, keep_previous=True, accept=lambda current: True)
    own = tokens(jwt(iat=3))
    await storage.store_tokens("openai", own)
    assert await storage.login_rejected("openai", own.access_token) is None
    assert (await storage.read_login("openai")).access_token == own.access_token
    assert storage.is_ignored("openai", own.access_token)


@pytest.mark.asyncio
async def test_an_unshared_login_keeps_no_rejection_list(storage):
    own = tokens()
    await storage.store_tokens("openai", own)
    assert await storage.login_rejected("openai", own.access_token) is None
    assert not storage.is_ignored("openai", own.access_token)
