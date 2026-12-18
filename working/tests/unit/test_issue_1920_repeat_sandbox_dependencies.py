"""The repeat-test job provisions dependencies required by changed sandbox tests."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_repeat_changed_tests_installs_linux_sandbox_dependencies():
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    steps = workflow["jobs"]["repeat_changed_tests"]["steps"]
    install = next(
        (step for step in steps if step.get("name") == "Install sandbox and shell dependencies"),
        None,
    )

    assert install is not None
    assert "bubblewrap zsh" in install["run"]
    assert "bwrap --unshare-user --ro-bind / / true" in install["run"]
