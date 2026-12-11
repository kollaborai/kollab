"""API contract for explicitly environment backed provider keys (#2393)."""

from kollabor_engine.routes.profiles import CreateProfileRequest, UpdateProfileRequest
from pydantic import ValidationError


def test_create_and_update_accept_variable_name_and_reject_invalid_name():
    assert CreateProfileRequest(name="x", api_key_env="CLAUDE_KEY").api_key_env == "CLAUDE_KEY"
    assert UpdateProfileRequest(api_key_env="CLAUDE_KEY").api_key_env == "CLAUDE_KEY"
    for factory in (lambda: CreateProfileRequest(name="x", api_key_env="9BAD"), lambda: UpdateProfileRequest(api_key_env="BAD-NAME")):
        try:
            factory()
        except ValidationError:
            pass
        else:
            raise AssertionError("invalid environment variable name was accepted")


def test_empty_update_value_is_supported_to_clear_environment_selection():
    assert UpdateProfileRequest(api_key_env="").api_key_env == ""
