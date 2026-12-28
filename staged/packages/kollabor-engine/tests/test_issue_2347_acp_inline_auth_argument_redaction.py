"""Combined ACP option tokens can contain authentication values."""

from kollabor_engine.routes.profiles import _redacted_profile_dict

from kollabor_ai import LLMProfile


def test_combined_header_argument_value_is_redacted():
    secret = "private-authorization-value"
    profile = LLMProfile(
        name="harness",
        provider="acp",
        command=("runner", f"-HAuthorization: Bearer {secret}"),
    )

    response = _redacted_profile_dict(profile)

    assert secret not in str(response), response
