"""Issue #3217: a base URL that only mentions localhost is not a URL and is refused."""

import pytest

from kollabor.panels.setup import valid_base_url
from kollabor_ai.profile_validator import validate_base_url
from kollabor_ai.providers.models import (
    OpenAIConfig,
    OpenRouterConfig,
    ProviderConfig,
    ProviderType,
)
from kollabor_config.loader import ConfigurationValidationError, validate_openai_config

MENTIONS_ONLY = [
    "definitely not a URL localhost",
    "definitely not a URL@localhost",
    "someone@127.0.0.1",
    "not a URL/localhost",
]


@pytest.mark.parametrize("base_url", MENTIONS_ONLY)
def test_malformed_value_that_only_mentions_localhost_is_refused(base_url):
    with pytest.raises(ConfigurationValidationError):
        validate_openai_config({"model": "gpt-4", "base_url": base_url})


@pytest.mark.parametrize(
    "base_url",
    [
        "http://localhost:abc",
        "localhost:abc",
        "http://localhost:99999",
        "http://localhost:1234 junk",
        "ftp://localhost",
        "http://me@@localhost/v1",
        "http://%zz@localhost/v1",
        "http://localhost/%zz",
        "http://localhost/v1%",
        "http://[v1.localhost]/v1",
        "https://256.0.0.1/v1",
    ],
)
def test_localhost_url_with_a_malformed_part_is_refused(base_url):
    with pytest.raises(ConfigurationValidationError):
        validate_openai_config({"model": "gpt-4", "base_url": base_url})


@pytest.mark.parametrize(
    "base_url",
    [
        "http://localhost:1234/v1",
        "http://127.0.0.1:1234",
        " http://localhost:1234 ",
        "http://localhost.:1234",
        "http://me:secret@localhost:1234",
        "http://me%40home:secret@localhost:1234/my%20models",
        "http://localhost:1234/my models",
        "http://my name:pass word@localhost:1234",
        "http://ollama.localhost:8080",
        "https://api.example.com/v1",
    ],
)
def test_real_local_and_remote_base_urls_still_pass(base_url):
    validate_openai_config({"model": "gpt-4", "base_url": base_url})


def _provider_config(base_url):
    return ProviderConfig(
        provider=ProviderType.OPENAI,
        api_key="sk-test",
        model="gpt-4",
        base_url=base_url,
    )


def _openai_config(base_url):
    return OpenAIConfig(api_key="sk-test", model="gpt-4", base_url=base_url)


def _openrouter_config(base_url):
    return OpenRouterConfig(
        api_key="sk-or-test", model="openai/gpt-4", base_url=base_url
    )


CONFIG_BUILDERS = [_provider_config, _openai_config, _openrouter_config]
CONFIG_IDS = ["provider", "openai", "openrouter"]


@pytest.mark.parametrize("build", CONFIG_BUILDERS, ids=CONFIG_IDS)
@pytest.mark.parametrize(
    "base_url",
    [
        "http://attacker.example/localhost",
        "http://127.0.0.1.attacker.example/v1",
        "http://localhost@attacker.example/v1",
        *MENTIONS_ONLY,
        "https://localhost:abc",
        "http://localhost:abc",
        "ftp://localhost",
    ],
)
def test_provider_config_checks_the_host_not_the_text(build, base_url):
    with pytest.raises(ValueError):
        build(base_url)


@pytest.mark.parametrize("build", CONFIG_BUILDERS, ids=CONFIG_IDS)
@pytest.mark.parametrize(
    "base_url",
    [
        "http://localhost:1234/v1",
        "http://127.0.0.1:1234",
        "http://ollama.localhost:8080",
        "https://api.example.com/v1",
        "https://me:secret@api.example.com/v1",
    ],
)
def test_provider_config_still_accepts_local_and_https_urls(build, base_url):
    assert build(base_url).base_url == base_url


@pytest.mark.parametrize("build", CONFIG_BUILDERS, ids=CONFIG_IDS)
def test_provider_config_drops_spaces_around_a_pasted_url(build):
    assert build(" http://localhost:1234/v1 ").base_url == "http://localhost:1234/v1"


@pytest.mark.parametrize("build", CONFIG_BUILDERS, ids=CONFIG_IDS)
def test_provider_config_accepts_the_loopback_address_that_setup_accepts(build):
    assert valid_base_url("http://[::1]:1234/v1")
    assert build("http://[::1]:1234/v1").base_url == "http://[::1]:1234/v1"


@pytest.mark.parametrize(
    "value",
    [
        *MENTIONS_ONLY,
        "http://localhost:abc",
        "localhost:abc",
        "ftp://localhost",
    ],
)
def test_profile_base_url_prompt_refuses_text_that_only_mentions_localhost(value):
    assert validate_base_url(value).success is False


@pytest.mark.parametrize(
    "value",
    [
        "http://localhost:1234/v1",
        "http://127.0.0.1:1234",
        "https://api.example.com/v1",
    ],
)
def test_profile_base_url_prompt_still_accepts_local_and_remote(value):
    assert validate_base_url(value).success is True


@pytest.mark.parametrize(
    "value",
    [
        "http://local\nhost:1234/v1",
        "http://example.com:99999/localhost",
        "http://example.com/localhost",
        "localhost:1234",
        "http://local host/v1",
        "http://localhost/a\tb",
        "https://example.com/a\x80b",
        "http://[::1]garbage/v1",
        "https://example.com\\evil/v1",
        "http://localhost@example.com/v1",
        "http://localhost.example.com/v1",
        "http://foo..localhost/v1",
        "http://localhost../v1",
        "https://.example.com/v1",
        f"http://{'a' * 64}.localhost/v1",
    ],
)
def test_all_url_consumers_refuse_invalid_addresses(value):
    with pytest.raises(ConfigurationValidationError):
        validate_openai_config({"model": "gpt-4", "base_url": value})
    assert not validate_base_url(value).success
    assert not valid_base_url(value)
    with pytest.raises(ValueError):
        _provider_config(value)


@pytest.mark.parametrize("host", ["ollama.localhost:8080", "a" * 63 + ".localhost", "localhost."])
def test_setup_accepts_a_name_of_this_computer(host):
    assert valid_base_url(f"http://{host}/v1")
