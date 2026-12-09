"""Dash-prefixed ACP flag values stay masked and survive unchanged edits."""

from kollabor_engine.routes.profiles import (
    _redacted_profile_dict,
    _restore_masked_acp_arguments,
)

from kollabor_ai import LLMProfile


def test_dash_prefixed_credential_value_is_redacted_and_restored():
    secret = "-private-material"
    command = ("runner", "--private-key", secret)
    profile = LLMProfile(name="harness", provider="acp", command=command)

    response = _redacted_profile_dict(profile)

    assert response["acp_command"] == ["runner", "--private-key", "••••••••"]
    assert secret not in str(response)
    assert _restore_masked_acp_arguments(response["acp_command"], command) == list(
        command
    )
