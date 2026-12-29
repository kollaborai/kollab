"""Regression coverage for boolean values in numeric profile settings."""

import pytest

from kollabor_ai.profile_validator import validate_profile_config


@pytest.mark.parametrize("field", ["temperature", "max_tokens"])
@pytest.mark.parametrize("value", [True, False])
def test_openai_profile_rejects_boolean_numeric_settings(field, value):
    result = validate_profile_config({"provider": "openai", "model": "x", field: value})

    assert not result.success
    assert field in result.message


@pytest.mark.parametrize(
    "settings",
    [
        {},
        {"temperature": 0, "max_tokens": 0},
        {"temperature": 2.0, "max_tokens": 100},
        {"temperature": 0.7, "max_tokens": 1},
    ],
)
def test_openai_profile_accepts_numeric_and_missing_settings(settings):
    result = validate_profile_config({"provider": "openai", "model": "x", **settings})

    assert result.success


@pytest.mark.parametrize(
    "settings",
    [{"temperature": None}, {"temperature": 2.1}, {"max_tokens": 1.5}],
)
def test_openai_profile_rejects_invalid_numeric_settings(settings):
    result = validate_profile_config({"provider": "openai", "model": "x", **settings})

    assert not result.success
