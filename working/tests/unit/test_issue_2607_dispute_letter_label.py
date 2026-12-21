"""The dispute role explicitly labels drafts, including conditional requests (#2607)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_dispute_prompt_labels_conditional_request_as_letter():
    prompt = (ROOT / "bundles/agents/dispute-resolution/sections/00-header.md").read_text(encoding="utf-8")
    assert "Label a drafted request as a draft letter" in prompt
