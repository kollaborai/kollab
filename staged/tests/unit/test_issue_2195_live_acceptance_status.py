from pathlib import Path

GUIDE = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "operations"
    / "network-agent-acceptance.md"
)


def test_guide_reports_missing_exact_build_live_acceptance_runs():
    content = GUIDE.read_text(encoding="utf-8")

    assert (
        "No live source-mode or installed-package run was supplied for the current build."
        in content
    )
    assert (
        "acceptance for both modes is not established"
        in content
    )
