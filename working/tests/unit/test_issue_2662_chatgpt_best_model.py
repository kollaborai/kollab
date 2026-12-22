"""A ChatGPT sign-in saved with no model uses the account's best model (#2662)."""

from __future__ import annotations

import asyncio

import pytest

from kollabor.panels.setup import SetupPanel
from kollabor_ai.model_registry import resolve_default_model
from tests.unit.test_setup_chatgpt_oauth_finish import FakeOAuthClient, FakeSetupContext


async def _finish(monkeypatch, values, catalog):
    client = FakeOAuthClient()
    asked = []

    class FakeStorage:
        async def store_tokens(self, provider, tokens):
            return None

    async def fake_query(access_token, account_id=None):
        asked.append((access_token, account_id))
        return list(catalog)

    monkeypatch.setattr("kollabor_ai.oauth.openai_oauth.OpenAIOAuthClient", lambda: client)
    monkeypatch.setattr("kollabor_ai.oauth.openai_oauth.query_codex_models", fake_query)
    monkeypatch.setattr("kollabor_ai.oauth.OAuthTokenStorage", FakeStorage)
    context = FakeSetupContext()
    panel = SetupPanel()
    started = await panel.act(context, "oauth_start", {})
    client.release.set()
    for _ in range(20):
        polled = await panel.act(context, "oauth_poll", {"flow_id": started["flow_id"]})
        if polled["status"] == "signed_in":
            break
        await asyncio.sleep(0)
    result = await panel.act(
        context,
        "finish",
        {"values": {"provider": "OpenAI (sign in with ChatGPT)", **values}, "oauth_flow_id": started["flow_id"]},
    )
    assert result["ok"], result
    return context._profile_manager.get_profile("openai-oauth").model, asked


@pytest.mark.asyncio
async def test_no_model_chosen_saves_the_accounts_best_model(monkeypatch):
    model, asked = await _finish(
        monkeypatch, {}, ["gpt-5.6-luna", "gpt-6.3-astra", "gpt-6.2-sol", "codex-auto-review"]
    )
    assert model == "gpt-6.3-astra"
    assert asked == [("access-secret", "account-123")]


@pytest.mark.asyncio
async def test_a_chosen_model_is_kept(monkeypatch):
    model, asked = await _finish(monkeypatch, {"oauth_model": "gpt-6.2-sol"}, ["gpt-6.3-astra"])
    assert model == "gpt-6.2-sol"
    assert asked == []


@pytest.mark.asyncio
async def test_unreachable_catalog_falls_back_to_the_default(monkeypatch):
    model, _asked = await _finish(monkeypatch, {}, [])
    assert model == resolve_default_model("openai")
