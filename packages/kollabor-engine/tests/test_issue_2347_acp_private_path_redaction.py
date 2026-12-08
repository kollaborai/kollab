"""Private ACP configuration paths are hidden from profile responses."""

from kollabor_engine.routes.profiles import _redacted_profile_dict

from kollabor_ai import LLMProfile


def test_config_file_argument_path_is_redacted_from_profile_response():
    private_path = "/home/alice/.config/acp/private.toml"
    profile = LLMProfile(
        name="harness",
        provider="acp",
        command=("runner", "--config-file", private_path),
    )

    response = _redacted_profile_dict(profile)

    assert response["acp_command"] == ["runner", "--config-file", "••••••••"]
    assert private_path not in str(response)
