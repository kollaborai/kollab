"""A refused refresh changes the provider status for only that sign-in."""

import asyncio
import time
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.routes.profiles import _redacted_profile_dict

from kollabor_ai import LLMProfile
from kollabor_ai.oauth import openai_oauth as oauth
from kollabor_ai.oauth import token_storage as ts


def tokens(name, *, expired=True):
    return oauth.OAuthTokens(
        f"access-{name}", f"refresh-{name}", time.time() + (-1 if expired else 3600), account_id="same-account"
    )


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(ts, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(ts, "get_config_directory_candidates", lambda: [tmp_path])
    return ts.OAuthTokenStorage()


def status():
    profile = LLMProfile(name="openai-oauth", provider="openai_responses", auth_type="oauth", model="gpt")
    return _redacted_profile_dict(profile)["sign_in_status"]


@pytest.mark.asyncio
async def test_refusal_and_replacement(storage, monkeypatch):
    await storage.store_tokens("openai", tokens("old"))
    assert status() == "signed_in"
    monkeypatch.setattr(
        oauth.OpenAIOAuthClient, "refresh_access_token", AsyncMock(side_effect=oauth.OAuthRefusedError("server-secret"))
    )
    assert await storage.load_tokens("openai") is None
    assert status() == "not_signed_in"
    files = [p for p in storage._oauth_dir.iterdir() if p.name not in {"openai.json", "openai.lock"}]
    assert all(
        "server-secret" not in p.read_text()
        and "refresh-old" not in p.read_text()
        and "access-old" not in p.read_text()
        for p in files
    )
    await storage.store_tokens("openai", tokens("new"))
    assert status() == "signed_in"
    await storage.clear_tokens("openai")
    assert status() == "not_signed_in"


@pytest.mark.asyncio
async def test_refusal_marker_uses_the_storage_directory(storage, monkeypatch, tmp_path):
    oauth_dir = tmp_path / "device" / "oauth"
    oauth_dir.mkdir(parents=True)
    storage._oauth_dir = oauth_dir
    storage._token_path_candidates = lambda provider: [oauth_dir / f"{provider}.json"]
    await storage.store_tokens("openai", tokens("device"))
    monkeypatch.setattr(
        oauth.OpenAIOAuthClient,
        "refresh_access_token",
        AsyncMock(side_effect=oauth.OAuthRefusedError("refused")),
    )

    assert await storage.load_tokens("openai") is None
    assert (oauth_dir / "openai.global.refused").is_file()


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [OSError(), TimeoutError(), oauth.OAuthError("server error")])
async def test_temporary_failure_does_not_change_status(storage, monkeypatch, error):
    await storage.store_tokens("openai", tokens("old"))
    monkeypatch.setattr(oauth.OpenAIOAuthClient, "refresh_access_token", AsyncMock(side_effect=error))
    assert await storage.load_tokens("openai") is None
    assert status() == "signed_in"


@pytest.mark.asyncio
async def test_successful_refresh_clears_refusal(storage, monkeypatch):
    await storage.store_tokens("openai", tokens("old"))
    refresh = AsyncMock(side_effect=oauth.OAuthRefusedError("refused"))
    monkeypatch.setattr(oauth.OpenAIOAuthClient, "refresh_access_token", refresh)
    assert await storage.load_tokens("openai") is None
    assert status() == "not_signed_in"
    refresh.side_effect = None
    refresh.return_value = tokens("old", expired=False)
    assert await storage.load_tokens("openai") is not None
    assert status() == "signed_in"


@pytest.mark.asyncio
async def test_old_scoped_refusal_arrives_after_new_login(storage, monkeypatch):
    from kollabor_config.provisioned_state import ProvisionedStateFile

    saved = {"tokens": tokens("old").to_dict()}
    monkeypatch.setattr(ProvisionedStateFile, "get_profile_oauth_tokens", lambda self, name: saved["tokens"])
    monkeypatch.setattr(
        ProvisionedStateFile,
        "update_profile_oauth_tokens",
        lambda self, name, value, **kw: saved.update(tokens=value) or True,
    )
    started, finish = asyncio.Event(), asyncio.Event()

    async def refused(*args, **kwargs):
        started.set()
        await finish.wait()
        raise oauth.OAuthRefusedError("server-secret")

    monkeypatch.setattr(oauth.OpenAIOAuthClient, "refresh_access_token", refused)
    pending = asyncio.create_task(storage.load_tokens("openai", profile_name="scoped"))
    await started.wait()
    await storage.store_tokens("openai", tokens("new"), profile_name="scoped")
    finish.set()
    assert await pending is None
    profile = LLMProfile(name="scoped", provider="openai_responses", auth_type="oauth", model="gpt")
    assert _redacted_profile_dict(profile)["sign_in_status"] == "signed_in"
