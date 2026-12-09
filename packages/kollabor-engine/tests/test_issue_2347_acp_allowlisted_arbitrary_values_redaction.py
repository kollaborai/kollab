"""Unrestricted ACP option values must not be echoed by profile responses."""

from kollabor_engine.routes.profiles import (
    _redacted_profile_dict,
    _restore_masked_acp_arguments,
)

from kollabor_ai import LLMProfile


def test_arbitrary_values_for_previously_allowlisted_flags_are_hidden_and_restored():
    command = ("runner", "--model", "violet-rail-5029", "--profile=personal")
    profile = LLMProfile(name="harness", provider="acp", command=command)

    response = _redacted_profile_dict(profile)

    assert response["acp_command"] == [
        "runner",
        "--model",
        "••••••••",
        "--profile=••••••••",
    ]
    assert "violet-rail-5029" not in str(response)
    assert "personal" not in str(response)
    assert _restore_masked_acp_arguments(response["acp_command"], command) == list(
        command
    )
