"""MCP form patterns use the Unicode ECMAScript grammar and semantics."""

import pytest

from kollabor_agent.mcp_elicitation import _FormValidator, _form_schema


def schema(pattern):
    return _form_schema({"type": "object", "properties": {
        "value": {"type": "string", "pattern": pattern},
    }, "required": ["value"]})


@pytest.mark.parametrize(("pattern", "value", "expected"), [
    (r"^.$", "\r", False),
    (r"^.$", "🙂", True),
    (r"^\S$", "\u00a0", False),
    (r"^\s$", "\u00a0", True),
    (r"(?<word>ab)\k<word>", "abab", True),
    (r"^\p{Letter}+$", "日本", True),
    (r"^\uD800$", "\ud800", True),
    (r"^\uD800$", "\ufffd", False),
    (r"a", "cat", True),
])
def test_unicode_ecmascript_matching(pattern, value, expected):
    validator = _FormValidator(schema(pattern))
    assert validator.is_valid({"value": value}) is expected


@pytest.mark.parametrize("pattern", [r"\Z", "(?P<name>ab)", "[", "\ud800"])
def test_invalid_or_unrepresentable_pattern_is_rejected_before_display(pattern):
    with pytest.raises(ValueError, match="Unsupported MCP form pattern"):
        schema(pattern)


def test_matching_limit_fails_closed(monkeypatch):
    from kollabor_agent import mcp_elicitation

    class LimitReached:
        def test(self, *_args):
            raise mcp_elicitation.ecma.MatchLimitError("limit")

    monkeypatch.setattr(mcp_elicitation, "_compile_pattern", lambda _pattern: LimitReached())
    errors = list(mcp_elicitation._bounded_pattern(None, "a", "a", {}))
    assert len(errors) == 1
