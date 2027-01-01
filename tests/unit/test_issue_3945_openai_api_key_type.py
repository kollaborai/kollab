"""OpenAI API keys must be strings when supplied."""

import pytest

from kollabor_ai.profile_validator import validate_profile_config
from kollabor_config.loader import ConfigurationValidationError, validate_openai_config


@pytest.mark.parametrize("value", [0, 0.0, False, None, [], {}, 1, True])
def test_openai_validators_reject_non_string_api_keys(value):
    config = {"model": "gpt-x", "api_key": value}
    with pytest.raises(ConfigurationValidationError, match="api_key must be a string"):
        validate_openai_config(config)

    result = validate_profile_config({"provider": "openai", **config})
    assert not result.success
    assert "api_key must be a string" in result.message


@pytest.mark.parametrize("config", [{}, {"api_key": ""}, {"api_key": "key-例"}])
def test_openai_validators_accept_missing_or_string_api_keys(config):
    config = {"model": "gpt-x", **config}
    validate_openai_config(config)
    assert validate_profile_config({"provider": "openai", **config}).success
