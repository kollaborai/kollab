from pathlib import Path


def test_coordinator_requires_both_live_runs_before_completion():
    prompt = (
        Path(__file__).parents[2]
        / "bundles/agents/koordinator/sections/00-header.md"
    ).read_text()

    assert (
        "when acceptance requires live source-mode and installed-package runs,\n"
        "      do not use the exact first line “Task complete” until both have passed\n"
        "      on the exact current build and their results are recorded"
    ) in prompt
