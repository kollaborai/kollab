"""Unknown ACP option values must not be exposed by profile responses."""

from kollabor_engine.routes.profiles import _redacted_profile_dict

from kollabor_ai import LLMProfile


def test_unknown_credential_flag_values_are_redacted_from_profile_response():
    secrets = (
        "private-signed-assertion",
        "private-client-jwt",
        "private-signing-material",
    )
    profile = LLMProfile(
        name="harness",
        provider="acp",
        command=(
            "runner",
            f"--client-assertion={secrets[0]}",
            "--jwt",
            secrets[1],
            f"--private-key={secrets[2]}",
        ),
    )

    response = _redacted_profile_dict(profile)

    assert all(secret not in str(response) for secret in secrets), response
    assert response["acp_command"] == [
        "runner",
        "--client-assertion=••••••••",
        "--jwt",
        "••••••••",
        "--private-key=••••••••",
    ]
