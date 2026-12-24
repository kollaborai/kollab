"""Keep the waiter resource-leak test on a Windows smoke path that loads conftest."""

from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "windows-smoke.yml"


def test_waiter_line_windows_smoke_loads_unclosed_resource_fixture():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["import-smoke"]["steps"]
    invocations = [
        step["run"]
        for step in steps
        if "test_hub_bridge_waiter_line.py" in step.get("run", "")
        and '-m "not quarantine"' in step["run"]
    ]

    assert len(invocations) == 1
    assert "--noconftest" not in invocations[0]
