"""GET /profiles says which providers Kollab can start, by the rule that starts them (#3353)."""

import asyncio
import json
import os
import sys
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import profiles as routes

from kollabor.llm import acp_discovery
from kollabor.llm.acp_bridge import ACPError, ACPProfile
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
            {"provider": "acp", "model": "", "command": (sys.executable,)},
            {},
            True,
            id="harness",
        ),
        # The environment can name another provider than the saved one; that one starts.
        pytest.param(
            {"provider": "acp", "command": (sys.executable,)},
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
            {"provider": "openai", "command": (sys.executable,)},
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
    profile = LLMProfile(name="p", provider="acp", command=(sys.executable,))
    if last_check:
        monkeypatch.setitem(
            routes._HARNESS_SIGN_IN, "p", (routes._launch_digest(profile), last_check)
        )
    assert routes._redacted_profile_dict(profile)["ready"] is ready


def _file(path, text="#!/bin/sh\n", mode=0o755):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)
    return path


NODE_SCRIPT = "#!/usr/bin/env node\n"
OLD_PATH = "elsewhere/codex-acp"
MANAGED = ".local/share/kollab/acp-adapters/codex-{}/node_modules/.bin/codex-acp"


@pytest.mark.parametrize(
    ("files", "fields", "node", "ready", "shell_runs"),
    [
        pytest.param(["bin/codex-acp"], {}, "", True, 0, id="on the PATH"),
        pytest.param([MANAGED.format("2.5.0")], {}, "", True, 0, id="installed by Kollab"),
        pytest.param([MANAGED.format("2.1.1")], {}, "", True, 0, id="installed by an older Kollab"),
        pytest.param([OLD_PATH], {}, "", True, 0, id="where an earlier start found it"),
        pytest.param(["shell/codex-acp"], {}, "", True, 1, id="only the login shell knows it"),
        pytest.param([], {}, "", False, 3, id="nowhere"),
        pytest.param(["bin/own"], {"command": ("{home}/bin/own",)}, "", True, 0, id="a full path"),
        pytest.param([], {"command": ("{home}/bin/own",)}, "", False, 3, id="a full path with nothing there"),
        pytest.param(["bin/codex-acp"], {"cwd": "{home}/bin"}, "", True, 0, id="a folder that is there"),
        pytest.param(["bin/codex-acp"], {"cwd": "{home}/gone"}, "", False, 0, id="a folder that is gone"),
        pytest.param(["bin/codex-acp"], {"workspace": "{home}/gone"}, "", False, 0, id="a workspace that is gone"),
        pytest.param(["bin/codex-acp", "bin/node"], {}, NODE_SCRIPT, True, 0, id="a Node program with Node"),
        pytest.param(["bin/codex-acp"], {}, NODE_SCRIPT, False, 3, id="a Node program without Node"),
    ],
)
def test_a_harness_is_ready_when_its_start_finds_the_program(
    monkeypatch, tmp_path, files, fields, node, ready, shell_runs
):
    for name in files:
        _file(tmp_path / name, node or "#!/bin/sh\n")
    asked = tmp_path / "asked"
    known = tmp_path / "shell/codex-acp"
    shell = _file(
        tmp_path / "login-shell",
        f'#!/bin/sh\necho "$2" >> {asked}\n[ "$2" = "command -v codex-acp" ] && [ -x {known} ] && echo {known}\n',
    )
    _file(
        tmp_path / ".kollab/acp/resolved.json",
        json.dumps({"p": {"command": "codex-acp", "path": str(tmp_path / OLD_PATH)}}),
        0o600,
    )
    for name, value in {"HOME": tmp_path, "PATH": tmp_path / "bin", "SHELL": shell}.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.delenv("KOLLAB_CONFIG_DIR", raising=False)
    monkeypatch.setattr(ACPProfile, "_shell_found", {}, raising=False)
    here = str(tmp_path / "bin/node") if "bin/node" in files else ""
    monkeypatch.setattr("kollabor.llm.acp_bridge.find_node", lambda: here)

    def filled(value):
        return tuple(map(filled, value)) if isinstance(value, tuple) else value.format(home=tmp_path)

    settings = {"command": ("codex-acp",), **fields}
    profile = LLMProfile(name="p", provider="acp", **{key: filled(value) for key, value in settings.items()})
    answers = [routes._redacted_profile_dict(profile)["ready"] for _ in range(3)]
    assert answers == [ready] * 3
    # A login shell can take seconds: it is asked only when the program is in no other place.
    assert len(asked.read_text().splitlines() if asked.exists() else []) == shell_runs

    try:
        acp_discovery._configured_profile(profile).resolve(persist_cache=False)
    except ACPError:
        assert not ready
    else:
        assert ready
