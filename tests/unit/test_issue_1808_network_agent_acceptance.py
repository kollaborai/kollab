from pathlib import Path

GUIDE = Path(__file__).parents[2] / "docs/operations/network-agent-acceptance.md"


def test_network_acceptance_guide_records_provenance_and_limits() -> None:
    guide = GUIDE.read_text()

    assert "## Source-mode acceptance" in guide
    assert "77b9db446b4667f8f2bc42682b950c41ef6fb6a37fcdf5abc6e7f74725a9f29b" in guide
    assert "ea72847ad2b5276d82e5d47f952ed6504e8d7edef311a556539c4f95e51cee55" in guide
    assert "## Installed-package acceptance" in guide
    assert "kollab-0.10.1-py3-none-any.whl" in guide
    assert "059a00c46ff989bfed1efc19e7bac65b16a4fbf1f18ad1f518ae98d8870a0b85" in guide
    assert "## Reviewed change boundary" in guide
    assert "No live source-mode or installed-package run was performed" in guide
