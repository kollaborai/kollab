"""Keep the public ACP guide aligned with current profiles and evidence."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_acp_guide_scopes_current_profiles_and_historical_evidence():
    guide = (ROOT / "docs/features/acp.md").read_text()
    profiles_source = (
        ROOT / "packages/kollabor-ai/src/kollabor_ai/profile_manager.py"
    ).read_text()
    profiles_block = profiles_source.split("DEFAULT_PROFILES: Dict", 1)[1].split(
        "def __init__", 1
    )[0]
    built_in_acp_profiles = set(
        re.findall(r'^        "([^"]+)": \{\s*\n            "provider": "acp"', profiles_block, re.MULTILINE)
    )

    assert built_in_acp_profiles == {"claude-code", "codex-cli"}
    assert "Qualification status (2026-10-18)" in guide
    assert "same-host" in guide
    assert "cross-device vendor continuity is not established" in guide
    assert "`agy acp` in a custom profile" in guide
    assert "supported-auth positive qualification remains open" in guide
    assert "307390ce" not in guide

    for profile in built_in_acp_profiles:
        assert f"`{profile}`" in guide

    for link in ("../specs/acp-bridge.md", "../specs/acp-bridge-phase1.md"):
        assert f"]({link})" in guide
        assert (ROOT / "docs/features" / link).resolve().is_file()


ACP_PAGES = (
    "docs/features/acp.md",
    "docs/specs/acp-bridge.md",
    "docs/specs/acp-bridge-phase1.md",
)


def test_acp_pages_state_the_user_web_ui_refresh_only_in_past_tense():
    # The Web UI refresh is a dated 2026-10-14 event. A sentence about it must
    # say what happened ("was refreshed") and must not say what runs now.
    for page in ACP_PAGES:
        text = " ".join((ROOT / page).read_text().split())
        for sentence in re.findall(r"user's existing Web UI[^.]*", text):
            assert re.search(r"\b(?:was|were)\b", sentence), f"{page}: {sentence}"
            assert not re.search(r"\b(?:now|currently)\b", sentence), f"{page}: {sentence}"
