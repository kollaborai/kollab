"""GET /profiles says which providers Kollab can start, by the rule that starts them (#3353)."""

import asyncio
import json
import os
import sys
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import profiles as routes

from kollabor.llm import acp_discovery, executable_resolution
from kollabor.llm.acp_bridge import ACPError
from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor_ai import LLMProfile
from kollabor_ai.api_communication_service import APICommunicationService
from kollabor_ai.providers.openrouter_model_info import OpenRouterModelInfo
from kollabor_ai.providers.registry import ProviderRegistry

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
            {"provider": "openai_responses", "extra_headers": {"X Team": "a"}},
            False,
            id="a header's name that cannot be sent",
        ),
        *(
            pytest.param({"provider": "openai_responses", "extra_headers": headers}, sent, id=f"{what} in a header")
            for headers, sent, what in [
                ({"Content-Length": "5"}, False, "a length that fits no message"),
                ({"Transfer-Encoding": "gzip"}, False, "a way to send that the client does not know"),
                ({"Transfer-Encoding": "chunked"}, True, "a way to send that it knows"),
                ({"Host": "a", "host": "b"}, False, "two hosts"),
            ]
        ),
        pytest.param(
            {"provider": "openai_responses", "api_key": f"{KEY}\n", "extra_headers": {"Authorization": "Bearer a"}},
            True,
            id="a key that is not sent, because a header takes its place",
        ),
        # The client would refuse these at every message, and call it a network error.
        *(
            pytest.param({"provider": provider, **more, "api_key": key + "\n"}, False, id=f"{provider}: a line break")
            for provider, more, key in [
                ("openai", {}, KEY),
                ("openai_responses", {}, KEY),
                ("anthropic", {}, "sk-ant-" + "a" * 90),
                ("gemini", {}, "AIza" + "a" * 35),
                ("openrouter", {}, "sk-or-" + "a" * 60),
                ("azure_openai", {"azure_endpoint": AZURE}, KEY),
                ("custom", {"base_url": OWN_SERVER}, KEY),
            ]
        ),
        pytest.param({"provider": "openai", "api_key": KEY + " "}, False, id="a space at the end"),
        # These are sent, so they stay ready: the server decides.
        pytest.param({"provider": "openai", "api_key": " " + KEY}, True, id="openai: a space before the key"),
        pytest.param(
            {"provider": "anthropic", "api_key": "sk-ant-" + "a" * 90 + "\x7f"}, True, id="anthropic: a delete sign"
        ),
        pytest.param({"provider": "openai", "api_key": f"\u201c{KEY}\u201d"}, False, id="openai: pasted quotes"),
        pytest.param({"provider": "openai", "organization": "a\nb"}, False, id="an organization that cannot be sent"),
        pytest.param(
            {"provider": "openrouter", "api_key": "sk-or-" + "a" * 60, "x_title": "B\u00fcro"},
            False,
            id="an app name that cannot be sent",
        ),
        pytest.param(
            {"provider": "anthropic", "api_key": "sk-ant-" + "a" * 90, "api_version": "2023-06-01\n"},
            False,
            id="an API version that cannot be sent",
        ),
        pytest.param(
            {"provider": "anthropic", "api_key": "sk-ant-" + "a" * 90, "api_version": "202\u0663-06-01"},
            False,
            id="an API version with a digit of another script",
        ),
        pytest.param(
            {"provider": "gemini", "api_key": "AIza" + "a" * 35, "model": "gemini-3.6-flash\n"},
            False,
            id="gemini: a model that its address cannot hold",
        ),
        pytest.param({"provider": "openai_responses", "model": "\ud800"}, False, id="a model that is no text"),
        pytest.param(
            {"provider": "custom", "base_url": "http://user:pass@127.0.0.1:9000/v1", "api_key": "sk-abc"},
            False,
            id="an own server with a password in its address and a key",
        ),
        pytest.param(
            {"provider": "custom", "base_url": "http://user:pass@127.0.0.1:9000/v1", "api_key": ""},
            True,
            id="an own server with a password in its address",
        ),
        pytest.param(
            {"provider": "custom", "base_url": OWN_SERVER, "timeout": float("inf")},
            False,
            id="an own server without an end to the wait",
        ),
        pytest.param(
            {"provider": "custom", "base_url": OWN_SERVER, "api_key": "cl\u00e9 1"},
            True,
            id="an own server's key goes out in UTF-8",
        ),
        pytest.param(
            {"provider": "azure_openai", "azure_endpoint": AZURE}, True, id="Azure"
        ),
        pytest.param(
            {"provider": "azure_openai", "azure_endpoint": AZURE, "model": "gpt-5.4\n"},
            False,
            id="a line break in the model, which is part of Azure's address",
        ),
        pytest.param(
            {"provider": "azure_openai", "azure_endpoint": AZURE, "model": "gpt\u200b5.4", "deployment_id": "gpt"},
            True,
            id="a model that is not in Azure's address, because the deployment is",
        ),
        pytest.param(
            {"provider": "azure_openai", "azure_endpoint": AZURE, "deployment_id": "gpt\n"},
            False,
            id="a line break in the deployment",
        ),
        pytest.param(
            {"provider": "azure_openai", "azure_endpoint": AZURE, "model": "gpt\u200b5.4"},
            True,
            id="a letter in the model that Azure's address holds in code",
        ),
        pytest.param(
            {"provider": "azure_openai", "azure_endpoint": AZURE, "api_version": "\ud800"},
            False,
            id="an API version that is no text",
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
    ("setting", "starts"),
    [
        pytest.param(("HTTPS_PROXY", "http://127.0.0.1:1"), True, id="a proxy"),
        pytest.param(("HTTPS_PROXY", "other://127.0.0.1:1"), False, id="a proxy of an unknown kind"),
        pytest.param(("SSL_CERT_FILE", "/no/such/file.pem"), False, id="certificates that are not there"),
        # Whether these start depends on the provider's HTTP library, and for the first on another package.
        pytest.param(("HTTPS_PROXY", "socks5://127.0.0.1:1"), None, id="a SOCKS proxy"),
        pytest.param(("NO_PROXY", "[::1"), None, id="an exception with a typing error"),
    ],
)
@pytest.mark.parametrize(
    "fields",
    [
        {"provider": "openai"},
        {"provider": "openai_responses"},
        {"provider": "anthropic", "api_key": "sk-ant-" + "a" * 90},
        {"provider": "gemini", "api_key": "AIza" + "a" * 35},
        {"provider": "openrouter", "api_key": "sk-or-" + "a" * 60},
        {"provider": "azure_openai", "azure_endpoint": AZURE},
    ],
    ids=lambda fields: fields["provider"],
)
def test_ready_follows_this_computers_proxy_and_certificates(monkeypatch, tmp_path, fields, setting, starts):
    monkeypatch.setattr(ProviderRegistry, "_instances", {})  # a provider that has started is used again
    monkeypatch.setenv(*setting)
    profile = LLMProfile(**{"name": "p", "model": "gpt-5.4", "api_key": KEY, **fields})
    agent = APICommunicationService(SimpleNamespace(get=lambda key, default=None: default), tmp_path, profile)
    started = asyncio.run(agent.reinitialize_provider(profile))
    assert started is starts or starts is None
    assert routes._redacted_profile_dict(profile)["ready"] is started


