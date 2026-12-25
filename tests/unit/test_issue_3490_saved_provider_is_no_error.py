"""A provider that the setup panel saved is no error, also when the agent did not switch to it (#3490).

An error keeps the form as it is, and pressing its button again adds the same provider once more.
"""

import json
from types import SimpleNamespace

import pytest

from kollabor.panels import setup
from kollabor.panels.base import PanelError
from kollabor_ai.profile_manager import ProfileManager

VALUES = {"provider": "anthropic", "api_key": "sk-not-a-real-key", "base_url": "", "model": "claude-sonnet-5"}


@pytest.fixture
def busy_agent(tmp_path, monkeypatch):
    """What the panel gets of an agent that is in the middle of a turn."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    async def set_active_profile(*_args, **_kwargs):
        raise setup.ProfileActivationError(previous_profile_restored=True)

    return SimpleNamespace(_profile_manager=ProfileManager(), set_active_profile=set_active_profile)


def _saved(home):
    config = home / ".kollab" / "config.json"
    return sorted(json.loads(config.read_text())["kollabor"]["llm"]["profiles"]) if config.exists() else []


@pytest.mark.asyncio
async def test_a_provider_that_was_saved_ends_the_form(busy_agent, tmp_path):
    result = await setup.SetupPanel().act(busy_agent, "finish", {"values": VALUES, "step": "model"})

    assert _saved(tmp_path) == ["anthropic"]
    assert result["ok"] is True
    assert result["message"] == (
        "Provider 'anthropic' is saved. Could not activate 'anthropic': the previous profile remains active. "
        "Check which model is shown before you send a message."
    )

    # The page puts this fresh form in place of the filled one: pressing its button adds nothing.
    fresh = {field["path"]: field.get("value") for step in result["panel"]["steps"] for field in step["fields"]}
    with pytest.raises(PanelError, match="Check the highlighted fields"):
        await setup.SetupPanel().act(busy_agent, "finish", {"values": fresh, "step": "model"})
    assert _saved(tmp_path) == ["anthropic"]


@pytest.mark.asyncio
async def test_a_chatgpt_sign_in_that_was_saved_ends_the_form(busy_agent, monkeypatch):
    stored = []

    class Storage:
        async def store_tokens(self, provider, _tokens):
            stored.append(provider)

    monkeypatch.setattr("kollabor_ai.oauth.OAuthTokenStorage", Storage)
    panel = setup.SetupPanel()
    tokens = SimpleNamespace(access_token="access-secret", account_id="account")
    panel._oauth_flows["flow"] = {"status": "signed_in", "tokens": tokens}
    values = {"provider": "openai-chatgpt", "oauth_model": "gpt-6-luna"}

    result = await panel.act(busy_agent, "finish", {"values": values, "oauth_flow_id": "flow"})

    assert stored == ["openai"]
    assert result["ok"] is True
    assert result["message"] == (
        "Provider 'openai-oauth' is saved. Could not activate 'openai-oauth': the previous profile remains active. "
        "Check which model is shown before you send a message."
    )
    assert panel._oauth_flows == {}  # done: the fresh form starts a new sign-in


@pytest.mark.asyncio
async def test_a_provider_that_was_not_saved_stays_an_error(busy_agent, tmp_path, monkeypatch):
    def full_disk(**_kwargs):
        raise OSError("no space left on the disk")

    monkeypatch.setattr(busy_agent._profile_manager, "create_profile", full_disk)

    result = await setup.SetupPanel().act(busy_agent, "finish", {"values": VALUES, "step": "model"})

    assert result["ok"] is False
    assert result["message"] == "no space left on the disk"
    assert _saved(tmp_path) == []
