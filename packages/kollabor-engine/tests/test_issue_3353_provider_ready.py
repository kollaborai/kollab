"""GET /profiles says which providers Kollab can start, by the rule that starts them (#3353)."""

import asyncio
import os
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import profiles as routes

from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor_ai import LLMProfile
from kollabor_ai.api_communication_service import APICommunicationService

KEY = "sk-" + "a" * 48
OWN_SERVER = "http://127.0.0.1:9000/v1"
AZURE = "https://example.openai.azure.com"


@pytest.fixture(autouse=True)
def no_keys_in_the_environment(monkeypatch):
    for name in list(os.environ):
        if name.endswith("_API_KEY") or name.startswith("KOLLAB_P_"):
            monkeypatch.delenv(name)


@pytest.mark.parametrize(
    ("fields", "environment", "ready"),
    [
        pytest.param(
            {"provider": "auto", "model": ""}, {}, False, id="nothing to detect"
        ),
        pytest.param(
            {"provider": "auto", "api_key": KEY}, {}, True, id="detected from its key"
        ),
        pytest.param({"provider": "openai", "api_key": KEY}, {}, True, id="saved key"),
        pytest.param({"provider": "openai"}, {}, False, id="no key"),
        pytest.param(
            {"provider": "openai", "base_url": OWN_SERVER},
            {},
            False,
            id="own server, no key",
        ),
        pytest.param(
            {"provider": "openai", "api_key_env": "MY_KEY"},
            {"MY_KEY": KEY},
            True,
            id="named variable",
        ),
        pytest.param(
            {"provider": "openai", "api_key_env": "MY_KEY"},
            {},
            False,
            id="named variable not set",
        ),
        pytest.param(
            {"provider": "azure_openai", "api_key": KEY},
            {},
            False,
            id="Azure without its address",
        ),
        pytest.param(
            {"provider": "azure_openai", "api_key": KEY, "azure_endpoint": AZURE},
            {},
            True,
            id="Azure",
        ),
        pytest.param(
            {"provider": "custom", "base_url": OWN_SERVER},
            {},
            True,
            id="custom, no key",
        ),
        # A Profile can name the model for a provider that has none of its own.
        pytest.param(
            {"provider": "custom", "base_url": OWN_SERVER, "model": ""},
            {},
            True,
            id="custom, no model",
        ),
        pytest.param(
            {"provider": "acp", "model": "", "command": ("codex",)},
            {},
            True,
            id="harness",
        ),
        # The environment can name another provider than the saved one; that one starts.
        pytest.param(
            {"provider": "acp", "command": ("codex",)},
            {"KOLLAB_P_PROVIDER": "openai"},
            False,
            id="harness saved, the environment names a provider without its key",
        ),
    ],
)
def test_ready_is_what_a_start_would_find(monkeypatch, fields, environment, ready):
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    profile = LLMProfile(**{"name": "p", "model": "gpt-5.4", **fields})
    assert routes._redacted_profile_dict(profile)["ready"] is ready


@pytest.mark.parametrize(
    ("fields", "starts"),
    [
        pytest.param({"provider": "openai_responses"}, True, id="a key"),
        pytest.param(
            {"provider": "openai_responses", "api_key": f"\u201c{KEY}\u201d"},
            False,
            id="a key pasted with its quotes, which no HTTP header can carry",
        ),
        pytest.param(
            {"provider": "openai_responses", "extra_headers": {"X-Team": "\u00e9quipe"}},
            False,
            id="a header that cannot be sent",
        ),
        pytest.param(
            {"provider": "azure_openai", "azure_endpoint": AZURE}, True, id="Azure"
        ),
        pytest.param(
            {"provider": "azure_openai", "azure_endpoint": AZURE, "model": "gpt-5.4\n"},
            False,
            id="a line break in the model, which is part of Azure's address",
        ),
    ],
)
def test_ready_is_what_a_real_start_finds(tmp_path, fields, starts):
    profile = LLMProfile(**{"name": "p", "model": "gpt-5.4", "api_key": KEY, **fields})
    config = SimpleNamespace(get=lambda key, default=None: default)
    agent = APICommunicationService(config, tmp_path, profile)
    assert asyncio.run(agent.reinitialize_provider(profile)) is starts
    assert routes._redacted_profile_dict(profile)["ready"] is starts


@pytest.mark.parametrize(
    ("fields", "environment"),
    [
        pytest.param({"provider": "acp"}, {}, id="no command"),
        pytest.param(
            {"provider": "openai", "command": ("codex",)},
            {"KOLLAB_P_PROVIDER": "acp"},
            id="another provider saved, the environment names a harness",
        ),
    ],
)
def test_a_harness_that_its_start_refuses_is_not_ready(monkeypatch, fields, environment):
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    profile = LLMProfile(name="p", model="", **fields)
    assert profile.get_provider() == "acp"
    owner = ACPOrchestrator(SimpleNamespace(get_service=lambda name: None))
    with pytest.raises(ValueError):
        asyncio.run(owner.start(profile))
    assert routes._redacted_profile_dict(profile)["ready"] is False


@pytest.mark.parametrize(("login", "ready"), [("token", True), ("", False)])
def test_a_chatgpt_sign_in_that_is_gone_is_not_ready(monkeypatch, login, ready):
    monkeypatch.setattr(
        "kollabor_ai.oauth.token_storage.stored_login_mark", lambda *_: login
    )
    profile = LLMProfile(
        name="openai-oauth",
        provider="openai_responses",
        model="gpt-5.4",
        auth_type="oauth",
        api_key="t" * 60,
    )
    answer = routes._redacted_profile_dict(profile)
    assert answer["ready"] is ready
    assert "t" * 60 not in str(answer)


def test_a_missing_chatgpt_sign_in_says_nothing_about_another_provider(monkeypatch):
    monkeypatch.setattr(
        "kollabor_ai.oauth.token_storage.stored_login_mark", lambda *_: ""
    )
    monkeypatch.setenv("KOLLAB_P_PROVIDER", "custom")
    profile = LLMProfile(
        name="p",
        provider="openai_responses",
        model="m",
        auth_type="oauth",
        base_url=OWN_SERVER,
    )
    assert routes._redacted_profile_dict(profile)["ready"] is True


@pytest.mark.parametrize(
    ("last_check", "ready"),
    [("not_signed_in", False), ("signed_in", True), (None, True)],
)
def test_a_harness_is_ready_unless_its_last_check_found_no_sign_in(
    monkeypatch, last_check, ready
):
    profile = LLMProfile(name="p", provider="acp", command=("codex",))
    if last_check:
        monkeypatch.setitem(
            routes._HARNESS_SIGN_IN, "p", (routes._launch_digest(profile), last_check)
        )
    assert routes._redacted_profile_dict(profile)["ready"] is ready
