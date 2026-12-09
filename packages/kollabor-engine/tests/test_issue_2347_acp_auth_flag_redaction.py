"""ACP authorization flag values are not exposed by profile responses."""

from kollabor_engine.routes.profiles import _redacted_profile_dict

from kollabor_ai import LLMProfile


def test_authorization_flag_value_is_redacted_from_profile_response():
    secret = "Bearer private-auth-value"
    profile = LLMProfile(
        name="harness",
        provider="acp",
        command=("runner", f"--authorization={secret}"),
    )

    response = _redacted_profile_dict(profile)

    assert response["acp_command"] == ["runner", "--authorization=••••••••"]
    assert secret not in str(response)
