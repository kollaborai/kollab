from pathlib import Path


def test_coordinator_reports_missing_exact_build_live_runs_as_incomplete():
    prompt = (
        Path(__file__).parents[2]
        / "bundles/agents/koordinator/sections/00-header.md"
    ).read_text()

    assert (
        "If either required live run is missing, failed, or cannot be tied to the\n"
        "      exact current build, report acceptance as incomplete and do not\n"
        "      claim task completion"
    ) in prompt
