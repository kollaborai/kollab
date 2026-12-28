"""A provider that the setup panel saved is no error, also when the agent did not switch to it (#3490).

An error keeps the form as it is, and pressing its button again adds the same provider once more.
"""

import copy
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.commands.system_commands.handlers.login import LoginCommandHandler
from kollabor.panels import setup
from kollabor.panels.base import PanelError
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_ai import profile_manager
from kollabor_ai.oauth import OAuthTokenStorage
from kollabor_ai.oauth.openai_oauth import OAuthTokens, openai_default_model
from kollabor_ai.profile_manager import LLMProfile, ProfileManager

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


async def _finish_chatgpt(ctx, model, account="account"):
    panel = setup.SetupPanel()
    tokens = OAuthTokens("access-secret", "refresh-secret", time.time() + 86400, account)
    panel._oauth_flows["flow"] = {"status": "signed_in", "tokens": tokens}
    values = {"provider": "openai-chatgpt", "oauth_model": model}
    return panel, await panel.act(ctx, "finish", {"values": values, "oauth_flow_id": "flow"})


@pytest.mark.asyncio
async def test_a_chatgpt_sign_in_that_was_saved_ends_the_form(busy_agent, tmp_path):
    assert openai_default_model() != "gpt-picked"
    panel, result = await _finish_chatgpt(busy_agent, "gpt-picked")

    # The next start has the sign-in with the chosen model; its token is not in the settings file.
    assert ProfileManager().get_profile("openai-oauth").model == "gpt-picked"
    assert "access-secret" not in (tmp_path / ".kollab" / "config.json").read_text()
    assert result["ok"] is True
    assert result["message"] == (
        "Provider 'openai-oauth' is saved. The agent did not confirm the switch to it: provider activation failed; "
        "previous profile was restored. Check which model is shown before you send a message."
    )
    assert panel._oauth_flows == {}  # done: the fresh form starts a new sign-in


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "said"),
    [("anthropic", "The agent did not take it"), ("openai-oauth", "The agent did not confirm the switch to it")],
)
async def test_nothing_goes_around_an_agent_that_says_no(busy_agent, name, said):
    """Such as in the middle of another change. Switching behind its back would only look like a success."""

    async def refuses(*_args, **_kwargs):
        raise ValueError("ACP conversation change is in progress; retry when ready")

    busy_agent.set_active_profile = refuses
    before = busy_agent._profile_manager.get_active_profile().name

    if name == "anthropic":
        result = await setup.SetupPanel().act(busy_agent, "finish", {"values": VALUES, "step": "model"})
    else:
        _, result = await _finish_chatgpt(busy_agent, "gpt-picked")

    assert result["ok"] is True
    assert result["message"] == (
        f"Provider '{name}' is saved. {said}: ACP conversation change is in progress; "
        "retry when ready. Check which model is shown before you send a message."
    )
    assert busy_agent._profile_manager.get_active_profile().name == before


@pytest.mark.asyncio
async def test_an_agent_that_runs_on_the_older_sign_in_has_not_taken_the_new_one(busy_agent):
    """Both have the same name, so the name says nothing about the model that was chosen now."""

    class Attached(RemoteStateService):
        def __init__(self):
            self._profile_manager = busy_agent._profile_manager

        async def set_active_profile(self, *_args, **_kwargs):
            raise ValueError("ACP conversation change is in progress; retry when ready")

        async def get_active_profile(self):
            return SimpleNamespace(name="openai-oauth", model="gpt-older")

    _, result = await _finish_chatgpt(Attached(), "gpt-picked")

    assert "active now" not in result["message"]
    assert result["message"].startswith("Provider 'openai-oauth' is saved. The agent did not confirm the switch to it")


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["gpt-picked", "gpt-picked-next"])
async def test_the_model_chosen_at_the_chatgpt_sign_in_is_the_one_in_use(busy_agent, model):
    """The switch reads the providers from the settings file again."""
    manager = busy_agent._profile_manager
    if model == "gpt-picked-next":  # a second sign-in
        older = LLMProfile("openai-oauth", provider="openai_responses", model="gpt-older", auth_type="oauth")
        manager.save_profile_values_to_config(older)
        manager.reload()
    agent = LocalStateService(None, manager)

    _, result = await _finish_chatgpt(agent, model)

    assert result["ok"] is True, result
    assert (manager.get_active_profile().name, manager.get_active_profile().model) == ("openai-oauth", model)


