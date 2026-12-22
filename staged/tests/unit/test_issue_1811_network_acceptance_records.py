from pathlib import Path

GUIDE = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "operations"
    / "network-agent-acceptance.md"
)


def test_network_acceptance_guide_binds_records_to_source_and_artifact_identity():
    content = GUIDE.read_text(encoding="utf-8")

    assert "## Current-source acceptance" in content
    assert "## Installed-package acceptance" in content
    assert "source commit" in content.lower()
    assert "tree state" in content.lower()
    assert "sha-256" in content.lower()
    assert "distribution version" in content.lower()
    assert "wheel" in content.lower()
    assert "not established" in content.lower()
