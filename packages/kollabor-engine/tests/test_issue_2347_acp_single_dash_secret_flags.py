"""Single-dash ACP credential flags stay hidden and survive profile edits."""

from kollabor_engine.routes.profiles import (
    _redacted_acp_command,
    _redacted_profile_dict,
    _restore_masked_acp_arguments,
)

from kollabor_ai import LLMProfile


def test_single_dash_credential_flag_value_is_redacted_from_profile_response():
    secret = "single-dash-secret"
    profile = LLMProfile(
        name="harness",
        provider="acp",
        command=("runner", f"-access-token={secret}"),
    )

    assert _redacted_profile_dict(profile)["acp_command"] == [
        "runner",
        "-access-token=••••••••",
    ]


def test_single_dash_separate_credential_value_is_redacted():
    assert _redacted_acp_command(["runner", "-client-key", "single-dash-secret"]) == [
        "runner",
        "-client-key",
        "••••••••",
    ]


def test_single_dash_masked_credential_is_restored_when_profile_is_edited():
    original = ["runner", "-access-token=single-dash-secret"]
    submitted = ["runner", "-access-token=••••••••"]

    assert _restore_masked_acp_arguments(submitted, original) == original