@pytest.fixture
def read_only_project(busy_agent, tmp_path, monkeypatch):
    """A project whose settings have a copy of the ChatGPT sign-in, which comes first there, and cannot be written."""
    project = tmp_path / "project"
    (project / ".kollab").mkdir(parents=True)
    copy = {"provider": "openai_responses", "model": "gpt-older", "auth_type": "oauth"}
    settings = {"kollabor": {"llm": {"profiles": {"openai-oauth": copy}}}}
    (project / ".kollab" / "config.json").write_text(json.dumps(settings))
    monkeypatch.chdir(project)
    write = profile_manager.write_text_atomic

    def refused(path, *args, **kwargs):
        if project in path.parents:
            raise PermissionError(path)
        return write(path, *args, **kwargs)

    monkeypatch.setattr(profile_manager, "write_text_atomic", refused)
    return ProfileManager()


@pytest.mark.asyncio
@pytest.mark.parametrize("agent", [True, False], ids=["an agent", "the first start, without an agent"])
async def test_a_project_that_stays_on_the_older_model_is_named(read_only_project, tmp_path, monkeypatch, agent):
    manager = read_only_project
    ctx = LocalStateService(None, manager) if agent else SimpleNamespace(_profile_manager=manager)

    _, result = await _finish_chatgpt(ctx, "gpt-picked")

    assert result["ok"] is True
    assert result["message"] == (
        "Provider 'openai-oauth' is saved. The agent did not confirm the switch to it: it runs on gpt-older, "
        "which this project's settings or the environment name for it. "
        "Check which model is shown before you send a message."
    )
    # What the next start finds, here and in every other project.
    assert ProfileManager().get_profile("openai-oauth").model == "gpt-older"
    monkeypatch.chdir(tmp_path)
    elsewhere = ProfileManager().get_active_profile()
    assert (elsewhere.name, elsewhere.model) == ("openai-oauth", "gpt-picked")


@pytest.mark.asyncio
async def test_a_provider_that_was_not_saved_stays_an_error(busy_agent, tmp_path, monkeypatch):
    def full_disk(**_kwargs):
        raise OSError("no space left on the disk")

    monkeypatch.setattr(busy_agent._profile_manager, "create_profile", full_disk)

    result = await setup.SetupPanel().act(busy_agent, "finish", {"values": VALUES, "step": "model"})

    assert result["ok"] is False
    assert result["message"] == "no space left on the disk"
    assert _saved(tmp_path) == []


def _refused(path, *_args, **_kwargs):
    raise PermissionError(path)


@pytest.mark.asyncio
@pytest.mark.parametrize("earlier", [False, True], ids=["the first sign-in", "a later one"])
@pytest.mark.parametrize("agent", [True, False], ids=["an agent", "the first start, without an agent"])
async def test_a_chatgpt_sign_in_counts_when_only_its_model_cannot_be_saved(busy_agent, monkeypatch, earlier, agent):
    manager = busy_agent._profile_manager
    ctx = LocalStateService(None, manager) if agent else SimpleNamespace(_profile_manager=manager)
    if earlier:
        await _finish_chatgpt(ctx, "gpt-older")
    monkeypatch.setattr(profile_manager, "write_text_atomic", _refused)

    panel, result = await _finish_chatgpt(ctx, "gpt-picked", "another account")

    assert result["ok"] is True
    assert result["message"] == (
        "Provider ready: profile 'openai-oauth' (openai_responses), model gpt-picked, active now. "
        "Its model could not be saved, so the next start can use another one."
    )
    running = manager.get_active_profile()
    account = running.extra_headers["ChatGPT-Account-Id"]
    assert (running.name, running.model, account) == ("openai-oauth", "gpt-picked", "another account")
    assert (await OAuthTokenStorage().load_tokens("openai")).account_id == "another account"
    assert panel._oauth_flows == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("earlier", [False, True], ids=["the first sign-in", "a later one"])
