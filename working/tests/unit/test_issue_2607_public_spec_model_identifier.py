import re
from pathlib import Path

SPEC = (
    Path(__file__).resolve().parents[2]
    / "docs/specs/2607-dispute-resolution-specialist.md"
)


def test_public_feature_spec_does_not_publish_model_identifiers():
    text = SPEC.read_text(encoding="utf-8")

    assert not re.search(
        r"\b(?:gpt|claude|gemini)[-_]?\d*[-_][a-z0-9.-]+\b",
        text,
        re.IGNORECASE,
    ), "public feature spec contains a model identifier"
