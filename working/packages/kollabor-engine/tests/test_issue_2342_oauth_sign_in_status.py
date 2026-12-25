"""ChatGPT OAuth sign-in status is available in provider responses (#2342)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from kollabor_ai import LLMProfile


@pytest.mark.asyncio
async def test_oauth_profile_reports_signed_in_from_its_local_login_marker(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    import kollabor_ai.oauth.token_storage as token_storage

    profile = LLMProfile(
        name="openai-oauth", provider="openai_responses", auth_type="oauth", model="gpt"
    )
    monkeypatch.setattr(token_storage, "stored_login_mark", lambda *_args, **_kwargs: "account-marker")
    monkeypatch.setattr(
        routes,
        "_get_profile_manager",
        lambda: SimpleNamespace(get_profile=lambda _name: profile, is_active=lambda _name: False),
    )

    response = await routes.get_profile("openai-oauth")

    assert response["sign_in_status"] == "signed_in"


@pytest.mark.asyncio
async def test_oauth_profile_without_a_local_login_marker_reports_not_signed_in(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    import kollabor_ai.oauth.token_storage as token_storage

    profile = LLMProfile(
        name="openai-oauth", provider="openai_responses", auth_type="oauth", model="gpt"
    )
    monkeypatch.setattr(token_storage, "stored_login_mark", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(
        routes,
        "_get_profile_manager",
        lambda: SimpleNamespace(get_profile=lambda _name: profile, is_active=lambda _name: False),
    )

    response = await routes.get_profile("openai-oauth")

    assert response["sign_in_status"] == "not_signed_in"
