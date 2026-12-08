"""Credential-shaped ACP flag names are redacted from profile responses."""

from kollabor_engine.routes.profiles import _redacted_profile_dict

from kollabor_ai import LLMProfile


def test_access_token_flag_value_is_redacted_from_profile_response():
    secret = "access-token-must-not-leak"
    profile = LLMProfile(
        name="harness",
        provider="acp",
        command=("runner", f"--access-token={secret}"),
    )

    response = _redacted_profile_dict(profile)

    assert response["acp_command"] == ["runner", "--access-token=••••••••"]
    assert secret not in str(response)
