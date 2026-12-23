from __future__ import annotations

import pytest

from kollabor_ai import LLMProfile


def _manager(source: str):
    class Manager:
        DEFAULT_PROFILES = {"default": {}}
        active_profile_name = "openai-oauth" if source.startswith("oauth:") else "env-auto"
        is_auto_detected = True
        auto_detected_source = source
        is_oauth_profile = source == "oauth:openai"

        def list_profiles(self):
            return [
                LLMProfile(name="default", provider="auto"),
                LLMProfile(name=self.active_profile_name, provider="openai_responses"),
            ]

        def get_invalid_profiles(self):
            return {}

    return Manager()


@pytest.mark.asyncio
async def test_chatgpt_sign_in_is_not_builtin_after_restart(monkeypatch):
    """A ChatGPT sign-in rebuilt from stored tokens is a provider the user added (#2656)."""
    import kollabor_engine.routes.profiles as routes

    monkeypatch.setattr(routes, "_folder_profile_manager", lambda _workspace: _manager("oauth:openai"))
    monkeypatch.setattr(routes, "_default_loadout", lambda *_args: None)

    response = await routes.list_profiles()

    assert {p["name"]: p["is_builtin"] for p in response["profiles"]} == {
        "default": True,
        "openai-oauth": False,
    }


@pytest.mark.asyncio
async def test_env_detected_profile_stays_builtin(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    monkeypatch.setattr(routes, "_folder_profile_manager", lambda _workspace: _manager("OPENROUTER_API_KEY"))
    monkeypatch.setattr(routes, "_default_loadout", lambda *_args: None)

    response = await routes.list_profiles()

    assert {p["name"]: p["is_builtin"] for p in response["profiles"]} == {"default": True, "env-auto": True}
