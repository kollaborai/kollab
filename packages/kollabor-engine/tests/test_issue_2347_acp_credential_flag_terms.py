"""Credential terminology outside token/key/password/secret stays redacted."""

import pytest
from kollabor_engine.routes.profiles import _redacted_profile_dict

from kollabor_ai import LLMProfile


@pytest.mark.parametrize("flag", ["--auth", "--credential", "--bearer"])
def test_credential_flag_values_are_redacted_from_profile_response(flag):
    secret = "private-auth-value"
    profile = LLMProfile(
        name="harness",
        provider="acp",
        command=("runner", f"{flag}={secret}"),
    )

    response = _redacted_profile_dict(profile)

    assert response["acp_command"] == ["runner", f"{flag}=••••••••"]
    assert secret not in str(response)
