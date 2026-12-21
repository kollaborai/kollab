"""Every workflow ``shell:`` is one GitHub Actions runs (#1920).

A job with ``shell: zsh`` fails in seconds with "Invalid shell option": only the built-in
names run as-is, any other shell needs a ``{0}`` template such as ``zsh {0}``.
"""

from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
BUILT_IN = {"bash", "sh", "pwsh", "python", "cmd", "powershell"}


def _shells(node, where):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "shell" and isinstance(value, str):
                yield where, value
            else:
                yield from _shells(value, f"{where}.{key}")
    elif isinstance(node, list):
        for i, item in enumerate(node):
            yield from _shells(item, f"{where}[{i}]")


def test_every_workflow_shell_is_built_in_or_a_template():
    bad = [
        f"{path.name}:{where}: {shell!r}"
        for path in sorted(WORKFLOWS.glob("*.yml"))
        for where, shell in _shells(yaml.safe_load(path.read_text()), "")
        if shell not in BUILT_IN and "{0}" not in shell and "${{" not in shell
    ]
    assert not bad, "shell must be a built-in or contain {0}: " + "; ".join(bad)
