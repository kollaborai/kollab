"""Regression tests for boolean OpenAI max_tokens configuration values."""

import pytest

from kollabor_config.loader import (
    ConfigurationValidationError,
    validate_openai_config,
)


@pytest.mark.parametrize("max_tokens", [True, False])
def test_boolean_max_tokens_is_rejected(max_tokens):
    with pytest.raises(
        ConfigurationValidationError, match="max_tokens must be an integer"
    ):
        validate_openai_config({"model": "x", "max_tokens": max_tokens})


def test_positive_integer_max_tokens_is_accepted():
    validate_openai_config({"model": "x", "max_tokens": 1})