async def test_a_chatgpt_sign_in_that_was_not_saved_changes_nothing(busy_agent, tmp_path, monkeypatch, earlier):
    if earlier:
        await _finish_chatgpt(busy_agent, "gpt-older")
    manager, config = busy_agent._profile_manager, tmp_path / ".kollab" / "config.json"
    before = copy.deepcopy(manager.get_profile("openai-oauth")), config.exists() and config.read_text()
    monkeypatch.setattr(OAuthTokenStorage, "_atomic_write", _refused)

    with pytest.raises(PermissionError):
        await _finish_chatgpt(busy_agent, "gpt-picked", "another account")

    assert (manager.get_profile("openai-oauth"), config.exists() and config.read_text()) == before
    signed_in = await OAuthTokenStorage().load_tokens("openai")
    assert (signed_in and signed_in.account_id) == ("account" if earlier else None)


@pytest.mark.asyncio
@pytest.mark.parametrize("writable", [True, False], ids=["saved", "not saved"])
async def test_a_login_in_the_terminal_app_runs_on_its_model(busy_agent, monkeypatch, writable):
    manager = busy_agent._profile_manager
    tokens = OAuthTokens("access-secret", "refresh-secret", time.time() + 86400, "account")
    await OAuthTokenStorage().store_tokens("openai", tokens)  # as the login view does before it asks its last question
    view = SimpleNamespace(result_error=None, result_tokens=tokens, result_models=[], result_best_model="gpt-picked")
    monkeypatch.setattr("plugins.altview.login_altview.LoginAltView", lambda: view)
    stack, state = SimpleNamespace(push=AsyncMock()), LocalStateService(None, manager)
    services = {"altview_stack_manager": stack, "state_service": state}
    if not writable:
        monkeypatch.setattr(profile_manager, "write_text_atomic", _refused)

    result = await LoginCommandHandler(None, SimpleNamespace(get_service=services.get), manager)._login_openai()

    assert result.success is True
    running = manager.get_active_profile()
    assert (running.name, running.model, running.get_api_key()) == ("openai-oauth", "gpt-picked", "access-secret")
    assert "model:   gpt-picked\n" in result.message
    assert ("could not save profile 'openai-oauth'" in result.message) is not writable


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", ["agent", "own window", "default for new sessions"])
async def test_a_key_in_an_error_is_neither_shown_nor_logged(busy_agent, monkeypatch, caplog, broken):
    key = "an-opaque-key-of-no-known-shape"

    def fails(*_args, **_kwargs):
        raise OSError(f"cannot write {key}")

    async def agent(*_args, **_kwargs):
        if broken == "agent":
            fails()

    busy_agent.set_active_profile = agent
    monkeypatch.setattr(busy_agent._profile_manager, "set_active_profile", fails)
    if broken == "default for new sessions":
        monkeypatch.setattr(setup, "_use_as_first_default", fails)

    values = {**VALUES, "api_key": key}
    result = await setup.SetupPanel().act(busy_agent, "finish", {"values": values, "step": "model"})

    assert result["ok"] is True
    assert ("cannot write [REDACTED]" in result["message"]) is (broken != "own window")
    assert "cannot write" in caplog.text
    assert key not in json.dumps(result) + caplog.text


@pytest.mark.asyncio
async def test_a_token_in_an_error_is_not_shown(busy_agent):
    async def fails(*_args, **_kwargs):
        raise OSError("cannot write access-secret or refresh-secret")

    busy_agent.set_active_profile = fails
    _, result = await _finish_chatgpt(busy_agent, "gpt-picked")

    assert "cannot write [REDACTED] or [REDACTED]" in result["message"]
