"""Regression coverage for mixed-case 19-character GitHub token redaction."""

from kollabor_plugins.redaction import contains_sensitive_text, redact_sensitive_text


def test_mixed_case_nineteen_character_github_tokens_are_redacted() -> None:
    tokens = (f"ghp_{'A' * 18}a", f"ghp_{'a' * 18}A")

    for token in tokens:
        assert contains_sensitive_text(token)
        assert redact_sensitive_text(token, redact_paths=False) == "[redacted]"


def test_identical_nineteen_character_lookalikes_stay_unredacted() -> None:
    for token in (f"ghp_{'A' * 19}", f"ghp_{'a' * 19}"):
        assert not contains_sensitive_text(token)
        assert redact_sensitive_text(token, redact_paths=False) == token


def test_twenty_character_github_suffix_is_redacted_even_when_identical() -> None:
    token = f"ghp_{'A' * 20}"

    assert contains_sensitive_text(token)
    assert redact_sensitive_text(token, redact_paths=False) == "[redacted]"
