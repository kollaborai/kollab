from pathlib import Path


def test_coordinator_requires_both_network_agent_runs_even_when_omitted():
    prompt = (
        Path(__file__).parents[2]
        / "bundles/agents/koordinator/sections/00-header.md"
    ).read_text()

    assert (
        "for network-agent work covered by the network agent acceptance guide,\n"
        "      treat separate current-source and installed-package live runs as\n"
        "      acceptance criteria even when the task omits them; require both to\n"
        "      pass on the exact current build with their results recorded; if a\n"
        "      run cannot be performed, report the work incomplete and name the\n"
        "      missing run"
    ) in prompt
