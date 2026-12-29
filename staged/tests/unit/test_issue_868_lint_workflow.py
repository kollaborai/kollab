import shlex
from pathlib import Path

import yaml


def test_standards_checks_all_product_rules_and_narrow_test_rules():
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.load((root / ".github/workflows/ci.yml").read_text(), Loader=yaml.BaseLoader)
    steps = workflow["jobs"]["standards-check"]["steps"]
    commands = [
        shlex.split(line) for step in steps for line in step.get("run", "").splitlines() if "ruff check" in line
    ]
    assert any(
        all(path in cmd for path in ("kollabor", "packages", "plugins")) and "--select" not in cmd for cmd in commands
    )
    assert any("tests" in cmd and "--select" in cmd and "E9,F63,F7,F82" in cmd for cmd in commands)
