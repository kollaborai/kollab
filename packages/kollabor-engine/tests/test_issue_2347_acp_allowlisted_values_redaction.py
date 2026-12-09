from kollabor_engine.routes.profiles import (
    _redacted_profile_dict,
    _restore_masked_acp_arguments,
)

from kollabor_ai import LLMProfile


def test_allowlisted_acp_flag_values_are_hidden_and_restored_on_unchanged_edit():
    command = (
        "runner",
        "--model",
        "Bearer private-auth-material",
        "--profile",
        "/home/alice/.config/acp/private.toml",
        "--log-level=info",
    )
    profile = LLMProfile(name="harness", provider="acp", command=command)

    response = _redacted_profile_dict(profile)

    assert response["acp_command"] == [
        "runner",
        "--model",
        "••••••••",
        "--profile",
        "••••••••",
        "--log-level=info",
    ]
    assert _restore_masked_acp_arguments(response["acp_command"], command) == list(
        command
    )
