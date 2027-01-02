"""Regression tests for whole-profile token limit validation."""

import pytest

from kollabor_ai.profile_validator import validate_profile_config


@pytest.mark.parametrize("provider", ["openai", "anthropic", "auto"])
@pytest.mark.parametrize("limit", [-100, -1, 0])
def test_profile_rejects_nonpositive_token_limits(provider, limit):
    result = validate_profile_config(
        {"provider": provider, "model": "gpt-4o-mini", "max_tokens": limit}
    )

    assert not result.success
    assert "max_tokens" in result.message
    assert ">= 1" in result.message


@pytest.mark.parametrize("provider", ["openai", "anthropic", "auto"])
@pytest.mark.parametrize("settings", [{}, {"max_tokens": 1}, {"max_tokens": 1000000}])
def test_profile_accepts_missing_or_positive_token_limits(provider, settings):
    result = validate_profile_config(
        {"provider": provider, "model": "gpt-4o-mini", **settings}
    )

    assert result.success
