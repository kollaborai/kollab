"""The web UI recognizes the engine's "provider is unavailable" text (#3353).

The sentence is written for the terminal app and tells the reader to run /setup.
The web UI replaces it with its own words and a button, and finds it by this exact
text (packages/kollabor-webui/frontend/src/provider-readiness.ts). Change both together.
"""

import types

from kollabor_ai.api_communication_service import APICommunicationService


def _error(name: str):
    service = types.SimpleNamespace(
        _profile=types.SimpleNamespace(name=name, get_provider=lambda: "auto")
    )
    return APICommunicationService._provider_unavailable_error(service)


def test_provider_unavailable_text_is_the_one_the_web_ui_replaces():
    error = _error("default")
    assert error.error_code == "provider_unavailable"
    assert str(error).endswith(
        "Provider for profile 'default' is unavailable. Check the profile "
        "configuration and run /setup to reinitialize it."
    )


def test_a_name_with_an_apostrophe_is_double_quoted():
    assert 'Provider for profile "what\'s new" is unavailable. ' in str(_error("what's new"))