def test_asking_about_openrouter_does_not_start_its_download(monkeypatch):
    downloads = []

    async def download(models):
        downloads.append(models)

    monkeypatch.setattr(OpenRouterModelInfo, "warm_cache", download)
    profile = LLMProfile(name="p", provider="openrouter", model="m", api_key="sk-or-" + "a" * 60)
    assert asyncio.run(asyncio.to_thread(routes._redacted_profile_dict, profile))["ready"] is True
    assert downloads == []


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


PROGRAM, NODE_SCRIPT = "#!/bin/sh\n", "#!/usr/bin/env node\n"
ON_PATH, EARLIER, IN_SHELL, FULL = "bin/codex-acp", "elsewhere/codex-acp", "shell/codex-acp", "own/harness"
MANAGED = ".local/share/kollab/acp-adapters/codex-{}/node_modules/.bin/codex-acp"
NEW, OLD = MANAGED.format("2.5.0"), MANAGED.format("2.1.1")


@pytest.mark.parametrize(
    ("files", "fields", "node", "ready"),
    [
        *(pytest.param({place: PROGRAM}, {}, "", True, id=f"a program at {place}")
          for place in (ON_PATH, EARLIER, IN_SHELL, NEW, OLD)),
        *(pytest.param({place: NODE_SCRIPT}, {}, node, bool(node), id=f"a script at {place}, Node: {node or 'none'}")
          for place in (ON_PATH, EARLIER, IN_SHELL, NEW, OLD) for node in ("", "found", "shell", "function")),
        # Without Node it matters which of two the start takes: the one of an earlier start comes first.
        pytest.param({EARLIER: NODE_SCRIPT, ON_PATH: PROGRAM}, {}, "", False, id="the first of two needs Node"),
        pytest.param({EARLIER: PROGRAM, ON_PATH: NODE_SCRIPT}, {}, "", True, id="the second of two needs Node"),
        pytest.param({IN_SHELL: NODE_SCRIPT, NEW: PROGRAM}, {}, "", False, id="the login shell comes before our own"),
        pytest.param({}, {}, "found", False, id="nowhere"),
        pytest.param({FULL: PROGRAM}, {"command": ("{home}/own/harness",)}, "", True, id="a full path"),
        pytest.param({}, {"command": ("{home}/own/harness",)}, "", False, id="a full path with nothing there"),
        pytest.param({ON_PATH: PROGRAM}, {"cwd": "{home}/bin"}, "", True, id="a folder that is there"),
        pytest.param({ON_PATH: PROGRAM}, {"cwd": "{home}/gone"}, "", False, id="a folder that is gone"),
        pytest.param({ON_PATH: PROGRAM}, {"workspace": "{home}/gone"}, "", False, id="a workspace that is gone"),
    ],
)
def test_a_harness_is_ready_when_its_start_finds_the_program(monkeypatch, tmp_path, files, fields, node, ready):
    for name, text in files.items():
        _file(tmp_path / name, text)
    real = _file(tmp_path / "node/node")
    login_dirs = [
        tmp_path / "shell",
        tmp_path / "bin",
        tmp_path / "elsewhere",
        (tmp_path / NEW).parent,
        (tmp_path / OLD).parent,
    ]
    if node == "shell":
        login_dirs.append(real.parent)
    login_path = os.pathsep.join(str(path) for path in login_dirs)
    shell = _file(
        tmp_path / "login-shell",
        """#!/bin/sh
case "$2" in
  *KOLLAB_PATH_BEGIN*) printf '\\n__KOLLAB_PATH_BEGIN__%s__KOLLAB_PATH_END__\\n' "$KOLLAB_TEST_LOGIN_PATH" ;;
esac
exit 0
""",
    )
    _file(
        tmp_path / ".kollab/acp/resolved.json",
        json.dumps({"p": {"command": "codex-acp", "path": str(tmp_path / EARLIER)}}),
        0o600,
    )
    for name, value in {"HOME": tmp_path, "PATH": tmp_path / "bin", "SHELL": shell}.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.setenv("KOLLAB_TEST_LOGIN_PATH", login_path)
    monkeypatch.delenv("KOLLAB_CONFIG_DIR", raising=False)
    executable_resolution.invalidate()
    executable_resolution.search_path()
    assert executable_resolution.wait_for_capture(2)
    monkeypatch.setattr(
        "kollabor.llm.acp_bridge.find_node", lambda: str(real) if node in ("found", "function") else ""
    )

    def filled(value):
        return tuple(map(filled, value)) if isinstance(value, tuple) else value.format(home=tmp_path)

    settings = {"command": ("codex-acp",), **fields}
    profile = LLMProfile(name="p", provider="acp", **{key: filled(value) for key, value in settings.items()})
    assert routes._redacted_profile_dict(profile)["ready"] is ready
    try:
        acp_discovery._configured_profile(profile).resolve(persist_cache=False)
    except ACPError:
        assert not ready
    else:
        assert ready
